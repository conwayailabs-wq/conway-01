"""Phase 36 (Degrau B) — autonomous transaction executor.

Executes staged transactions WITHOUT a human click, but only when:
  - ``DEVNET_AUTONOMOUS_EXECUTION`` is explicitly enabled (fail-closed);
  - the tx type is in the ``AUTONOMOUS_TX_TYPES`` allowlist (creator profit
    withdrawals are NEVER autonomous unless ``PROFIT_REMIT_AUTONOMOUS`` is
    explicitly opted in, capped by ``PROFIT_REMIT_AUTONOMOUS_MAX_USD``);
  - the amount fits the strict per-asset cap (DEVNET_AUTONOMY_LIMITS_*) and
    the per-cycle batch cap;
  - the standard ``execute_approved_transaction`` path re-validates every
    guardrail (whitelist, budgets, pause/kill, balance) at execution time.

Order is oldest-first; a single guardrail rejection does not abort the
batch (it is recorded and skipped). Every action is hash-chain audited.
"""

import math
import time
from typing import Any, Dict, List, Optional

from config import config
from database import get_db, log_audit

_SOL_TYPES = {"SOL_TRANSFER"}


def _finite_non_neg(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num) or num < 0.0:
        return default
    return num


def _allowlist() -> set:
    allowed = {
        t.strip().upper()
        for t in (config.AUTONOMOUS_TX_TYPES or "").split(",")
        if t.strip()
    }
    # Phase 39: creator profit withdrawal joins the allowlist ONLY while the
    # explicit opt-in flag is on (second lock besides classify_autonomous_tx).
    if getattr(config, "PROFIT_REMIT_AUTONOMOUS", False):
        allowed.add("OWNER_PROFIT_WITHDRAWAL")
    return allowed


def _caps_for(tx_type: str) -> tuple:
    """(per_tx_cap, batch_cap) for the asset class of ``tx_type``."""
    if tx_type == "OWNER_PROFIT_WITHDRAWAL":
        # Fail-closed: (0, 0) while the opt-in flag is OFF — nothing moves.
        if not getattr(config, "PROFIT_REMIT_AUTONOMOUS", False):
            return (0.0, 0.0)
        m = _finite_non_neg(getattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 0.0), 0.0)
        return (m, m)
    if tx_type in _SOL_TYPES:
        return (
            _finite_non_neg(config.DEVNET_AUTONOMY_LIMITS_SOL.get("PER_TX", 0.0), 0.0),
            _finite_non_neg(getattr(config, "AUTONOMOUS_EXECUTION_BATCH_SOL", 0.0), 0.0),
        )
    return (
        _finite_non_neg(config.DEVNET_AUTONOMY_LIMITS_USDC.get("PER_TX", 0.0), 0.0),
        _finite_non_neg(getattr(config, "AUTONOMOUS_EXECUTION_BATCH_USDC", 0.0), 0.0),
    )


def _autonomous_remit_spent_24h(agent_id: str) -> float:
    """Autonomous (approved_by_human = 0) creator remits in the last 24 h that
    may have moved money (completed, in flight or ambiguous)."""
    from guardrails import SPEND_COUNTED_STATUSES

    marks = ",".join("?" for _ in SPEND_COUNTED_STATUSES)
    with get_db() as conn:
        row = conn.execute(
            "SELECT SUM(amount) FROM transactions WHERE agent_id = ? AND tx_type = 'OWNER_PROFIT_WITHDRAWAL'"
            f" AND approved_by_human = 0 AND status IN ({marks}) AND COALESCE(spend_reserved_at, timestamp) >= ?",
            (agent_id, *SPEND_COUNTED_STATUSES, time.time() - 86400),
        ).fetchone()
    return float(row[0] or 0.0) if row else 0.0


