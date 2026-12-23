"""
economic_core/business.py — Phase R2B: the agent as a self-sustaining company.

The agent is a startup with branches (children):
    1. Cover operating costs (LLM/RPC/tools) or it dies.
    2. Keep an emergency reserve.
    3. Reinvest to grow (skills, children).
    4. Remit net profit to the creator (payout wallet).
    5. Fund/sustain children only when the books allow it.

Every decision here is ADVISORY + auditable. Moving money still requires the
existing guardrails and human approval — this module only decides *when* the
company should expand, shrink, cut costs, or remit profits.
"""

from __future__ import annotations

import datetime
import math
import time
from enum import Enum
from typing import Any, Dict, Optional, Tuple

from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from config import config
from database import get_db, log_audit
from economy import add_ledger_entry


class BusinessMode(str, Enum):
    SURVIVAL = "SURVIVAL"   # runway < MIN_RUNWAY_SURVIVAL_DAYS → cut costs, spawn nothing
    NORMAL = "NORMAL"       # stable → operate, cover costs
    GROWTH = "GROWTH"       # runway >= MIN_RUNWAY_GROWTH_DAYS and profit >= threshold → may spawn


# --- Decision thresholds (devnet-sim friendly, config overridable later) ------
MIN_RUNWAY_SURVIVAL_DAYS = 30.0    # below → SURVIVAL mode
MIN_RUNWAY_GROWTH_DAYS = 60.0      # above + profit → GROWTH mode
MIN_GROWTH_PROFIT_USD = 50.0       # profit needed to consider spawning
CHILD_MIN_RUNWAY_DAYS = 7.0        # below → prune child
CHILD_MAX_LOSS_DAYS = 3.0          # consecutive loss days → prune child
CHILD_REMIT_RATIO = 0.90           # child sends 90% of profit to parent, keeps 10%
SURVIVAL_BUDGET_FACTOR = 0.50      # budgets cut to 50% in SURVIVAL mode


# ---------------------------------------------------------------------------
# Measurement helpers (per-agent, from the ledger — deterministic & auditable)
# ---------------------------------------------------------------------------

def _agent_daily_burn_usd(agent_id: str) -> float:
    """Average daily burn (USD) from the agent's own ledger (last 30 days).

    Deterministic and auditable like ``_agent_runway_days``; returns 0.0 when
    there is no measured cost in the window (the agent is not spending yet).
    """
    cutoff = time.time() - (30 * 86400)
    with get_db() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(amount), 0.0) AS burn FROM economy_ledger"
            " WHERE agent_id = ? AND entry_type = 'COST' AND timestamp >= ?",
            (agent_id, cutoff),
        ).fetchone()
    burn_30d = float(row["burn"] or 0.0)
    if burn_30d <= 0:
        return 0.0
    return burn_30d / 30.0


def _agent_runway_days(agent_id: str) -> float:
    """Runway (days) from the agent's own ledger: USDC+reserve / daily burn.

    Returns float('inf') when there is no measured burn in the last 30 days
    (the agent is not yet spending anything → runway is unconstrained).
    """
    daily_burn = _agent_daily_burn_usd(agent_id)
    if daily_burn <= 0:
        return float("inf")
    agent = get_agent(agent_id)
    usdc = float(agent.get("usdc_balance") or 0.0) + float(agent.get("bucket_reserve") or 0.0)
    if not math.isfinite(usdc) or usdc <= 0:
        return 0.0
    ratio = usdc / daily_burn
    if not math.isfinite(ratio):
        return float("inf")
    return round(ratio, 2)


