"""Phase R3 — Learning Anchor: cognition has an on-chain price.

Anchors the sha256 chain of consolidated learnings (PROCEDURAL + EPISODIC
memories) on Solana devnet via gas-only SPL Memo transactions. No funds ever
move — the cost is pure network gas paid from the agent's own wallet, which
makes learning a REAL expense and closes the survival loop:

    learn (burns gas)  →  work (x402 / tasks)  →  earn USDC  →  keep living

Safety contract (fail-closed everywhere):
  - ``LEARNING_ANCHOR_ENABLED`` must be explicitly true (double-checked here
    and in the autonomy-loop hook);
  - mock backends are skipped (nothing to anchor on-chain);
  - triple cap: batch threshold, inter-tx cooldown, hard daily gas ceiling;
  - the cursor advances ONLY after a successful broadcast — an RPC outage
    leaves the learnings pending and they are anchored on a later cycle;
  - the safe wrapper never raises (mirrors colony_governance pattern).
"""
from __future__ import annotations

import hashlib
import time
from typing import Any, Dict, List

from config import config
from database import autonomy_kv_get, autonomy_kv_set, get_db, log_audit
from agents_store import DEFAULT_AGENT_ID

_ANCHOR_TIERS = ("PROCEDURAL", "EPISODIC")
_CURSOR_KEY = "learning_anchor_cursor"
_LAST_AT_KEY = "learning_anchor_last_at"
_LAST_TX_KEY = "learning_anchor_last_tx"
_GAS_DAY_KEY = "learning_anchor_gas_day"
_GAS_USED_KEY = "learning_anchor_gas_used_sol"
_MEMO_MAX_BYTES = 400


def _kv_float(key: str, default: float = 0.0) -> float:
    raw = autonomy_kv_get(key)
    try:
        return float(raw) if raw else default
    except (TypeError, ValueError):
        return default


def _daily_gas_state() -> tuple:
    """(today_key, gas_used_today_sol) with automatic day rollover."""
    today = time.strftime("%Y-%m-%d", time.localtime())
    stored_day = autonomy_kv_get(_GAS_DAY_KEY) or ""
    if stored_day != today:
        return today, 0.0
    return today, _kv_float(_GAS_USED_KEY, 0.0)


def collect_pending(agent_id: str, limit: int | None = None) -> List[Dict[str, Any]]:
    """Oldest-first batch of not-yet-anchored learnings (cursor = created_at)."""
    since = _kv_float(_CURSOR_KEY, 0.0)
    cap = int(limit or max(1, int(config.LEARNING_ANCHOR_BATCH_SIZE)))
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT id, tier, content, created_at FROM agent_memory_v3 "
                "WHERE agent_id = ? AND created_at > ? AND tier IN (?, ?) "
                "ORDER BY created_at ASC LIMIT ?",
                (agent_id, since, _ANCHOR_TIERS[0], _ANCHOR_TIERS[1], cap),
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception:  # pylint: disable=broad-except  # fail-closed: empty batch
        return []


def build_anchor_payload(entries: List[Dict[str, Any]]) -> str:
    """Deterministic, size-capped memo payload over the learning batch.

    Layout: ``CONWAY_LEARN|v1|<count>|<first_id>|<last_id>|<chain_hash>``
    where ``chain_hash`` folds sha256(memory_id + sha256(content)) for every
    entry in order. Same batch ⇒ same payload (idempotent anchoring).
    """
    chain = ""
    for entry in entries:
        content_hash = hashlib.sha256(
            str(entry.get("content") or "").encode("utf-8")
        ).hexdigest()
        chain = hashlib.sha256(
            f"{chain}{entry.get('id')}{content_hash}".encode("utf-8")
        ).hexdigest()
    ids = [str(e.get("id") or "") for e in entries]
    payload = (
        f"CONWAY_LEARN|v1|{len(entries)}|{ids[0] if ids else ''}"
        f"|{ids[-1] if ids else ''}|{chain}"
    )
    return payload[:_MEMO_MAX_BYTES]


def _pending_memo_approval_count() -> int:
    """Count existing memo operations awaiting operator approval (read-only).

    Prevents spawning duplicate pending approval requests every cycle while
    never approving, signing, or deleting existing requests.
    """
    try:
        with get_db() as conn:
            ops = 0
            reqs = 0
            try:
                ops = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM signer_operations "
                        "WHERE operation_type = 'memo' AND state = 'AWAITING_APPROVAL'"
                    ).fetchone()[0]
                )
            except Exception:
                ops = 0
            try:
                reqs = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM signer_approval_requests "
                        "WHERE operation_id LIKE 'memo_%' AND status = 'PENDING'"
                    ).fetchone()[0]
                )
            except Exception:
                reqs = 0
            return max(ops, reqs)
    except Exception:  # pylint: disable=broad-except
        return 0


