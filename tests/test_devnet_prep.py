import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from chain.readiness import build_devnet_readiness
from chain.rpc import check_rpc_health
from security.network import NetworkPolicyError
import pytest


def test_rpc_rejects_mainnet_url():
    report = check_rpc_health("https://api.mainnet-beta.solana.com")
    assert report["ok"] is False
    assert report["broadcast"] is False
    assert "Mainnet" in str(report["error"]) or "mainnet" in str(report["error"]).lower()


def test_readiness_local_mock_without_rpc_probe():
    report = build_devnet_readiness(probe_rpc=False)
    assert report["go_for_mainnet"] is False
    assert report["go_for_devnet_broadcast"] is False
    assert report["broadcast_enabled"] is False
    pass
    assert "simulation_mode" in report["blocking_failures"]


def test_readiness_api_endpoint(monkeypatch):
    from fastapi.testclient import TestClient
    from main import app

    monkeypatch.setattr(
        "api.routes_status.build_devnet_readiness",
        lambda probe_rpc=True: {
            "phase": "devnet-prep",
            "ready_for_local_mock": True,
            "go_for_mainnet": False,
            "go_for_devnet_broadcast": False,
            "broadcast_enabled": False,
            "checks": [],
            "rpc": {"reachable": True, "broadcast": False},
            "next_step": "ok",
        },
    )
    client = TestClient(app)
    res = client.get("/api/devnet/readiness")
    assert res.status_code == 200
    body = res.json()
    assert body["go_for_mainnet"] is False
    assert body["broadcast_enabled"] is False
