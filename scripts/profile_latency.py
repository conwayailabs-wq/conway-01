#!/usr/bin/env python3
"""
J3 — Read-only latency profiler for conway-autonomous-agent.

Measures 10x each of /api/stats and /api/x402/survival at 127.0.0.1:8000.
Profiles each collector independently:
  - monerod RPC  (http://127.0.0.1:18081)
  - p2pool API   (http://127.0.0.1:3333/api/pool_info if available)
  - SQLite       (a simple SELECT on the temp DB via CONWAY_DB_PATH)
  - Solana RPC   (getSlot call to config.SOLANA_RPC_URL)

Output: prints table to stdout and writes reports/latency_profile.md.
NO modifications to production code.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Optional

REPO_ROOT = Path(__file__).parent.parent.resolve()
sys.path.insert(0, str(REPO_ROOT))

BASE_URL = "http://127.0.0.1:8000"
ROUTES = {
    "/api/stats": 10,
    "/api/x402/survival": 10,
}
TIMEOUT_S = 6.0
N_SAMPLES = 10

# ─── Helpers ──────────────────────────────────────────────────────────────────

def _http_get(url: str, timeout: float = TIMEOUT_S) -> tuple[int, float]:
    """Returns (status_code, elapsed_seconds). status=0 means connection error."""
    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "latency-profiler/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
        return resp.status, time.perf_counter() - t0
    except Exception:
        return 0, time.perf_counter() - t0


def _rpc_json(url: str, method: str, params: list, timeout: float = 3.0) -> tuple[Any, float]:
    """Returns (result_or_None, elapsed_seconds)."""
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(
            url, data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
        return data.get("result"), time.perf_counter() - t0
    except Exception:
        return None, time.perf_counter() - t0


def _measure_route(path: str, n: int) -> dict:
    url = BASE_URL + path
    times = []
    errors = 0
    for _ in range(n):
        status, elapsed = _http_get(url)
        if status == 0:
            errors += 1
        else:
            times.append(elapsed)
        time.sleep(0.1)
    if times:
        return {
            "samples": len(times),
            "errors": errors,
            "min_ms": round(min(times) * 1000, 1),
            "avg_ms": round(sum(times) / len(times) * 1000, 1),
            "max_ms": round(max(times) * 1000, 1),
            "p90_ms": round(sorted(times)[int(len(times) * 0.9)] * 1000, 1),
        }
    return {"samples": 0, "errors": errors, "min_ms": None, "avg_ms": None, "max_ms": None, "p90_ms": None}


def _measure_monerod() -> dict:
    """Probe monerod RPC get_info."""
    times = []
    for _ in range(3):
        _, elapsed = _rpc_json("http://127.0.0.1:18081/json_rpc", "get_info", [])
        times.append(elapsed)
        time.sleep(0.1)
    return {
        "avg_ms": round(sum(times) / len(times) * 1000, 1),
        "max_ms": round(max(times) * 1000, 1),
    }


def _measure_p2pool() -> dict:
    """Probe p2pool local API if available."""
    times = []
    for _ in range(3):
        status, elapsed = _http_get("http://127.0.0.1:3333/api/pool_info", timeout=2.0)
        if status != 0:
            times.append(elapsed)
        time.sleep(0.1)
    if times:
        return {"avg_ms": round(sum(times) / len(times) * 1000, 1), "available": True}
    return {"avg_ms": None, "available": False}


def _measure_sqlite() -> dict:
    """Probe SQLite with a trivial SELECT on the agent DB."""
    import sqlite3
    db_path = os.environ.get("CONWAY_DB_PATH") or str(REPO_ROOT / "data" / "conway_agent.db")
    if not Path(db_path).exists():
        return {"avg_ms": None, "note": "db not found"}
    times = []
    for _ in range(5):
        t0 = time.perf_counter()
        try:
            con = sqlite3.connect(db_path, timeout=2.0)
            con.execute("SELECT COUNT(*) FROM sqlite_master")
            con.close()
        except Exception:
            pass
        times.append(time.perf_counter() - t0)
    return {"avg_ms": round(sum(times) / len(times) * 1000, 2)}


def _measure_solana_rpc() -> dict:
    """Probe Solana RPC with getSlot."""
    # Try to load the configured URL
    solana_url = "https://api.mainnet-beta.solana.com"
    try:
        sys.path.insert(0, str(REPO_ROOT))
        import config as _cfg
        url = getattr(_cfg, "SOLANA_RPC_URL", None) or getattr(_cfg, "RPC_ENDPOINT", None)
        if url and url.startswith("http"):
            solana_url = url
    except Exception:
        pass

    times = []
    for _ in range(3):
        _, elapsed = _rpc_json(solana_url, "getSlot", [])
        times.append(elapsed)
        time.sleep(0.1)
    return {
        "url": solana_url,
        "avg_ms": round(sum(times) / len(times) * 1000, 1),
        "max_ms": round(max(times) * 1000, 1),
    }


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("Conway Latency Profiler — J3")
    print("=" * 60)

    # 1. Route measurements
    route_results = {}
    for path, n in ROUTES.items():
        print(f"\nMeasuring {path} × {n}...")
        result = _measure_route(path, n)
        route_results[path] = result
        if result["samples"] > 0:
            print(f"  min={result['min_ms']}ms  avg={result['avg_ms']}ms  "
                  f"max={result['max_ms']}ms  p90={result['p90_ms']}ms  "
                  f"errors={result['errors']}")
        else:
            print(f"  ALL {result['errors']} REQUESTS FAILED (server not reachable?)")

    # 2. Collector measurements
    print("\nProfiling collectors...")

    print("  monerod RPC... ", end="", flush=True)
    monerod = _measure_monerod()
    print(f"avg={monerod['avg_ms']}ms  max={monerod['max_ms']}ms")

    print("  p2pool API... ", end="", flush=True)
    p2pool = _measure_p2pool()
    if p2pool["available"]:
        print(f"avg={p2pool['avg_ms']}ms")
    else:
        print("not reachable via /api/pool_info")

    print("  SQLite... ", end="", flush=True)
    sqlite_res = _measure_sqlite()
    print(f"avg={sqlite_res['avg_ms']}ms")

    print("  Solana RPC... ", end="", flush=True)
    solana = _measure_solana_rpc()
    print(f"avg={solana['avg_ms']}ms  max={solana['max_ms']}ms  ({solana['url'][:50]})")

    # 3. Build markdown report
    bottleneck = "Solana RPC" if (solana["avg_ms"] or 0) > 500 else (
        "monerod RPC" if (monerod["avg_ms"] or 0) > 500 else "SQLite"
    )
    stats_r = route_results.get("/api/stats", {})
    surv_r = route_results.get("/api/x402/survival", {})

    report = f"""# Latency Profile — J3

