"""
tests/test_ui_economic_truth.py - UI Economic Truth Validation Tests
"""

from fastapi.testclient import TestClient
from main import app
from database import init_db, get_db
import time
import pytest

client = TestClient(app)

@pytest.fixture(autouse=True)
def setup_db():
    init_db()
    with get_db() as conn:
        now = time.time()
        tables = ["invoices", "invoice_payments", "tasks", "task_steps", "task_costs", "revenues", "expenses", "task_resource_usage"]
        for t in tables:
            try:
                conn.execute(f"DELETE FROM {t}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.execute(
            """
            UPDATE treasury_allocations
            SET total_balance_bu       = 500000000,
                virtual_seed_bu        = 500000000,
                on_chain_reconciled_bu = 0,
                unallocated_onchain_funds_bu = 0,
                operating_reserve_bu   = 100000000,
                committed_funds_bu     = 0,
                updated_at             = ?
            WHERE id = 'default_treasury'
            """, (now,)
        )
        conn.commit()
    yield

def test_A_ui_does_not_confuse_ar_with_realized_revenue():
    # Insert an invoice (AR) but no payment
    with get_db() as conn:
        conn.execute(
            "INSERT INTO invoices (invoice_id, amount, status, currency) VALUES (?, ?, 'OPEN', 'USDC')",
            ("inv_ar_only", 100.0)
        )
        conn.commit()
    
    resp = client.get("/api/economy/dashboard/v2")
    assert resp.status_code == 200
    data = resp.json()
    
    assert data["accounts_receivable_usdc"] == 100.0
    assert data["realized_revenue_usdc"] == 0.0




