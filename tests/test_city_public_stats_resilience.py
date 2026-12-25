"""Regression tests for Conway City /api/city/public-stats resilience and api.js GET cleanup."""

from __future__ import annotations

import asyncio
import sys
import time
import types
from pathlib import Path

import pytest

import api.routes_city as rc

REPO_ROOT = Path(__file__).resolve().parent.parent


def _step_coro(coro):
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise AssertionError("Coroutine yielded unexpectedly without resolving")


@pytest.fixture(autouse=True)
def _reset_public_stats_cache():
    rc._PUBLIC_STATS_CACHE["data"] = None
    rc._PUBLIC_STATS_CACHE["ts"] = 0.0
    yield
    rc._PUBLIC_STATS_CACHE["data"] = None
    rc._PUBLIC_STATS_CACHE["ts"] = 0.0


def test_public_stats_ttl_cache_prevents_repeated_collect(monkeypatch):
    calls = {"collect": 0, "fallback": 0}

    def fake_collect(use_cache=True):
        calls["collect"] += 1
        return {
            "node": {"synced": True, "height": 3819401, "target": 3819401, "sync_pct": 100.0},
            "mining": {"hashrate_hps": 120.5, "stratum_endpoint": "pool.conwayagent.net:3333"},
            "treasury": {
                "conway_sol_burned": 35525375,
                "jupiter_lock": {"total_locked_tokens": 11998217.10, "locks_count": 5},
            },
        }

    async def sync_to_thread(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    async def sync_wait_for(coro, timeout=None):
        return await coro

    fake_main = types.SimpleNamespace(_collect_p2pool_live_stats_sync=fake_collect)
    monkeypatch.setitem(sys.modules, "main", fake_main)
    monkeypatch.setattr(rc.asyncio, "to_thread", sync_to_thread)
    monkeypatch.setattr(rc.asyncio, "wait_for", sync_wait_for)
    monkeypatch.setattr(
        rc,
        "_fallback_public_stats_inputs",
        lambda: (calls.__setitem__("fallback", calls["fallback"] + 1) or {}, {}),
    )

    first = _step_coro(rc.get_city_public_stats())
    second = _step_coro(rc.get_city_public_stats())

    assert calls["collect"] == 1
    assert calls["fallback"] == 0
    assert first == second
    assert set(first.keys()) == {"status", "node", "mining", "supply"}
    assert first["status"] == "ONLINE"
    assert first["mining"]["hashrate_hps"] == 120.5
    text = repr(first)
    assert "127.0.0.1" not in text
    assert "hot_signer" not in text
    assert "usdc_balance" not in text


def test_public_stats_timeout_falls_back_off_loop(monkeypatch):
    events = {"off_loop": 0}

    def slow_collect(use_cache=True):
        return {"node": {"synced": True}}

    async def sync_to_thread(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    async def timeout_wait_for(coro, timeout=None):
        coro.close()
        raise asyncio.TimeoutError()

    fake_main = types.SimpleNamespace(_collect_p2pool_live_stats_sync=slow_collect)
    monkeypatch.setitem(sys.modules, "main", fake_main)
    monkeypatch.setattr(rc.asyncio, "to_thread", sync_to_thread)
    monkeypatch.setattr(rc.asyncio, "wait_for", timeout_wait_for)

    def _offline_snapshot(use_cache=True, max_stale_sec=120.0):
        return {
            "hashrate_hps": 0.0,
            "hashrate_verified": False,
            "overall_status": "OFFLINE",
            "local_monerod": {"synced": False, "height": 0, "target_height": 0, "sync_pct": 0.0},
            "live_workers": {"connected_count": 0},
            "vps_p2pool": {"status": "NOT_CONFIGURED", "host_configured": False},
        }

    monkeypatch.setattr("miner_onboarding.p2pool_telemetry.get_mining_state_snapshot", _offline_snapshot)

    async def fake_run_blocking(fn, *args, **kwargs):
        events["off_loop"] += 1
        return fn(*args, **kwargs)

    monkeypatch.setattr(rc, "_run_blocking_in_thread", fake_run_blocking)
    monkeypatch.setattr(
        rc,
        "build_city_state",
        lambda: {"metrics": {"p2pool_hashrate_hps": 45.0}},
    )
    monkeypatch.setattr(
        rc,
        "_live_supply_snapshot",
        lambda: {
            "conway_sol_burned": 35525375,
            "burned_pct": 3.55,
            "jupiter_locked_tokens": 11998217.1,
            "jupiter_locks_count": 5,
            "total_removed_from_circulation": 47523592.1,
        },
    )

    res = _step_coro(rc.get_city_public_stats())

    assert events["off_loop"] == 2  # _fallback_public_stats_inputs + get_mining_state_snapshot, ambos fora do loop
    assert set(res.keys()) == {"status", "node", "mining", "supply"}
    assert res["status"] == "ONLINE"
    assert res["mining"]["hashrate_hps"] == 45.0
    assert res["mining"]["p2pool_daemon_status"] == "ONLINE"


def test_public_stats_returns_stale_cache_when_collect_returns_none(monkeypatch):
    stale_payload = {
        "status": "ONLINE",
        "node": {"synced": True, "height": 3819400, "target": 3819400, "sync_pct": 100.0},
        "mining": {
            "pool": "Monero P2Pool Mini (rx/0)",
            "fee": "0.00%",
            "hashrate_hps": 88.0,
            "stratum_endpoint": "pool.conwayagent.net:3333",
            "p2pool_daemon_status": "ONLINE",
        },
        "supply": {
            "token_ca": rc.CONWAY_SOL_MINT,
            "conway_sol_burned": 35525375,
            "burned_pct": 3.55,
            "jupiter_locked_tokens": 11998217.1,
            "jupiter_locks_count": 5,
            "total_removed_from_circulation": 47523592.1,
            "self_updating": True,
        },
    }
    rc._PUBLIC_STATS_CACHE["data"] = stale_payload
    rc._PUBLIC_STATS_CACHE["ts"] = time.time() - (rc._PUBLIC_STATS_TTL_SEC + 10.0)

    async def sync_to_thread(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    async def sync_wait_for(coro, timeout=None):
        return await coro

    fake_main = types.SimpleNamespace(_collect_p2pool_live_stats_sync=lambda use_cache=True: None)
    monkeypatch.setitem(sys.modules, "main", fake_main)
    monkeypatch.setattr(rc.asyncio, "to_thread", sync_to_thread)
    monkeypatch.setattr(rc.asyncio, "wait_for", sync_wait_for)

    def fail_fallback():
        raise AssertionError("fallback should not run when stale cache exists")

    monkeypatch.setattr(rc, "_fallback_public_stats_inputs", fail_fallback)

    res = _step_coro(rc.get_city_public_stats())
    assert res == stale_payload


def test_city_api_js_cleans_inflight_gets_without_finally_rejection():
    api_js = (REPO_ROOT / "frontend" / "city" / "api.js").read_text(encoding="utf-8")
    assert "run.finally(" not in api_js
    assert "run.then(\n      () => _inflightGets.delete(url),\n      () => _inflightGets.delete(url)\n    );" in api_js