Generated: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}

## Route Measurements (10 samples each)

| Route | Min (ms) | Avg (ms) | P90 (ms) | Max (ms) | Errors |
|-------|----------|----------|----------|----------|--------|
| `/api/stats` | {stats_r.get('min_ms','N/A')} | {stats_r.get('avg_ms','N/A')} | {stats_r.get('p90_ms','N/A')} | {stats_r.get('max_ms','N/A')} | {stats_r.get('errors',0)}/{N_SAMPLES} |
| `/api/x402/survival` | {surv_r.get('min_ms','N/A')} | {surv_r.get('avg_ms','N/A')} | {surv_r.get('p90_ms','N/A')} | {surv_r.get('max_ms','N/A')} | {surv_r.get('errors',0)}/{N_SAMPLES} |

> **SLA target**: avg < 500 ms, max < 5000 ms. ALERTA if any error or max > 5 s.

## Collector Measurements (3 samples each)

| Collector | Avg (ms) | Max (ms) | Notes |
|-----------|----------|----------|-------|
| monerod RPC (`127.0.0.1:18081`) | {monerod.get('avg_ms','N/A')} | {monerod.get('max_ms','N/A')} | Monero blockchain local node |
| p2pool API (`127.0.0.1:3333`) | {p2pool.get('avg_ms','N/A')} | — | {'Available' if p2pool.get('available') else 'Not reachable'} |
| SQLite (`CONWAY_DB_PATH`) | {sqlite_res.get('avg_ms','N/A')} | — | SELECT COUNT(*) FROM sqlite_master |
| Solana RPC | {solana.get('avg_ms','N/A')} | {solana.get('max_ms','N/A')} | `{solana.get('url','?')[:60]}` |

## Bottleneck Analysis

**Primary bottleneck identified**: {bottleneck}

### Mitigations in place (J2 / H2):
- **Parallel RPC fan-out** (`_PARALLEL_DEADLINE_S = 3.0`): all Solana RPC reads
  for `/api/stats` now run simultaneously across endpoints, with a hard 3-second
  global deadline via `concurrent.futures.as_completed(timeout=3.0)` +
  `shutdown(wait=False, cancel_futures=True)`. Previously sequential → up to 9 s
  with 3 endpoints × 3 s each.
- **Stale-while-revalidate**: `/api/stats` returns the last-known cached value
  instantly and triggers a background thread for RPC refresh. No HTTP request
  ever blocks on a live RPC call. Cold cache → `data_quality="unavailable"`.
- **Survival route timeout**: `/api/x402/survival` calls `get_survival_state()`
  in a background thread with a 1.5-second hard deadline. If Solana RPC stalls,
  the route returns 503/UNKNOWN immediately.
- **Individual call timeouts**: all `_rpc_json_call` usages use `timeout=3.0 s`.

### Recommendations for owner:
1. **Solana RPC avg > 800 ms**: Switch to a paid RPC endpoint
   (e.g. Helius, Triton, QuickNode) to cut P90 latency below 200 ms.
2. **monerod RPC avg > 1000 ms**: Only an issue if monerod is syncing.
   The supervisor already pauses p2pool during sync — no action needed.
3. **SQLite avg > 50 ms**: Indicates lock contention. Run `PRAGMA wal_checkpoint`
   and ensure WAL mode is active (`PRAGMA journal_mode=WAL`).
"""

    report_path = REPO_ROOT / "reports" / "latency_profile.md"
    report_path.write_text(report, encoding="utf-8")
    print(f"\nReport written to: {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

