import pytest
import os
import re
from fastapi.testclient import TestClient
from main import app
from config import config

# We need to test the logic of SolanaAdapter.build_sol_transfer_instructions
# and SolanaAgentWallet.stage_sol_transfer

def test_sol_builder_system_program_transfer(monkeypatch):
    from finance.solana_adapter import SolanaAdapter, SYSTEM_PROGRAM_ID
    
    class MockKeyManager:
        def get_public_key(self):
            return "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
    
    monkeypatch.setattr("security.kms.DevnetEphemeralKeyManager", MockKeyManager)
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")
    monkeypatch.setattr(config, "SIMULATION_MODE", True)
    
    adapter = SolanaAdapter()
    
    dest_address = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
    lamports = 1000000
    
    meta = adapter.build_sol_transfer_instructions(lamports, dest_address)
    
    assert meta["network"] == "solana-devnet"
    assert meta["signer"] == "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
    assert meta["recipient"] == dest_address
    assert meta["lamports"] == lamports
    assert meta["system_program"] == str(SYSTEM_PROGRAM_ID)
    assert meta["transfer_ix"] is not None
    
    # Private key must not appear
    assert "private" not in str(meta).lower()
    assert "secret" not in str(meta).lower()
    assert "seed" not in str(meta).lower()

def test_sol_builder_rejects_invalid_amount(monkeypatch):
    from finance.solana_adapter import SolanaAdapter, SolanaAdapterError
    
    class MockKeyManager:
        def get_public_key(self):
            return "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
    monkeypatch.setattr("security.kms.DevnetEphemeralKeyManager", MockKeyManager)
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")
    
    adapter = SolanaAdapter()
    dest_address = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
    
    with pytest.raises(SolanaAdapterError, match="Amount must be greater than 0 lamports."):
        adapter.build_sol_transfer_instructions(0, dest_address)
        
    with pytest.raises(SolanaAdapterError, match="Lamports must be int."):
        adapter.build_sol_transfer_instructions(1.5, dest_address)

def test_sol_builder_rejects_invalid_destination(monkeypatch):
    from finance.solana_adapter import SolanaAdapter, SolanaAdapterError
    
    class MockKeyManager:
        def get_public_key(self):
            return "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
    monkeypatch.setattr("security.kms.DevnetEphemeralKeyManager", MockKeyManager)
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")
    
    adapter = SolanaAdapter()
    
    with pytest.raises(SolanaAdapterError, match="Invalid recipient"):
        adapter.build_sol_transfer_instructions(1000000, "not-a-valid-base58-address")

def test_sol_staging_creates_pending_approval(monkeypatch):
    from wallet import SolanaAgentWallet
    from database import get_db
    
    class MockAdapter:
        is_real_money = True
        kind = type("Kind", (), {"value": "SOLANA_ADAPTER"})
    
    monkeypatch.setattr("wallet.get_finance_adapter", lambda: MockAdapter())
    monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", True)
    
    wallet = SolanaAgentWallet()
    
    # Mock log_audit and save_transaction to avoid full DB setup complexity if possible,
    # or rely on test DB setup. We can rely on the real test DB since other tests do.
    
    dest_address = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
    amount = 0.001
    
    tx = wallet.stage_sol_transfer(dest_address, amount)
    
    assert tx["status"] == "PENDING_APPROVAL"
    assert tx["status_onchain"] == "PENDING"
    assert tx["tx_type"] == "SOL_TRANSFER"
    assert tx["amount"] == amount
    assert tx["recipient"] == dest_address
    assert tx["approved_by_human"] is False
    
    # Ensure it's in the database
    with get_db() as conn:
        cursor = conn.cursor()
        row = cursor.execute("SELECT * FROM transactions WHERE id = ?", (tx["id"],)).fetchone()
        assert row is not None
        assert row["status"] == "PENDING_APPROVAL"

def test_sol_staging_rejects_invalid_amount_or_recipient(monkeypatch):
    from wallet import SolanaAgentWallet
    wallet = SolanaAgentWallet()
    
    with pytest.raises(ValueError, match="Amount must be greater than 0 SOL"):
        wallet.stage_sol_transfer("AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg", 0)
        
    with pytest.raises(ValueError, match="Invalid recipient"):
        wallet.stage_sol_transfer("short", 0.001)

def test_phase18b_broadcast_remains_blocked():
    assert config.ALLOW_ONCHAIN_BROADCAST is False
    assert config.REQUIRE_HUMAN_APPROVAL is True
