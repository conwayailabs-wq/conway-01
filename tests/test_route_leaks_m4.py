"""M4 (audit 2026-10-13): internal exception text leaked to unauthenticated
callers, and GET routes with side effects (external fetch + memory write) ran
without the operator token. Hermetic: TestClient, stubbed internals."""
import pytest
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)
SECRET = "C:/Users/op/.secrets/kms.key: permission denied"


def test_db_health_does_not_leak_exception_text(monkeypatch):
    import database

    def _boom():
        raise RuntimeError(SECRET)
    monkeypatch.setattr(database, "get_db", _boom)
    r = client.get("/api/health/db")
    assert r.status_code == 503
    assert SECRET not in r.text and "permission" not in r.text


def test_wallet_capability_does_not_leak_exception_text(monkeypatch):
    import finance

    def _boom():
        raise RuntimeError(SECRET)
    monkeypatch.setattr(finance, "get_finance_adapter", _boom)
    r = client.get("/api/wallet/capability")
    assert r.status_code == 503
    assert SECRET not in r.text and "permission" not in r.text


@pytest.mark.parametrize("path", ["/api/ecosystem/force", "/api/ecosystem/snapshot"],
                         ids=["force", "snapshot"])
def test_ecosystem_side_effect_routes_need_operator(monkeypatch, path):
    import economic_core.solana_ecosystem as eco
    ran = []
    monkeypatch.setattr(eco, "run_ecosystem_safe", lambda *a, **k: ran.append(1) or {"ok": True})
    monkeypatch.setattr(eco, "collect_ecosystem_snapshot", lambda *a, **k: ran.append(1) or {})
    monkeypatch.setattr(eco, "store_ecosystem_observation", lambda *a, **k: {})
    assert client.get(path).status_code == 401
    assert ran == []
    ok = client.get(path, headers={"X-Operator-Token": "test-operator-token"})
    assert ok.status_code == 200 and ran


def test_wallet_capability_does_not_leak_rpc_error(monkeypatch):
    """Reality-check fix: the RPC branch returned str(e) to an unauthenticated
    caller; httpx errors carry the RPC URL, i.e. the provider api-key."""
    import finance
    import api.routes_status as rs
    probe = "https://rpc.example/?api-key=FAKE_PROBE_KEY_123"  # secret-scan: allow (fake probe)

    class _Km:
        def get_public_key(self):
            return "11111111111111111111111111111111"

    class _Adapter:
        key_manager = _Km()

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get_account_info(self, *a, **k):
            raise RuntimeError("connect failed for " + probe)

    monkeypatch.setattr(finance, "get_finance_adapter", lambda: _Adapter())
    monkeypatch.setattr(rs, "AsyncClient", _Client)
    r = client.get("/api/wallet/capability")
    assert r.status_code == 503
    assert "FAKE_PROBE_KEY_123" not in r.text and "api-key" not in r.text
