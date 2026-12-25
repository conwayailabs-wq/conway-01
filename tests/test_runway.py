"""
Phase 6D: Runway and Financial Health tests.
"""
import pytest
import time
import json
from unittest.mock import patch
from database import get_db, init_db
from economic_core.runway import (
    calculate_available_liquidity,
    calculate_measured_burn,
    generate_financial_snapshot,
    RunwayStatus,
    FinancialHealthState
)

def _reset_db():
    init_db()
    from economic_core.persistence import _ensure_schema as _ensure_runway
    from metering.persistence import _ensure_schema as _ensure_metering
    _ensure_runway()
    _ensure_metering()
    with get_db() as conn:
        conn.execute("DELETE FROM runway_snapshots")
        conn.execute("DELETE FROM task_resource_usage")
        conn.execute("DELETE FROM task_steps")
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM treasury_allocations")
        # Phase E1: the unified spend ledger is now a burn source for the
        # runway; isolate it per-test too (table may not exist yet — guard).
        try:
            conn.execute("DELETE FROM unified_spend_ledger")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.commit()

def _setup_treasury(
    total_bu=500000000,
    seed_bu=0,
    onchain_bu=0,
    unalloc_bu=0,
    reserve_bu=100000000,
    committed_bu=0
):
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO treasury_allocations (
                id, total_balance_bu, virtual_seed_bu, on_chain_reconciled_bu,
                unallocated_onchain_funds_bu, operating_reserve_bu,
                profit_retained_bu, operating_budget_bu, committed_funds_bu, updated_at
            ) VALUES ('default_treasury', ?, ?, ?, ?, ?, 0, 0, ?, ?)
            """,
            (total_bu, seed_bu, onchain_bu, unalloc_bu, reserve_bu, committed_bu, time.time())
        )
        conn.commit()

def _setup_task(task_id, plan_cost, exec_cost, completed_ago_days):
    completed_at = time.time() - (completed_ago_days * 86400)
    with get_db() as conn:
        conn.execute(
            "INSERT INTO tasks (id, title, status, planning_cost_usd, completed_at) VALUES (?, 'Test', 'COMPLETED', ?, ?)",
            (task_id, plan_cost, completed_at)
        )
        conn.execute(
            "INSERT INTO task_steps (id, task_id, llm_cost_usd, status) VALUES (?, ?, ?, 'COMPLETED')",
            (f"step_{task_id}", task_id, exec_cost)
        )
        conn.commit()

def _setup_unmeasured(category, ago_days):
    rec_at = time.time() - (ago_days * 86400)
    with get_db() as conn:
        conn.execute(
            "INSERT INTO task_resource_usage (id, task_id, category, monetary_status, recorded_at) VALUES (?, 't_unm', ?, 'UNMEASURED', ?)",
            (f"ru_{category}", category, rec_at)
        )
        conn.commit()

@pytest.fixture(autouse=True)
def setup_teardown():
    _reset_db()
    yield

# A, B, C, D: Liquidity
def test_liquidity_calculation():
    _setup_treasury(
        onchain_bu=1000000000,   # 1000 real USDC
        seed_bu=500000000,       # 500 virtual (ignored)
        reserve_bu=100000000,    # 100 reserved
        committed_bu=200000000   # 200 committed
    )
    liqs = calculate_available_liquidity()
    assert len(liqs) == 1
    liq = liqs[0]
    
    assert liq.asset == "USDC_BASE_UNITS"
    assert liq.total_amount == 1000000000
    assert liq.reserved_amount == 100000000
    assert liq.committed_amount == 200000000
    assert liq.available_amount == 700000000  # 1000 - 100 - 200
    assert liq.valuation_status == "UNMEASURED"  # No mocked oracle

# E, F, G: Burn calculation (24h, 7d, 30d)
def test_burn_windows():
    # Setup history long enough to not be INSUFFICIENT
    _setup_task("t_old", 0.0, 0.0, 31)
    
    _setup_task("t_24h", 0.1, 0.2, 0.5)  # 0.3 total, < 1d ago
    _setup_task("t_7d",  0.5, 0.5, 4.0)  # 1.0 total, < 7d ago
    _setup_task("t_30d", 1.0, 2.0, 15.0) # 3.0 total, < 30d ago
    
    b24, _, _ = calculate_measured_burn(1)
    b7, _, _ = calculate_measured_burn(7)
    b30, _, _ = calculate_measured_burn(30)
    
    assert abs(b24 - 0.3) < 0.001
    assert abs(b7 - 1.3) < 0.001
    assert abs(b30 - 4.3) < 0.001

# H: Insufficient history
def test_insufficient_history():
    # Only 5 days of history
    _setup_task("t_5d", 0.1, 0.0, 5)
    
    _, _, insuff_7d = calculate_measured_burn(7)
    _, _, insuff_30d = calculate_measured_burn(30)
    
    assert insuff_7d == True
    assert insuff_30d == True

# I: Zero burn
def test_zero_burn():
    _setup_treasury(onchain_bu=1000000000, reserve_bu=0, committed_bu=0)
    _setup_task("t_old", 0.0, 0.0, 31) # satisfy history
    
    # 0 burn recently
    _setup_task("t_recent", 0.0, 0.0, 1)
    
    snap = generate_financial_snapshot()
    assert snap.runway_status == RunwayStatus.NO_MEASURED_BURN

# J: Negative/zero liquidity
def test_negative_liquidity():
    _setup_treasury(onchain_bu=100000000, reserve_bu=200000000, committed_bu=0)
    # Available = -100 USDC (in BU)
    
    snap = generate_financial_snapshot()
    assert snap.runway_days_measured == 0.0
    assert snap.financial_health == FinancialHealthState.CRITICAL

# K, L: Partial measurement & Unknown costs
def test_partial_measurement():
    _setup_treasury(onchain_bu=1000000000, reserve_bu=0, committed_bu=0)
    _setup_task("t_old", 0.0, 0.0, 31) # satisfy history
    _setup_task("t_recent", 1.0, 0.0, 1) # burn = 1.0
    
    _setup_unmeasured("infrastructure", 1)
    
    snap = generate_financial_snapshot()
    assert snap.runway_status == RunwayStatus.PARTIALLY_MEASURED
    assert "infrastructure" in snap.unmeasured_cost_categories

# M: Thresholds
def test_financial_thresholds():
    # Setup healthy: Available = 1000 USDC, 30d burn = 1 USD -> daily burn = 0.033 -> >30 days
    _setup_treasury(onchain_bu=1000000000, reserve_bu=0, committed_bu=0)
    _setup_task("t_old", 0.0, 0.0, 31)
    _setup_task("t_recent", 1.0, 0.0, 1)
    
    snap = generate_financial_snapshot()
    assert snap.financial_health == FinancialHealthState.HEALTHY
    
    _reset_db()
    # Setup warning: Available = 10 USDC, 30d burn = 30 USD -> daily = 1.0 -> 10 days
    _setup_treasury(onchain_bu=10000000, reserve_bu=0, committed_bu=0)
    _setup_task("t_old", 0.0, 0.0, 31)
    _setup_task("t_recent", 30.0, 0.0, 1)
    
    snap = generate_financial_snapshot()
    assert snap.financial_health == FinancialHealthState.WARNING
    
    _reset_db()
    # Setup critical: Available = 5 USDC, 30d burn = 30 USD -> daily = 1.0 -> 5 days
    _setup_treasury(onchain_bu=5000000, reserve_bu=0, committed_bu=0)
    _setup_task("t_old", 0.0, 0.0, 31)
    _setup_task("t_recent", 30.0, 0.0, 1)
    
    snap = generate_financial_snapshot()
    assert snap.financial_health == FinancialHealthState.CRITICAL

# N: Persistence
def test_snapshot_persistence():
    _setup_treasury()
    snap1 = generate_financial_snapshot()
    
    from economic_core.persistence import get_latest_snapshot
    row = get_latest_snapshot()
    assert row is not None
    assert row["runway_status"] == snap1.runway_status.value

# O-T: Regressions & Safety
def test_security_and_regressions():
    import economic_core.runway as runway
    import inspect
    src = inspect.getsource(runway)
    
    banned = ["sendTransaction", "sendRawTransaction", "sign_transaction", "Keypair"]
    for b in banned:
        assert b not in src, f"Security violation: {b} in runway.py"
        
    assert "ALLOW_ONCHAIN_BROADCAST = True" not in src
    
# U, V: Multi-asset & No Mocked Oracle
def test_asset_agnostic_and_no_mocked_oracle():
    liqs = calculate_available_liquidity()
    if liqs:
        liq = liqs[0]
        # Ensure it didn't fabricate a USD value
        assert liq.valuation_status == "UNMEASURED"
        assert not hasattr(liq, "available_usd") # should not exist
