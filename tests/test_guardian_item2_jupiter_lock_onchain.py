"""Item 2 verification: Jupiter Lock telemetry comes dynamically from on-chain RPC."""
from __future__ import annotations

import json

import agent_core.onchain_telemetry as ot


def test_jupiter_locks_single_source_from_onchain_rpc(monkeypatch, tmp_path):
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "item2_locks.db"))
    from database import init_db
    init_db()

    ot._TELEMETRY_CACHE["data"] = None
    ot._TELEMETRY_CACHE["last_fetch"] = 0.0
    monkeypatch.setattr(ot, "fetch_token_supply_from_rpc", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        ot,
        "fetch_jupiter_locks_from_rpc",
        lambda *_a, **_kw: {
            "total_locked_tokens": 12_345_678.901234,
            "locks_count": 6,
            "locks": [
                {"label": "Lock #1", "escrow": "BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR", "locked_tokens": 12_345_678.901234, "status": "LOCKED"}
            ] * 6,
        },
    )

    metrics = ot.get_live_treasury_metrics(force_refresh=True)
    assert metrics["lock_source"] == "rpc_live"
    assert metrics["jupiter_locked_tokens"] == 12_345_678.901234
    assert metrics["jupiter_locks_count"] == 6

    import main as app_main
    import api.routes_x402 as rx
    app_main._STATS_CACHE["data"] = None
    app_main._STATS_CACHE["ts"] = 0.0
    stats = app_main._collect_p2pool_live_stats_sync(use_cache=False)
    specs = json.loads(bytes(rx.get_protocol_specs().body).decode("utf-8"))

    jup = stats["treasury"]["jupiter_lock"]
    assert jup["total_locked_tokens"] == 12_345_678.901234
    assert jup["locks_count"] == 6
    assert jup["lock_source"] == "rpc_live"
    assert specs["solana"]["jupiter_locked_tokens"] == 12_345_678.901234
    assert specs["solana"]["jupiter_locks_count"] == 6
    assert specs["solana"]["lock_source"] == "rpc_live"


def test_main_stats_never_invents_stale_2_lock_fallback_on_error(monkeypatch):
    import main as app_main

    app_main._STATS_CACHE["data"] = None
    app_main._STATS_CACHE["ts"] = 0.0
    monkeypatch.setattr(ot, "get_live_treasury_metrics", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("down")))

    stats = app_main._collect_p2pool_live_stats_sync(use_cache=False)
    jup = stats["treasury"]["jupiter_lock"]
    assert jup["status"] == "UNAVAILABLE"
    assert jup["lock_source"] == "unavailable"
    assert jup["total_locked_tokens"] is None
    assert jup["locks_count"] is None