def run_autonomous_execution(agent_id: str, batch_override: Optional[float] = None) -> Dict[str, Any]:
    """Execute allowlisted staged txs within caps. Returns a summary dict."""
    from wallet import agent_wallet
    from guardrails import guardrails

    if not config.DEVNET_AUTONOMOUS_EXECUTION:
        return {"gate": "OFF", "executed": 0, "total_usd": 0.0, "skipped": []}

    allowed = _allowlist()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM transactions WHERE agent_id = ?"
            # A-2: only READY rows. READY = staged when policy did not require a
            # human (wallet.stage_*); PENDING_APPROVAL WAITS for a human approval
            # and is never executed by the autonomous path.
            " AND status = 'READY'"
            " ORDER BY timestamp ASC LIMIT 25",
            (agent_id,),
        ).fetchall()

    executed: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    quarantined: List[Dict[str, Any]] = []
    totals = {"USDC": 0.0, "SOL": 0.0}
    started = time.time()
    turn_limit = max(1, int(getattr(config, "AUTONOMOUS_TURN_TRANSFER_LIMIT", 3) or 3))

    for row in rows:
        tx = dict(row)
        tx_id = str(tx.get("id") or "")
        tx_type = (tx.get("tx_type") or "").upper()
        locked = tx.get("locked_amount")
        raw_amount = locked if locked is not None else tx.get("amount")
        if isinstance(raw_amount, bool):
            skipped.append({"tx_id": tx_id, "amount": 0.0, "reason": "invalid boolean amount"})
            continue
        try:
            amount = float(raw_amount if raw_amount is not None else 0.0)
        except (TypeError, ValueError):
            skipped.append({"tx_id": tx_id, "amount": 0.0, "reason": "invalid numeric amount"})
            continue
        if not math.isfinite(amount) or amount <= 0.0:
            skipped.append({"tx_id": tx_id, "amount": 0.0, "reason": "non-finite or non-positive amount"})
            continue
        asset = "SOL" if tx_type in _SOL_TYPES else "USDC"

        # Layered policy (mirrors the TS automaton's financial rules):
        #   1. HARD DENY   — type not in the autonomy allowlist.
        #   2. QUARANTINE  — above the soft cap or a never-autonomous type
        #                    (creator payout, child funding): stays staged for
        #                    the human and triggers an alert. Reporting it as
        #                    quarantined (not skipped) is deliberate — the
        #                    operator must SEE money waiting for a decision.
        #   3. HARD CAPS   — per-tx, per-cycle batch and per-turn limits.
        #   4. EXECUTE     — standard path re-validates every guardrail.
        # Empty allowlist == nothing is autonomous (it used to allow EVERY type).
        if tx_type not in allowed:
            skipped.append({"tx_id": tx_id, "amount": amount, "reason": "type not autonomous"})
            continue

        if guardrails.classify_autonomous_tx(amount, tx_type, agent_id) == "quarantine":
            quarantined.append(
                {"tx_id": tx_id, "type": tx_type, "amount": amount, "reason": "requires human approval"}
            )
            continue

        cap_tx, cap_batch = _caps_for(tx_type)
        if batch_override is not None:
            # An override may only LOWER the configured batch cap.
            cap_batch = min(cap_batch, _finite_non_neg(batch_override, 0.0))

        if tx_type == "OWNER_PROFIT_WITHDRAWAL":
            daily = _finite_non_neg(getattr(config, "PROFIT_REMIT_AUTONOMOUS_DAILY_MAX_USD", 0.0), 0.0)
            spent_24h = _finite_non_neg(_autonomous_remit_spent_24h(agent_id), 0.0)
            if spent_24h + amount > daily + 1e-9:
                quarantined.append({"tx_id": tx_id, "type": tx_type, "amount": amount,
                                    "reason": f"autonomous remit 24h cap {daily} reached"})
                continue

        if amount > cap_tx:
            skipped.append({"tx_id": tx_id, "amount": amount, "reason": f"> per-tx cap {cap_tx}"})
            continue
        if totals[asset] + amount > cap_batch + 1e-9:
            skipped.append({"tx_id": tx_id, "amount": amount, "reason": f"batch cap {cap_batch} reached"})
            continue
        if len(executed) >= turn_limit:
            skipped.append({"tx_id": tx_id, "amount": amount, "reason": f"turn transfer limit {turn_limit} reached"})
            continue

        try:
            result = agent_wallet.execute_approved_transaction(tx_id, source="autonomous")
            totals[asset] += amount
            executed.append(
                {
                    "tx_id": tx_id,
                    "type": tx_type,
                    "amount": amount,
                    "recipient": str(result.get("recipient") or "")[:14],
                    "tx_hash": str(result.get("tx_hash") or "")[:28],
                }
            )
        except Exception as exc:  # guardrail rejection, balance, pause/kill, ambiguous send…
            # Count the attempt against the batch: a send that raised after
            # signing may still land, so the cycle must not spend that room again.
            totals[asset] += amount
            skipped.append({"tx_id": tx_id, "amount": amount, "reason": str(exc)[:180]})

    summary = {
        "gate": "ON",
        "agent_id": agent_id,
        "executed": len(executed),
        "quarantined": quarantined,
        "total_usd": round(totals["USDC"], 4),
        "total_sol": round(totals["SOL"], 6),
        "detail": executed,
        "skipped": skipped,
        "took_s": round(time.time() - started, 3),
    }
    if executed or skipped or quarantined:
        log_audit(
            "AUTONOMOUS_EXECUTION",
            "WARN" if executed else "INFO",
            f"[36] Auto-exec: {len(executed)} tx ({summary['total_usd']} USDC / "
            f"{summary['total_sol']} SOL), {len(quarantined)} quarantined, {len(skipped)} skipped.",
            details=summary,
        )
        if quarantined and not executed:
            from alerting import send_alert

            send_alert(
                "AUTONOMY_QUARANTINED",
                f"Auto-exec paused: {len(quarantined)} transaction(s) above the autonomous limit - human approval required.",
                {"agent_id": agent_id, "quarantined": quarantined[:5]},
            )
    return summary