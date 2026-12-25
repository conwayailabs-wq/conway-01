"""M2 (audit 2026-10-13): /api/rpc/health, /api/network/status and the audit
log (readable via /api/logs) echoed SOLANA_RPC_URL verbatim. Provider URLs
carry the API key in the query (Helius `?api-key=`) or the path (QuickNode
`/<token>/`), so the key leaked to any caller. Only scheme://host[:port] may
leave the process. Hermetic: temp DB, RPC probe stubbed, no network."""
import json

import pytest
from fastapi.testclient import TestClient

import database
from config import config
from security.network import redact_rpc_url

SECRET = "sekr3t-k3y-0000"
URLS = [
    f"https://mainnet.helius-rpc.com/?api-key={SECRET}",
    f"https://example.solana-mainnet.quiknode.pro/{SECRET}/",
    f"https://api.devnet.solana.com/#{SECRET}",
]


@pytest.mark.parametrize("url", URLS)
def test_redact_keeps_only_origin(url):
    out = redact_rpc_url(url)
    assert SECRET not in out
    assert out.startswith("https://") and "/" not in out[len("https://"):]


def test_redact_handles_garbage():
    assert redact_rpc_url("") == ""
    assert SECRET not in redact_rpc_url(f"not a url {SECRET}")
    assert redact_rpc_url("http://127.0.0.1:8899") == "http://127.0.0.1:8899"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "m2.db"))
    database.init_db()
    import api.routes_status as rs
    monkeypatch.setattr(rs, "check_rpc_health",
                        lambda url, **_k: {"ok": True, "reachable": True, "rpc_url": url, "mode": "stub"})
    from main import app
    return TestClient(app)


@pytest.mark.parametrize("url", URLS[:2])
def test_routes_and_audit_log_do_not_leak_key(client, monkeypatch, url):
    monkeypatch.setattr(config, "SOLANA_RPC_URL", url)
    headers = {"X-Operator-Token": config.OPERATOR_TOKEN or ""}
    for path in ("/api/rpc/health", "/api/network/status"):
        res = client.get(path, headers=headers)
        assert res.status_code == 200, (path, res.text)
        assert SECRET not in res.text, path
    with database.get_db() as c:
        rows = c.execute("SELECT * FROM audit_logs").fetchall()
    assert SECRET not in json.dumps([dict(r) for r in rows], default=str)


def test_network_policy_errors_never_carry_the_rpc_key():
    # Review 2026-10-13: the route redacted rpc_url but returned `error` verbatim.
    from chain.rpc import check_rpc_health
    from security.network import NetworkPolicyError, assert_network_allowed, assert_readonly_rpc_allowed
    out = check_rpc_health("https://devnet.unlisted-rpc.example/?api-key=FAKEKEY123")
    assert out["ok"] is False and "fakekey123" not in str(out).lower()
    for call in (lambda: assert_readonly_rpc_allowed("https://x.example/?api-key=FAKEKEY123"),
                 lambda: assert_network_allowed("devnet", "https://x.example/?api-key=FAKEKEY123", False)):
        try:
            call()
        except NetworkPolicyError as exc:
            assert "fakekey123" not in str(exc).lower()