def test_dashboard_keeps_sol_receivables_and_payments_out_of_usdc_totals():
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, amount, currency, status, created_at,
                   payment_asset, expected_amount_base_units
               ) VALUES (?, 2.5, 'SOL', 'OPEN', ?, 'SOL', 2500000000)""",
            ("inv_ui_sol_open", now),
        )
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, amount, currency, status, created_at,
                   paid_at, payment_asset, expected_amount_base_units
               ) VALUES (?, 1.0, 'SOL', 'PAID', ?, ?, 'SOL', 1000000000)""",
            ("inv_ui_sol_paid", now, now),
        )
        conn.execute(
            """INSERT INTO invoice_payments (
                   payment_id, invoice_id, signature, amount_base_units, mint,
                   status, detected_at, finalized_at, reconciliation_status
               ) VALUES (?, ?, ?, ?, ?, 'EXACT', ?, ?, 'RECONCILED')""",
            ("pay_ui_sol", "inv_ui_sol_paid", "sig_ui_sol", 1000000000, "SOL", now, now),
        )
        # Legacy migration edge: payment_asset defaults to USDC even if the
        # old currency column says SOL. Conflicting denomination must be UNKNOWN.
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, amount, currency, status, created_at,
                   expected_amount_base_units
               ) VALUES ('inv_ui_legacy_sol', 0.75, 'SOL', 'OPEN', ?, 750000000)""",
            (now,),
        )
        conn.commit()

    response = client.get("/api/economy/dashboard/v2")
    assert response.status_code == 200
    data = response.json()

    assert data["accounts_receivable_usdc"] == 0.0
    assert data["accounts_receivable_by_asset"]["SOL"]["amount"] == 2.5
    assert data["accounts_receivable_by_asset"]["SOL"]["amount_base_units"] == 2500000000
    assert data["accounts_receivable_by_asset"]["UNKNOWN"]["amount"] == 0.75
    assert data["accounts_receivable_by_asset"]["UNKNOWN"]["amount_base_units"] == 750000000
    assert data["realized_revenue_usdc"] == 0.0
    assert data["realized_revenue_base_units_by_asset"]["SOL"] == 1000000000


def test_B_ui_does_not_confuse_revenue_with_profit():
    # Provide revenue and costs
    with get_db() as conn:
        now = time.time()
        conn.execute("INSERT INTO tasks (id, status, completed_at, client_fee_usd) VALUES (?, 'COMPLETED', ?, 50.0)", ("t1", now))
        conn.execute("INSERT INTO task_steps (id, task_id, llm_cost_usd) VALUES (?, ?, 2.0)", ("ts1", "t1"))
        
        # We need a realized revenue via a paid invoice and a payment
        conn.execute(
            "INSERT INTO invoices (invoice_id, task_id, amount, status, currency) VALUES (?, ?, ?, 'PAID', 'USDC')",
            ("inv_paid", "t1", 50.0)
        )
        conn.execute(
            "INSERT INTO invoice_payments (payment_id, invoice_id, amount_base_units, status, reconciliation_status, signature, mint) VALUES (?, ?, ?, 'FINALIZED', 'RECONCILED', 'sig', 'mint')",
            ("pay1", "inv_paid", 50000000)
        )
        conn.commit()

    resp = client.get("/api/economy/dashboard/v2")
    assert resp.status_code == 200
    data = resp.json()
    
    assert data["realized_revenue_usdc"] == 50.0
    assert data["measured_costs_usdc"] == 2.0
    assert data["measured_profit_usdc"] == 48.0
    assert data["measured_profit_usdc"] != data["realized_revenue_usdc"]

def test_dashboard_counts_planning_cost_once_with_multiple_task_steps():
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """INSERT INTO tasks (
                   id, status, completed_at, planning_cost_usd
               ) VALUES (?, 'COMPLETED', ?, 3.0)""",
            ("task_multi_step_cost", now),
        )
        conn.execute(
            """INSERT INTO task_steps (id, task_id, llm_cost_usd)
               VALUES ('step_cost_1', 'task_multi_step_cost', 1.0)"""
        )
        conn.execute(
            """INSERT INTO task_steps (id, task_id, llm_cost_usd)
               VALUES ('step_cost_2', 'task_multi_step_cost', 2.0)"""
        )
        conn.commit()

    response = client.get("/api/economy/dashboard/v2")
    assert response.status_code == 200
    data = response.json()
    # One task-level planning cost ($3) + two step costs ($1 + $2).
    # The task-level $3 must not be duplicated once per joined step.
    assert data["measured_costs_usdc"] == 6.0


def test_C_virtual_seed_not_liquidity():
    resp = client.get("/api/economy/dashboard/v2")
    assert resp.status_code == 200
    data = resp.json()
    
    # 0 reconciled - 100 reserve = -100
    assert data["available_real_liquidity_usdc"] == -100.0
    assert data["virtual_seed_usdc"] == 500.0

def test_D_negative_liquidity_remains_negative():
    resp = client.get("/api/economy/dashboard/v2")
    assert resp.status_code == 200
    data = resp.json()
    
    assert data["available_real_liquidity_usdc"] < 0
    assert data["available_real_liquidity_usdc"] == -100.0

def test_E_unknown_cost_not_zero():
    # Insert unmeasured resource usage
    with get_db() as conn:
        now = time.time()
        conn.execute(
            "INSERT INTO task_resource_usage (id, task_id, category, monetary_status, recorded_at) VALUES (?, 't1', 'infrastructure', 'UNMEASURED', ?)",
            ("res1", now)
        )
        conn.commit()
    
    resp = client.get("/api/economy/dashboard/v2")
    assert resp.status_code == 200
    data = resp.json()
    
    assert "infrastructure" in data["unmeasured_cost_categories"]
    assert data["runway_status"] != "MEASURED"

def test_F_insufficient_runway_data_unknown():
    # If there's no data from 30 days ago, runway days should be null or 0 with INSUFFICIENT_DATA status
    with get_db() as conn:
        conn.execute("UPDATE treasury_allocations SET on_chain_reconciled_bu = 500000000 WHERE id = 'default_treasury'")
        conn.commit()
    
    resp = client.get("/api/economy/dashboard/v2")
    assert resp.status_code == 200
    data = resp.json()
    
    assert data["runway_status"] in ["INSUFFICIENT_DATA", "NO_MEASURED_BURN"]
    assert data["financial_health"] in ["UNKNOWN", "CRITICAL"]

def test_G_asset_agnostic():
    # Since we use SOL and USDC, we should be able to see base unit tracking
    resp = client.get("/api/economy/dashboard/v2")
    assert resp.status_code == 200
    data = resp.json()
    
    # Should have a list of assets
    assert "liquidity_assets" in data
    assert len(data["liquidity_assets"]) > 0
    assert data["liquidity_assets"][0]["asset"] == "USDC_BASE_UNITS"
    assert data["liquidity_assets"][0]["valuation_status"] == "UNMEASURED"

def test_H_security_endpoints_no_spending_signing_broadcast():
    resp = client.get("/api/economy/dashboard/v2")
    assert resp.status_code == 200
    data = resp.json()
    
    assert data["security"]["broadcast"] == "BLOCKED"
    assert data["security"]["signing"] == "BLOCKED"
    assert data["security"]["autonomous_spending"] == "BLOCKED"
    assert data["security"]["mainnet"] == "BLOCKED"
