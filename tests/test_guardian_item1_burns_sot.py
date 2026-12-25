"""Item 1 verification: on-chain burns use agent_core.onchain_telemetry as single source of truth."""
from __future__ import annotations

import agent_core.onchain_telemetry as ot


def test_burns_single_source_from_onchain_rpc(monkeypatch, tmp_path):
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "item1_burns.db"))
    from database import init_db
    init_db()

    ot._TELEMETRY_CACHE["data"] = None
    ot._TELEMETRY_CACHE["last_fetch"] = 0.0
    monkeypatch.setattr(ot, "fetch_token_supply_from_rpc", lambda *_a, **_kw: 964_469_005.668190)
    monkeypatch.setattr(ot, "fetch_jupiter_locks_from_rpc", lambda *_a, **_kw: None)

    metrics = ot.get_live_treasury_metrics(force_refresh=True)
    assert metrics["burn_source"] == "rpc_live"
    assert metrics["conway_sol_burned"] == 35_530_994
    assert metrics["total_supply_burned"] == 35_530_994.33

    import json
    import main as app_main
    import api.routes_x402 as rx
    app_main._STATS_CACHE["data"] = None
    app_main._STATS_CACHE["ts"] = 0.0
    stats = app_main._collect_p2pool_live_stats_sync(use_cache=False)
    specs_resp = rx.get_protocol_specs()
    specs = json.loads(bytes(specs_resp.body).decode("utf-8"))

    assert stats["treasury"]["conway_sol_burned"] == 35_530_994
    assert stats["treasury"]["burn_source"] == "rpc_live"
    assert specs["solana"]["permanently_burned_tokens"] == 35_530_994


def test_main_stats_never_invents_burn_number_when_telemetry_fails(monkeypatch):
    import main as app_main

    app_main._STATS_CACHE["data"] = None
    app_main._STATS_CACHE["ts"] = 0.0

    def _boom(*_a, **_kw):
        raise RuntimeError("telemetry down")

    monkeypatch.setattr(ot, "get_live_treasury_metrics", _boom)
    stats = app_main._collect_p2pool_live_stats_sync(use_cache=False)
    assert stats["treasury"]["conway_sol_burned"] is None
    assert stats["treasury"]["total_supply_burned"] is None
    assert stats["treasury"]["burn_source"] == "unavailable"


def test_notify_onchain_burn_uses_live_burn_total(monkeypatch):
    import agent_core.notifier as notifier

    ot._TELEMETRY_CACHE["data"] = {"conway_sol_burned": 35_530_994}
    ot._TELEMETRY_CACHE["last_fetch"] = 9999999999.0
    captured = {}

    def _fake_dispatch(category, title, message, level="INFO", force=False):
        captured["message"] = message
        return {"dispatched": True}

    monkeypatch.setattr(notifier, "dispatch_proactive_alert", _fake_dispatch)
    notifier.notify_onchain_burn(1000.0, "sig_test_123", usd_est=1.0)
    assert "35,530,994+ tokens" in captured["message"]
    assert "35,515,177" not in captured["message"]

