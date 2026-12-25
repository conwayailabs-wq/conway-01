"""
tests/test_onchain_telemetry_autosync.py
========================================
Unit tests verifying autonomous on-chain detection & KV persistence of:
  1. Every new Token-2022 Burn (live supply drop from 1B);
  2. Every new Jupiter Lock v2 escrow discovered automatically via getProgramAccounts.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import os

import pytest

import agent_core.onchain_telemetry as ot
import api.routes_city as rc
import database


@pytest.fixture()
def isolated_kv_db(tmp_path, monkeypatch):
    db_file = str(tmp_path / "telemetry_test.db")
    with sqlite3.connect(db_file) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS autonomy_kv (key TEXT PRIMARY KEY, value TEXT)")
        conn.commit()

    def _kv_get(key: str):
        with sqlite3.connect(db_file) as c:
            row = c.execute("SELECT value FROM autonomy_kv WHERE key = ?", (key,)).fetchone()
            return row[0] if row else None

    def _kv_set(key: str, value: str):
        with sqlite3.connect(db_file) as c:
            c.execute("INSERT OR REPLACE INTO autonomy_kv (key, value) VALUES (?, ?)", (key, str(value)))
            c.commit()

    monkeypatch.setattr(database, "autonomy_kv_get", _kv_get)
    monkeypatch.setattr(database, "autonomy_kv_set", _kv_set)
    ot._TELEMETRY_CACHE["data"] = None
    ot._TELEMETRY_CACHE["last_fetch"] = 0.0
    return db_file, _kv_get, _kv_set


def test_autosync_detects_new_burn_and_new_lock_automatically(isolated_kv_db, monkeypatch):
    _, kv_get, _ = isolated_kv_db

    # Simulate a NEW burn (total burned jumps to 40,000,000) and a 6th Jupiter Lock escrow (total locked = 15,500,000.5)
    monkeypatch.setattr(ot, "fetch_token_supply_from_rpc", lambda rpc_url, timeout=3.0: 960_000_000.0)
    monkeypatch.setattr(
        ot,
        "fetch_jupiter_locks_from_rpc",
        lambda rpc_url, timeout=4.5: {
            "total_locked_tokens": 15_500_000.5,
            "locks_count": 6,
            "locks": [
                {"label": f"Lock #{i}", "escrow": f"Escrow{i}" * 6, "locked_tokens": 2_583_333.416, "status": "LOCKED"}
                for i in range(1, 7)
            ],
        },
    )

    res = ot.get_live_treasury_metrics(force_refresh=True)
    assert res["rpc_synced"] is True
    assert res["self_updating"] is True
    assert res["conway_sol_burned"] == 40_000_000
    assert res["burned_pct"] == 4.0
    assert res["jupiter_locked_tokens"] == pytest.approx(15_500_000.5)
    assert res["jupiter_locks_count"] == 6
    assert res["jupiter_lock"]["locks_count"] == 6
    assert res["total_removed_from_circulation"] == pytest.approx(55_500_000.5)
    assert res["removed_pct"] == 5.55

    # Verify automatic persistence into autonomy_kv
    assert float(kv_get("telemetry_total_burned")) == pytest.approx(40_000_000.0)
    assert float(kv_get("telemetry_jupiter_locked")) == pytest.approx(15_500_000.5)
    persisted_locks = json.loads(kv_get("telemetry_jupiter_locks_json"))
    assert len(persisted_locks) == 6


def test_autosync_graceful_kv_and_baseline_fallback(isolated_kv_db, monkeypatch):
    _, _, kv_set = isolated_kv_db
    monkeypatch.setenv("TEST_ENV", "true")

    # 1. With empty KV and TEST_ENV=true -> uses verified 6-escrow baseline (~13.524M locked + 35.531M burned)
    res_base = ot.get_live_treasury_metrics(force_refresh=False)
    assert res_base["conway_sol_burned"] == int(ot.VERIFIED_BASELINE_BURN)
    assert res_base["jupiter_locks_count"] == 6
    assert res_base["jupiter_locked_tokens"] == pytest.approx(13_523_775.210112)

    # 2. If RPC later drops offline, persisted KV state keeps last observed higher burn & lock intact
    kv_set("telemetry_total_burned", "38250000.0")
    kv_set("telemetry_jupiter_locked", "14250000.25")
    kv_set("telemetry_jupiter_locks_json", json.dumps([{"label": "Lock #1", "locked_tokens": 14250000.25}] * 7))
    ot._TELEMETRY_CACHE["data"] = None
    ot._TELEMETRY_CACHE["last_fetch"] = 0.0
    res_kv = ot.get_live_treasury_metrics(force_refresh=False)
    assert res_kv["conway_sol_burned"] == 38_250_000
    assert res_kv["jupiter_locked_tokens"] == pytest.approx(14_250_000.25)
    assert res_kv["jupiter_locks_count"] == 7


def test_city_and_x402_reflect_live_autosynced_telemetry(isolated_kv_db, monkeypatch):
    monkeypatch.setattr(ot, "fetch_token_supply_from_rpc", lambda rpc_url, timeout=3.0: 963_000_000.0)
    monkeypatch.setattr(
        ot,
        "fetch_jupiter_locks_from_rpc",
        lambda rpc_url, timeout=4.5: {
            "total_locked_tokens": 12_888_000.0,
            "locks_count": 6,
            "locks": [{"label": "Lock #1", "escrow": "EscrowLive1", "locked_tokens": 12_888_000.0, "status": "LOCKED"}] * 6,
        },
    )
    ot.get_live_treasury_metrics(force_refresh=True)

    sup = rc._live_supply_snapshot()
    assert sup["conway_sol_burned"] == 37_000_000
    assert sup["jupiter_locked_tokens"] == pytest.approx(12_888_000.0)
    assert sup["jupiter_locks_count"] == 6


def test_get_live_treasury_metrics_never_blocks_http_on_slow_rpc(isolated_kv_db, monkeypatch):
    import time

    monkeypatch.delenv("TEST_ENV", raising=False)

    def _slow_rpc(*_args, **_kwargs):
        time.sleep(2.5)
        return 962_000_000.0

    def _slow_locks(*_args, **_kwargs):
        time.sleep(2.5)
        return {
            "total_locked_tokens": 13_000_000.0,
            "locks_count": 6,
            "locks": [{"label": "Lock #1", "escrow": "EscrowSlow", "locked_tokens": 13_000_000.0, "status": "LOCKED"}],
        }

    monkeypatch.setattr(ot, "fetch_token_supply_from_rpc", _slow_rpc)
    monkeypatch.setattr(ot, "fetch_jupiter_locks_from_rpc", _slow_locks)

    t0 = time.perf_counter()
    res = ot.get_live_treasury_metrics(force_refresh=False)
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.25, f"Non-blocking call stalled for {elapsed:.3f}s"
    assert res["conway_sol_burned"] >= 35_525_374
    assert res["jupiter_locks_count"] >= 5

