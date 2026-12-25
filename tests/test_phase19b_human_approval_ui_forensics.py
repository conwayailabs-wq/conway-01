import os
import pytest
from fastapi.testclient import TestClient
from main import app
from database import get_db

client = TestClient(app, raise_server_exceptions=False)

def test_phase19b_frontend_no_automatic_approval():
    """Frontend must not contain polling or automatic approval scripts."""
    js_path = os.path.join(os.path.dirname(__file__), "..", "static", "app.js")
    with open(js_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    # Must have the confirmApprove function
    assert "async function confirmApprove()" in content
    # Should not have automatic calls to it in intervals or timeouts
    assert "setInterval(confirmApprove" not in content.replace(" ", "")
    assert "setTimeout(confirmApprove" not in content.replace(" ", "")

def test_phase19b_frontend_solana_only():
    """Frontend must only reference Solana and related terms, no EVM."""
    js_path = os.path.join(os.path.dirname(__file__), "..", "static", "app.js")
    with open(js_path, "r", encoding="utf-8") as f:
        content = f.read()
        
    content_lower = content.lower()
    assert "ethereum" not in content_lower
    assert "metamask" not in content_lower
    assert "evm" not in content_lower

def test_phase19b_frontend_security_no_keys():
    """Frontend must not expose or contain private keys, seeds, or direct signing."""
    js_path = os.path.join(os.path.dirname(__file__), "..", "static", "app.js")
    with open(js_path, "r", encoding="utf-8") as f:
        content = f.read()
        
    assert "private_key" not in content.lower()
    
    # We allow "virtual_seed" as it's an economic metric, but no other "seed"
    content_no_virtual = content.lower().replace("virtual_seed", "").replace("dashvirtualseed", "")
    assert "seed" not in content_no_virtual
    
    assert "sign_transaction" not in content.lower()
    assert "send_transaction" not in content.lower()

def test_phase19b_approve_missing_token_blocked():
    """Approve endpoint must block requests without X-Operator-Token."""
    resp = client.post("/api/approve-tx", json={"transaction_id": "tx_mock"})
    assert resp.status_code in (401, 403, 503)

def test_phase19b_approve_invalid_token_blocked():
    """Approve endpoint must block requests with an invalid X-Operator-Token."""
    resp = client.post("/api/approve-tx", json={"transaction_id": "tx_mock"}, headers={"X-Operator-Token": "invalid_token"})
    assert resp.status_code in (401, 403, 503)

def test_phase19b_approve_nonexistent_transaction_blocked(monkeypatch):
    """Approve endpoint must block if transaction doesn't exist."""
    from config import config
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", False)
    
    resp = client.post("/api/approve-tx", json={"transaction_id": "tx_nonexistent_12345"})
    assert resp.status_code in (400, 404)
    assert "not found" in resp.json().get("detail", "").lower()

def test_phase19b_reject_requires_token():
    """Reject endpoint must require X-Operator-Token."""
    resp = client.post("/api/reject-tx", json={"transaction_id": "tx_mock"})
    assert resp.status_code in (401, 403, 503)

def test_phase19b_no_private_keys_in_pending(monkeypatch):
    """Pending approval endpoint must not return private keys."""
    from config import config
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", False)
    
    resp = client.get("/api/transactions/pending-approval")
    assert resp.status_code == 200
    data = resp.text.lower()
    
    assert "private_key" not in data
    assert "secret" not in data
    assert "seed" not in data
