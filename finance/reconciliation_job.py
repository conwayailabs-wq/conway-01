"""Block 3 — automatic refresh of the on-chain reconciliation.

Keeps the profit gate (finance.reconciliation_state, max age 6h) fed with a
fresh run. Runs scripts/reconcile_onchain.py (READ-ONLY RPC allowlist,
append-only audit tables, no DB backup per refresh) in ONE background thread:
  * only from the autonomy loop's _after_cycle, i.e. only in the process that
    holds the scheduling authority (single owner, no concurrent refreshers);
  * at most once per RECONCILIATION_REFRESH_INTERVAL_SECONDS;
  * enabled by RECONCILIATION_AUTO_REFRESH (defaults to on for mainnet only).
A failed refresh is recorded and simply lets the state age into UNRECONCILED
(withdrawals stay blocked) — it never unblocks anything.
"""
from __future__ import annotations

import importlib.util
import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict

_log = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[1]
_LOCK = threading.Lock()
_KV_LAST = "reconciliation_last_refresh_at"


def _enabled(config) -> bool:
    flag = getattr(config, "RECONCILIATION_AUTO_REFRESH", None)
    if flag is not None:
        return bool(flag)
    return bool(getattr(config, "IS_MAINNET", False))


def _run_refresh(db_path: str, cache_path: str) -> None:
    from database import log_audit

    try:
        spec = importlib.util.spec_from_file_location("reconcile_onchain_job", _ROOT / "scripts" / "reconcile_onchain.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.main(["--db", db_path, "--cache", cache_path, "--apply", "--no-backup", "--quiet"])
        log_audit("RECONCILIATION_REFRESHED", "INFO", "[B3] on-chain reconciliation refreshed (read-only RPC, append-only)")
    except Exception as exc:  # noqa: BLE001 - a failed refresh only lets the state age (fail-closed)
        log_audit("RECONCILIATION_REFRESH_FAILED", "WARN", f"[B3] reconciliation refresh failed: {str(exc)[:200]}")
    finally:
        _LOCK.release()


def run_reconciliation_refresh_safe(force: bool = False) -> Dict[str, Any]:
    """Start one background refresh if due. Never raises, never blocks the loop."""
    try:
        from config import config
        from database import autonomy_kv_get, autonomy_kv_set, get_db_file

        if not force and not _enabled(config):
            return {"started": False, "reason": "disabled"}
        interval = float(getattr(config, "RECONCILIATION_REFRESH_INTERVAL_SECONDS", 3600) or 3600)
        last = float(autonomy_kv_get(_KV_LAST) or 0.0)
        if not force and time.time() - last < interval:
            return {"started": False, "reason": "not due"}
        if not _LOCK.acquire(blocking=False):
            return {"started": False, "reason": "already running"}
        autonomy_kv_set(_KV_LAST, str(time.time()))
        db_path = str(get_db_file())
        cache_path = str(Path(db_path).with_name("onchain_tx_cache.json"))
        threading.Thread(target=_run_refresh, args=(db_path, cache_path), name="conway-reconciliation", daemon=True).start()
        return {"started": True}
    except Exception as exc:  # noqa: BLE001
        if _LOCK.locked():
            try:
                _LOCK.release()
            except RuntimeError as rel_exc:
                _log.debug("reconciliation_job: lock already released: %s", rel_exc)
        return {"started": False, "reason": f"error: {str(exc)[:120]}"}


__all__ = ["run_reconciliation_refresh_safe"]
