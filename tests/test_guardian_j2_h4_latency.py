"""
J2 / H4 Latency guardrail tests.

Proves that:
  J2A) _sync_rpc_and_update_cache() with ALL RPCs blocked for 8 s honours the
       3-second parallel deadline and returns in < 3.5 s.
       The resulting metrics must carry data_quality="unavailable" (cold cache,
       rpc_synced=False) — never a stale hard-coded number presented as live.

  J2B) get_live_treasury_metrics() with an empty cache (last_fetch=0) + RPC
       blocked returns in < 3.5 s and sets data_quality="unavailable".

  J2C) /api/x402/survival with get_survival_state() blocked for 8 s responds
       in < 2 s (the route catches all exceptions immediately).

  J2D) deploy_safe.ps1 source contains the DEPLOY_SUSPEITO + exit 3 guard.

No real network calls are made.  CONWAY_DB_PATH points to a temp file
(set by conftest.py), so data/conway_agent.db is never opened.
"""
import os
import time
import threading
from unittest.mock import patch

import pytest

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
PARALLEL_DEADLINE_S    = 3.0   # _PARALLEL_DEADLINE_S in onchain_telemetry.py
HARD_LIMIT_SYNC        = 3.5   # _sync_rpc_and_update_cache must finish within this
HARD_LIMIT_METRICS     = 3.5   # get_live_treasury_metrics must finish within this
HARD_LIMIT_SURVIVAL    = 2.0   # /api/x402/survival must finish within this
RPC_SLEEP_SEC          = 8.0   # simulated "stuck" RPC duration


# ---------------------------------------------------------------------------
# Helper: slow RPC that hangs for 8 s
# ---------------------------------------------------------------------------
def _slow_supply(*args, **kwargs) -> None:
    """Simulates an 8-second RPC hang then raises TimeoutError."""
    time.sleep(RPC_SLEEP_SEC)
    raise TimeoutError("simulated supply RPC timeout after 8 s")


def _slow_locks(*args, **kwargs) -> None:
    """Simulates an 8-second RPC hang then raises TimeoutError."""
    time.sleep(RPC_SLEEP_SEC)
    raise TimeoutError("simulated locks RPC timeout after 8 s")


# ---------------------------------------------------------------------------
# J2A — _sync_rpc_and_update_cache respects 3s parallel deadline
# ---------------------------------------------------------------------------
def test_sync_rpc_respects_parallel_deadline():
    """With all RPCs blocked for 8 s, _sync_rpc_and_update_cache must return
    in < 3.5 s and produce a result with rpc_synced=False."""
    import agent_core.onchain_telemetry as tel

    # Cold cache
    tel._TELEMETRY_CACHE["data"] = None
    tel._TELEMETRY_CACHE["last_fetch"] = 0.0

    with patch("agent_core.onchain_telemetry.fetch_token_supply_from_rpc",
               side_effect=_slow_supply), \
         patch("agent_core.onchain_telemetry.fetch_jupiter_locks_from_rpc",
               side_effect=_slow_locks):

        t0 = time.perf_counter()
        result = tel._sync_rpc_and_update_cache()
        elapsed = time.perf_counter() - t0

    assert elapsed < HARD_LIMIT_SYNC, (
        f"FAIL J2A: _sync_rpc_and_update_cache took {elapsed:.3f}s with blocked RPCs "
        f"(limit={HARD_LIMIT_SYNC}s). Parallel deadline not enforced."
    )
    assert isinstance(result, dict), "FAIL J2A: result must be a dict"
    assert result.get("rpc_synced") is False, (
        f"FAIL J2A: expected rpc_synced=False when RPC is blocked, got {result.get('rpc_synced')}"
    )


