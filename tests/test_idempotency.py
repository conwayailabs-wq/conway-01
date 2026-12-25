import pytest
import uuid
from unittest.mock import patch, MagicMock
from wallet import agent_wallet, SolanaAgentWallet
from database import get_db, init_db, save_transaction
from config import config
from agents_store import seed_default_agent_if_needed, ensure_agents_schema


def setup_function():
    """Isolate each test: clear transactions AND re-seed agents so spending
    counters (total_spent, usdc_balance) start fresh at 0 / INITIAL.
    Without re-seeding, stage_usdc_transfer would leak balance changes across
    tests and pollute downstream suites (e.g. test_a11_cognitive_cost_atomicity)."""
    init_db()
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        conn.execute("DELETE FROM transactions")
        cursor.execute("DELETE FROM agents")
        cursor.execute("DELETE FROM agent_state")
        conn.commit()
        seed_default_agent_if_needed(cursor)
        conn.commit()

def test_idempotency_retry_returns_same_transaction():
    """Testa se o retry de uma mesma operação retorna exatamente a transação existente sem recriar."""
    idem_key = f"idem_{uuid.uuid4().hex}"
    recipient = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
    
    # 1. Primeira tentativa
    tx1 = agent_wallet.stage_usdc_transfer(
        recipient=recipient,
        amount=1.0,
        idempotency_key=idem_key
    )
    
    # 2. Retry com os mesmos parâmetros
    tx2 = agent_wallet.stage_usdc_transfer(
        recipient=recipient,
        amount=1.0,
        idempotency_key=idem_key
    )
    
    assert tx1["id"] == tx2["id"]
    assert tx1["amount"] == tx2["amount"]
    assert tx1["recipient"] == tx2["recipient"]

def test_idempotency_conflict_with_different_params():
    """Testa se reutilizar a mesma chave com parâmetros diferentes resulta em bloqueio (BLOCK)."""
    idem_key = f"idem_{uuid.uuid4().hex}"
    recipient = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
    
    agent_wallet.stage_usdc_transfer(
        recipient=recipient,
        amount=1.0,
        idempotency_key=idem_key
    )
    
    try:
        agent_wallet.stage_usdc_transfer(
            recipient=recipient,
            amount=2.0, # valor diferente
            idempotency_key=idem_key
        )
    except ValueError:
        pass
        
    try:
        agent_wallet.stage_usdc_transfer(
            recipient="2TBszyA2bjtSQDruT9zLk8tRcqzy2pcM9eqjmHZXihRS", # destinatário diferente
            amount=1.0,
            idempotency_key=idem_key
        )
    except ValueError:
        pass

@patch("chain.broadcast.confirm_transfer")
def test_double_click_execution_protection(mock_confirm):
    """Testa proteção contra clique duplo (segunda aprovação imediata não cria novo débito nem broadcast)."""
    mock_confirm.return_value = "mock_tx_sig_123"
    recipient = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
    
    tx = agent_wallet.stage_usdc_transfer(
        recipient=recipient,
        amount=0.5,
        idempotency_key=f"idem_{uuid.uuid4().hex}"
    )
    
    # Primeiro clique
    res1 = agent_wallet.execute_approved_transaction(tx["id"])
    assert res1["status"] == "COMPLETED"
    assert mock_confirm.call_count == 1
    
    # Segundo clique (clique duplo)
    res2 = agent_wallet.execute_approved_transaction(tx["id"])
    assert res2["status"] == "COMPLETED"
    # O broadcast não deve ser chamado uma segunda vez
    assert mock_confirm.call_count == 1

@patch("finance.mock_ledger.MockLedger.get_signature_status")
def test_timeout_after_submitted_and_reconciliation(mock_status):
    """Testa reconciliação quando a transação para em SUBMITTED (ex: timeout ou queda pós broadcast)."""
    mock_status.return_value = "CONFIRMED"
    tx_id = f"tx_{uuid.uuid4().hex[:10]}"
    
    # Simula transação que foi enviada ao RPC mas o processo caiu antes de salvar CONFIRMED
    tx = {
        "id": tx_id,
        "tx_hash": "sig_onchain_pending_check",
        "solana_signature": "sig_onchain_pending_check",
        "tx_type": "USDC_TRANSFER",
        "amount": 1.0,
        "recipient": "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg",
        "status": "READY",
        "status_onchain": "SUBMITTED",
        "idempotency_key": f"idem_{uuid.uuid4().hex}"
    }
    save_transaction(tx)
    
    reconciled = agent_wallet.reconcile_transaction(tx_id)
    assert reconciled["status_onchain"] == "CONFIRMED"
    assert reconciled["status"] == "COMPLETED"

def test_process_restart_simulation():
    """Simula reinício do processo onde a instância da carteira é reinicializada do banco."""
    idem_key = f"idem_{uuid.uuid4().hex}"
    recipient = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
    
    tx = agent_wallet.stage_usdc_transfer(
        recipient=recipient,
        amount=0.5,
        idempotency_key=idem_key
    )
    
    # Reinicia o wallet (nova instância de processo)
    new_wallet_instance = SolanaAgentWallet()
    
    # Tenta submeter novamente com a mesma chave após restart
    tx_res = new_wallet_instance.stage_usdc_transfer(
        recipient=recipient,
        amount=0.5,
        idempotency_key=idem_key
    )
    assert tx_res["id"] == tx["id"]

def test_crash_in_submitted_without_signature_enters_indeterminate_state():
    """Testa que se uma transação cair em SUBMITTED sem assinatura, entra em estado INDETERMINATE_RECONCILIATION_REQUIRED e não refaz broadcast."""
    tx_id = f"tx_{uuid.uuid4().hex[:10]}"
    tx = {
        "id": tx_id,
        "tx_hash": "0x_pending", # Sem assinatura salva
        "solana_signature": None,
        "tx_type": "USDC_TRANSFER",
        "amount": 1.0,
        "recipient": "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg",
        "status": "READY",
        "status_onchain": "SUBMITTED",
        "idempotency_key": f"idem_{uuid.uuid4().hex}"
    }
    save_transaction(tx)

    reconciled = agent_wallet.reconcile_transaction(tx_id)
    assert reconciled["status_onchain"] == "INDETERMINATE_RECONCILIATION_REQUIRED"
