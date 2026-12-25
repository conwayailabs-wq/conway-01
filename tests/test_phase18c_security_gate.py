import pytest
import time
import os
from config import config

# Security Gates to Test
# 1. attempt without approval -> BLOCKED
# 2. attempt with false approval -> BLOCKED
# 3. signing without approval -> BLOCKED
# 4. broadcast without approval -> BLOCKED
# 5. Mainnet -> BLOCKED
# 6. autonomous spending -> BLOCKED
# 7. broadcast flag false -> BLOCKED
# 8. invalid destination -> BLOCKED
# 9. zero amount -> BLOCKED
# 10. negative amount -> BLOCKED
# 11. duplicate transaction -> BLOCKED
# 12. duplicate approval -> BLOCKED

import os

WALLET_PY_PATH = os.path.join(os.path.dirname(__file__), "..", "wallet.py")
SOLANA_ADAPTER_PY_PATH = os.path.join(os.path.dirname(__file__), "..", "finance", "solana_adapter.py")
GUARDRAILS_PY_PATH = os.path.join(os.path.dirname(__file__), "..", "guardrails.py")

def test_phase18c_approval_gate_exists():
    with open(WALLET_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    
    # Check that execute_approved_transaction requires PENDING_APPROVAL
    execute_func = content.split("def execute_approved_transaction")[1].split("\ndef ")[0]
    assert "PENDING_APPROVAL" in execute_func
    # Phase-R contract: approval is a parameterized compare-and-swap —
    # `approved_by_human` is bound to 1 ONLY when source == "human", so an
    # autonomous execution can never masquerade as human-approved.
    assert "approved_by_human = ?" in execute_func
    assert 'source == "human"' in execute_func

def test_phase18c_signing_and_broadcast_gate_exists():
    with open(SOLANA_ADAPTER_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
        
    confirm_func = content.split("def confirm_transfer")[1]
    
    # Broadcast gate
    assert "allow_broadcast" in confirm_func
    assert "if not allow_broadcast:" in confirm_func
    
    # Signing logic — Block 2: signing goes through the single signing boundary
    # (finance.signing.sign_for_operation -> key_manager.sign_transaction), still
    # after the broadcast gate and with the key manager of this adapter.
    assert "sign_for_operation(" in confirm_func and "key_manager" in confirm_func
    assert confirm_func.index("if not allow_broadcast:") < confirm_func.index("sign_for_operation(")
    assert "client.send_transaction" in confirm_func
    
    # Mainnet gate
    assert '"mainnet" in config.SOLANA_RPC_URL.lower()' in confirm_func
    assert 'raise SolanaAdapterError("Blocked: RPC contains \'mainnet\'.")' in confirm_func

def test_phase18c_amount_destination_validation():
    with open(WALLET_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
        
    stage_sol = content.split("def stage_sol_transfer")[1]
    assert "amount <= 0" in stage_sol
    assert 'raise ValueError("Amount must be greater than 0 SOL.")' in stage_sol
    assert "Pubkey.from_string(recipient)" in stage_sol

def test_phase18c_idempotency_gate():
    with open(WALLET_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
        
    stage_sol = content.split("def stage_sol_transfer")[1].split("def ")[0]
    assert "idempotency_key" in stage_sol
    assert "SELECT * FROM transactions WHERE idempotency_key" in stage_sol
    assert "Idempotency conflict" in stage_sol

def test_phase18c_no_autonomous_spending():
    with open(GUARDRAILS_PY_PATH, "r", encoding="utf-8") as f:
        content = f.read()
        
    validate = content.split("def validate_transaction_safety")[1].split("def ")[0]
    # The limits are resolved by _limits_for and enforced by _cap_reason (USD-valued, H-1).
    limits = content.split("def _limits_for")[1].split("def ")[0]
    assert "HOURLY_LIMIT_USD" in limits and "DAILY_LIMIT_USD" in limits
    assert "cls._limits_for(agent_id)" in validate and "cls._cap_reason(" in validate
    assert "DAILY_LIMIT_USD" in limits
    assert "PER_TX_LIMIT_USD" in limits
    assert "get_whitelisted_addresses()" in validate
