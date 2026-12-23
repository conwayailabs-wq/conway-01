"""Phase 6 — Post-broadcast signature confirmation (settlement).

Devnet is forgiving; Mainnet is not. After sendRawTransaction the signature
is only SUBMITTED — it must be observed on-chain (getSignatureStatuses)
with a real confirmation status. This module polls the RPC, marks the
transaction CONFIRMED / FAILED / UNCONFIRMED and audit-logs every step.

Idempotent by design: marking an already-CONFIRMED tx is a no-op.
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, Optional

from config import config
from database import get_db, log_audit

_VALID_SETTLEMENT_STATUSES = frozenset({"CONFIRMED", "FAILED", "UNCONFIRMED"})


def _bound_attempts(value: Any, default: int = 5) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        if isinstance(value, float) and not math.isfinite(value):
            return default
        num = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(1, min(num, 120))


def _bound_interval(value: Any, default: float = 1.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num) or num < 0.0:
        return default
    return min(num, 60.0)


def poll_signature_status(
    signature: str,
    rpc_url: str = "",
    max_attempts: Optional[int] = None,
    interval_seconds: Optional[float] = None,
) -> Dict[str, Any]:
    """Poll getSignatureStatuses until CONFIRMED or attempts exhausted.

    Returns {ok, status, confirmation_status, attempts}. Never raises.
    """
    from chain.rpc import rpc_call

    rpc = rpc_url or config.SOLANA_RPC_URL or ""
    raw_attempts = max_attempts if max_attempts is not None else getattr(config, "TX_CONFIRM_MAX_ATTEMPTS", 5)
    raw_interval = interval_seconds if interval_seconds is not None else getattr(config, "TX_CONFIRM_INTERVAL_SECONDS", 1.0)
    max_attempts_safe = _bound_attempts(raw_attempts, 5)
    interval = _bound_interval(raw_interval, 1.0)
    status = "UNCONFIRMED"
    confirmation_status = "none"
    ok = False
    attempts = 0
    for attempts in range(1, max_attempts_safe + 1):
        resp = rpc_call(rpc, "getSignatureStatuses", [[signature]], timeout=8.0)
        if resp.get("ok"):
            value = (resp.get("result") or {}).get("value") or [None]
            item = (value or [None])[0]
            if item:
                confirmation_status = (
                    (item.get("confirmationStatus") or item.get("err") and "failed")
                    or "confirmed"
                )
                if item.get("err"):
                    status = "FAILED"
                elif item.get("confirmationStatus") == "confirmed" or item.get(
                    "confirmationStatus"
                ) == "finalized":
                    status = "CONFIRMED"
                    ok = True
                    break
        time.sleep(interval)
    return {
        "ok": ok,
        "status": status,
        "confirmation_status": confirmation_status,
        "attempts": attempts,
    }


def mark_tx_status(tx_id: str, status: str, signature: str = "") -> Dict[str, Any]:
    """Persist the settlement status + audit. Idempotent on CONFIRMED."""
    if not tx_id or not isinstance(tx_id, str):
        raise ValueError("tx_id must be a non-empty string")
    if status not in _VALID_SETTLEMENT_STATUSES:
        raise ValueError(f"Unsupported settlement status: {status!r}")
    with get_db() as conn:
        if status == "CONFIRMED":
            cur = conn.execute(
                "SELECT status_onchain FROM transactions WHERE id = ?",
                (tx_id,),
            )
            row = cur.fetchone()
            if row and row["status_onchain"] == "CONFIRMED":
                return {"tx_id": tx_id, "status": status, "idempotent": True}
        conn.execute(
            "UPDATE transactions SET status_onchain = ?, tx_hash = ? "
            "WHERE id = ?",
            (status, signature, tx_id),
        )
        conn.commit()
    log_audit(
        "TX_SETTLEMENT",
        "INFO" if status == "CONFIRMED" else "WARN",
        f"Transaction {tx_id} settlement -> {status}",
        details={"tx_id": tx_id, "signature": signature, "status": status},
    )
    return {"tx_id": tx_id, "status": status, "idempotent": False}


def confirm_broadcast(
    tx_id: str,
    *,
    rpc_url: str = "",
    max_attempts: Optional[int] = None,
    interval_seconds: Optional[float] = None,
) -> Dict[str, Any]:
    """Poll a SUBMITTED tx to settlement. Returns {ok, status, ...}."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM transactions WHERE id = ?", (tx_id,)
        ).fetchone()
    if not row:
        return {"ok": False, "status": "NOT_FOUND", "tx_id": tx_id}
    tx = dict(row)
    signature = tx.get("tx_hash") or ""
    if not signature:
        return {"ok": False, "status": "NO_SIGNATURE", "tx_id": tx_id}
    if tx.get("status_onchain") == "CONFIRMED":
        return {"ok": True, "status": "CONFIRMED", "tx_id": tx_id, "idempotent": True}

    poll = poll_signature_status(
        signature, rpc_url=rpc_url,
        max_attempts=max_attempts, interval_seconds=interval_seconds,
    )
    mark_tx_status(tx_id, poll["status"], signature)
    poll["tx_id"] = tx_id
    return poll


__all__ = ["confirm_broadcast", "mark_tx_status", "poll_signature_status"]