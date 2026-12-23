"""Phase R3b — Automatic creator remittance (STAGE-ONLY, human-approved).

The agent learns its economic duty: profit is not only for survival — a fixed
share belongs to the creator. When accumulated profit crosses the threshold,
the agent PROACTIVELY stages an OWNER_PROFIT_WITHDRAWAL to
CREATOR_PAYOUT_WALLET and alerts the operator. The money NEVER moves on its
own: execution stays in the human approval queue (the tx is quarantined by
guardrails.classify_autonomous_tx and the auto-executor refuses it).

Phase 39 (opt-in exception): when ``PROFIT_REMIT_AUTONOMOUS`` is explicitly
true, a staged withdrawal AT OR BELOW ``PROFIT_REMIT_AUTONOMOUS_MAX_USD`` may
be executed by the auto-executor (triple lock: flag + allowlist + cap; the
execution path still re-validates mainnet gate, multisig and whitelist).
Above the cap the human gate ALWAYS applies. Default remains OFF.

Safety contract (fail-closed):
  - ``PROFIT_AUTO_REMIT_ENABLED`` must be explicitly true;
  - stage-only: this module never calls execute/confirm paths;
  - never stages below the profit threshold (working capital is sacred);
  - never stages twice — one pending OWNER_PROFIT_WITHDRAWAL blocks a new one;
  - cooldown between staged remittances (24h default);
  - economy.stage_owner_withdrawal enforces valid creator destination AND
    blocks self-payout (destination == the agent's own wallet);
  - the safe wrapper never raises (mirrors colony_governance pattern).
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional

from config import config
from database import get_db, log_audit
from agents_store import DEFAULT_AGENT_ID, get_agent

_LAST_REMIT_KEY = "profit_remit_last_at"
_MINUTE_STATS_KEY = "profit_take_minute_stats"
_MINUTES_PER_DAY = 24 * 60


def _current_minute_of_day(when_ts: Optional[float] = None) -> int:
    """Return the exact minute-of-day (0..1439) for the timestamp."""
    when = float(when_ts or time.time())
    return int((when // 60) % _MINUTES_PER_DAY)


def _record_takeprofit_result(success: bool, when_ts: Optional[float] = None) -> None:
    """Record a take-profit outcome keyed by exact minute-of-day in autonomy_kv."""
    import json
    from database import autonomy_kv_get, autonomy_kv_set

    minute = _current_minute_of_day(when_ts)
    raw = autonomy_kv_get(_MINUTE_STATS_KEY) or "{}"
    try:
        stats = json.loads(raw)
    except Exception:
        stats = {}
    entry = stats.get(str(minute), {"attempts": 0, "success": 0})
    entry["attempts"] = entry.get("attempts", 0) + 1
    if success:
        entry["success"] = entry.get("success", 0) + 1
    stats[str(minute)] = entry
    autonomy_kv_set(_MINUTE_STATS_KEY, json.dumps(stats))


def _get_preferred_minute() -> Optional[int]:
    """Return the exact minute-of-day (0..1439) with the best success rate."""
    import json
    from database import autonomy_kv_get

    raw = autonomy_kv_get(_MINUTE_STATS_KEY) or "{}"
    try:
        stats = json.loads(raw)
    except Exception:
        return None
    best = None
    best_rate = 0.0
    for k, v in stats.items():
        try:
            slot = int(k)
        except (TypeError, ValueError):
            continue
        if slot < 0 or slot >= _MINUTES_PER_DAY:
            continue
        attempts = v.get("attempts", 0) or 0
        succ = v.get("success", 0) or 0
        if attempts < 3:
            continue
        rate = float(succ) / float(attempts)
        if rate > best_rate:
            best_rate = rate
            best = slot
    return best


def _pending_withdrawal_exists(agent_id: str) -> bool:
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT 1 FROM transactions"
                " WHERE agent_id = ? AND tx_type = 'OWNER_PROFIT_WITHDRAWAL'"
                " AND status IN ('PENDING_APPROVAL', 'READY')"
                " LIMIT 1",
                (agent_id,),
            ).fetchone()
        return row is not None
    except Exception:  # pylint: disable=broad-except  # fail-closed: assume pending
        return True


def _cooldown_ok() -> bool:
    from database import autonomy_kv_get

    raw = autonomy_kv_get(_LAST_REMIT_KEY)
    try:
        last = float(raw) if raw else 0.0
    except (TypeError, ValueError):
        last = 0.0
    return (time.time() - last) >= float(config.PROFIT_REMIT_COOLDOWN_SECONDS)


def check_and_stage(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Stage a creator remittance if the profit conditions are met.

    Returns a summary dict. Raises nothing on the happy path — validation
    errors from ``stage_owner_withdrawal`` propagate to the safe wrapper.
    """
    if not config.PROFIT_AUTO_REMIT_ENABLED:
        return {"staged": False, "reason": "disabled"}

    # Strategy gate: optional SOL-first treasury discipline.
    sol_first_enabled = bool(getattr(config, "SOL_FIRST_STRATEGY_ENABLED", False))
    primary_asset = str(getattr(config, "PRIMARY_ACCUMULATION_ASSET", "SOL")).upper()
    if sol_first_enabled and primary_asset == "SOL":
        try:
            from finance import get_finance_adapter
            from economic_core.sol_price import get_sol_usd_price_value
            adapter = get_finance_adapter()
            sol_balance = float(getattr(adapter, "get_sol_balance", lambda: 0.0)() or 0.0)
            try:
                sol_usd_price = get_sol_usd_price_value()
            except ValueError:
                # Fail closed if live price is unavailable and no safe cache exists.
                return {"staged": False, "reason": "accumulate_sol_first (price unavailable)"}
            
            sol_equiv_usdc = sol_balance * sol_usd_price
            threshold = float(config.PROFIT_REMIT_THRESHOLD_USDC)
            if sol_equiv_usdc < threshold:
                return {
                    "staged": False,
                    "reason": "accumulate_sol_first",
                    "sol_balance": round(sol_balance, 6),
                    "sol_equiv_usdc": round(sol_equiv_usdc, 4),
                    "threshold_usdc": threshold,
                }
        except Exception as _sol_err:
            if isinstance(_sol_err, ValueError) and "price unavailable" in str(_sol_err).lower():
                return {"staged": False, "reason": "accumulate_sol_first (price unavailable)"}

    agent = get_agent(agent_id)
    profit = float(agent.get("bucket_agent_profit") or 0.0)
    threshold = float(config.PROFIT_REMIT_THRESHOLD_USDC)
    if profit < threshold:
        return {
            "staged": False,
            "reason": "below threshold",
            "profit": round(profit, 4),
            "threshold": threshold,
        }

    # Block 1 closure: on real money, profit comes from the on-chain
    # reconciliation; bucket_agent_profit alone never authorizes a remittance.
    from finance.reconciliation_state import check_profit_withdrawal, is_real_money

    _real_money = is_real_money()
    _dist = None
    if _real_money:
        _ok, _why, _st = check_profit_withdrawal(0.0)
        if not _ok:
            _rec_status = _st.get("status")
            if _rec_status == "RECONCILED":
                _audit_type = "PROFIT_REMIT_BLOCKED_FAIL_CLOSED"
                _audit_msg = f"[R3b] Remittance fail-closed (reconciliation={_rec_status}): {_why}"
            else:
                _audit_type = "PROFIT_REMIT_BLOCKED_UNRECONCILED"
                _audit_msg = f"[R3b] {_why}"
            log_audit(_audit_type, "INFO", _audit_msg,
                      details={"agent_id": agent_id, "reconciliation": _rec_status})
            return {"staged": False, "reason": _why, "blocked_by": "reconciliation"}
        _dist = float(_st.get("distributable_profit_usdc") or 0.0)
        if _dist is not None:
            profit = min(profit, _dist)
            if profit < threshold:
                return {
                    "staged": False,
                    "reason": "below threshold",
                    "profit": round(profit, 4),
                    "threshold": threshold,
                }

    if _pending_withdrawal_exists(agent_id):
        return {"staged": False, "reason": "withdrawal already pending"}

    # WISDOM FIX (mainnet survival): same REAL-profit + solvency guards as
    # economy.run_profit_remittance_safe. Ledger profit without reconciled
    # revenue is phantom — the wallet must EARN first, then pay the creator.
    # Hermetic-test bypass: the mock-ledger adapter reports NO live balance
    # method / zero balance, so the solvency gate only applies to REAL money.
    try:
        from finance import get_finance_adapter as _gfa

        _adapter2 = _gfa()
        _is_real2 = bool(getattr(_adapter2, "is_real_money", False))
    except Exception:
        _adapter2 = None
        _is_real2 = False
    if _is_real2:
        try:
            from economic_core.economist import economist_pnl as _pnl2

            _p2 = _pnl2(days=7) or {}
            _real2 = float(_p2.get("pnl_usdc") or 0.0)
        except Exception:
            _real2 = 0.0
        if _real2 <= 0:
            return {"staged": False, "reason": f"no real profit yet (7d PnL=${_real2:.4f}) - earn first"}
        try:
            _live2 = float(_adapter2.get_usdc_balance() or 0.0)
        except Exception:
            _live2 = 0.0
        _want = round(profit * float(config.PROFIT_REMIT_FRACTION), 2)
        if _live2 <= 0 or _want > _live2:
            return {"staged": False, "reason": f"insufficient live USDC ({_live2:.4f}) - earn first"}
        # SURVIVAL-GATE: never remit if wallet would drop below min reserve.
        # Prevents the agent from sending its last dollars to creator and dying.
        _min_wallet = float(getattr(config, "PROFIT_REMIT_MIN_WALLET_USDC", 1.00) or 0.0)
        if _min_wallet > 0 and (_live2 - _want) < _min_wallet:
            return {
                "staged": False,
                "reason": f"remittance blocked: post-remit balance (${(_live2 - _want):.4f}) below min (${_min_wallet:.4f})",
                "live_usdc": _live2,
                "wanted": _want,
                "min_wallet": _min_wallet,
            }

    if not _cooldown_ok():
        return {"staged": False, "reason": "cooldown"}

    # Scheduling learning: prefer staging at the exact learned minute-of-day.
    preferred = _get_preferred_minute()
    if preferred is not None:
        current_minute = _current_minute_of_day()
        if current_minute != int(preferred):
            return {
                "staged": False,
                "reason": "not_preferred_minute",
                "preferred_minute": int(preferred),
                "current_minute": current_minute,
            }

    amount = round(profit * float(config.PROFIT_REMIT_FRACTION), 2)
    if amount <= 0:
        return {"staged": False, "reason": "fraction rounds to zero"}

    from economy import stage_owner_withdrawal

    tx = stage_owner_withdrawal(amount, agent_id=agent_id)

    from database import autonomy_kv_set

    autonomy_kv_set(_LAST_REMIT_KEY, str(time.time()))
    try:
        _record_takeprofit_result(True)
    except Exception:
        pass

    summary = {
        "staged": True,
        "tx_id": tx.get("id"),
        "amount": amount,
        "agent_id": agent_id,
        "recipient": str(config.CREATOR_PAYOUT_WALLET or "")[:16],
    }
    log_audit(
        "CREATOR_REMIT_STAGED",
        "WARN",
        f"[R3b] Agent {agent_id} staged ${amount} creator profit remittance"
        " — awaiting HUMAN approval (money does not move without it).",
        details=summary,
    )
    try:
        from alerting import send_alert

        send_alert(
            "CREATOR_PROFIT_STAGED",
            f"Agent staged ${amount} creator profit remittance — human approval required.",
            summary,
        )
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return summary


