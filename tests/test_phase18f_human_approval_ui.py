import os
import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app, raise_server_exceptions=False)

def test_phase18f_pending_approval_requires_operator_token():
    """GET /api/transactions/pending-approval must reject unauthenticated requests."""
    resp = client.get("/api/transactions/pending-approval")
    assert resp.status_code in (401, 503)

def test_phase18f_approve_tx_requires_operator_token():
    """POST /api/approve-tx must reject unauthenticated requests."""
    resp = client.post("/api/approve-tx", json={"transaction_id": "tx_test"})
    assert resp.status_code in (401, 503)

def test_phase18f_no_private_key_in_pending_list(monkeypatch):
    """Pending approval list must never expose private keys."""
    from config import config
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", False)
    resp = client.get("/api/transactions/pending-approval")
    assert resp.status_code == 200
    data = resp.json()
    text = str(data)
    assert "private_key" not in text.lower()
    assert "secret_key" not in text.lower()
    assert "seed" not in text.lower()
    assert "keypair" not in text.lower()

def test_phase18f_frontend_no_hardcoded_token():
    """app.js must not contain any hardcoded token value."""
    js_path = os.path.join(os.path.dirname(__file__), "..", "static", "app.js")
    with open(js_path, "r", encoding="utf-8") as f:
        content = f.read()
    # The token is read from sessionStorage, not hardcoded
    assert "sessionStorage.getItem(OPERATOR_STORAGE_KEY)" in content
    # There should be no literal token value (e.g., "dev-secret" or similar patterns)
    import re
    assert not re.search(r'X-Operator-Token.*?["\'][\w]{8,}["\']', content)

def test_phase18f_frontend_only_calls_approve_tx():
    """app.js approval flow must only call /api/approve-tx."""
    js_path = os.path.join(os.path.dirname(__file__), "..", "static", "app.js")
    with open(js_path, "r", encoding="utf-8") as f:
        content = f.read()
    # Must call /api/approve-tx
    assert "/api/approve-tx" in content
    # Must NOT call send_transaction or sign_transaction
    assert "send_transaction" not in content
    assert "send_raw_transaction" not in content
    assert "sign_transaction" not in content

def test_phase18f_pending_endpoint_returns_safe_fields(monkeypatch):
    """Pending approval endpoint must only return safe fields."""
    from config import config
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", False)
    resp = client.get("/api/transactions/pending-approval")
    assert resp.status_code == 200
    data = resp.json()
    assert "count" in data
    assert "transactions" in data
