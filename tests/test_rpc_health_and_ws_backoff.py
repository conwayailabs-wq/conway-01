"""Tests for Multi-RPC latency/429 histogram (/api/rpc/health) and City WebSocket backoff."""
from __future__ import annotations

import pathlib

from agent_core import onchain_telemetry as ot
from api import routes_status


def test_multi_rpc_ordering_prefers_fastest_and_demotes_429(monkeypatch):
    monkeypatch.setattr(ot, "_RPC_METRICS", {})
    slow = "https://rpc.ankr.com/solana"
    fast = "https://solana-mainnet.rpc.extrnode.com"
    throttled = "https://api.mainnet-beta.solana.com?api-key=secret123"

    ot._record_rpc_outcome(slow, 420.0, ok=True)
    ot._record_rpc_outcome(fast, 55.0, ok=True)
    ot._record_rpc_outcome(throttled, 30.0, ok=False, is_429=True)

    ordered = ot.get_ordered_rpc_endpoints(throttled)
    assert ordered[0] == fast
    assert ordered[1] == slow
    assert ordered[-1] == throttled

    hist = ot.get_rpc_telemetry_histogram()
    assert len(hist) == 3
    # Ensure secret query params are redacted in public histogram
    assert all("secret123" not in item["rpc_url"] for item in hist)
    throttled_entry = [item for item in hist if item["errors_429"] == 1][0]
    assert throttled_entry["last_status"] == "RATE_LIMITED_429"


def test_rpc_health_endpoint_exposes_latency_and_histogram(monkeypatch):
    monkeypatch.setattr(ot, "_RPC_METRICS", {})
    ot._record_rpc_outcome("https://api.mainnet-beta.solana.com", 85.0, ok=True)
    monkeypatch.setattr(
        routes_status,
        "check_rpc_health",
        lambda url: {"ok": True, "reachable": True, "rpc_url": url, "mode": "read-only-probe"},
    )
    monkeypatch.setattr(routes_status, "log_audit", lambda *a, **kw: None)

    res = routes_status.rpc_health()
    assert res["ok"] is True
    assert isinstance(res["probe_latency_ms"], float)
    assert res["probe_latency_ms"] >= 0.0
    assert isinstance(res["multi_rpc_histogram"], list)
    assert len(res["multi_rpc_histogram"]) == 1


def test_city_websocket_implements_jittered_backoff_and_state_hash():
    ws_js = (pathlib.Path(__file__).resolve().parent.parent / "frontend" / "city" / "websocket.js").read_text(
        encoding="utf-8"
    )
    assert "nextBackoffDelayMs" in ws_js
    assert "30000" in ws_js
    assert "lastStateHash" in ws_js
    assert "state_delta" in ws_js