def colony_financial_state(parent_id: str) -> Dict[str, Any]:
    """Family-wide liquidity snapshot (parent + active children), read-only.

    Fail-closed by design: a member that cannot be read is counted as $0 and
    flagged in ``unreadable_members``, so a data problem can never make the
    colony look richer than it is (a wrong "affordable" verdict is the only
    unacceptable failure mode for an autonomous spender).
    """
    from replication import list_children  # late import (module cycle avoidance)

    parent = get_agent(parent_id)
    parent_liquid = float(parent.get("usdc_balance") or 0.0) + float(parent.get("bucket_reserve") or 0.0)
    parent_sol = float(parent.get("sol_balance") or 0.0)
    members = [{
        "agent_id": parent_id,
        "liquid_usdc": round(parent_liquid, 4),
        "sol_balance": round(parent_sol, 6),
    }]
    child_liquid = 0.0
    child_sol = 0.0
    missing: list = []
    try:
        children = list_children(parent_id=parent_id, only_active=True)
    except Exception:
        children = []
    for child in children:
        cid = child.get("child_id")
        try:
            agent = get_agent(cid)
        except Exception:
            missing.append(cid)
            continue
        cl = float(agent.get("usdc_balance") or 0.0) + float(agent.get("bucket_reserve") or 0.0)
        cs = float(agent.get("sol_balance") or 0.0)
        child_liquid += cl
        child_sol += cs
        members.append({"agent_id": cid, "liquid_usdc": round(cl, 4), "sol_balance": round(cs, 6)})
    return {
        "parent_id": parent_id,
        "active_children": len([m for m in members if m["agent_id"] != parent_id]),
        "liquid_usdc": round(parent_liquid + child_liquid, 4),
        "sol_balance": round(parent_sol + child_sol, 6),
        "parent_liquid_usdc": round(parent_liquid, 4),
        "members": members,
        "unreadable_members": missing,
    }


def _consecutive_loss_days(agent_id: str) -> int:
    """Trailing days where measured costs exceeded revenue (0 if profitable)."""
    cutoff = time.time() - (CHILD_MAX_LOSS_DAYS * 86400 * 2)
    with get_db() as conn:
        rows = conn.execute(
            "SELECT entry_type, amount, timestamp FROM economy_ledger"
            " WHERE agent_id = ? AND timestamp >= ? ORDER BY timestamp ASC",
            (agent_id, cutoff),
        ).fetchall()
    days: Dict[str, float] = {}
    for r in rows:
        day = datetime.datetime.fromtimestamp(r["timestamp"], datetime.timezone.utc).strftime("%Y-%m-%d")
        val = float(r["amount"] or 0.0)
        if r["entry_type"] in ("COST", "WITHDRAWAL"):
            days[day] = days.get(day, 0.0) - val
        elif r["entry_type"] in ("REALIZED_REVENUE", "FUNDING_RECEIVED", "REVENUE", "REMIT_PARENT"):
            days[day] = days.get(day, 0.0) + val
    loss_days = 0
    for day in sorted(days, reverse=True):
        if days[day] < 0:
            loss_days += 1
        else:
            break
    return loss_days


# ---------------------------------------------------------------------------
# Public business API
# ---------------------------------------------------------------------------

def evaluate_business_health(agent_id: Optional[str] = None) -> Dict[str, Any]:
    """Return the company health snapshot for an agent."""
    aid = agent_id or DEFAULT_AGENT_ID
    agent = get_agent(aid)
    runway = _agent_runway_days(aid)
    profit = float(agent.get("bucket_agent_profit") or 0.0)
    reserve = float(agent.get("bucket_reserve") or 0.0)
    usdc = float(agent.get("usdc_balance") or 0.0)

    if runway < MIN_RUNWAY_SURVIVAL_DAYS:
        mode = BusinessMode.SURVIVAL
    elif runway >= MIN_RUNWAY_GROWTH_DAYS and profit >= MIN_GROWTH_PROFIT_USD:
        mode = BusinessMode.GROWTH
    else:
        mode = BusinessMode.NORMAL

    return {
        "agent_id": aid,
        "mode": mode.value,
        "runway_days": None if runway == float("inf") else runway,
        "runway_unconstrained": runway == float("inf"),
        "profit_usd": round(profit, 4),
        "reserve_usd": round(reserve, 4),
        "usdc_balance": round(usdc, 4),
        "can_spawn_child": mode == BusinessMode.GROWTH,
        "suggest_optimize_costs": mode == BusinessMode.SURVIVAL,
        "evaluated_at": time.time(),
    }


