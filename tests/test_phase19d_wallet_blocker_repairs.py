import pytest
import uuid
import math
from wallet import agent_wallet
from database import get_db
from agents_store import get_agent, update_agent, DEFAULT_AGENT_ID

VALID_PUBKEY = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
INVALID_PUBKEY = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb!@#"

@pytest.fixture
def fresh_sol_quote(monkeypatch):
    """SOL spends are valued with a fresh quote (H-1); none exists offline."""
    import time
    import economic_core.sol_price as sp
    monkeypatch.setattr(sp, "get_sol_spend_quote",
                        lambda *a, **k: {"price": 150.0, "source": "jupiter", "fetched_at": time.time()})

@pytest.fixture
def clean_balances():
    update_agent(DEFAULT_AGENT_ID, {"sol_balance": 10.0, "usdc_balance": 100.0})
    yield
    update_agent(DEFAULT_AGENT_ID, {"sol_balance": 10.0, "usdc_balance": 100.0})

def test_19d_sol_does_not_alter_usdc(clean_balances, fresh_sol_quote, monkeypatch):
    from guardrails import guardrails
    # Balance arithmetic only: 1 SOL (~$150) is above the 5 USD per-tx cap, so
    # the caps are bypassed on purpose, both the pre-check and the in-lock re-check.
    monkeypatch.setattr(guardrails, "validate_transaction_safety", lambda *a, **k: (True, "OK"))
    monkeypatch.setattr(guardrails, "spend_cap_violation", lambda *a, **k: None)
    
    idem_key = str(uuid.uuid4())
    tx = agent_wallet.stage_sol_transfer(amount=1.0, recipient=VALID_PUBKEY, idempotency_key=idem_key)
    agent_wallet.execute_approved_transaction(tx["id"])
    
    state = get_agent(DEFAULT_AGENT_ID)
    assert state["usdc_balance"] == 100.0
    assert state["sol_balance"] < 10.0  # 1.0 + gas deducted

def test_19d_usdc_does_not_alter_sol(clean_balances, monkeypatch):
    from guardrails import guardrails
    # Balance arithmetic only: spend caps are bypassed on purpose (10 USDC is
    # above the 5 USD per-tx cap), both the pre-check and the in-lock re-check.
    monkeypatch.setattr(guardrails, "validate_transaction_safety", lambda *a, **k: (True, "OK"))
    monkeypatch.setattr(guardrails, "spend_cap_violation", lambda *a, **k: None)
    
    idem_key = str(uuid.uuid4())
    tx = agent_wallet.stage_usdc_transfer(amount=10.0, recipient=VALID_PUBKEY, idempotency_key=idem_key)
    agent_wallet.execute_approved_transaction(tx["id"])
    
    state = get_agent(DEFAULT_AGENT_ID)
    assert state["usdc_balance"] == 90.0
    assert state["sol_balance"] < 10.0  # Only gas fee for SOL deducted!
    # Wait, execution of USDC transfer also deducts gas_fee_sol according to wallet.py line 291-300:
    # sol_bal - gas_fee_sol is applied in both paths. This is correct as SOL is used for gas!
    # But it shouldn't deduct 10.0 from SOL.

def test_19d_usdc_amount_validation():
    # Zero
    with pytest.raises(ValueError, match="greater than 0"):
        agent_wallet.stage_usdc_transfer(amount=0, recipient=VALID_PUBKEY)
    
    # Negative
    with pytest.raises(ValueError, match="greater than 0"):
        agent_wallet.stage_usdc_transfer(amount=-5, recipient=VALID_PUBKEY)
        
    # Invalid precision
    with pytest.raises(ValueError, match="Invalid precision"):
        agent_wallet.stage_usdc_transfer(amount=1.1234567, recipient=VALID_PUBKEY)

    # Valid
    tx = agent_wallet.stage_usdc_transfer(amount=1.123456, recipient=VALID_PUBKEY)
    assert tx["status"] in ["PENDING_APPROVAL", "READY"]

def test_19d_sol_destination_validation():
    # Empty
    with pytest.raises(ValueError, match="valid Solana Base58"):
        agent_wallet.stage_sol_transfer(amount=1.0, recipient="")
        
    # Invalid chars
    with pytest.raises(ValueError, match="valid Solana Base58"):
        agent_wallet.stage_sol_transfer(amount=1.0, recipient=INVALID_PUBKEY)
        
    # Valid
    tx = agent_wallet.stage_sol_transfer(amount=1.0, recipient=VALID_PUBKEY)
    assert tx["status"] in ["PENDING_APPROVAL", "READY"]

def test_19d_idempotency_duplicate_stage():
    idem_key = str(uuid.uuid4())
    tx1 = agent_wallet.stage_sol_transfer(amount=1.0, recipient=VALID_PUBKEY, idempotency_key=idem_key)
    tx2 = agent_wallet.stage_sol_transfer(amount=1.0, recipient=VALID_PUBKEY, idempotency_key=idem_key)
    assert tx1["id"] == tx2["id"]

def test_19d_duplicate_approval_blocked(clean_balances, fresh_sol_quote, monkeypatch):
    from guardrails import guardrails
    # Replay behavior only: 0.1 SOL (~$15) is above the 5 USD per-tx cap.
    monkeypatch.setattr(guardrails, "validate_transaction_safety", lambda *a, **k: (True, "OK"))
    monkeypatch.setattr(guardrails, "spend_cap_violation", lambda *a, **k: None)
    
    idem_key = str(uuid.uuid4())
    tx = agent_wallet.stage_sol_transfer(amount=0.1, recipient=VALID_PUBKEY, idempotency_key=idem_key)
    
    # Approve first time
    updated_1 = agent_wallet.execute_approved_transaction(tx["id"])
    assert updated_1["status"] == "COMPLETED"
    
    # Approve second time -> should return completed immediately without double spending
    state_before = get_agent(DEFAULT_AGENT_ID)
    updated_2 = agent_wallet.execute_approved_transaction(tx["id"])
    state_after = get_agent(DEFAULT_AGENT_ID)
    
    assert updated_2["status"] == "COMPLETED"
    assert state_before["sol_balance"] == state_after["sol_balance"]

def test_19d_no_private_keys_or_real_signing():
    """Verify that no sign_transaction or private key exposure happens during normal usage."""
    import inspect
    source = inspect.getsource(agent_wallet.execute_approved_transaction)
    assert "private_key" not in source.lower()
    assert "sign_transaction" not in source.lower()
    assert "send_transaction" not in source.lower()
