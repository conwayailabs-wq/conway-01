import pytest
from fastapi.testclient import TestClient
from main import app
from config import config

client = TestClient(app)

def test_wallet_capability_endpoint_returns_200(monkeypatch):
    # Mock KMS and RPC to avoid live network calls in test suite
    class MockKeyManager:
        def get_public_key(self):
            return "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"

    monkeypatch.setattr("security.kms.DevnetEphemeralKeyManager", MockKeyManager)

    # We need to mock AsyncClient to avoid real RPC calls
    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass
        async def get_account_info(self, pubkey):
            class MockInfo:
                def __init__(self):
                    self.lamports = 2140000000
            class MockResp:
                def __init__(self):
                    self.value = MockInfo()
            return MockResp()
        async def get_token_accounts_by_owner(self, owner, opts):
            class MockTa:
                def __init__(self):
                    self.pubkey = "dummy_ta"
            class MockResp:
                def __init__(self):
                    self.value = [MockTa()]
            return MockResp()
        async def get_token_account_balance(self, ta_pubkey):
            class MockBal:
                def __init__(self):
                    self.ui_amount = 150.0
            class MockResp:
                def __init__(self):
                    self.value = MockBal()
            return MockResp()

    monkeypatch.setattr("api.routes_status.AsyncClient", MockAsyncClient)

    # Force expected config states for the test
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")
    monkeypatch.setattr(config, "SIMULATION_MODE", True)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", False)
    monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", True)
    monkeypatch.setattr(config, "FINANCE_BACKEND", "mock_ledger")

    response = client.get("/api/wallet/capability")
    assert response.status_code == 200

    data = response.json()
    assert data["network"] == "solana-devnet"
    assert data["address"] == "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
    assert data["sol_balance_real"] == 2.14
    assert data["usdc_balance_real"] == 150.0
    assert data["simulation_mode"] is True
    assert data["broadcast"] == "BLOCKED"
    assert data["mainnet"] == "BLOCKED"
    assert data["autonomous_spending"] == "BLOCKED"
    assert data["mock_ledger"] == "ACTIVE"

    # Confirm no private key exposure
    assert "private" not in str(data).lower()
    assert "secret" not in str(data).lower()
    assert "seed" not in str(data).lower()
    assert "keypair" not in str(data).lower()

def test_wallet_capability_rpc_failure(monkeypatch):
    class MockKeyManager:
        def get_public_key(self):
            return "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
    monkeypatch.setattr("security.kms.DevnetEphemeralKeyManager", MockKeyManager)

    class MockAsyncClientFail:
        def __init__(self, *args, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass
        async def get_account_info(self, pubkey):
            raise Exception("Simulated RPC Error")

    monkeypatch.setattr("api.routes_status.AsyncClient", MockAsyncClientFail)
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")

    response = client.get("/api/wallet/capability")
    assert response.status_code == 503
    assert "Devnet RPC Error" in response.json()["detail"]

def test_wallet_capability_multiple_usdc_accounts(monkeypatch):
    class MockKeyManager:
        def get_public_key(self):
            return "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
    monkeypatch.setattr("security.kms.DevnetEphemeralKeyManager", MockKeyManager)

    class MockAsyncClientMulti:
        def __init__(self, *args, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass
        async def get_account_info(self, pubkey):
            class MockInfo:
                def __init__(self):
                    self.lamports = 1000000000
            class MockResp:
                def __init__(self):
                    self.value = MockInfo()
            return MockResp()
        async def get_token_accounts_by_owner(self, owner, opts):
            class MockTa:
                def __init__(self, pubkey):
                    self.pubkey = pubkey
            class MockResp:
                def __init__(self):
                    self.value = [MockTa("ta1"), MockTa("ta2")]
            return MockResp()
        async def get_token_account_balance(self, ta_pubkey):
            class MockBal:
                def __init__(self, amt):
                    self.ui_amount = amt
            class MockResp:
                def __init__(self, amt):
                    self.value = MockBal(amt)
            
            # Return different amounts for different ATAs
            if ta_pubkey == "ta1":
                return MockResp(100.0)
            else:
                return MockResp(50.0)

    monkeypatch.setattr("api.routes_status.AsyncClient", MockAsyncClientMulti)
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")

    response = client.get("/api/wallet/capability")
    assert response.status_code == 200
    data = response.json()
    assert data["usdc_balance_real"] == 150.0

def test_wallet_capability_no_usdc_accounts(monkeypatch):
    class MockKeyManager:
        def get_public_key(self):
            return "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
    monkeypatch.setattr("security.kms.DevnetEphemeralKeyManager", MockKeyManager)

    class MockAsyncClientEmpty:
        def __init__(self, *args, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass
        async def get_account_info(self, pubkey):
            class MockInfo:
                def __init__(self):
                    self.lamports = 1000000000
            class MockResp:
                def __init__(self):
                    self.value = MockInfo()
            return MockResp()
        async def get_token_accounts_by_owner(self, owner, opts):
            class MockResp:
                def __init__(self):
                    self.value = []
            return MockResp()
        async def get_token_account_balance(self, ta_pubkey):
            raise Exception("Should not be called")

    monkeypatch.setattr("api.routes_status.AsyncClient", MockAsyncClientEmpty)
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")

    response = client.get("/api/wallet/capability")
    assert response.status_code == 200
    data = response.json()
    assert data["usdc_balance_real"] == 0.0