def can_parent_afford_child(parent_id: str) -> Tuple[bool, str]:
    """Fail-closed gate: only spawn when the WHOLE colony can actually afford it.

    Rules (each one independently able to block; any data problem denies):
      - Not in SURVIVAL mode (runway >= MIN_RUNWAY_SURVIVAL_DAYS).
      - Parent keeps COLONY_MIN_RESERVE_AFTER_SPAWN_USDC after funding the seed.
      - Post-funding runway (liquid / daily burn) stays >= the configured
        COLONY_MIN_POST_FUNDING_RUNWAY_DAYS.
      - Colony SOL never drops below COLONY_MIN_SOL_GAS_RESERVE (default 0 = off).
      - The seed never exceeds COLONY_MAX_SEED_FRACTION_OF_COLONY of the colony's
        liquid USDC (parent + active children), so a single decision can never
        bet the family's runway.
    """
    health = evaluate_business_health(parent_id)
    if health["mode"] == BusinessMode.SURVIVAL.value:
        runway_txt = health["runway_days"] if health["runway_days"] is not None else "∞"
        return False, (
            f"Modo SOBREVIVÊNCIA (runway {runway_txt}d < {MIN_RUNWAY_SURVIVAL_DAYS:.0f}d): "
            "the company must cut costs before expanding."
        )
    seed = float(getattr(config, "REPLICATION_DEFAULT_INITIAL_USDC", 10.0) or 10.0)
    agent = get_agent(parent_id)
    fundable = float(agent.get("usdc_balance") or 0.0) + float(agent.get("bucket_reserve") or 0.0)
    sol = float(agent.get("sol_balance") or 0.0)
    if fundable < seed:
        return False, f"Progenitor balance {fundable} < minimum child seed ({seed})."

    # Security: use 5.0 as the floor (not 0.0) so a missing/blank env var
    # can never silently disable the reserve requirement.
    # NOTE: no trailing "or 0.0" — 0.0 is falsy in Python and would override
    # an explicit monkeypatched 0.0; the getattr default (5.0) suffices.
    reserve_floor = float(getattr(config, "COLONY_MIN_RESERVE_AFTER_SPAWN_USDC", 5.0))
    post_funding = fundable - seed
    if post_funding < reserve_floor:
        return False, (
            f"Post-spawn liquid {post_funding:.2f} < required reserve floor "
            f"{reserve_floor:.2f}."
        )

    min_runway = float(getattr(config, "COLONY_MIN_POST_FUNDING_RUNWAY_DAYS", 0.0) or 0.0)
    if min_runway > 0:
        daily_burn = _agent_daily_burn_usd(parent_id)
        if daily_burn > 0 and (post_funding / daily_burn) < min_runway:
            return False, (
                f"Post-spawn runway {post_funding / daily_burn:.1f}d < required "
                f"{min_runway:.0f}d (burn ${daily_burn:.3f}/day)."
            )

    sol_floor = float(getattr(config, "COLONY_MIN_SOL_GAS_RESERVE", 0.0) or 0.0)
    if sol_floor > 0 and sol < sol_floor:
        return False, f"SOL gas reserve {sol} < required {sol_floor}."

    # Security: cap at 80% by default so a missing/blank config can never
    # let the seed swallow the entire colony liquidity.
    max_fraction = float(getattr(config, "COLONY_MAX_SEED_FRACTION_OF_COLONY", 0.80))
    family_liquid = colony_financial_state(parent_id)["liquid_usdc"]
    if family_liquid > 0 and (seed / family_liquid) > max_fraction:
        return False, (
            f"Seed ${seed:.2f} would exceed {max_fraction:.0%} of colony "
            f"liquidity (${family_liquid:.2f}); expansion is capped by design."
        )
    return True, "Progenitor healthy to expand (child spawn approved by governance)."


