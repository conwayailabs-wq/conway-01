"""
economic_core/economist.py
==========================
Phase E1 — The Economist.

Turns the agent's scattered ledgers (cognitive cost, unified spend, invoices,
payments) into ONE number — realized PnL — plus the deterministic daily
discipline rule that makes the agent an economist instead of a speculator.

The 30-day goal this module feeds:
  "Close the month in the blue: realized PnL > 0 after ALL costs
   (LLM + tool + onchain gas + remits), runway MEASURED, and the first
   autonomous remit to the creator >= $1.00."

INVARIANTS:
  - READ-ONLY over money: never signs, never broadcasts, never moves funds.
  - Fail-closed: any DB/parse error yields zeros/empty, never crashes a turn.
  - Single truth for PnL:
        revenue = RECONCILED payments only (invoice_payments.reconciliation_status
                  = 'RECONCILED'; never virtual seed, never OPEN invoices).
                  The realized_revenues table mirrors the same payments for
                  audit/contability and is NEVER added here (Phase 2A-C03:
                  summing both double-counted every settled payment).
        cost    = unified_spend_ledger (LLM inference via the cognitive-cost
                  mirror + tool_execution + onchain_fee + gas_refill)
  - Double-count is impossible by construction: cognitive costs are counted
    via their mirror row in unified_spend_ledger (id prefix "cog_"), never
    added a second time from cognitive_cost_ledger.
  - The daily rule is deterministic and stateless:
        burn_24h > revenue_7d / 7  =>  DAY_TO_EARN (create value, don't trade)
        burn_24h <= revenue_7d / 7 =>  BALANCED (trading window allowed)
"""
from __future__ import annotations

import json
import math
import time
from typing import Any, Dict

from database import get_db, autonomy_kv_get, autonomy_kv_set


def _safe_usd(val: Any) -> float:
    try:
        num = float(val or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(num):
        return 0.0
    return round(num, 8)

# ---------------------------------------------------------------------------
# Revenue helpers
# ---------------------------------------------------------------------------

# 1 USDC_BASE_UNIT = 1e-6 USDC (Solana USDC mint has 6 decimals).
USDC_FACTOR = 1_000_000.0

# KV keys (autonomy_kv) — the day-close snapshot the agent wakes up to.
KV_DAY_CLOSE = "economist_day_close"
KV_VERDICT = "economist_verdict"


def _reconciled_revenue_usdc(since: float) -> float:
    """Realised revenue from RECONCILED invoice payments since `since`."""
    try:
        with get_db() as conn:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(p.amount_base_units), 0.0) AS total
                FROM invoice_payments p
                JOIN invoices i ON i.invoice_id = p.invoice_id
                WHERE p.reconciliation_status = 'RECONCILED'
                  AND p.finalized_at >= ?
                  AND UPPER(COALESCE(NULLIF(i.payment_asset, ''), 'USDC')) = 'USDC'
                  AND UPPER(COALESCE(NULLIF(i.currency, ''), 'USD')) IN ('USD', 'USDC')
                """,
                (since,),
            ).fetchone()
        return round(float(row["total"] or 0.0) / USDC_FACTOR, 8)
    except Exception:  # noqa: BLE001 — fail-closed accounting
        return 0.0


def _realized_revenues_usdc(since: float) -> float:
    """AUDIT-ONLY: revenue recorded in realized_revenues (schema amount_usdc).

    Phase 2A-C03: this table mirrors the same payments already counted by
    `_reconciled_revenue_usdc` — it is kept for audit/contability and is
    NEVER summed into the PnL (that double-counted every settled payment).

    Phase 2A-C04: `realized_at` is canonical ISO-8601 UTC TEXT, so the
    window cutoff must be bound in the same format (a raw float compares
    as text and would match every ISO-8601 row regardless of age).
    """
    try:
        since_iso = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(since))
        with get_db() as conn:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(rr.amount_usdc), 0.0) AS total
                FROM realized_revenues rr
                JOIN invoices i ON i.invoice_id = rr.invoice_id
                WHERE rr.realized_at >= ? AND rr.is_simulated = 0
                  AND UPPER(COALESCE(NULLIF(i.payment_asset, ''), NULLIF(i.currency, ''), 'USDC')) = 'USDC'
                """,
                (since_iso,),
            ).fetchone()
        return round(float(row["total"] or 0.0), 8)
    except Exception:  # noqa: BLE001 — fail-closed accounting
        return 0.0