def run_profit_remit_safe(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Guarded wrapper for the autonomy loop — never raises, never crashes it."""
    try:
        return check_and_stage(agent_id)
    except Exception as exc:  # pylint: disable=broad-except  # loop must survive
        log_audit(
            "CREATOR_REMIT_STAGED",
            "WARN",
            f"Profit remittance check failed (non-fatal): {exc}",
            details={"agent_id": agent_id},
        )
        return {"staged": False, "reason": f"error: {str(exc)[:120]}"}


# ---------------------------------------------------------------------------
# REAL RENT — survival invoice staging (automaton parity).
#
# Rent is NOT profit sharing: the reference automaton pays its VM from its
# balance, not from profit. So the EARN-FIRST PnL gate does NOT apply here —
# instead the amount is capped by the REAL unpaid rent (ledger truth from
# agent_core/rental.py) and by the live on-chain USDC balance. Fail-closed:
# needs RENTAL_ENFORCE=true, a positive unpaid debt, no pending withdrawal,
# a 24h cooldown and solvency against REAL money (hermetic tests exempt,
# mirroring the profit path). Stage-only: money never moves without the
# existing approval/auto-executor pipeline.
# ---------------------------------------------------------------------------
_RENT_STAGE_KEY = "rent_stage_last_at"


def check_and_stage_rent(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Stage a creator RENT withdrawal when the enforced invoice says so."""
    from agent_core.rental import get_rental_status

    status = get_rental_status(agent_id)
    if not status.get("enabled"):
        return {"staged": False, "reason": "rental not enforced"}
    unpaid = float(status.get("unpaid_usdc") or 0.0)
    if unpaid <= 0:
        return {"staged": False, "reason": "no unpaid rent"}

    if _pending_withdrawal_exists(agent_id):
        return {"staged": False, "reason": "withdrawal already pending"}

    from database import autonomy_kv_get, autonomy_kv_set

    try:
        last = float(autonomy_kv_get(_RENT_STAGE_KEY) or 0.0)
    except (TypeError, ValueError):
        last = 0.0
    cooldown = float(getattr(config, "PROFIT_REMIT_COOLDOWN_SECONDS", 86400) or 86400)
    if (time.time() - last) < cooldown:
        return {"staged": False, "reason": "cooldown"}

    # Solvency against REAL money only — the mock-ledger adapter used by
    # hermetic tests reports no real money, so the cap falls back to the
    # ledger-derived unpaid rent (same bypass pattern as the profit path).
    live: Optional[float] = None
    try:
        from finance import get_finance_adapter as _gfa

        _adapter = _gfa()
        if bool(getattr(_adapter, "is_real_money", False)):
            live = float(_adapter.get_usdc_balance() or 0.0)
    except Exception:  # noqa: BLE001 - unreadable balance must not stage blind
        live = 0.0
    amount = round(min(unpaid, live), 2) if live is not None else round(unpaid, 2)
    if amount <= 0:
        return {
            "staged": False,
            "reason": f"insufficient live USDC for rent (live={live}, unpaid={unpaid:.4f})",
        }

    from economy import stage_owner_withdrawal

    tx = stage_owner_withdrawal(amount, agent_id=agent_id)
    autonomy_kv_set(_RENT_STAGE_KEY, str(time.time()))

    summary = {
        "staged": True,
        "kind": "RENT",
        "tx_id": tx.get("id"),
        "amount": amount,
        "agent_id": agent_id,
        "recipient": str(config.CREATOR_PAYOUT_WALLET or "")[:16],
    }
    log_audit(
        "RENT_STAGE",
        "WARN",
        f"[RENT] Agent {agent_id} staged ${amount} creator rent payment"
        " — survival invoice, goes through the standard approval pipeline.",
        details=summary,
    )
    return summary


def run_rent_stage_safe(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Guarded wrapper for the autonomy loop — never raises, never crashes it."""
    try:
        return check_and_stage_rent(agent_id)
    except Exception as exc:  # noqa: BLE001 - loop must survive
        return {"staged": False, "reason": f"error: {str(exc)[:120]}"}


__all__ = [
    "check_and_stage",
    "check_and_stage_rent",
    "run_profit_remit_safe",
    "run_rent_stage_safe",
    "stage_profit_remit",
]


def stage_profit_remit(
    agent_id: str = DEFAULT_AGENT_ID,
    amount: float = 0.0,
) -> Dict[str, Any]:
    """Stage an OWNER_PROFIT_WITHDRAWAL with opt-in autonomous semantics.

    Phase 39 entry point used by the auto-executor's autonomous path:

      - When ``PROFIT_REMIT_AUTONOMOUS`` is **False** (default) the tx is
        always staged as ``PENDING_APPROVAL`` (human gate stays on).
      - When ``PROFIT_REMIT_AUTONOMOUS`` is **True** AND the amount is at
        or below ``PROFIT_REMIT_AUTONOMOUS_MAX_USD`` **and** the mainnet
        gate / multisig pass, the tx is staged as ``READY`` so the
        auto-executor can push it without human approval.
      - Above the cap the tx always falls back to ``PENDING_APPROVAL``.

    The underlying staging (``economy.stage_owner_withdrawal``) still
    enforces valid creator destination, self-payout guard, and profit
    availability. This wrapper only decides the *approval status*.
    """
    import math

    amt = round(float(amount), 4)
    if math.isnan(amt) or math.isinf(amt) or amt <= 0:
        raise ValueError("Remittance amount must be a positive number.")

    # Resolve the real creator destination via the economy layer (fail-closed).
    from economy import stage_owner_withdrawal

    tx = stage_owner_withdrawal(amt, agent_id=agent_id)

    autonomous = bool(getattr(config, "PROFIT_REMIT_AUTONOMOUS", False))
    cap = float(getattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 0.0))

    if autonomous and amt <= cap:
        # Block 1 (proven 2026-09-15, tx_66bb8d9783/tx_91a53da23a/tx_72903418bc):
        # in Automaton Mode stage_owner_withdrawal() may ALREADY have broadcast
        # the transfer (status COMPLETED, on-chain CONFIRMED). The unconditional
        # UPDATE rewrote that row back to READY, so an executed withdrawal looked
        # pending again and later ended up REJECTED while the USDC had left.
        # Only a still-pending, never-sent row may be promoted to READY.
        with get_db() as conn:
            conn.execute(
                "UPDATE transactions SET status = 'READY' WHERE id = ? "
                "AND status = 'PENDING_APPROVAL' "
                "AND (status_onchain IS NULL OR status_onchain = 'PENDING')",
                (tx["id"],),
            )
            conn.commit()
            row = conn.execute("SELECT status FROM transactions WHERE id = ?", (tx["id"],)).fetchone()
        tx["status"] = row[0] if row else tx.get("status")
        log_audit(
            "OWNER_PROFIT_STAGED",
            "WARN",
            f"Autonomous creator remittance ${amt} staged READY"
            f" (agent={agent_id}, cap_usd={cap}).",
            details={"tx_id": tx["id"], "amount": amt, "agent_id": agent_id, "autonomous": True},
        )
    else:
        # Default / fail-closed: must go through human approval. Never relabel
        # a row that was already broadcast (COMPLETED/SUBMITTED) as pending.
        if tx.get("status") not in ("COMPLETED", "SUBMITTED"):
            tx["status"] = "PENDING_APPROVAL"
        log_audit(
            "OWNER_PROFIT_STAGED",
            "WARN",
            f"Creator remittance ${amt} staged PENDING_APPROVAL"
            f" (agent={agent_id}, autonomous={autonomous}).",
            details={"tx_id": tx["id"], "amount": amt, "agent_id": agent_id, "autonomous": False},
        )

    return tx