def should_create_child(parent_id: str) -> Dict[str, Any]:
    """Company decision on whether to expand now (advisory, audited).

    Includes a snapshot of the whole colony so callers never have to re-derive
    the family's liquidity to interpret the decision.
    """
    decision, reason = can_parent_afford_child(parent_id)
    return {
        "decision": decision,
        "reason": reason,
        "parent_id": parent_id,
        "decided_at": time.time(),
        "seed_usd": float(getattr(config, "REPLICATION_DEFAULT_INITIAL_USDC", 0.0) or 0.0),
        "colony": colony_financial_state(parent_id),
    }


def should_prune_child(child_id: str) -> Dict[str, Any]:
    """Company decision on whether a branch is a liability (advisory)."""
    runway = _agent_runway_days(child_id)
    loss_days = _consecutive_loss_days(child_id)
    reasons: list = []
    if runway < CHILD_MIN_RUNWAY_DAYS and runway != float("inf"):
        reasons.append(f"runway {runway}d < {CHILD_MIN_RUNWAY_DAYS:.0f}d")
    if loss_days >= CHILD_MAX_LOSS_DAYS:
        reasons.append(f"{loss_days:.0f} consecutive days of loss")
    if runway == float("inf") and loss_days == 0:
        reasons.append("child never spent nor profited (inactive)")
    decision = len(reasons) > 0
    return {
        "child_id": child_id,
        "decision": decision,
        "reasons": reasons,
        "runway_days": None if runway == float("inf") else runway,
        "consecutive_loss_days": loss_days,
        "decided_at": time.time(),
    }


def optimize_costs(agent_id: Optional[str] = None) -> Dict[str, Any]:
    """SURVIVAL-mode cost management: halve budgets (fail-closed, audited).

    Only lowers budgets when it actually reduces something; never touches
    balances or reserve. Idempotent per evaluation.
    """
    aid = agent_id or DEFAULT_AGENT_ID
    health = evaluate_business_health(aid)
    actions: list = []
    if health["mode"] == BusinessMode.SURVIVAL.value:
        agent = get_agent(aid)
        current_daily = float(agent.get("budget_daily_usd") or 0.0)
        current_hourly = float(agent.get("budget_hourly_usd") or 0.0)
        new_daily = round(current_daily * SURVIVAL_BUDGET_FACTOR, 4)
        new_hourly = round(current_hourly * SURVIVAL_BUDGET_FACTOR, 4)
        if new_daily < current_daily or new_hourly < current_hourly:
            update_agent(aid, {"budget_daily_usd": new_daily, "budget_hourly_usd": new_hourly})
            actions.append(
                f"budgets reduced to {SURVIVAL_BUDGET_FACTOR:.0%} "
                f"(daily {current_daily}→{new_daily}, hourly {current_hourly}→{new_hourly})"
            )
            log_audit(
                "BUSINESS_OPTIMIZE_COSTS",
                "WARN",
                f"Agent {aid} in SURVIVAL - costs optimized: {actions[0]}",
                details={"agent_id": aid, "daily": new_daily, "hourly": new_hourly},
            )
        else:
            actions.append("costs already at the floor - nothing to reduce")
    return {"agent_id": aid, "mode": health["mode"], "actions": actions, "optimized_at": time.time()}


