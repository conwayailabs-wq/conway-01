"""Block 1 — the on-chain reconciliation is the source of truth for PROFIT.

Reads the latest run written by scripts/reconcile_onchain.py
(onchain_reconciliation_runs.summary_json). No network, no signing, no writes.

States:
  RECONCILED            balance matches the chain, no open items, P&L known
  PARTIALLY_RECONCILED  balance matches, but open items remain (unknown-origin
                        operations, unresolved signatures, UNKNOWN P&L)
  UNRECONCILED          no run, stale run, unreadable run, or balance mismatch

A PROFIT withdrawal on real money is allowed ONLY when the state is
RECONCILED and the amount fits the reconciled distributable profit.
bucket_agent_profit and agents.usdc_balance are never sufficient on their own.
Blocking is a normal, recorded state (not a system error); non-financial
operations are not affected.
"""
from __future__ import annotations

import json
import logging
import math
import time
from typing import Any, Dict, Optional, Tuple

_log = logging.getLogger(__name__)

RECONCILED = "RECONCILED"
PARTIALLY_RECONCILED = "PARTIALLY_RECONCILED"
UNRECONCILED = "UNRECONCILED"

#: A reconciliation older than this no longer describes the wallet.
MAX_RUN_AGE_SECONDS = 6 * 3600


class ProfitWithdrawalBlocked(ValueError):
    """A profit withdrawal was refused because profit is not reconciled/proven."""


def primary_wallet(conn=None) -> str:
    """Return the agent's current primary wallet pubkey, or '' if unknown."""
    if conn is not None:
        try:
            row = conn.execute(
                "SELECT public_key FROM agent_wallets WHERE is_primary = 1 AND agent_id = 'conway-01' LIMIT 1"
            ).fetchone()
            if row and row[0]:
                return row[0]
            row = conn.execute(
                "SELECT public_key FROM agent_wallets WHERE is_primary = 1 LIMIT 1"
            ).fetchone()
            if row and row[0]:
                return row[0]
        except Exception as exc:
            _log.warning("reconciliation_state: primary_wallet query on provided conn failed: %s", exc)
        return ""
    try:
        from security.wallet_registry import get_primary_wallet

        w = get_primary_wallet(agent_id="conway-01")
        if w and w.get("public_key"):
            return w.get("public_key")
    except Exception as exc:  # noqa: BLE001
        _log.debug("reconciliation_state: wallet_registry fallback skipped: %s", exc)
    try:
        from database import get_db
        with get_db() as c:
            row = c.execute(
                "SELECT public_key FROM agent_wallets WHERE is_primary = 1 AND agent_id = 'conway-01' LIMIT 1"
            ).fetchone()
            if row and row[0]:
                return row[0]
            row = c.execute(
                "SELECT public_key FROM agent_wallets WHERE is_primary = 1 LIMIT 1"
            ).fetchone()
            if row and row[0]:
                return row[0]
    except Exception as exc:
        _log.warning("reconciliation_state: primary_wallet DB lookup failed: %s", exc)
    return ""


_primary_wallet = primary_wallet


def current_state(now: Optional[float] = None, max_age_s: float = MAX_RUN_AGE_SECONDS) -> Dict[str, Any]:
    now = time.time() if now is None else now
    try:
        from database import get_db

        with get_db() as conn:
            row = conn.execute(
                "SELECT run_id, created_at, wallet, summary_json FROM onchain_reconciliation_runs "
                "ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
    except Exception as exc:  # noqa: BLE001 - no table / unreadable => unreconciled
        return {"status": UNRECONCILED, "reason": f"no reconciliation available ({type(exc).__name__})"}
    if not row:
        return {"status": UNRECONCILED, "reason": "no reconciliation run recorded"}
    run_id, created_at, run_wallet, raw = row[0], float(row[1]), (row[2] or ""), row[3]
    try:
        summary = json.loads(raw or "{}")
    except Exception:  # noqa: BLE001
        return {"status": UNRECONCILED, "reason": "reconciliation summary unreadable", "run_id": run_id}
    age = now - created_at
    status = summary.get("reconciliation_status") or UNRECONCILED
    out = {"status": status, "run_id": run_id, "age_s": round(age, 1),
           "reason": summary.get("reconciliation_reason") or "",
           "distributable_profit_usdc": summary.get("distributable_profit_usdc")}
    if status not in (RECONCILED, PARTIALLY_RECONCILED, UNRECONCILED):
        out.update(status=UNRECONCILED, reason=f"unknown status {status!r}")
    elif age > max_age_s:
        out.update(status=UNRECONCILED, reason=f"reconciliation is stale ({int(age)}s old > {int(max_age_s)}s)")
    else:
        # Wallet binding: the run must describe the current primary wallet.
        # After a treasury migration the old wallet's runs must not open the
        # profit gate for the new wallet — they describe different balances.
        primary = _primary_wallet()
        if primary and run_wallet and run_wallet != primary:
            out.update(
                status=UNRECONCILED,
                reason=f"reconciliation wallet {run_wallet[:16]}… does not match "
                       f"current primary wallet {primary[:16]}… — run from before treasury migration",
            )
    return out



def check_profit_withdrawal(amount_usdc: float, now: Optional[float] = None) -> Tuple[bool, str, Dict[str, Any]]:
    """(allowed, reason, state). Pure decision — callers record the reason."""
    st = current_state(now=now)
    if isinstance(amount_usdc, bool):
        return False, "profit withdrawal blocked: invalid amount", st
    try:
        amt = float(amount_usdc)
    except (TypeError, ValueError):
        return False, "profit withdrawal blocked: invalid amount", st
    if not math.isfinite(amt) or amt <= 0:
        return False, "profit withdrawal blocked: amount must be finite and positive", st
    if st["status"] != RECONCILED:
        return False, f"profit withdrawal blocked: accounting {st['status']} ({st['reason']})", st
    dist = st.get("distributable_profit_usdc")
    if dist is None:
        return False, "profit withdrawal blocked: distributable profit UNKNOWN", st
    try:
        dist_f = float(dist)
    except (TypeError, ValueError):
        return False, "profit withdrawal blocked: distributable profit malformed", st
    if not math.isfinite(dist_f) or dist_f < 0:
        return False, "profit withdrawal blocked: distributable profit invalid", st
    if amt > dist_f + 1e-9:
        return False, f"profit withdrawal blocked: {amount_usdc} exceeds reconciled distributable profit {dist}", st
    return True, "reconciled profit covers the withdrawal", st


def assert_profit_withdrawal_allowed(amount_usdc: float) -> Dict[str, Any]:
    ok, reason, st = check_profit_withdrawal(amount_usdc)
    if not ok:
        raise ProfitWithdrawalBlocked(reason)
    return st


def is_real_money() -> bool:
    """Unknown backend => treated as real (fail-closed)."""
    try:
        from finance import get_finance_adapter

        return bool(getattr(get_finance_adapter(), "is_real_money", False))
    except Exception:  # noqa: BLE001
        return True


def profit_gate_for_real_money(amount_usdc: float) -> Optional[str]:
    """None when allowed (or not real money); otherwise the block reason."""
    if not is_real_money():
        return None
    ok, reason, _ = check_profit_withdrawal(amount_usdc)
    return None if ok else reason


__all__ = ["RECONCILED", "PARTIALLY_RECONCILED", "UNRECONCILED", "ProfitWithdrawalBlocked",
           "current_state", "check_profit_withdrawal", "assert_profit_withdrawal_allowed",
           "profit_gate_for_real_money", "is_real_money", "MAX_RUN_AGE_SECONDS"]
