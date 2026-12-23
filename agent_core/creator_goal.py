"""
agent_core/creator_goal.py — Creator Goal: the creator payout target as machine state.

The SOUL states the agent exists to earn its existence and that part of the
profit belongs to the creator. Until now that target lived only in prose
("pagar ao criador $5.000 em 30 dias" — the survival test): nothing measured it,
the agent never saw it at decision time, and no endpoint exposed it. This module
turns it into deterministic, auditable state.

TRUTH RULES (no self-reported numbers):
  * Progress is DERIVED from the ledger, never declared: the sum of
    ``transactions.amount`` for ``tx_type='OWNER_PROFIT_WITHDRAWAL'`` with
    ``status='COMPLETED'`` inside the active window. ``wallet`` writes COMPLETED
    only after a confirmed execution, so staged / awaiting-approval / rejected /
    failed withdrawals never count toward the goal.
  * The window start is armed ONCE and persisted in ``autonomy_kv``. Restarts
    and redeploys do not silently reset the 30-day clock. An explicit
    ``CREATOR_GOAL_START_TS`` always wins (operator override).
  * Fail-closed: goal disabled (0) -> ``enabled=False``. Any read failure
    degrades to a fail-closed dict; this module NEVER raises.

READ-ONLY: never signs, never broadcasts, never moves money. The only write is
the arm-once KV marker for the window start.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from config import config

# Window start marker (arm-once). Kept in autonomy_kv, which already survives
# process restarts in the persisted data/ volume.
KV_START = "creator_goal_start_ts"

# Terminal state proving money actually left for the creator. Written by
# wallet.execute_approved_transaction only after a confirmed execution.
_COMPLETED_TX_TYPE = "OWNER_PROFIT_WITHDRAWAL"


def _goal_settings() -> Dict[str, Any]:
    """Read the goal config at call time so monkeypatch/config reloads apply."""
    goal = float(getattr(config, "CREATOR_GOAL_USDC", 0.0) or 0.0)
    days = int(getattr(config, "CREATOR_GOAL_DAYS", 0) or 0)
    explicit_start = float(getattr(config, "CREATOR_GOAL_START_TS", 0.0) or 0.0)
    return {"goal_usdc": goal, "days": days, "explicit_start": explicit_start}


def _window_start_ts(now: float) -> float:
    """Return the window start epoch.

    Priority: explicit config override > persisted arm-once marker > arm now.
    Arming writes the marker so the deadline is stable across restarts; a
    failure to persist never breaks the read (the caller still gets a coherent
    window for this call).
    """
    explicit = _goal_settings()["explicit_start"]
    if explicit > 0:
        return explicit

    from database import autonomy_kv_get, autonomy_kv_set

    try:
        raw = autonomy_kv_get(KV_START)
        if raw:
            stored = float(raw)
            if stored > 0:
                return stored
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    try:
        autonomy_kv_set(KV_START, repr(now))
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return now


def _remitted_in_window(start_ts: float, agent_id: Optional[str] = None) -> float:
    """Sum COMPLETED creator withdrawals inside the window (ledger truth)."""
    from database import get_db

    sql = (
        "SELECT COALESCE(SUM(amount), 0.0) AS total FROM transactions "
        "WHERE tx_type = ? AND status = 'COMPLETED' AND timestamp >= ? AND is_simulated = 0"
    )
    params: list = [_COMPLETED_TX_TYPE, start_ts]
    if agent_id:
        sql += " AND agent_id = ?"
        params.append(agent_id)

    with get_db() as conn:
        row = conn.execute(sql, tuple(params)).fetchone()
    return round(float((row["total"] if row else 0.0) or 0.0), 4)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_creator_goal(agent_id: Optional[str] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """Deterministic creator-goal readout. Never raises, never moves money.

    Returns ``enabled=False`` (fail-closed) when the goal is not configured.
    When enabled, ``progress_usdc`` comes from the ledger and the status is one
    of MET / EXPIRED / ON_TRACK / BEHIND / NO_DATA.
    """
    try:
        settings = _goal_settings()
        goal = settings["goal_usdc"]
        days = settings["days"]
        if goal <= 0 or days <= 0:
            return {
                "enabled": False,
                "reason": (
                    "CREATOR_GOAL_USDC/CREATOR_GOAL_DAYS not configured — "
                    "no creator target defined."
                ),
                "goal_usdc": goal,
                "goal_days": days,
            }

        ts_now = float(now if now is not None else time.time())
        start_ts = _window_start_ts(ts_now)
        window_seconds = days * 86400.0
        deadline_ts = start_ts + window_seconds

        progress = _remitted_in_window(start_ts, agent_id)
        remaining = round(max(0.0, goal - progress), 4)
        pct_complete = round(min(100.0, (progress / goal) * 100.0), 2)

        elapsed_s = max(0.0, ts_now - start_ts)
        seconds_left = deadline_ts - ts_now
        days_elapsed = round(elapsed_s / 86400.0, 2)
        days_left = round(max(0.0, seconds_left) / 86400.0, 2)
        elapsed_frac = min(1.0, elapsed_s / window_seconds)

        if progress >= goal:
            status = "MET"
        elif seconds_left <= 0:
            status = "EXPIRED"
        elif progress <= 0:
            # No money moved yet: honest "no data" rather than a fake on-track.
            status = "NO_DATA"
        elif (progress / goal) >= elapsed_frac:
            status = "ON_TRACK"
        else:
            status = "BEHIND"

        # Required pace to still hit the deadline (None when the clock is out).
        required_daily = (
            round(remaining / days_left, 4) if days_left > 0 and remaining > 0 else None
        )

        # Projected completion from observed pace (None when pace is unknown).
        pace_daily = (
            round(progress / days_elapsed, 4) if days_elapsed > 0 and progress > 0 else None
        )
        eta_days = round(remaining / pace_daily, 2) if pace_daily and remaining > 0 else None

        return {
            "enabled": True,
            "status": status,
            "goal_usdc": goal,
            "goal_days": days,
            "progress_usdc": progress,
            "remaining_usdc": remaining,
            "pct_complete": pct_complete,
            "started_at_ts": start_ts,
            "started_at_utc": _iso(start_ts),
            "deadline_ts": deadline_ts,
            "deadline_utc": _iso(deadline_ts),
            "days_elapsed": days_elapsed,
            "days_left": days_left,
            "required_daily_usdc": required_daily,
            "observed_daily_usdc": pace_daily,
            "eta_days_at_current_pace": eta_days,
            "accounting": (
                "Derived from COMPLETED OWNER_PROFIT_WITHDRAWAL transactions in "
                "the window; staged/awaiting/rejected/failed withdrawals excluded."
            ),
        }
    except Exception as exc:  # noqa: BLE001 - readout must never break a turn
        return {
            "enabled": False,
            "reason": f"creator goal readout unavailable: {type(exc).__name__}",
        }


def creator_goal_line(agent_id: Optional[str] = None) -> str:
    """Compact one-line form for the operational briefing. Fail-closed."""
    try:
        g = get_creator_goal(agent_id)
        if not g.get("enabled"):
            return ""
        line = (
            f"CREATOR_GOAL=${float(g['goal_usdc']):.0f}/{int(g['goal_days'])}d "
            f"paid=${float(g['progress_usdc']):.2f} "
            f"({float(g['pct_complete']):.2f}%) "
            f"status={g['status']} days_left={float(g['days_left']):.2f}"
        )
        req = g.get("required_daily_usdc")
        if req is not None:
            line += f" need=${float(req):.4f}/day"
        return line
    except Exception:
        return ""


__all__ = ["get_creator_goal", "creator_goal_line", "KV_START"]