import pytest
import sqlite3
import time
from database import get_db, init_db
from economy import record_realized_revenue_from_reconciled_payment, settle_task_economy
from agents_store import get_agent, ensure_agents_schema
from payment_service.reconciliation import reconcile_payment

@pytest.fixture(autouse=True)
def setup_db():
    init_db()
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        conn.commit()
        cursor = conn.cursor()
        # Reset tables
        cursor.execute("DELETE FROM realized_revenues")
        cursor.execute("DELETE FROM invoice_payments")
        cursor.execute("DELETE FROM invoices")
        cursor.execute("DELETE FROM tasks")
        cursor.execute("DELETE FROM agents")
        cursor.execute("DELETE FROM economy_ledger")
        

def test_A_execution_zero_revenue():
    """execution_completed_creates_zero_revenue"""
    with get_db() as conn:
        conn.execute("INSERT INTO tasks (id, client_fee_usd) VALUES ('task_exec', 10.0)")
        conn.commit()
    settle_task_economy('task_exec', 10.0, 1.0)
    
    agent = get_agent('conway-01')
    assert agent["total_revenue"] == 0.0
    assert agent["bucket_agent_profit"] == 0.0

def test_N_exact_reconciliation_creates_exact_revenue():
    """reconciled_payment_creates_exact_revenue"""
    with get_db() as conn:
        conn.execute("INSERT INTO invoices (invoice_id, task_id, amount, status) VALUES ('inv_1', 'task_1', 1.0, 'OPEN')")
        conn.execute("INSERT INTO invoice_payments (payment_id, status, invoice_id, signature, amount_base_units, reconciliation_status) VALUES ('pay_1', 'FINALIZED', 'inv_1', 'sig_1', 1000000, 'RECONCILED')")
        conn.commit()
    
    result = record_realized_revenue_from_reconciled_payment('inv_1', 'sig_1')
    assert result is True
    
    agent = get_agent('conway-01')
    assert agent["total_revenue"] == 0.9
    # profit is 1.0 - platform_fee (0.10) = 0.9 -> reserve (0.18) -> agent profit (0.72)
    assert agent["bucket_agent_profit"] == 0.72

def test_O_repeated_reconciliation_zero_duplicate_revenue():
    """repeated_reconciliation_creates_no_duplicate_revenue"""
    with get_db() as conn:
        conn.execute("INSERT INTO invoices (invoice_id, task_id, amount, status) VALUES ('inv_2', 'task_2', 1.0, 'OPEN')")
        conn.execute("INSERT INTO invoice_payments (payment_id, status, invoice_id, signature, amount_base_units, reconciliation_status) VALUES ('pay_2', 'FINALIZED', 'inv_2', 'sig_2', 1000000, 'RECONCILED')")
        conn.commit()
    
    res1 = record_realized_revenue_from_reconciled_payment('inv_2', 'sig_2')
    res2 = record_realized_revenue_from_reconciled_payment('inv_2', 'sig_2')
    assert res1 is True
    assert res2 is False
    
    agent = get_agent('conway-01')
    assert agent["total_revenue"] == 0.9

def test_W_direct_call_without_reconciled_fails():
    """direct_call_to_revenue_gate_without_RECONCILED_fails"""
    with get_db() as conn:
        conn.execute("INSERT INTO invoices (invoice_id, task_id, amount, status) VALUES ('inv_3', 'task_3', 1.0, 'OPEN')")
        conn.execute("INSERT INTO invoice_payments (payment_id, status, invoice_id, signature, amount_base_units, reconciliation_status) VALUES ('pay_3', 'FINALIZED', 'inv_3', 'sig_3', 1000000, 'DETECTED')")
        conn.commit()
    
    res = record_realized_revenue_from_reconciled_payment('inv_3', 'sig_3')
    assert res is False
    
    agent = get_agent('conway-01')
    assert agent["total_revenue"] == 0.0

def test_F_observation_zero_revenue():
    """observation_creates_zero_revenue"""
    pass