def open_ar_usdc() -> float:
    """Accounts receivable: total of OPEN invoices (not yet revenue)."""
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(amount), 0.0) AS total "
                "FROM invoices "
                "WHERE status = 'OPEN' "
                "AND UPPER(COALESCE(NULLIF(payment_asset, ''), 'USDC')) = 'USDC' "
                "AND UPPER(COALESCE(NULLIF(currency, ''), 'USD')) IN ('USD', 'USDC')"
            ).fetchone()
        return round(float(row["total"] or 0.0), 8)
    except Exception:  # noqa: BLE001 — fail-closed accounting
        return 0.0

# ---------------------------------------------------------------------------
# Cost helpers — single source of truth: unified_spend_ledger
# ---------------------------------------------------------------------------

def _spend_since(seconds: float, category: str = "") -> float:
    """USD spent in unified_spend_ledger over the trailing window.

    Category '' = all categories. This is the ONLY cost truth the economist
    reads; cognitive costs are present through their mirror rows (id cog_*).
    """
    try:
        if isinstance(seconds, bool):
            return 0.0
        sec_f = float(seconds)
        if not math.isfinite(sec_f) or sec_f < 0:
            return 0.0
        cutoff = time.time() - sec_f
        with get_db() as conn:
            if category:
                row = conn.execute(
                    "SELECT COALESCE(SUM(amount_usd), 0.0) AS total "
                    "FROM unified_spend_ledger WHERE recorded_at >= ? AND category = ?",
                    (cutoff, category),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COALESCE(SUM(amount_usd), 0.0) AS total "
                    "FROM unified_spend_ledger WHERE recorded_at >= ?",
                    (cutoff,),
                ).fetchone()
        return round(float(row["total"] or 0.0), 8)
    except Exception:  # noqa: BLE001 — fail-closed accounting
        return 0.0


def cost_by_category(seconds: float) -> Dict[str, float]:
    """Per-category spend over the window: {'inference': x, 'tool_execution': y, ...}."""
    out: Dict[str, float] = {}
    try:
        if isinstance(seconds, bool):
            return out
        sec_f = float(seconds)
        if not math.isfinite(sec_f) or sec_f < 0:
            return out
        cutoff = time.time() - sec_f
        with get_db() as conn:
            rows = conn.execute(
                "SELECT category, COALESCE(SUM(amount_usd), 0.0) AS total "
                "FROM unified_spend_ledger WHERE recorded_at >= ? GROUP BY category",
                (cutoff,),
            ).fetchall()
        for r in rows:
            out[str(r["category"])] = round(float(r["total"] or 0.0), 8)
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return out


# ---------------------------------------------------------------------------
# The Economist's PnL
# ---------------------------------------------------------------------------

def economist_pnl(days: int = 7) -> Dict[str, Any]:
    """One number, one truth: realized PnL over the trailing `days`.

    Returns a dict with revenue, cost by category, total cost, net PnL and
    the runway snapshot status so the briefing can quote one verdict.
    """
    if isinstance(days, bool):
        raw_days = 7.0
    else:
        try:
            raw_days = float(days)
        except (TypeError, ValueError):
            raw_days = 7.0
    safe_days = max(1.0, min(raw_days, 3650.0)) if math.isfinite(raw_days) else 7.0
    window = safe_days * 86400.0
    since = time.time() - window

    revenue = _safe_usd(_reconciled_revenue_usdc(since))  # Phase 2A-C03: single truth (realized_revenues is audit-only)
    costs = cost_by_category(window)
    total_cost = _safe_usd(sum(costs.values()))

    return {
        "window_days": safe_days,
        "revenue_usdc": revenue,
        "costs_usdc": costs,
        "total_cost_usdc": total_cost,
        "pnl_usdc": _safe_usd(revenue - total_cost),
        "runway_status": _runway_status_value(),
        "snapshot_at": time.time(),
    }


def _runway_status_value() -> str:
    try:
        from economic_core.runway import generate_financial_snapshot
        return generate_financial_snapshot().runway_status.value
    except Exception:  # noqa: BLE001 — fail-closed
        return "UNKNOWN"

# ---------------------------------------------------------------------------
# Daily discipline — the economist's rule
# ---------------------------------------------------------------------------

def burn_24h_usd() -> float:
    """Total USD spent in the trailing 24h (all categories)."""
    return _spend_since(86400.0)


def burn_7d_avg_usd() -> float:
    """Average daily burn over the trailing 7 days."""
    return _spend_since(7 * 86400.0) / 7.0


def economist_daily_target() -> float:
    """Revenue the agent must earn today to stay in the blue.

    Rule: cover today's burn plus a 20% discipline margin — the agent must
    EARN at least `burn_7d_avg * 1.2` each day (Automaton survival parity).
    """
    return round(burn_7d_avg_usd() * 1.2, 8)