def child_pays_parent(child_id: str, amount: float, note: str = "") -> Dict[str, Any]:
    """Branch remits profit to the parent company (90/10 split by default).

    Fail-closed:
      - Child must be a live lineage row and must have the profit to remit.
      - Ledger books the whole flow (child debit, parent credit, child keep).
      - Never moves more than the child's `bucket_agent_profit`.
    """
    # Late import avoids the economy⇄replication cycle at module load.
    from replication import get_child

    child = get_child(child_id)
    if not child:
        raise ValueError(f"Child {child_id} not found in the lineage.")
    parent_id = child.get("parent_id") or DEFAULT_AGENT_ID

    if isinstance(amount, bool):
        raise ValueError("Remittance amount must be a positive finite number.")
    raw_amt = float(amount)
    if not math.isfinite(raw_amt):
        raise ValueError("Remittance amount must be a positive finite number.")
    amt = round(raw_amt, 4)
    if amt <= 0:
        raise ValueError("Remittance amount must be a positive finite number.")
    clean_note = str(note or "")[:500]
    child_agent = get_agent(child_id)
    profit = float(child_agent.get("bucket_agent_profit") or 0.0)
    if amt > profit + 1e-9:
        raise ValueError(f"Child profit insufficient ({profit:.4f} < {amt}).")

    remit = round(amt * CHILD_REMIT_RATIO, 4)
    keep = round(amt - remit, 4)

    # Debit child, credit parent (both through the audited agent store).
    new_child_profit = round(profit - amt, 4)
    new_child_usdc = round(float(child_agent.get("usdc_balance") or 0.0) - amt + keep, 4)
    if new_child_usdc < -1e-9:
        raise ValueError(f"Child USDC balance insufficient for remittance ({child_agent.get('usdc_balance')} < {amt - keep:.4f}).")
    update_agent(child_id, {"bucket_agent_profit": new_child_profit, "usdc_balance": max(0.0, new_child_usdc)})

    parent_agent = get_agent(parent_id)
    update_agent(parent_id, {
        "bucket_agent_profit": round(float(parent_agent.get("bucket_agent_profit") or 0.0) + remit, 4),
        "usdc_balance": round(float(parent_agent.get("usdc_balance") or 0.0) + remit, 4),
    })

    add_ledger_entry("REMIT_SENT", amt, "AGENT_PROFIT", "", f"Remittance to progenitor {parent_id} {clean_note}".strip(), child_id)
    add_ledger_entry("REMIT_KEPT", keep, "RESERVE", "", f"Child retention ({child_id})", child_id)
    add_ledger_entry("REMIT_PARENT", remit, "AGENT_PROFIT", "", f"Remittance received from child {child_id} {clean_note}".strip(), parent_id)

    log_audit(
        "CHILD_REMITS_TO_PARENT",
        "INFO",
        f"Child {child_id} remitted ${remit:.4f} to progenitor {parent_id} (retention ${keep:.4f}).",
        details={"child_id": child_id, "parent_id": parent_id, "remit": remit, "keep": keep, "note": clean_note},
    )
    return {"child_id": child_id, "parent_id": parent_id, "remitted": remit, "kept": keep, "note": clean_note}


def business_summary(agent_id: Optional[str] = None) -> Dict[str, Any]:
    """Company dashboard: health + lineage + active decision thresholds."""
    aid = agent_id or DEFAULT_AGENT_ID
    health = evaluate_business_health(aid)
    from replication import lineage_summary

    return {
        "health": health,
        "lineage": lineage_summary(aid),
        "colony": colony_financial_state(aid),
        "policy": {
            "min_runway_survival_days": MIN_RUNWAY_SURVIVAL_DAYS,
            "min_runway_growth_days": MIN_RUNWAY_GROWTH_DAYS,
            "min_growth_profit_usd": MIN_GROWTH_PROFIT_USD,
            "child_min_runway_days": CHILD_MIN_RUNWAY_DAYS,
            "child_max_loss_days": CHILD_MAX_LOSS_DAYS,
            "child_remit_ratio": CHILD_REMIT_RATIO,
            "survival_budget_factor": SURVIVAL_BUDGET_FACTOR,
        },
        "generated_at": time.time(),
    }