"""Autonomous On-Chain Telemetry Engine for Conway-01 Agent.

Continuously observes Solana Mainnet Token-2022 supply and Jupiter Lock v2 escrow
accounts via RPC in a non-blocking background thread (stale-while-revalidate),
auto-calculates live burn/deflation and locked-token metrics, and persists them
into the agent's autonomy KV store so the Storefront, City 3D, P2Pool portal,
and x402 cards self-update automatically without ever stalling HTTP requests.
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from security.network import redact_rpc_url

logger = logging.getLogger("onchain_telemetry")

TOKEN_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
INITIAL_SUPPLY = 1_000_000_000.0

JUPITER_LOCK_PROGRAM_ID = "LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn"
JUPITER_LOCK_MINT_OFFSET = 40  # Verified byte offset of mint pubkey inside 296-byte Jupiter Lock v2 escrow accounts

# Verified Solana Mainnet snapshot baseline (2026-12-05) used for instant cold boot & offline resilience
VERIFIED_BASELINE_BURN = 38_558_131.51  # snapshot on-chain 2026-12-23: INITIAL_SUPPLY - getTokenSupply
VERIFIED_BASELINE_LOCKS: List[Dict[str, Any]] = [
    {
        "label": "Lock #1",
        "program": JUPITER_LOCK_PROGRAM_ID,
        "escrow": "BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR",
        "vault_ata": "EJeTu2sCKebJBS2sjwf35EGwW2Dwu4Mux52FMn3oP2qC",
        "metadata": "8dMuaWVMx5wEu7wR889rfbkVUQ6sWfyJRM8EQHGgc1Gk",
        "locked_tokens": 4_546_584.390888,
        "created_at": "2026-11-04T18:04:22Z",
        "creation_tx": "3R4YVTDPVbc7nY9rfrcu16NN3edx2meo7mrPH9TVM5exqSiUVsjycwpcKAMHi2LTzZwKFsosyXY7koNCrV7HjQEB",
        "status": "LOCKED",
    },
    {
        "label": "Lock #2 (Auto-Synced Escrow)",
        "program": JUPITER_LOCK_PROGRAM_ID,
        "escrow": "62NLAWrqoUFNkyjbEWCaCd1X8UmFAdJTc3zkEH6KxRVL",
        "vault_ata": "3nRDXv2KmzYV97tEPsGenPQujtkqvfvZ4D5wBKeUnv3E",
        "locked_tokens": 3_005_242.655808,
        "created_at": "2026-11-12T00:00:49Z",
        "creation_tx": "ucKZkhAhP9QuCF7UbePbfMnKZxcvqSyKzDNcQGDQJFybBX8Pc6RdHM991CvPZyCLfDJsoeU5FUeTFESqQn5Pe26",
        "status": "LOCKED",
    },
    {
        "label": "Lock #3",
        "program": JUPITER_LOCK_PROGRAM_ID,
        "escrow": "F26NGeFmsgUecKw381JY2cz9cJptJSMnZiPoApFL2XQG",
        "vault_ata": "9v5n5f5JQGZE2hRSbyPJmTrXq7DsyjZBcbfcErJFE6zo",
        "metadata": "CKjyGkSrLESVoLEiETDp2t72ESjptA71AVkBHGCJgCrB",
        "locked_tokens": 1_592_563.723379,
        "created_at": "2026-11-11T06:15:51Z",
        "creation_tx": "5ksTfcNBg9aCdWLpSCAnCzQg9WMWP9D6kQrbHXPJpoKMSVXCxjUSCn3WLCYSR82hBgQ3o1cztrntN7Hf6PGFbfYQ",
        "status": "LOCKED",
    },
    {
        "label": "Lock #4 (Auto-Synced Escrow)",
        "program": JUPITER_LOCK_PROGRAM_ID,
        "escrow": "ETaQ6o6ePpuJPA2ng3BWB665rsgA1s1W8XWNaMRcaZPu",
        "vault_ata": "6iQGP4oaETPBK1NohFQzqJ3ULWyYjBBeuiunKUXTpyjm",
        "locked_tokens": 1_458_383.373283,
        "created_at": "2026-11-20T03:27:17Z",
        "creation_tx": "65WBHWPVpaPxYffTaLhZMFnYSCgGv7ZzCGeDsEV8We1vy1QcH62TqKZJyNiQY7N5s1pa8Mp8LZueHqn7C9emJFJn",
        "status": "LOCKED",
    },
    {
        "label": "Lock #5",
        "program": JUPITER_LOCK_PROGRAM_ID,
        "escrow": "HAmuUxNt3jBK9ZYPiF11yoL4QeCQiSnB6YYQfq8uBBBx",
        "vault_ata": "ASwKogC7ByFRaT5GQkqDcDrhiQxtYyeKb8kYFK8jm7bj",
        "locked_tokens": 1_395_442.961111,
        "created_at": "2026-11-18T20:21:15Z",
        "creation_tx": "5J8zBY55WKGEGCBbNcCVtkS4VoEYRsSDfByTqDYCXawCHVotx9AnVEhpz7Ja2m9jC3p2vDuiR59SLbcdoVqdxf9E",
        "status": "LOCKED",
    },
    {
        "label": "Lock #6 (Conway01)",
        "program": JUPITER_LOCK_PROGRAM_ID,
        "escrow": "BGmMqzs2xqGeU8MLLLTrkQ3W7Gqgph7ty1vyKFD2KNUX",
        "vault_ata": "987xURai5FXgrWyvXy4icbxXrqCBPzjt2bc9mNXyThQK",
        "locked_tokens": 1_525_558.105643,
        "created_at": "2026-12-06T18:11:42Z",
        "creation_tx": "kCPEYSfhnn9Djmjn2wqFQJQd9ZK4HrkZskJ8MWSwq6PeD6bgVq61dKsMzU4NrdgxUWbc11ASiqWYnCR28n1BJCs",
        "status": "LOCKED",
    },
]
VERIFIED_BASELINE_LOCKED_TOTAL = round(sum(item["locked_tokens"] for item in VERIFIED_BASELINE_LOCKS), 6)

DEFAULT_RPC_ENDPOINTS = [
    "https://api.mainnet-beta.solana.com",
    "https://solana-mainnet.rpc.extrnode.com",
    "https://rpc.ankr.com/solana",
]

_TELEMETRY_CACHE: Dict[str, Any] = {
    "data": None,
    "last_fetch": 0.0,
    "ttl_seconds": 45.0,
}

_REFRESH_LOCK = threading.Lock()
_REFRESH_IN_PROGRESS = False

_RPC_METRICS_LOCK = threading.Lock()
_RPC_METRICS: Dict[str, Dict[str, Any]] = {}
_RPC_429_COOLDOWN_SEC = 60.0


def _record_rpc_outcome(rpc_url: str, latency_ms: float, *, ok: bool, is_429: bool = False) -> None:
    if not rpc_url:
        return
    now = time.time()
    with _RPC_METRICS_LOCK:
        st = _RPC_METRICS.setdefault(
            rpc_url,
            {
                "requests": 0,
                "ok_count": 0,
                "errors_429": 0,
                "errors_other": 0,
                "last_latency_ms": None,
                "ema_latency_ms": None,
                "last_status": "UNKNOWN",
                "last_429_at": 0.0,
            },
        )
        st["requests"] += 1
        st["last_latency_ms"] = round(latency_ms, 2)
        prev_ema = st["ema_latency_ms"]
        st["ema_latency_ms"] = round(latency_ms if prev_ema is None else (0.3 * latency_ms + 0.7 * prev_ema), 2)
        if ok:
            st["ok_count"] += 1
            st["last_status"] = "OK"
        elif is_429:
            st["errors_429"] += 1
            st["last_status"] = "RATE_LIMITED_429"
            st["last_429_at"] = now
        else:
            st["errors_other"] += 1
            st["last_status"] = "ERROR"


def get_ordered_rpc_endpoints(primary_rpc: str = "") -> List[str]:
    """Return deduplicated RPC endpoints ordered by health (no recent 429) and lowest EMA latency."""
    raw = ([primary_rpc] if primary_rpc.startswith("https://") else []) + list(DEFAULT_RPC_ENDPOINTS)
    seen: set = set()
    unique: List[str] = []
    for idx, ep in enumerate(raw):
        if ep and ep not in seen:
            seen.add(ep)
            unique.append(ep)

    now = time.time()
    with _RPC_METRICS_LOCK:
        def _rank(ep: str) -> tuple:
            st = _RPC_METRICS.get(ep)
            if not st:
                return (0, 1, 0.0, unique.index(ep))
            in_429_cooldown = 1 if (now - float(st.get("last_429_at") or 0.0)) < _RPC_429_COOLDOWN_SEC else 0
            has_ok = 0 if int(st.get("ok_count") or 0) > 0 else 1
            ema = float(st["ema_latency_ms"]) if st.get("ema_latency_ms") is not None else 9999.0
            return (in_429_cooldown, has_ok, ema, unique.index(ep))

        return sorted(unique, key=_rank)


def get_rpc_telemetry_histogram() -> List[Dict[str, Any]]:
    """Return sanitized per-endpoint latency & 429 error histogram for /api/rpc/health."""
    with _RPC_METRICS_LOCK:
        items: List[Dict[str, Any]] = []
        for url, st in _RPC_METRICS.items():
            items.append(
                {
                    "rpc_url": redact_rpc_url(url),
                    "requests": int(st["requests"]),
                    "ok_count": int(st["ok_count"]),
                    "errors_429": int(st["errors_429"]),
                    "errors_other": int(st["errors_other"]),
                    "last_latency_ms": st["last_latency_ms"],
                    "ema_latency_ms": st["ema_latency_ms"],
                    "last_status": st["last_status"],
                }
            )
        items.sort(key=lambda x: (x["errors_429"], x["ema_latency_ms"] if x["ema_latency_ms"] is not None else 99999.0))
        return items


def _rpc_json_call(rpc_url: str, method: str, params: list, timeout: float = 3.0) -> Optional[Any]:
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
    req = urllib.request.Request(
        rpc_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "ConwayAutonomousAgent/1.0"},
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        _record_rpc_outcome(rpc_url, (time.perf_counter() - t0) * 1000.0, ok=True)
        return data.get("result")
    except urllib.error.HTTPError as exc:
        _record_rpc_outcome(rpc_url, (time.perf_counter() - t0) * 1000.0, ok=False, is_429=(exc.code == 429))
        raise
    except Exception:
        _record_rpc_outcome(rpc_url, (time.perf_counter() - t0) * 1000.0, ok=False, is_429=False)
        raise


def fetch_token_supply_from_rpc(rpc_url: str, timeout: float = 3.0) -> Optional[float]:
    """Query Solana RPC for the exact live token supply of $Conway-Sol."""
    try:
        res = _rpc_json_call(rpc_url, "getTokenSupply", [TOKEN_MINT], timeout=timeout)
        val = (res or {}).get("value", {})
        ui_amount = val.get("uiAmount")
        if ui_amount is not None:
            return float(ui_amount)
        amt_str = val.get("amount")
        decimals = int(val.get("decimals", 6))
        if amt_str:
            return float(amt_str) / (10 ** decimals)
    except Exception as exc:
        logger.debug("RPC supply fetch failed on %s: %s", rpc_url, exc)
    return None


def fetch_jupiter_locks_from_rpc(rpc_url: str, timeout: float = 3.0) -> Optional[Dict[str, Any]]:
    """
    Auto-discover EVERY Jupiter Lock v2 escrow for $Conway-Sol directly on-chain
    using memcmp at byte offset 40 and sum every locked vault ATA balance.
    """
    try:
        escrow_accounts = _rpc_json_call(
            rpc_url,
            "getProgramAccounts",
            [
                JUPITER_LOCK_PROGRAM_ID,
                {
                    "encoding": "base64",
                    "dataSlice": {"offset": 0, "length": 0},
                    "filters": [{"memcmp": {"offset": JUPITER_LOCK_MINT_OFFSET, "bytes": TOKEN_MINT}}],
                },
            ],
            timeout=timeout,
        )
        if not isinstance(escrow_accounts, list) or not escrow_accounts:
            return None

        discovered: List[Dict[str, Any]] = []
        total_locked = 0.0
        for acc in escrow_accounts:
            escrow_pubkey = str(acc.get("pubkey") or "").strip()
            if not escrow_pubkey:
                continue
            ta_res = _rpc_json_call(
                rpc_url,
                "getTokenAccountsByOwner",
                [escrow_pubkey, {"mint": TOKEN_MINT}, {"encoding": "jsonParsed"}],
                timeout=timeout,
            )
            for ta in (ta_res or {}).get("value", []):
                info = ta.get("account", {}).get("data", {}).get("parsed", {}).get("info", {})
                amt = float((info.get("tokenAmount") or {}).get("uiAmount") or 0.0)
                if amt > 0:
                    total_locked += amt
                    discovered.append({
                        "program": JUPITER_LOCK_PROGRAM_ID,
                        "escrow": escrow_pubkey,
                        "vault_ata": str(ta.get("pubkey") or ""),
                        "locked_tokens": round(amt, 6),
                        "status": "LOCKED",
                    })

        if not discovered:
            return None

        discovered.sort(key=lambda x: x["locked_tokens"], reverse=True)
        for idx, item in enumerate(discovered, start=1):
            item["label"] = f"Lock #{idx}"

        return {
            "total_locked_tokens": round(total_locked, 6),
            "locks_count": len(discovered),
            "locks": discovered,
        }
    except Exception as exc:
        logger.debug("RPC Jupiter Lock discovery failed on %s: %s", rpc_url, exc)
        return None


def _build_metrics_payload(
    total_burned: float,
    locked_total: float,
    locks_list: List[Dict[str, Any]],
    fallback_buyback: int,
    now: float,
    rpc_synced: bool,
    burn_source: str = "baseline_fallback",
    lock_source: str = "baseline_fallback",
) -> Dict[str, Any]:
    live_supply = max(0.0, INITIAL_SUPPLY - total_burned)
    locks_count = len(locks_list)
    conway_sol_burned = int(total_burned)
    total_supply_burned = round(total_burned, 2)
    burned_pct = round((total_supply_burned / INITIAL_SUPPLY) * 100.0, 2)
    locked_total_rounded = round(locked_total, 6)
    total_removed = round(total_supply_burned + locked_total_rounded, 2)
    removed_pct = round((total_removed / INITIAL_SUPPLY) * 100.0, 2)

    primary_lock = locks_list[0] if locks_list else VERIFIED_BASELINE_LOCKS[0]
    jupiter_lock_obj = {
        "program": JUPITER_LOCK_PROGRAM_ID,
        "escrow": primary_lock.get("escrow", "BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR"),
        "vault_ata": primary_lock.get("vault_ata", "EJeTu2sCKebJBS2sjwf35EGwW2Dwu4Mux52FMn3oP2qC"),
        "metadata": "8dMuaWVMx5wEu7wR889rfbkVUQ6sWfyJRM8EQHGgc1Gk",
        "label": f"Conway Autonomous AI ({locks_count} Live Escrows)",
        "locked_tokens": locked_total_rounded,
        "total_locked_tokens": locked_total_rounded,
        "locks_count": locks_count,
        "status": "LOCKED",
        "auto_synced_onchain": rpc_synced,
        "lock_source": lock_source,
        "locks": locks_list,
    }

    return {
        "conway_sol_burned": conway_sol_burned,
        "total_supply_burned": total_supply_burned,
        "burned_pct": burned_pct,
        "itemized_burned": fallback_buyback,
        "initial_supply": int(INITIAL_SUPPLY),
        "current_supply": round(live_supply, 2),
        "jupiter_locked_tokens": locked_total_rounded,
        "jupiter_locks_count": locks_count,
        "jupiter_locks": locks_list,
        "jupiter_lock": jupiter_lock_obj,
        "total_removed_from_circulation": total_removed,
        "removed_pct": removed_pct,
        "token_ca": TOKEN_MINT,
        "last_sync_timestamp": now,
        "rpc_synced": rpc_synced,
        "burn_source": burn_source,
        "lock_source": lock_source,
        "self_updating": True,
    }


def _load_kv_or_baseline(fallback_burn: float, fallback_buyback: int, now: float) -> Dict[str, Any]:
    kv_get = None
    try:
        from database import autonomy_kv_get as _kv_get
        kv_get = _kv_get
    except Exception:
        pass

    total_burned: Optional[float] = None
    locked_total: Optional[float] = None
    locks_list: Optional[List[Dict[str, Any]]] = None
    burn_source = "baseline_fallback"
    lock_source = "baseline_fallback"

    if kv_get:
        stored_burned = kv_get("telemetry_total_burned")
        if stored_burned:
            try:
                total_burned = float(stored_burned)
                if total_burned >= 1_000_000:
                    burn_source = "kv_cached"
            except Exception as exc:
                logger.warning("Telemetry supply KV parse failed (%s)", type(exc).__name__)
        stored_locked = kv_get("telemetry_jupiter_locked")
        stored_locks_raw = kv_get("telemetry_jupiter_locks_json")
        if stored_locked:
            try:
                locked_total = float(stored_locked)
                locks_list = json.loads(stored_locks_raw) if stored_locks_raw else list(VERIFIED_BASELINE_LOCKS)
                if locked_total >= VERIFIED_BASELINE_LOCKED_TOTAL:
                    lock_source = "kv_cached"
            except Exception as exc:
                logger.warning("Telemetry Jupiter Lock KV parse failed (%s)", type(exc).__name__)

    if total_burned is None or total_burned < 1_000_000:
        total_burned = float(fallback_burn)
        burn_source = "baseline_fallback"
    if locked_total is None or locked_total < VERIFIED_BASELINE_LOCKED_TOTAL:
        locked_total = VERIFIED_BASELINE_LOCKED_TOTAL
        locks_list = list(VERIFIED_BASELINE_LOCKS)
        lock_source = "baseline_fallback"

    return _build_metrics_payload(
        total_burned=total_burned,
        locked_total=locked_total,
        locks_list=locks_list or list(VERIFIED_BASELINE_LOCKS),
        fallback_buyback=fallback_buyback,
        now=now,
        rpc_synced=False,
        burn_source=burn_source,
        lock_source=lock_source,
    )


def _sync_rpc_and_update_cache(
    fallback_burn: float = VERIFIED_BASELINE_BURN,
    fallback_buyback: int = 513827,
) -> Dict[str, Any]:
    now = time.time()
    kv_set = None
    try:
        from database import autonomy_kv_set as _kv_set
        kv_set = _kv_set
    except Exception:
        pass

    try:
        from config import config as _cfg
        cfg_rpc = getattr(_cfg, "SOLANA_RPC_URL", "") or ""
    except Exception:
        cfg_rpc = ""

    unique_ep = get_ordered_rpc_endpoints(cfg_rpc)

    # --- J2(1): Fan-out all RPC reads IN PARALLEL with a 3-second global deadline ---
    # Each (endpoint, kind) pair is a task. We take the first valid result per kind.
    _PARALLEL_DEADLINE_S = 3.0
    live_supply: Optional[float] = None
    live_locks_info: Optional[Dict[str, Any]] = None

    def _fetch_supply(ep: str) -> Optional[float]:
        try:
            s = fetch_token_supply_from_rpc(ep, timeout=_PARALLEL_DEADLINE_S)
            if s is not None and 500_000_000 < s <= INITIAL_SUPPLY:
                return s
        except Exception:
            pass
        return None

    def _fetch_locks(ep: str) -> Optional[Dict[str, Any]]:
        try:
            r = fetch_jupiter_locks_from_rpc(ep, timeout=_PARALLEL_DEADLINE_S)
            if r and r.get("total_locked_tokens", 0.0) > 0:
                return r
        except Exception:
            pass
        return None

    n_tasks = max(len(unique_ep) * 2, 1)  # supply + locks per endpoint
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=n_tasks)
    try:
        fut_supply = {ex.submit(_fetch_supply, ep): ep for ep in unique_ep}
        fut_locks  = {ex.submit(_fetch_locks,  ep): ep for ep in unique_ep}
        all_futs   = list(fut_supply) + list(fut_locks)

        deadline = time.monotonic() + _PARALLEL_DEADLINE_S
        remaining_at_start = max(0.1, deadline - time.monotonic())
        try:
            for fut in concurrent.futures.as_completed(all_futs, timeout=remaining_at_start):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    result = fut.result(timeout=0)
                except Exception:
                    continue
                if fut in fut_supply and result is not None and live_supply is None:
                    live_supply = result
                elif fut in fut_locks and result is not None and live_locks_info is None:
                    live_locks_info = result
                if live_supply is not None and live_locks_info is not None:
                    break  # Both resolved — no need to wait further
        except concurrent.futures.TimeoutError:
            pass  # Deadline expired — proceed with whatever was collected
    finally:
        # shutdown(wait=False) returns immediately; daemon threads finish in background.
        # cancel_futures cancels any PENDING (not yet running) futures immediately.
        ex.shutdown(wait=False, cancel_futures=True)

    base = _load_kv_or_baseline(fallback_burn, fallback_buyback, now)
    total_burned = float(base["total_supply_burned"])
    locked_total = float(base["jupiter_locked_tokens"])
    locks_list = list(base["jupiter_locks"])
    rpc_synced = False
    burn_source = str(base.get("burn_source") or "baseline_fallback")
    lock_source = str(base.get("lock_source") or "baseline_fallback")

    if live_supply is not None:
        total_burned = INITIAL_SUPPLY - live_supply
        rpc_synced = True
        burn_source = "rpc_live"
        if kv_set:
            try:
                kv_set("telemetry_live_supply", str(live_supply))
                kv_set("telemetry_total_burned", str(total_burned))
                kv_set("telemetry_last_sync", str(now))
            except Exception as exc:
                logger.warning("Telemetry supply KV write failed (%s)", type(exc).__name__)

    if live_locks_info:
        locked_total = float(live_locks_info["total_locked_tokens"])
        locks_list = list(live_locks_info["locks"])
        rpc_synced = True
        lock_source = "rpc_live"
        if kv_set:
            try:
                kv_set("telemetry_jupiter_locked", str(locked_total))
                kv_set("telemetry_jupiter_locks_json", json.dumps(locks_list))
            except Exception as exc:
                logger.warning("Telemetry Jupiter Lock KV write failed (%s)", type(exc).__name__)

    result = _build_metrics_payload(
        total_burned=total_burned,
        locked_total=locked_total,
        locks_list=locks_list,
        fallback_buyback=fallback_buyback,
        now=now,
        rpc_synced=rpc_synced,
        burn_source=burn_source,
        lock_source=lock_source,
    )
    _TELEMETRY_CACHE["data"] = result
    _TELEMETRY_CACHE["last_fetch"] = now
    return result


def get_live_treasury_metrics(
    fallback_burn: float = VERIFIED_BASELINE_BURN,
    fallback_buyback: int = 513827,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Retrieve self-updating live burn + Jupiter Lock metrics in < 2ms (non-blocking).
    When stale, triggers ONE background daemon refresh thread so HTTP endpoints never stall on RPC.
    """
    global _REFRESH_IN_PROGRESS

    if force_refresh:
        return _sync_rpc_and_update_cache(fallback_burn=fallback_burn, fallback_buyback=fallback_buyback)

    now = time.time()
    cached = _TELEMETRY_CACHE.get("data")
    if not isinstance(cached, dict):
        cached = _load_kv_or_baseline(fallback_burn, fallback_buyback, now)
        _TELEMETRY_CACHE["data"] = cached
        # Keep last_fetch at 0.0 on cold KV load so first live non-test request queues a background RPC sync

    is_stale = (now - float(_TELEMETRY_CACHE.get("last_fetch") or 0.0)) >= float(_TELEMETRY_CACHE.get("ttl_seconds") or 45.0)
    if is_stale and os.getenv("TEST_ENV") != "true":
        with _REFRESH_LOCK:
            if not _REFRESH_IN_PROGRESS:
                _REFRESH_IN_PROGRESS = True

                def _bg_worker() -> None:
                    global _REFRESH_IN_PROGRESS
                    try:
                        _sync_rpc_and_update_cache(fallback_burn=fallback_burn, fallback_buyback=fallback_buyback)
                    except Exception as exc:
                        logger.debug("Background telemetry refresh failed: %s", exc)
                    finally:
                        with _REFRESH_LOCK:
                            _REFRESH_IN_PROGRESS = False

                threading.Thread(target=_bg_worker, daemon=True, name="conway-onchain-sync").start()

    out = dict(cached)
    out["stale"] = bool(is_stale or not cached.get("rpc_synced", False))
    # J2(2): When cache is cold (last_fetch==0 → never synced) AND rpc_synced is False,
    # mark data_quality="unavailable" so callers never surface a stale hard-coded number
    # as if it were live.  The baseline values remain so burn math is internally consistent,
    # but the API exposes the flag and callers should render "indisponível" not the old value.
    never_synced = float(_TELEMETRY_CACHE.get("last_fetch") or 0.0) == 0.0
    if never_synced and not cached.get("rpc_synced", False):
        out["data_quality"] = "unavailable"
    else:
        out["data_quality"] = "live" if cached.get("rpc_synced") else "stale_baseline"
    return out
