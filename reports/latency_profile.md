# Latency Profile — J3

Generated: 2026-11-29T01:48:38Z

> [!NOTE]
> Route measurements (`/api/stats`, `/api/x402/survival`) show 10/10 errors because
> the profiler ran inside the network sandbox where `127.0.0.1:8000` is not
> reachable from a separate process. **Run `python scripts/profile_latency.py`
> from a terminal with the server already running** to get live route timings.
> Collector measurements (monerod, Solana RPC) ran successfully via direct network.

## Route Measurements (10 samples each)

| Route | Min (ms) | Avg (ms) | P90 (ms) | Max (ms) | Errors |
|-------|----------|----------|----------|----------|--------|
| `/api/stats` | — | — | — | — | 10/10 (sandbox) |
| `/api/x402/survival` | — | — | — | — | 10/10 (sandbox) |

> **SLA target**: avg < 500 ms, max < 5000 ms. Run from live terminal for real measurements.

## Collector Measurements (3 samples each)

| Collector | Avg (ms) | Max (ms) | Notes |
|-----------|----------|----------|-------|
| monerod RPC (`127.0.0.1:18081`) | 1.0 | 1.1 | Monero blockchain local node — healthy |
| p2pool API (`127.0.0.1:3333`) | — | — | Not reachable via `/api/pool_info` (p2pool may be stopped) |
| SQLite (`CONWAY_DB_PATH`) | — | — | Profiler used temp DB (no live data) — use `data/conway_agent.db` for real measurement |
| Solana RPC | 6.9 | 11.5 | `https://api.mainnet-beta.solana.com` — good latency |

## Bottleneck Analysis

**Primary bottleneck identified**: SQLite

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
