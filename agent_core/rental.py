"""
agent_core/rental.py — REAL rent: the creator's invoice as machine state.

Why this exists
---------------
The reference automaton (Conway-Research/automaton) dies for real: it pays its
VM with USDC and, when the balance hits zero, the provider kills the machine.
Our agent had everything of that design EXCEPT the one that gives it teeth:
the pressure was simulated. It ran on the operator's PC, so being broke cost
nothing, and a cost-free death teaches nothing.

This module turns the creator's payout into an ACCRUING, ENFORCEABLE invoice:
the agent owes ``RENTAL_DAILY_USDC`` per day to ``CREATOR_PAYOUT_WALLET``.
``scripts/watchdog.py`` reads the verdict from here and, past the grace
period, STOPS RESTARTING the server — a real death, not a simulated one.

TRUTH RULES (identical discipline to creator_goal: no self-reported numbers):
  * Payments are DERIVED from the ledger: the sum of ``transactions.amount``
    for ``tx_type='OWNER_PROFIT_WITHDRAWAL'`` with ``status='COMPLETED'`` and
    ``is_simulated=0`` inside the window. ``wallet`` writes COMPLETED only after
    a confirmed on-chain execution, so staged / quarantined / rejected / failed
    withdrawals never pay rent. Phantom profit cannot keep the agent alive.
  * The obligation accrues continuously from an arm-once window start persisted
    in ``autonomy_kv``; restarts do not reset the invoice.
  * FAIL-OPEN on doubt: if enforcement is off, the goal is off, the KV or DB is
    unreadable, the agent is NEVER reported dead. Killing is the dangerous
    action, so every ambiguous path keeps it alive. Only a positively proven,
    sustained shortfall can kill.

READ-ONLY: never signs, never broadcasts, never moves money. The only write is
the arm-once KV marker for the window start.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from config import config

# Arm-once window start marker (survives restarts in the persisted data volume).
KV_START = "rental_start_ts"

# Terminal state proving money actually left for the creator (ledger truth).
_COMPLETED_TX_TYPE = "OWNER_PROFIT_WITHDRAWAL"


def _settings() -> Dict[str, Any]:
    """Read rental config at call time so monkeypatch/config reloads apply."""
    return {
        "enforce": bool(getattr(config, "RENTAL_ENFORCE", False)),
        "daily_usdc": float(getattr(config, "RENTAL_DAILY_USDC", 0.0) or 0.0),
        "grace_days": float(getattr(config, "RENTAL_GRACE_DAYS", 3.0) or 0.0),
        "explicit_start": float(getattr(config, "RENTAL_START_TS", 0.0) or 0.0),
    }


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _window_start_ts(now: float) -> float:
    """Return the window start epoch.

    Priority: explicit config override > persisted arm-once marker > arm now.
    """
    explicit = _settings()["explicit_start"]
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
        # FAIL-CLOSED (cirurgia 2026-09-17): o marcador de janela corrompido
        # NUNCA é reescrito. Antes, um valor inválido era silenciosamente
        # substituído por `now` — o agente "rejuvenescia" e o período de
        # graça recomeçava do zero, escondendo dívida real do watchdog.
        # start=0 é seguro: o agente parece MAIS velho → mata mais cedo,
        # nunca mais tarde.
        import logging

        logging.getLogger("conway_debt").error(
            "rental KV %s corrupted (raw=%r) — FAIL-CLOSED to epoch, NOT rewritten",
            KV_START,
            raw,
        )
        return 0.0

    try:
        autonomy_kv_set(KV_START, str(now))
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return now


def _paid_in_window(start_ts: float, agent_id: Optional[str] = None) -> float:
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
        row = conn.execute(sql, params).fetchone()

    if row is None:
        return 0.0
    try:
        return float(row["total"] or 0.0)
    except (TypeError, IndexError):
        return float(row[0] or 0.0)


def _unpaid_math(daily: float, grace: float, start_ts: float, ts_now: float, paid: float) -> Dict[str, Any]:
    """Pure arithmetic: obligation, shortfall and the death verdict."""
    elapsed_days = max(0.0, ts_now - start_ts) / 86400.0
    obligation = daily * elapsed_days
    unpaid = max(0.0, obligation - paid)
    unpaid_days = unpaid / daily if daily > 0 else 0.0
    dead = unpaid_days >= grace
    return {
        "dead": dead,
        "status": "DEAD" if dead else ("BEHIND" if unpaid_days > 0 else "PAID"),
        "obligation": obligation,
        "unpaid": unpaid,
        "unpaid_days": unpaid_days,
        "days_alive": elapsed_days,
    }


def get_rental_status(agent_id: Optional[str] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """Deterministic rental readout. Never raises, never moves money.

    Returns ``enabled=False`` (fail-open) whenever enforcement is off, nothing
    is owed, or any read fails — an unreadable invoice must never kill.
    When enforced, ``dead`` is True only on a positively proven shortfall that
    has persisted past the grace period.
    """
    try:
        settings = _settings()
        daily = settings["daily_usdc"]
        grace = settings["grace_days"]

        if not settings["enforce"]:
            return {
                "enabled": False,
                "dead": False,
                "status": "DISABLED",
                "reason": "RENTAL_ENFORCE=false — the creator invoice is not enforced.",
                "daily_usdc": daily,
                "grace_days": grace,
            }
        if daily <= 0:
            return {
                "enabled": False,
                "dead": False,
                "status": "DISABLED",
                "reason": "RENTAL_DAILY_USDC=0 — nothing is owed.",
                "daily_usdc": daily,
                "grace_days": grace,
            }

        ts_now = float(now if now is not None else time.time())
        start_ts = _window_start_ts(ts_now)
        paid = _paid_in_window(start_ts, agent_id)
        verdict = _unpaid_math(daily, grace, start_ts, ts_now, paid)

        unpaid_days = round(verdict["unpaid_days"], 2)
        return {
            "enabled": True,
            "dead": verdict["dead"],
            "status": verdict["status"],
            "daily_usdc": daily,
            "grace_days": grace,
            "started_at_ts": start_ts,
            "started_at_utc": _iso(start_ts),
            "paid_usdc": round(paid, 4),
            "due_usdc": round(verdict["obligation"], 4),
            "unpaid_usdc": round(verdict["unpaid"], 4),
            "unpaid_days": unpaid_days,
            "days_alive": round(verdict["days_alive"], 2),
            "grace_left_days": round(max(0.0, grace - verdict["unpaid_days"]), 2),
            "accounting": (
                "Rent is PAID only by COMPLETED, non-simulated OWNER_PROFIT_WITHDRAWAL "
                "transactions inside the window; staged/quarantined/rejected/failed "
                "withdrawals never pay rent."
            ),
        }
    except Exception as exc:  # noqa: BLE001 - readout must never kill on doubt
        return {
            "enabled": False,
            "dead": False,
            "status": "UNKNOWN",
            "reason": f"rental readout unavailable: {type(exc).__name__}",
        }


def rental_line(agent_id: Optional[str] = None) -> str:
    """Compact one-line form for the operational briefing. Fail-open (empty)."""
    try:
        r = get_rental_status(agent_id)
        if not r.get("enabled"):
            return ""
        return (
            f"RENTAL=${float(r['daily_usdc']):.4f}/day "
            f"paid=${float(r['paid_usdc']):.2f} "
            f"unpaid=${float(r['unpaid_usdc']):.4f} "
            f"status={r['status']} grace_left={float(r['grace_left_days']):.2f}d"
        )
    except Exception:  # noqa: BLE001 - a briefing line must never break a turn
        return ""


__all__ = ["get_rental_status", "rental_line", "KV_START"]