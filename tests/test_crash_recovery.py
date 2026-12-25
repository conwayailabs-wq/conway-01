import pytest
import sqlite3
import time
from unittest.mock import patch, MagicMock
from economy import get_db, stage_owner_withdrawal, apply_owner_withdrawal
from wallet import agent_wallet
from database import init_db
from agents_store import get_agent, update_agent

@pytest.fixture(autouse=True)
def setup_db(monkeypatch):
    init_db()
    
    update_agent("conway-01", {
        "bucket_agent_profit": 500.0,
        "usdc_balance": 1000.0,
        "sol_balance": 10.0,
    })
    
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM economy_ledger")

def test_scenario_1_stage_payout_then_restart(monkeypatch):
    monkeypatch.setattr("config.config.CREATOR_PAYOUT_WALLET", "DUMMY11111111111111111111111111111111111111")
    # Stage payout
    res = stage_owner_withdrawal(100.0)
    assert res["status"] in ("PENDING_APPROVAL", "success")
    
    # Restart: check if bucket is still 500
    agent = get_agent("conway-01")
    assert float(agent["bucket_agent_profit"]) == 500.0
    
    # Re-stage should fail because pending exists
    res2 = stage_owner_withdrawal(100.0)
    assert res2["status"] == "error"

def test_scenario_2_broadcast_restart_confirm_reconcile(monkeypatch):
    monkeypatch.setattr("config.config.CREATOR_PAYOUT_WALLET", "DUMMY11111111111111111111111111111111111111")
    res = stage_owner_withdrawal(100.0)
    tx_id = res["transaction_id"]
    
    with get_db() as conn:
        conn.execute("UPDATE transactions SET status = 'READY' WHERE id = ?", (tx_id,))
    
    # Broadcast: wallet executes but crashes after SUBMITTED
    with get_db() as conn:
        conn.execute("UPDATE transactions SET status_onchain = 'SUBMITTED', status = 'PENDING', solana_signature = 'sig_123' WHERE id = ?", (tx_id,))
        
    # Restart
    adapter_mock = MagicMock()
    adapter_mock.get_signature_status.return_value = "CONFIRMED"
    with patch("wallet.get_finance_adapter", return_value=adapter_mock):
        rec_tx = agent_wallet.reconcile_transaction(tx_id)
        
    assert rec_tx["status"] == "COMPLETED"
    assert rec_tx["status_onchain"] == "CONFIRMED"
    
    agent = get_agent("conway-01")
    assert float(agent["bucket_agent_profit"]) == 400.0

def test_scenario_3_broadcast_restart_not_confirmed(monkeypatch):
    monkeypatch.setattr("config.config.CREATOR_PAYOUT_WALLET", "DUMMY11111111111111111111111111111111111111")
    res = stage_owner_withdrawal(100.0)
    tx_id = res["transaction_id"]
    
    with get_db() as conn:
        conn.execute("UPDATE transactions SET status = 'READY', status_onchain = 'SUBMITTED', solana_signature = 'sig_123' WHERE id = ?", (tx_id,))
        
    adapter_mock = MagicMock()
    adapter_mock.get_signature_status.return_value = "PENDING"
    with patch("wallet.get_finance_adapter", return_value=adapter_mock):
        rec_tx = agent_wallet.reconcile_transaction(tx_id)
        
    assert rec_tx["status"] == "READY"  # stays as is (or pending)
    assert rec_tx["status_onchain"] == "SUBMITTED"
    
    agent = get_agent("conway-01")
    assert float(agent["bucket_agent_profit"]) == 500.0

def test_idempotency():
    # Multiple calls to apply_owner_withdrawal should debit only once
    apply_owner_withdrawal(100.0, "tx_id_999")
    
    agent = get_agent("conway-01")
    assert float(agent["bucket_agent_profit"]) == 400.0
    
    # Call again
    apply_owner_withdrawal(100.0, "tx_id_999")
    
    agent2 = get_agent("conway-01")
    assert float(agent2["bucket_agent_profit"]) == 400.0  # Should not be 300
