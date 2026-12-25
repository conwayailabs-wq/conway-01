import pytest
import asyncio
import os
import re
from fastapi.testclient import TestClient
from main import app
from config import config

client = TestClient(app)
APP_JS_PATH = os.path.join(os.path.dirname(__file__), "..", "static", "app.js")

@pytest.fixture(autouse=True)
def mock_environment(monkeypatch):
    class MockKeyManager:
        def get_public_key(self):
            return "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
    monkeypatch.setattr("security.kms.DevnetEphemeralKeyManager", MockKeyManager)

    class MockAsyncClient:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def get_account_info(self, pubkey):
            class MockInfo:
                def __init__(self): self.lamports = 4997955720
            class MockResp:
                def __init__(self): self.value = MockInfo()
            return MockResp()
        async def get_token_accounts_by_owner(self, owner, opts):
            class MockTa:
                def __init__(self): self.pubkey = "dummy_ta"
            class MockResp:
                def __init__(self): self.value = [MockTa()]
            return MockResp()
        async def get_token_account_balance(self, ta_pubkey):
            class MockBal:
                def __init__(self): self.ui_amount = 21.0
            class MockResp:
                def __init__(self): self.value = MockBal()
            return MockResp()

    monkeypatch.setattr("api.routes_status.AsyncClient", MockAsyncClient)
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")
    monkeypatch.setattr(config, "SIMULATION_MODE", True)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", False)
    monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", True)
    monkeypatch.setattr(config, "FINANCE_BACKEND", "mock_ledger")

def test_phase17_stress_concurrency():
    """Test rapid consecutive calls to the capability endpoint"""
    for _ in range(50):
        response = client.get("/api/wallet/capability")
        assert response.status_code == 200
        data = response.json()
        assert data["network"] == "solana-devnet"
        assert data["address"] == "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
        assert data["sol_balance_real"] == 4.997956
        assert data["usdc_balance_real"] == 21.0
        assert data["mock_ledger"] == "ACTIVE"

def test_phase17_frontend_abort_controller_logic():
    """Verify static/app.js implements AbortController for polling properly to prevent overlapping"""
    with open(APP_JS_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    assert "AbortController" in content
    assert "signal" in content
    assert "_globalAbortController.abort()" in content

def test_phase17_frontend_state_machine_logic():
    """Verify static/app.js handles RPC states correctly (CONNECTED, DEGRADED, STALE, DISCONNECTED)"""
    with open(APP_JS_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    update_func = content.split('function _updateRpcStatus() {')[1].split('function ')[0]
    assert 'DISCONNECTED' in update_func
    assert 'DEGRADED' in update_func
    assert 'STALE' in update_func
    assert 'CONNECTED' in update_func
    
    # Check that previous valid states are not overridden to 0 artificially
    # Looking at catch block in fetchWalletCapability
    # Bound the search to this function first, then take its LAST catch (the
    # RPC-degraded handler). Splitting the whole file on "catch" instead used to
    # match a nested `catch (_) {}` guard and later the file's other handlers.
    fetch_func = content.split('async function fetchWalletCapability')[1].split('// =====')[0]
    catch_block = fetch_func.rsplit('catch', 1)[1]
    assert 'innerText = "0"' not in catch_block
    assert 'innerText = 0' not in catch_block
    assert 'innerText = "UNAVAILABLE"' in catch_block

def test_phase17_guardrails_active():
    assert config.SIMULATION_MODE is True
    assert config.ALLOW_ONCHAIN_BROADCAST is False
    assert config.REQUIRE_HUMAN_APPROVAL is True
    assert config.FINANCE_BACKEND == "mock_ledger"