def economist_verdict(force_recompute: bool = False) -> Dict[str, Any]:
    """Deterministic daily verdict (read from KV unless recomputing).

    - DAY_TO_EARN: burn_24h > revenue_7d/7 -> today the agent must create
      value (jobs, work_inbox, livestream pitches); trading is NOT the move.
    - BALANCED:   burn is covered by typical daily revenue -> trading window
      is allowed to open (subject to all existing guardrails).
    """
    try:
        if not force_recompute:
            raw = autonomy_kv_get(KV_VERDICT)
            if raw:
                return json.loads(raw)
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    burn = burn_24h_usd()
    rev_7d = economist_pnl(days=7)["revenue_usdc"]
    daily_rev = rev_7d / 7.0
    target = economist_daily_target()
    runway = _runway_status_value()

    if burn > daily_rev:
        verdict = "DAY_TO_EARN"
    else:
        verdict = "BALANCED"

    result = {
        "verdict": verdict,
        "burn_24h_usd": round(burn, 8),
        "revenue_7d_usd": round(rev_7d, 8),
        "revenue_per_day_usd": round(daily_rev, 8),
        "daily_target_usd": target,
        "runway_status": runway,
    }
    try:
        autonomy_kv_set(KV_VERDICT, json.dumps(result))
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return result


def economist_priority() -> Dict[str, Any]:
    """Action directive for the current cycle (read-only).

    Merges the daily verdict with the income-channel scorecard so the loop
    knows WHAT to do next:

      - verdict=DAY_TO_EARN  -> priority='EARN'  (create value: work_inbox,
                                internal jobs, livestream pitches; NO trading)
      - verdict=BALANCED     -> priority='EARN'  still (income is thin — the
                                agent must keep earning) but with
                                allow_trading=True so the existing
                                trading guardrails may open the window.

    The top income channel comes from the agent's OWN learned scorecard
    (income_learner), so the directive is data-driven, never guessed.
    Fail-closed: any read failure degrades to a conservative EARN.
    """
    try:
        from agent_core.income_learner import (
            collect_revenue_attribution,
            score_channels,
        )

        attrib = collect_revenue_attribution()
        score = score_channels(attrib)
        ranked = sorted(
            score.items(),
            key=lambda kv: (
                float(kv[1].get("revenue_usdc") or 0.0),
                float(kv[1].get("orders") or 0.0),
            ),
            reverse=True,
        )
        top_channel = ranked[0][0] if ranked else "work_inbox"
    except Exception:  # noqa: BLE001 - conservative default
        top_channel = "work_inbox"

    v = economist_verdict(force_recompute=False)
    verdict = str(v.get("verdict") or "BALANCED").upper()
    return {
        "priority": "EARN",
        "verdict": verdict,
        "allow_trading": verdict == "BALANCED",
        "top_income_channel": top_channel,
        "daily_target_usd": float(v.get("daily_target_usd") or 0.0),
        "reason": (
            "burn exceeds daily revenue" if verdict == "DAY_TO_EARN"
            else "cover target, stay in the blue"
        ),
    }


# ---------------------------------------------------------------------------
# Day close — the snapshot the agent wakes up to
# ---------------------------------------------------------------------------

def economist_day_close(agent_id: str = "conway-01") -> Dict[str, Any]:
    """End-of-day economic close, persisted to autonomy_kv.

    Saves the full day's truth so the agent's next wake knows, without any
    API call, whether it is in the blue. Read-only over money.
    """
    since_day = time.time() - 86400.0
    day_revenue = _reconciled_revenue_usdc(since_day)  # Phase 2A-C03: single truth
    day_cost = _spend_since(86400.0)
    verdict = economist_verdict(force_recompute=True)

    close = {
        "day": time.strftime("%Y-%m-%d", time.gmtime()),
        "revenue_usdc": round(day_revenue, 8),
        "cost_usdc": round(day_cost, 8),
        "pnl_usdc": round(day_revenue - day_cost, 8),
        "daily_target_usdc": verdict["daily_target_usd"],
        "verdict": verdict["verdict"],
        "runway_status": verdict["runway_status"],
        "open_ar_usdc": open_ar_usdc(),
        "closed_at": time.time(),
        "agent_id": agent_id,
    }
    try:
        autonomy_kv_set(KV_DAY_CLOSE, json.dumps(close))
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return close


def last_day_close() -> Dict[str, Any]:
    """Read the most recent day-close snapshot (empty dict if none yet)."""
    try:
        raw = autonomy_kv_get(KV_DAY_CLOSE)
        return json.loads(raw) if raw else {}
    except Exception:  # noqa: BLE001
        return {}


__all__ = [
    "economist_pnl",
    "economist_verdict",
    "economist_priority",
    "economist_day_close",
    "last_day_close",
    "economist_daily_target",
    "burn_24h_usd",
    "burn_7d_avg_usd",
    "cost_by_category",
    "open_ar_usdc",
]
