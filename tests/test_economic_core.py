import os
import pytest
from unittest import mock
import uuid
from typing import Dict, Any

from database import get_db, init_db
from config import config
from economic_core.pricing import PricingEngine
from economic_core.billing import BillingEngine
from economic_core.status import determine_economic_status
from economic_core.cost_accounting import record_task_cost
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

def test_migration_idempotency():
    # Calling init_db multiple times should not fail
    init_db()
    init_db()
    
    with get_db() as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        assert "task_costs" in tables
        assert "revenues" in tables
        assert "expenses" in tables
        assert "invoices" in tables
        assert "customers" in tables

def test_task_cost_creation_and_persistence():
    task_id = "test_task_123"
    cost = record_task_cost(
        task_id=task_id,
        customer_id=None,
        started_at=1000.0,
        completed_at=1005.0,
        tool_calls=3,
        rpc_calls=3,
        tokens_usage=100,
        compute_cost_estimate=0.5,
        rpc_cost_estimate=0.1,
        infrastructure_cost_estimate=0.05
    )
    
    assert cost["task_id"] == task_id
    assert cost["execution_time_ms"] == 5000.0
    assert cost["total_cost_estimate"] == 0.65
    assert cost["measurement_status"] == "estimated"
    
    with get_db() as conn:
        row = conn.execute("SELECT * FROM task_costs WHERE id = ?", (cost["id"],)).fetchone()
        assert row is not None
        assert row["total_cost_estimate"] == 0.65

def test_task_cost_missing():
    cost = record_task_cost(
        task_id="test_missing",
        customer_id=None,
        started_at=0.0,
        completed_at=1.0,
        tool_calls=0,
        rpc_calls=0,
        tokens_usage=0,
        compute_cost_estimate=None,
        rpc_cost_estimate=None,
        infrastructure_cost_estimate=None
    )
    assert cost["total_cost_estimate"] is None
    assert cost["measurement_status"] == "unavailable"

def test_pricing_calculation():
    config.MARGIN_MULTIPLIER = 2.0
    res = PricingEngine.calculate_price("task", 10.0)
    assert res["price"] == 20.0
    assert res["gross_margin"] == 10.0
    assert res["margin_percentage"] == 50.0

def test_pricing_zero_cost():
    config.MARGIN_MULTIPLIER = 2.0
    res = PricingEngine.calculate_price("task", 0.0)
    assert res["price"] == 0.0
    assert res["gross_margin"] == 0.0
    assert res["margin_percentage"] == 0.0

def test_pricing_negative_cost():
    config.MARGIN_MULTIPLIER = 2.0
    res = PricingEngine.calculate_price("task", -5.0)
    assert res["price"] is None
    assert "negative" in res["pricing_reason"]

def test_pricing_invalid_multiplier():
    config.MARGIN_MULTIPLIER = -1.0
    res = PricingEngine.calculate_price("task", 10.0)
    assert res["price"] is None
    
    config.MARGIN_MULTIPLIER = None
    res = PricingEngine.calculate_price("task", 10.0)
    assert res["price"] is None
    
    config.MARGIN_MULTIPLIER = 2.0 # reset

def test_invoice_creation_and_idempotency():
    task_id = "task_inv"
    ik = "idempotency_123"
    
    inv1 = BillingEngine.create_invoice(task_id, 100.0, idempotency_key=ik)
    assert inv1["amount"] == 100.0
    assert inv1["status"] == "DRAFT"
    
    # idempotent call
    inv2 = BillingEngine.create_invoice(task_id, 200.0, idempotency_key=ik)
    assert inv2["invoice_id"] == inv1["invoice_id"]
    assert inv2["amount"] == 100.0  # returned first one

def test_invoice_state_transitions():
    inv = BillingEngine.create_invoice("t1", 50.0)
    assert inv["status"] == "DRAFT"
    
    updated = BillingEngine.update_invoice_status(inv["invoice_id"], "OPEN")
    assert updated["status"] == "OPEN"
    
    updated = BillingEngine.update_invoice_status(inv["invoice_id"], "PAID")
    assert updated["status"] == "PAID"
    assert updated["paid_at"] is not None
    
    with pytest.raises(ValueError):
        BillingEngine.update_invoice_status(inv["invoice_id"], "INVALID")

def test_economic_status_logic():
    assert determine_economic_status(10.0, 20.0) == "PROFITABLE"
    assert determine_economic_status(20.0, 10.0) == "LOSS"
    assert determine_economic_status(10.0, 10.0) == "BREAK_EVEN"
    assert determine_economic_status(10.0, None) == "ESTIMATED"
    assert determine_economic_status(None, 10.0) == "INSUFFICIENT_DATA"
    assert determine_economic_status(None, None) == "INSUFFICIENT_DATA"
    assert determine_economic_status(-10.0, 20.0) == "UNKNOWN"

def test_api_read_only_behavior():
    # Insert task manually
    with get_db() as conn:
        conn.execute("INSERT INTO tasks (id, title) VALUES ('t_api', 'test')")
        conn.commit()
        
    res = client.get("/api/economy/task/t_api")
    assert res.status_code == 200
    data = res.json()
    assert data["task_id"] == "t_api"
    assert data["economic_status"] == "INSUFFICIENT_DATA"
    
    # Calling GET should not create an invoice
    with get_db() as conn:
        invs = conn.execute("SELECT * FROM invoices WHERE task_id = 't_api'").fetchall()
        assert len(invs) == 0

def test_dashboard_aggregation():
    with get_db() as conn:
        conn.execute("DELETE FROM task_costs")
        conn.execute("DELETE FROM revenues")
        conn.execute("DELETE FROM expenses")
        conn.commit()
    # Empty DB gives N/A
    res = client.get("/api/economy/dashboard")
    assert res.status_code == 200
    data = res.json()
    assert data["Revenue"] == "N/A"
    assert data["Expenses"] == "N/A"
    assert data["Task Costs"] == "N/A"
    
    # Insert some data
    with get_db() as conn:
        conn.execute("INSERT INTO tasks (id, title) VALUES ('t1', 'test')")
        conn.execute("INSERT INTO revenues (id, task_id, amount) VALUES ('r1', 't1', 100.0)")
        conn.execute("INSERT INTO expenses (id, task_id, amount) VALUES ('e1', 't1', 10.0)")
        conn.execute("INSERT INTO task_costs (id, task_id, total_cost_estimate) VALUES ('tc1', 't1', 50.0)")
        conn.commit()
        
    res2 = client.get("/api/economy/dashboard")
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["Revenue"] == 100.0
    assert data2["Expenses"] == 10.0
    assert data2["Task Costs"] == 50.0
    assert data2["Gross Margin"] == 50.0
    assert data2["Profitability"] == "PROFITABLE"