def anchor_learnings(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Anchor one batch of learnings on-chain. Never raises on its own path.

    Returns a summary dict: ``{"anchored": bool, "reason"/"signature", ...}``.
    """
    if not config.LEARNING_ANCHOR_ENABLED:
        return {"anchored": False, "reason": "disabled"}

    from finance import get_finance_adapter

    adapter = get_finance_adapter()
    if not getattr(adapter, "is_real_money", False):
        return {"anchored": False, "reason": "mock backend (nothing to anchor)"}

    entries = collect_pending(agent_id)
    pending = len(entries)
    if pending < int(config.LEARNING_ANCHOR_BATCH_SIZE):
        return {"anchored": False, "reason": "batch not full", "pending": pending}

    last_at = _kv_float(_LAST_AT_KEY, 0.0)
    elapsed = time.time() - last_at
    if elapsed < float(config.LEARNING_ANCHOR_COOLDOWN_SECONDS):
        return {
            "anchored": False,
            "reason": "cooldown",
            "retry_in_s": round(float(config.LEARNING_ANCHOR_COOLDOWN_SECONDS) - elapsed, 1),
        }

    today, gas_used = _daily_gas_state()
    est_gas = float(config.LEARNING_ANCHOR_EST_GAS_SOL or 0.0)
    if gas_used + est_gas > float(config.LEARNING_ANCHOR_MAX_SOL_DAILY) + 1e-12:
        return {
            "anchored": False,
            "reason": "daily gas cap",
            "used_sol": round(gas_used, 6),
            "cap_sol": float(config.LEARNING_ANCHOR_MAX_SOL_DAILY),
        }

    pending_approvals = _pending_memo_approval_count()
    if pending_approvals > 0:
        return {
            "anchored": False,
            "reason": "memo_approval_pending",
            "pending_approvals": pending_approvals,
        }

    payload = build_anchor_payload(entries)
    signature = adapter.send_memo(payload)  # raises on RPC failure → no cursor bump

    max_created = max(float(e.get("created_at") or 0.0) for e in entries)
    autonomy_kv_set(_CURSOR_KEY, repr(max_created))
    autonomy_kv_set(_LAST_AT_KEY, str(time.time()))
    autonomy_kv_set(_LAST_TX_KEY, str(signature))
    autonomy_kv_set(_GAS_DAY_KEY, today)
    autonomy_kv_set(_GAS_USED_KEY, repr(gas_used + est_gas))

    try:
        # Row 4: costs live in ONE ledger (unified_spend_ledger, read by the
        # economist and runway). Treasury caps stay on the transactions table.
        from economic_core.sol_price import get_sol_usd_price_value
        from economic_core.spend import CATEGORY_ONCHAIN_FEE, record_spend

        gas_usd = est_gas * float(get_sol_usd_price_value() or 0.0)
        if gas_usd > 0:
            record_spend(
                CATEGORY_ONCHAIN_FEE,
                gas_usd,
                agent_id=agent_id,
                metadata={"source": "learning_anchor", "signature": str(signature)[:28]},
            )
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    summary = {
        "anchored": True,
        "count": pending,
        "signature": str(signature)[:28],
        "payload": payload[:60],
        "est_gas_sol": est_gas,
        "agent_id": agent_id,
    }
    log_audit(
        "LEARNING_ANCHOR",
        "INFO",
        f"[R3] Anchored {pending} learnings on devnet (gas-only memo).",
        details=summary,
    )
    return summary


def run_learning_anchor_safe(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Guarded wrapper for the autonomy loop — never raises, never crashes it."""
    try:
        return anchor_learnings(agent_id)
    except Exception as exc:  # pylint: disable=broad-except  # loop must survive
        log_audit(
            "LEARNING_ANCHOR",
            "WARN",
            f"Learning anchor failed (non-fatal, cursor unchanged): {exc}",
            details={"agent_id": agent_id},
        )
        return {"anchored": False, "reason": f"error: {str(exc)[:120]}"}


def anchor_status() -> Dict[str, Any]:
    """Read-only observability snapshot for the dashboard/API."""
    _, gas_used = _daily_gas_state()
    pending = len(collect_pending(DEFAULT_AGENT_ID))
    return {
        "enabled": bool(config.LEARNING_ANCHOR_ENABLED),
        "cursor": _kv_float(_CURSOR_KEY, 0.0),
        "pending": pending,
        "last_tx": (autonomy_kv_get(_LAST_TX_KEY) or "")[:28],
        "gas_used_today_sol": round(gas_used, 6),
        "gas_cap_today_sol": float(config.LEARNING_ANCHOR_MAX_SOL_DAILY),
        "batch_size": int(config.LEARNING_ANCHOR_BATCH_SIZE),
    }


__all__ = [
    "anchor_learnings",
    "anchor_status",
    "build_anchor_payload",
    "collect_pending",
    "run_learning_anchor_safe",
]
