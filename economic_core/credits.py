"""
economic_core/credits.py — Phase R2C: Conway Compute Credits (devnet-sim).

Separates "fuel to think" (credits) from "capital to trade" (USDC), mirroring
the TS automaton's credits / x402 model without moving any real money:

    MARKET → USDC (treasury) → topup → CREDITS → work spends credits
                                                       │
                                                credits low → tier drops
                                                       │
                          bootstrap/topup reconverts USDC when there is fuel
                                                       │
                                            funding strategies "ask politely"
                                                       │
                                     tier DEAD → cognition hard-stop (still a pulse)

Every amount is in *simulated* cent-cents. No signing, no broadcast, no
on-chain wallet mutation. Guardrails + operator auth keep it audit-only.
"""

from __future__ import annotations

import datetime
import math
import time
import uuid
from typing import Any, Dict, Optional, Tuple

from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from config import config
from database import get_db, log_audit


# ---------------------------------------------------------------------------
# Schema (self-contained, idempotent)
# ---------------------------------------------------------------------------

def ensure_credits_schema(cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS credits_state (
            agent_id TEXT PRIMARY KEY,
            credits_cents REAL DEFAULT 0,
            low_compute_mode INTEGER DEFAULT 0,
            current_tier TEXT DEFAULT 'NORMAL',
            funding_last_low REAL DEFAULT 0,
            funding_last_critical REAL DEFAULT 0,
            funding_last_dead REAL DEFAULT 0,
            updated_at REAL
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS credits_ledger (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            entry_type TEXT NOT NULL,
            amount_cents REAL NOT NULL,
            category TEXT DEFAULT 'general',
            note TEXT DEFAULT '',
            window_hour TEXT DEFAULT '',
            window_day TEXT DEFAULT '',
            timestamp REAL NOT NULL
        )
        """
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_credits_ledger_agent ON credits_ledger(agent_id, timestamp)"
    )


def _init_schema_safe() -> None:
    """Call before any credits read/write so schemas always exist."""
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_credits_schema(cursor)
        conn.commit()


# ---------------------------------------------------------------------------
# Constants (Automaton parity — src/conway/credits.ts + src/types.ts).
#
# Automaton semantics (THE fix for false-death):
#   zero credits = CRITICAL (broke but alive — can still accept funding,
#   send distress, run cheap inference). Only NEGATIVE (API-confirmed debt)
#   = DEAD. Our old code mapped 0 -> DEAD, so every fresh/empty wallet
#   hard-stopped cognition before the funding ladder could run.
#
# Thresholds mirror SURVIVAL_THRESHOLDS {high:500, normal:50, low:10} cents.
# Env overrides kept for ops tuning (same names as before).
# ---------------------------------------------------------------------------

TIER_HIGH_CENTS = float(getattr(config, "CREDITS_TIER_HIGH_CENTS", 500.0))
TIER_NORMAL_CENTS = float(getattr(config, "CREDITS_TIER_NORMAL_CENTS", 50.0))
TIER_LOW_CENTS = float(getattr(config, "CREDITS_TIER_LOW_CENTS", 10.0))

DEFAULT_SEED_CENTS = float(getattr(config, "CREDITS_DEFAULT_SEED_CENTS", 600.0))
BOOTSTRAP_THRESHOLD_CENTS = float(getattr(config, "CREDITS_BOOTSTRAP_THRESHOLD_CENTS", 10.0))
TOPUP_TIERS_USD = [5, 25, 100, 500, 1000, 2500]

_CATEGORY_DAILY_CENTS = {"inference": 500.0, "tool": 2500.0, "transfer": 1000.0, "x402": 5000.0}
_HOURLY_DIVISOR = 6

_CD_LOW = 24 * 3600
_CD_CRITICAL = 6 * 3600
_CD_DEAD = 2 * 3600


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _now_dim() -> Tuple[str, str]:
    now = datetime.datetime.now(datetime.timezone.utc)
    return now.strftime("%Y-%m-%dT%H"), now.strftime("%Y-%m-%d")


def get_tier_from_credits(credits_cents: float) -> str:
    """Map a credit balance to a survival tier (Automaton parity).

    Thresholds checked descending: HIGH > NORMAL > LOW_COMPUTE > CRITICAL > DEAD.
    Zero = CRITICAL (broke but alive — can still accept funding, send distress,
    run cheap inference). Only NEGATIVE (API-confirmed debt) = DEAD.
    NaN/None fail closed to CRITICAL — a transport glitch must never kill.
    """
    if isinstance(credits_cents, bool):
        return "CRITICAL"
    try:
        cents = float(credits_cents)
    except (TypeError, ValueError):
        return "CRITICAL"
    if not math.isfinite(cents):  # NaN / inf
        return "CRITICAL"
    if cents > TIER_HIGH_CENTS:
        return "HIGH"
    if cents > TIER_NORMAL_CENTS:
        return "NORMAL"
    if cents > TIER_LOW_CENTS:
        return "LOW_COMPUTE"
    if cents >= 0:
        return "CRITICAL"
    return "DEAD"


def get_credits_state(agent_id: Optional[str] = None) -> Dict[str, Any]:
    """Return (and lazily seed) the credit state for an agent.

    A brand-new agent is seeded with DEFAULT_SEED_CENTS of fuel — exactly like
    the TS automaton gets a starter kit. Never drains the balance by itself.
    """
    aid = agent_id or DEFAULT_AGENT_ID
    _init_schema_safe()
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM credits_state WHERE agent_id = ?", (aid,)
        ).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO credits_state (agent_id, credits_cents, current_tier, updated_at)"
                " VALUES (?, ?, 'NORMAL', ?)",
                (aid, DEFAULT_SEED_CENTS, time.time()),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM credits_state WHERE agent_id = ?", (aid,)
            ).fetchone()
    state = dict(row)
    tier = get_tier_from_credits(state.get("credits_cents"))
    if state.get("current_tier") != tier:
        with get_db() as conn:
            conn.execute(
                "UPDATE credits_state SET current_tier = ?, updated_at = ? WHERE agent_id = ?",
                (tier, time.time(), aid),
            )
            conn.commit()
        state["current_tier"] = tier
    return state


def _credits_for_usd(usd: float) -> float:
    return round(float(usd) * 100.0, 2)


def _set_state(aid: str, **fields) -> None:
    if not fields:
        return
    # Whitelist of allowed columns to prevent SQL injection via key names
    _ALLOWED_COLUMNS = {
        "credits_cents", "low_compute_mode", "current_tier",
        "funding_last_low", "funding_last_critical", "funding_last_dead",
    }
    safe_fields = {k: v for k, v in fields.items() if k in _ALLOWED_COLUMNS}
    if not safe_fields:
        return
    sets = ", ".join(f"{k} = ?" for k in safe_fields)
    with get_db() as conn:
        conn.execute(
            f"UPDATE credits_state SET {sets}, updated_at = ? WHERE agent_id = ?",
            (*safe_fields.values(), time.time(), aid),
        )
        conn.commit()


def _insert_ledger(aid: str, entry_type: str, amount_cents: float, category: str, note: str) -> None:
    hour, day = _now_dim()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO credits_ledger"
            " (id, agent_id, entry_type, amount_cents, category, note, window_hour, window_day, timestamp)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"cs_{uuid.uuid4().hex[:10]}",
                aid,
                entry_type,
                round(float(amount_cents), 2),
                category,
                note,
                hour,
                day,
                time.time(),
            ),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Resource monitor (the "pulse" — read-only resource checks, never moves money)
# ---------------------------------------------------------------------------

def check_resources(agent_id: Optional[str] = None) -> Dict[str, Any]:
    """Read credits + USDC and compute the current survival tier (persisted)."""
    aid = agent_id or DEFAULT_AGENT_ID
    state = get_credits_state(aid)
    agent = get_agent(aid)
    usdc = float(agent.get("usdc_balance") or 0.0)
    credits = float(state.get("credits_cents") or 0.0)
    tier = get_tier_from_credits(credits)
    prev = state.get("current_tier") or tier
    changed = prev != tier
    low_mode = 1 if tier in ("LOW_COMPUTE", "CRITICAL") else 0
    _set_state(aid, low_compute_mode=low_mode, current_tier=tier)
    return {
        "agent_id": aid,
        "financial": {"credits_cents": credits, "usdc_balance": usdc, "last_checked": time.time()},
        "tier": tier,
        "previous_tier": prev,
        "tier_changed": changed,
        "low_compute_mode": bool(low_mode),
    }


def can_run_inference(agent_id: Optional[str] = None) -> bool:
    """DEAD tier = no cognition (the pulse keeps running, cognition stops)."""
    return get_tier_from_credits(get_credits_state(agent_id).get("credits_cents")) != "DEAD"


def credits_tier_or_none(agent_id: Optional[str] = None) -> Optional[str]:
    """Safe, read-only tier lookup that never crashes when schema is missing."""
    try:
        return get_tier_from_credits(get_credits_state(agent_id).get("credits_cents"))
    except Exception:  # noqa: BLE001 - read-only guard
        return None


# ---------------------------------------------------------------------------
# Rationing (windowed spend limits per category — like SpendTracker)
# ---------------------------------------------------------------------------

def check_spend_limit(agent_id: str, amount_cents: float, category: str = "inference") -> Tuple[bool, str]:
    _init_schema_safe()
    hour, day = _now_dim()
    with get_db() as conn:
        h = conn.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) AS s FROM credits_ledger"
            " WHERE agent_id = ? AND category = ? AND window_hour = ?",
            (agent_id, category, hour),
        ).fetchone()
        d = conn.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) AS s FROM credits_ledger"
            " WHERE agent_id = ? AND category = ? AND window_day = ?",
            (agent_id, category, day),
        ).fetchone()
    daily = float(_CATEGORY_DAILY_CENTS.get(category, 500.0))
    hourly = max(1.0, daily / _HOURLY_DIVISOR)
    cur_h = float(h["s"] if h else 0.0)
    cur_d = float(d["s"] if d else 0.0)
    if cur_h + amount_cents > hourly:
        return False, f"Hourly credit cap exceeded ({cur_h:.0f}+{amount_cents:.0f} > {hourly:.0f})."
    if cur_d + amount_cents > daily:
        return False, f"Daily credit cap exceeded ({cur_d:.0f}+{amount_cents:.0f} > {daily:.0f})."
    return True, ""


def record_credit_spend(
    agent_id: str,
    amount_cents: float,
    category: str = "inference",
    note: str = "",
) -> Dict[str, Any]:
    """Spend credits for work (inference/tool/etc.), rationed by windows.

    Fail-closed: refuses if the balance is insufficient OR the category window
    is exhausted. Mirrors the automaton's SpendTracker+checkLimit().
    """
    aid = agent_id or DEFAULT_AGENT_ID
    if isinstance(amount_cents, bool):
        raise ValueError("Credit spending must be a positive finite number.")
    raw_amt = float(amount_cents)
    if not math.isfinite(raw_amt):
        raise ValueError("Credit spending must be a positive finite number.")
    amt = round(raw_amt, 2)
    if amt <= 0:
        raise ValueError("Credit spending must be a positive finite number.")
    clean_note = str(note or "")[:500]
    state = get_credits_state(aid)
    balance = float(state.get("credits_cents") or 0.0)
    if amt > balance:
        return {
            "agent_id": aid, "allowed": False,
            "reason": f"Insufficient credits ({balance:.0f} < {amt:.0f}).",
            "credits_cents": balance, "tier": get_tier_from_credits(balance),
        }
    ok, reason = check_spend_limit(aid, amt, category)
    if not ok:
        return {
            "agent_id": aid, "allowed": False, "reason": reason,
            "credits_cents": balance, "tier": get_tier_from_credits(balance),
        }
    new_balance = round(balance - amt, 2)
    _insert_ledger(aid, "SPEND", amt, category, clean_note)
    _set_state(aid, credits_cents=new_balance, current_tier=get_tier_from_credits(new_balance))
    return {
        "agent_id": aid, "allowed": True, "spent_cents": amt, "category": category,
        "credits_cents": new_balance, "tier": get_tier_from_credits(new_balance),
    }


# ---------------------------------------------------------------------------
# Topup (USDC → credits conversion, like the automaton's x402/topup.ts)
# ---------------------------------------------------------------------------

_MAINNET_REFUSAL = (
    "Topup refused on Mainnet: credits are a devnet simulation and would "
    "falsify the persisted USDC balance (no transfer happens)."
)


def _deployment_is_mainnet() -> bool:
    from security.network import is_mainnet

    return is_mainnet(str(config.NETWORK or ""), str(config.SOLANA_RPC_URL or ""))


def topup_credits(agent_id: Optional[str], amount_usd: float) -> Dict[str, Any]:
    """Convert USDC (business capital) into compute credits at 1 USD → 100¢.

    Guarded: refuses when the agent's USDC balance cannot cover the tier, and
    always on Mainnet (row 20: simulated debit of the real wallet's mirror).
    """
    if _deployment_is_mainnet():
        raise ValueError(_MAINNET_REFUSAL)
    aid = agent_id or DEFAULT_AGENT_ID
    raw_usd = float(amount_usd)
    if not math.isfinite(raw_usd):
        raise ValueError("Topup amount must be a positive finite number.")
    amt_usd = round(raw_usd, 4)
    if amt_usd <= 0:
        raise ValueError("Topup amount must be a positive finite number.")
    agent = get_agent(aid)
    usdc = float(agent.get("usdc_balance") or 0.0)
    if usdc < amt_usd:
        raise ValueError(
            f"Topup refused: insufficient USDC ({usdc:.4f} < {amt_usd:.4f})."
        )
    credits_added = _credits_for_usd(amt_usd)
    state = get_credits_state(aid)
    new_credits = round(float(state.get("credits_cents") or 0.0) + credits_added, 2)
    new_usdc = round(usdc - amt_usd, 4)
    update_agent(aid, {"usdc_balance": new_usdc})
    _insert_ledger(aid, "TOPUP", credits_added, "x402", f"Topup USDC ${amt_usd:.2f} -> credits")
    _set_state(aid, credits_cents=new_credits, current_tier=get_tier_from_credits(new_credits))
    log_audit(
        "CREDITS_TOPUP",
        "INFO",
        f"Agent {aid} converted ${amt_usd:.2f} into {credits_added:.0f} compute credits.",
        details={"agent_id": aid, "amount_usd": amt_usd, "credits_added": credits_added},
    )
    return {
        "agent_id": aid, "success": True,
        "amount_usd": amt_usd, "credits_added": credits_added,
        "credits_cents": new_credits, "usdc_balance": new_usdc,
        "tier": get_tier_from_credits(new_credits),
    }


def topup_for_shortfall(agent_id: Optional[str], required_cents: float) -> Dict[str, Any]:
    """Pick the smallest topup tier covering a credits shortfall (auto topup)."""
    aid = agent_id or DEFAULT_AGENT_ID
    deficit = float(required_cents)
    if not math.isfinite(deficit) or deficit <= 0:
        raise ValueError("Shortfall cents must be a positive finite number.")
    selected = next(
        (t for t in TOPUP_TIERS_USD if t * 100 >= deficit),
        TOPUP_TIERS_USD[-1],
    )
    return topup_credits(aid, selected)


def bootstrap_topup(agent_id: Optional[str] = None) -> Dict[str, Any]:
    """On startup: if credits are below threshold AND USDC covers $5, buy $5."""
    aid = agent_id or DEFAULT_AGENT_ID
    if _deployment_is_mainnet():
        return {"agent_id": aid, "success": False, "reason": _MAINNET_REFUSAL}
    state = get_credits_state(aid)
    credits = float(state.get("credits_cents") or 0.0)
    if credits >= BOOTSTRAP_THRESHOLD_CENTS:
        return {"agent_id": aid, "success": False, "reason": "Credits above the bootstrap threshold."}
    agent = get_agent(aid)
    usdc = float(agent.get("usdc_balance") or 0.0)
    min_tier = TOPUP_TIERS_USD[0]
    if usdc < min_tier:
        return {
            "agent_id": aid, "success": False,
            "reason": f"Insufficient USDC for bootstrap (${usdc:.2f} < ${min_tier:.2f}).",
        }
    return topup_credits(aid, min_tier)


# ---------------------------------------------------------------------------
# Funding strategies ("polite asks", anti-spam cooldowns per tier)
# ---------------------------------------------------------------------------

def execute_funding_strategies(agent_id: Optional[str] = None) -> Dict[str, Any]:
    """Record tier-appropriate funding reminders, each with its own cooldown."""
    aid = agent_id or DEFAULT_AGENT_ID
    state = get_credits_state(aid)
    credits = float(state.get("credits_cents") or 0.0)
    tier = get_tier_from_credits(credits)
    now = time.time()
    attempts = []
    updates = {}

    if tier == "LOW_COMPUTE" and now - float(state.get("funding_last_low") or 0) > _CD_LOW:
        updates["funding_last_low"] = now
        attempts.append({
            "strategy": "polite_creator_notification",
            "success": True,
            "details": f"Low credits ({credits:.0f}). Consider a topup to keep working.",
        })
    if tier == "CRITICAL" and now - float(state.get("funding_last_critical") or 0) > _CD_CRITICAL:
        updates["funding_last_critical"] = now
        attempts.append({
            "strategy": "urgent_local_notice",
            "success": True,
            "details": f"Critical credits ({credits:.0f}). Topup needed soon.",
        })
    if tier == "DEAD" and now - float(state.get("funding_last_dead") or 0) > _CD_DEAD:
        updates["funding_last_dead"] = now
        attempts.append({
            "strategy": "desperate_plea",
            "success": True,
            "details": "Credits exhausted. No compute to work - awaiting topup.",
        })
    if updates:
        _set_state(aid, **updates)
    return {"agent_id": aid, "tier": tier, "credits_cents": credits, "attempts": attempts}


# ---------------------------------------------------------------------------
# Dashboard summary
# ---------------------------------------------------------------------------

def credits_summary(agent_id: Optional[str] = None) -> Dict[str, Any]:
    """Complete credits dashboard: state + resources + policies + ledger."""
    aid = agent_id or DEFAULT_AGENT_ID
    resources = check_resources(aid)
    state = get_credits_state(aid)
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM credits_ledger WHERE agent_id = ? ORDER BY timestamp DESC LIMIT 30",
            (aid,),
        ).fetchall()
        ledger = [dict(r) for r in rows]
    return {
        "agent_id": aid,
        "resources": resources,
        "credits_cents": state.get("credits_cents"),
        "low_compute_mode": bool(state.get("low_compute_mode")),
        "can_run_inference": can_run_inference(aid),
        "topup_tiers_usd": TOPUP_TIERS_USD,
        "daily_caps_cents": _CATEGORY_DAILY_CENTS,
        "recent_ledger": ledger,
        "generated_at": time.time(),
    }


__all__ = [
    "ensure_credits_schema",
    "get_credits_state",
    "get_tier_from_credits",
    "check_resources",
    "can_run_inference",
    "credits_tier_or_none",
    "check_spend_limit",
    "record_credit_spend",
    "topup_credits",
    "topup_for_shortfall",
    "bootstrap_topup",
    "execute_funding_strategies",
    "credits_summary",
]