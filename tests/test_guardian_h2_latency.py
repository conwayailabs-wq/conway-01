"""
H2 Latency guardrail tests.

Proves that:
  A) get_live_treasury_metrics() with a FRESH cache (last_fetch=now-1) returns
     in < 2 s even when _sync_rpc_and_update_cache is blocked for 8 s.
     → result["stale"] is False (cache is fresh).

  B) get_live_treasury_metrics() with a STALE cache (last_fetch=0) returns
     in < 2 s even when _sync_rpc_and_update_cache is blocked for 8 s.
     → background thread fires, call site returns cached data with stale=True.
     (TEST_ENV override removed for this sub-test so the stale branch runs.)

  C) /api/x402/survival with the RPC blocked (get_survival_state sleeps 3 s
     simulating a 3-s hard timeout) responds in < 5 s.
     (The route catches all exceptions and returns 503 immediately.)

No real network calls are made.  CONWAY_DB_PATH is set by conftest.py to a
temp file, so no data/ is touched.
"""
import os
import time
import threading
from unittest.mock import patch

import pytest

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
HARD_LIMIT_TREASURY = 2.0  # seconds – treasury metrics must return under this
HARD_LIMIT_SURVIVAL = 5.0  # seconds – survival route must respond under this
RPC_SLEEP_SEC = 8.0        # simulated "stuck" RPC duration

# ---------------------------------------------------------------------------
# Shared sample cached payload (what a warm cache looks like)
# ---------------------------------------------------------------------------
_SAMPLE_CACHE_DATA = {
    "total_supply": 10_000_000_000,
    "circulating": 9_900_000_000,
    "burn_total": 100_000_000,
    "buyback_total": 513_827,
    "locks": {"escrow_a": 1_000_000},
    "rpc_synced": True,
    "fetched_at": time.time(),
}


# ---------------------------------------------------------------------------
# Helper: slow RPC stand-in
# ---------------------------------------------------------------------------
def _slow_rpc(*args, **kwargs):
    """Simulates an 8-second RPC call (network hang)."""
    time.sleep(RPC_SLEEP_SEC)
    raise TimeoutError("simulated RPC timeout after 8 s")


# ---------------------------------------------------------------------------
# Test A – FRESH cache: get_live_treasury_metrics must NOT block on RPC
# ---------------------------------------------------------------------------
def test_treasury_metrics_fresh_cache_does_not_block(monkeypatch):
    """With a fresh cache, the call returns cached data immediately (< 2 s)."""
    import agent_core.onchain_telemetry as tel

    # Reset global cache state
    tel._TELEMETRY_CACHE["data"] = dict(_SAMPLE_CACHE_DATA)
    tel._TELEMETRY_CACHE["last_fetch"] = time.time() - 1.0   # 1 s ago → NOT stale (ttl=45s)
    tel._TELEMETRY_CACHE["ttl_seconds"] = 45.0

    with patch.object(tel, "_sync_rpc_and_update_cache", side_effect=_slow_rpc):
        t0 = time.perf_counter()
        result = tel.get_live_treasury_metrics()
        elapsed = time.perf_counter() - t0

    assert elapsed < HARD_LIMIT_TREASURY, (
        f"FAIL: get_live_treasury_metrics took {elapsed:.3f}s with fresh cache "
        f"(limit={HARD_LIMIT_TREASURY}s)"
    )
    assert result.get("stale") is False, (
        f"FAIL: expected stale=False for fresh cache, got stale={result.get('stale')}"
    )
    assert result.get("total_supply") == _SAMPLE_CACHE_DATA["total_supply"], (
        "FAIL: returned data does not match the seeded cache"
    )


