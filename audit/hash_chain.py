import hashlib
import json
from typing import Any, Dict, Optional

from database import get_db


def verify_audit_chain(batch_size: int = 2000) -> Dict[str, Any]:
    """Verify audit log hash-chain integrity in chronological order using bounded streaming batches."""
    step = max(1, int(batch_size or 2000))
    with get_db() as conn:
        meta_cur = conn.cursor()
        meta_row = meta_cur.execute(
            "SELECT COUNT(*), (SELECT log_hash FROM audit_logs ORDER BY id DESC LIMIT 1) FROM audit_logs"
        ).fetchone()
        total_count = int((meta_row[0] if meta_row else 0) or 0)
        last_hash_db: Optional[str] = meta_row[1] if meta_row else None

        if total_count == 0:
            return {
                "ok": True,
                "count": 0,
                "message": "No logs to verify.",
                "first_hash": None,
                "last_hash": None,
                "broken_at": None,
            }

        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, timestamp, log_type, level, message, details_json, previous_hash, log_hash "
            "FROM audit_logs ORDER BY id ASC"
        )
        previous_hash = "GENESIS"
        first_hash: Optional[str] = None
        last_hash: Optional[str] = None
        verified_count = 0

        while True:
            rows = cursor.fetchmany(step)
            if not rows:
                break
            for raw_row in rows:
                log = dict(raw_row) if hasattr(raw_row, "keys") else {
                    "id": raw_row[0],
                    "timestamp": raw_row[1],
                    "log_type": raw_row[2],
                    "level": raw_row[3],
                    "message": raw_row[4],
                    "details_json": raw_row[5],
                    "previous_hash": raw_row[6],
                    "log_hash": raw_row[7],
                }
                if first_hash is None:
                    first_hash = log.get("log_hash")
                last_hash = log.get("log_hash")
                verified_count += 1

                expected_previous = previous_hash
                actual_previous = log.get("previous_hash") or ""
                if actual_previous != expected_previous:
                    return {
                        "ok": False,
                        "count": total_count,
                        "message": "Previous hash mismatch.",
                        "broken_at": log["id"],
                        "expected_previous_hash": expected_previous,
                        "actual_previous_hash": actual_previous,
                        "first_hash": first_hash,
                        "last_hash": last_hash_db or last_hash,
                    }

                details_str = log.get("details_json") or "{}"
                payload = (
                    f"{actual_previous}|{log['log_type']}|{log['level']}|"
                    f"{log['message']}|{details_str}|{float(log['timestamp']):.6f}"
                )
                expected_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
                actual_hash = log.get("log_hash") or ""
                if actual_hash != expected_hash:
                    return {
                        "ok": False,
                        "count": total_count,
                        "message": "Log hash mismatch.",
                        "broken_at": log["id"],
                        "expected_hash": expected_hash,
                        "actual_hash": actual_hash,
                        "first_hash": first_hash,
                        "last_hash": last_hash_db or last_hash,
                    }
                previous_hash = actual_hash

    return {
        "ok": True,
        "count": verified_count,
        "message": "Audit hash-chain intact.",
        "first_hash": first_hash,
        "last_hash": last_hash,
        "broken_at": None,
    }


_SENSITIVE_KEY_PARTS = ("private", "secret", "seed", "mnemonic", "keypair")


def redact_record(obj: Any) -> Any:
    """Strip secret-like fields from nested audit payloads before export or API output."""
    if isinstance(obj, dict):
        redacted = {}
        for key, value in obj.items():
            if any(part in str(key).lower() for part in _SENSITIVE_KEY_PARTS):
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = redact_record(value)
        return redacted
    if isinstance(obj, list):
        return [redact_record(item) for item in obj]
    return obj


def _resolve_audit_mode() -> str:
    try:
        from config import config

        if getattr(config, "MAINNET_AUTOMATON_MODE", False):
            return "mainnet-autonomous"
        if getattr(config, "SIMULATION_MODE", True):
            return "mock-devnet-sim"
        return "devnet-real"
    except Exception:
        return "mock-devnet-sim"


def export_audit_bundle(logs: list) -> Dict[str, Any]:
    verification = verify_audit_chain()
    safe_logs = []
    for log in logs:
        item = redact_record(dict(log))
        details = item.get("details_json")
        if isinstance(details, str):
            try:
                parsed = json.loads(details)
                item["details"] = redact_record(parsed)
            except json.JSONDecodeError:
                item["details"] = {}
        safe_logs.append(item)
    return {
        "mode": _resolve_audit_mode(),
        "verification": verification,
        "count": len(safe_logs),
        "logs": safe_logs,
    }