# ---------------------------------------------------------------------------
# J2B — get_live_treasury_metrics cold cache + blocked RPC
# ---------------------------------------------------------------------------
def test_treasury_metrics_cold_cache_blocked_rpc():
    """Cold cache + 8-s blocked RPC: get_live_treasury_metrics must return
    in < 3.5 s with data_quality='unavailable' (never a stale live number)."""
    import agent_core.onchain_telemetry as tel

    # Completely cold cache
    tel._TELEMETRY_CACHE["data"] = None
    tel._TELEMETRY_CACHE["last_fetch"] = 0.0
    tel._TELEMETRY_CACHE["ttl_seconds"] = 45.0
    tel._REFRESH_IN_PROGRESS = False

    with patch("agent_core.onchain_telemetry.fetch_token_supply_from_rpc",
               side_effect=_slow_supply), \
         patch("agent_core.onchain_telemetry.fetch_jupiter_locks_from_rpc",
               side_effect=_slow_locks):

        t0 = time.perf_counter()
        result = tel.get_live_treasury_metrics()
        elapsed = time.perf_counter() - t0

    assert elapsed < HARD_LIMIT_METRICS, (
        f"FAIL J2B: get_live_treasury_metrics took {elapsed:.3f}s with cold cache + 8s blocked RPC "
        f"(limit={HARD_LIMIT_METRICS}s)."
    )
    assert isinstance(result, dict), "FAIL J2B: result must be a dict"

    dq = result.get("data_quality")
    assert dq == "unavailable", (
        f"FAIL J2B: data_quality must be 'unavailable' on cold cache with blocked RPC, got {dq!r}. "
        "Stale hard-coded numbers must NOT be surfaced as live."
    )
    assert result.get("stale") is True, (
        f"FAIL J2B: expected stale=True, got {result.get('stale')}"
    )


# ---------------------------------------------------------------------------
# J2C — /api/x402/survival with 8-s blocked get_survival_state → < 2 s
# ---------------------------------------------------------------------------
def test_survival_route_blocked_rpc_responds_fast():
    """When get_survival_state blocks for 8 s the route must respond in < 2 s.
    The route catches all exceptions and returns immediately with a 503-like payload."""
    import agent_core.survival as _surv_mod

    _called = threading.Event()

    def _slow_survival():
        _called.set()
        time.sleep(RPC_SLEEP_SEC)
        raise TimeoutError("simulated survival RPC timeout after 8 s")

    with patch.object(_surv_mod, "get_survival_state", side_effect=_slow_survival):
        from api.routes_storefront_api import get_x402_survival

        t0 = time.perf_counter()
        result = get_x402_survival()
        elapsed = time.perf_counter() - t0

    assert elapsed < HARD_LIMIT_SURVIVAL, (
        f"FAIL J2C: get_x402_survival() took {elapsed:.3f}s with 8s blocked RPC "
        f"(limit={HARD_LIMIT_SURVIVAL}s). Route must not block on RPC errors."
    )
    assert _called.is_set(), "FAIL J2C: mock was never invoked — patch did not apply"

    # Result must be a JSONResponse (503) or dict — both must carry 'tier'
    if hasattr(result, "body"):
        import json as _json
        body = _json.loads(result.body)
        assert result.status_code in (200, 503), (
            f"FAIL J2C: unexpected HTTP status {result.status_code}"
        )
    else:
        body = result

    assert "tier" in body, f"FAIL J2C: response missing 'tier': {body}"


# ---------------------------------------------------------------------------
# J2D — deploy_safe.ps1 contains DEPLOY_SUSPEITO + exit 3 guard
# ---------------------------------------------------------------------------
def test_deploy_safe_has_deploy_suspeito_exit_3():
    """deploy_safe.ps1 must abort with exit 3 when /api/stats is slow
    (J2 requirement 3: DEPLOY_SUSPEITO + rollback printed + non-zero exit)."""
    import pathlib

    deploy_ps1 = (
        pathlib.Path(__file__).parent.parent / "scripts" / "deploy_safe.ps1"
    )
    assert deploy_ps1.exists(), f"FAIL J2D: scripts/deploy_safe.ps1 not found at {deploy_ps1}"

    src = deploy_ps1.read_text(encoding="utf-8", errors="replace")
    # Strip block comments (PowerShell <# ... #>)
    import re
    src_stripped = re.sub(r"<#.*?#>", "", src, flags=re.DOTALL)

    assert "DEPLOY_SUSPEITO" in src_stripped, (
        "FAIL J2D: 'DEPLOY_SUSPEITO' not found in deploy_safe.ps1 (outside block comments)"
    )
    assert "exit 3" in src_stripped, (
        "FAIL J2D: 'exit 3' not found in deploy_safe.ps1 — non-zero exit on slow /api/stats required"
    )
    assert "AutoRollback" in src_stripped, (
        "FAIL J2D: '-AutoRollback' flag / rollback block missing from deploy_safe.ps1"
    )