# ---------------------------------------------------------------------------
# Test B – STALE cache: get_live_treasury_metrics must fire bg thread, not block
# ---------------------------------------------------------------------------
def test_treasury_metrics_stale_cache_fires_bg_thread_not_blocking(monkeypatch):
    """With a stale cache and 8-s blocked RPC, the call returns in < 2 s.

    The background thread fires but the HTTP path is unblocked immediately.
    Result includes stale=True.
    """
    import agent_core.onchain_telemetry as tel

    # Seed stale cache (last_fetch=0 → definitely stale)
    tel._TELEMETRY_CACHE["data"] = dict(_SAMPLE_CACHE_DATA)
    tel._TELEMETRY_CACHE["last_fetch"] = 0.0
    tel._TELEMETRY_CACHE["ttl_seconds"] = 45.0
    tel._REFRESH_IN_PROGRESS = False   # reset so a new refresh can start

    bg_started = threading.Event()
    original_sync = None

    def _slow_rpc_tracking(*args, **kwargs):
        bg_started.set()
        time.sleep(RPC_SLEEP_SEC)
        raise TimeoutError("simulated RPC timeout after 8 s")

    # Temporarily remove TEST_ENV so the stale branch is not short-circuited
    original_test_env = os.environ.pop("TEST_ENV", None)
    try:
        with patch.object(tel, "_sync_rpc_and_update_cache", side_effect=_slow_rpc_tracking):
            t0 = time.perf_counter()
            result = tel.get_live_treasury_metrics()
            elapsed = time.perf_counter() - t0
    finally:
        if original_test_env is not None:
            os.environ["TEST_ENV"] = original_test_env

    assert elapsed < HARD_LIMIT_TREASURY, (
        f"FAIL: get_live_treasury_metrics took {elapsed:.3f}s with stale cache+8s RPC "
        f"(limit={HARD_LIMIT_TREASURY}s)"
    )
    assert result.get("stale") is True, (
        f"FAIL: expected stale=True for expired cache, got stale={result.get('stale')}"
    )
    assert result.get("total_supply") == _SAMPLE_CACHE_DATA["total_supply"], (
        "FAIL: returned data does not match the seeded stale cache"
    )
    # Background thread should have been kicked off
    assert bg_started.wait(timeout=2.0), (
        "FAIL: background thread did not start within 2 s after stale cache hit"
    )


# ---------------------------------------------------------------------------
# Test C – /api/x402/survival with blocked RPC responds within limit
# ---------------------------------------------------------------------------
def test_survival_route_responds_within_limit_when_rpc_blocked():
    """When get_survival_state sleeps 3 s (simulating a 3-s hard RPC timeout),
    the route handler must still finish within HARD_LIMIT_SURVIVAL seconds.

    The route is a plain sync function; we call it directly (no TestClient /
    anyio portal needed) and patch the survival import that lives inside the
    function body.
    """
    # The route imports get_survival_state lazily inside the function body:
    #   from agent_core.survival import get_survival_state
    # We patch it on the survival module so the lazy import picks up our mock.
    import agent_core.survival as _surv_mod

    _slow_called = threading.Event()

    def _mock_survival_slow():
        """Simulates a 3-s RPC hard timeout then returns an error-like state."""
        _slow_called.set()
        time.sleep(3.0)
        return {
            "tier": "UNKNOWN",
            "available_liquidity": 0.0,
            "runway": None,
            "liquidity_source": "unavailable",
            "emancipated": False,
            "reason": "simulated RPC timeout",
        }

    with patch.object(_surv_mod, "get_survival_state", side_effect=_mock_survival_slow):
        from api.routes_storefront_api import get_x402_survival

        t0 = time.perf_counter()
        result = get_x402_survival()
        elapsed = time.perf_counter() - t0

    assert elapsed < HARD_LIMIT_SURVIVAL, (
        f"FAIL: get_x402_survival() took {elapsed:.3f}s with 3-s blocked RPC "
        f"(limit={HARD_LIMIT_SURVIVAL}s)"
    )
    # Route catches all exceptions → result is either a dict or a JSONResponse
    # In both cases it must carry a 'tier' field
    if hasattr(result, "body"):
        import json as _json
        body = _json.loads(result.body)
        assert result.status_code in (200, 503), f"FAIL: unexpected status {result.status_code}"
    else:
        body = result
    assert "tier" in body, f"FAIL: response missing 'tier': {body}"
    assert _slow_called.is_set(), "FAIL: mock was never called – patch did not apply"

