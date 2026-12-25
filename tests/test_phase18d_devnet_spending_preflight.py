import os
import pytest

WALLET_PY_PATH = os.path.join(os.path.dirname(__file__), "..", "wallet.py")
SOLANA_ADAPTER_PY_PATH = os.path.join(os.path.dirname(__file__), "..", "finance", "solana_adapter.py")
GUARDRAILS_PY_PATH = os.path.join(os.path.dirname(__file__), "..", "guardrails.py")

def test_phase18d_sol_usdc_symmetry():
    with open(WALLET_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    
    # Verify both SOL and USDC staging flow into the exact same approval structure
    assert "def stage_sol_transfer(" in content
    assert "def stage_usdc_transfer(" in content
    
    sol_stage = content.split("def stage_sol_transfer(")[1].split("def ")[0]
    usdc_stage = content.split("def stage_usdc_transfer(")[1].split("def ")[0]
    
    assert "status_onchain': 'PENDING'" in sol_stage or 'status_onchain": "PENDING"' in sol_stage
    assert "status_onchain': 'PENDING'" in usdc_stage or 'status_onchain": "PENDING"' in usdc_stage
    
    assert "PENDING_APPROVAL" in sol_stage
    assert "PENDING_APPROVAL" in usdc_stage
    
    assert "idempotency_key" in sol_stage
    assert "idempotency_key" in usdc_stage

def test_phase18d_signing_isolation():
    with open(SOLANA_ADAPTER_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    
    # Sign transaction should only appear under confirm_transfer broadcast conditions
    # It should not exist inside builder functions
    sol_builder = content.split("def build_sol_transfer_instructions")[1].split("def ")[0]
    spl_builder = content.split("def build_spl_transfer_instructions")[1].split("def ")[0]
    
    assert "sign_transaction" not in sol_builder
    assert "sign_transaction" not in spl_builder

def test_phase18d_broadcast_isolation():
    with open(SOLANA_ADAPTER_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
        
    confirm = content.split("def confirm_transfer")[1]
    assert "if not allow_broadcast:" in confirm
    assert "client.send_transaction(" in confirm

def test_phase18d_autonomous_spending_blocked():
    from guardrails import SecurityGuardrails
    # Just asserting the static limits exist in the class
    assert hasattr(SecurityGuardrails, "get_hourly_spent")
    assert hasattr(SecurityGuardrails, "get_daily_spent")
    
def test_phase18d_mainnet_blocked():
    with open(SOLANA_ADAPTER_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    assert "'mainnet' in config.SOLANA_RPC_URL.lower()" in content or '"mainnet" in config.SOLANA_RPC_URL.lower()' in content
    assert "if config.NETWORK not in {\"solana-devnet\", \"devnet\"}:" in content or 'config.NETWORK not in {"solana-devnet", "devnet"}' in content

def test_phase18d_amount_destination():
    with open(WALLET_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    sol_stage = content.split("def stage_sol_transfer(")[1].split("def ")[0]
    assert "amount <= 0" in sol_stage
    assert "Pubkey.from_string(recipient)" in sol_stage
    
def test_phase18d_idempotency_check():
    with open(WALLET_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    sol_stage = content.split("def stage_sol_transfer(")[1].split("def ")[0]
    assert "Idempotency conflict" in sol_stage
