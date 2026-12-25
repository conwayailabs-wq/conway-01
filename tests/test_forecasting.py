"""
Phase 6E: Adversarial financial forecasting tests (A through T).
"""
import time
import pytest
from database import get_db, init_db
from metering.persistence import _ensure_schema as _ensure_metering
from economic_core.persistence import _ensure_schema as _ensure_runway_schema
from economic_core.forecast_persistence import _ensure_schema as _ensure_forecast_schema
from economic_core.forecasting import (
    generate_forecast,
    ForecastStatus,
    ForecastConfidence,
)
from economic_core.runway import (
    calculate_available_liquidity,
    generate_financial_snapshot,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _reset_db():
    init_db()
    _ensure_runway_schema()
    _ensure_metering()
    _ensure_forecast_schema()
    with get_db() as conn:
        conn.execute("DELETE FROM forecast_snapshots")
        conn.execute("DELETE FROM runway_snapshots")
        conn.execute("DELETE FROM task_resource_usage")
        conn.execute("DELETE FROM task_steps")
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM treasury_allocations")
        conn.commit()


def _setup_treasury(onchain_bu=0, seed_bu=0, unalloc_bu=0, reserve_bu=0, committed_bu=0):
    with get_db() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO treasury_allocations (
                   id, total_balance_bu, virtual_seed_bu, on_chain_reconciled_bu,
                   unallocated_onchain_funds_bu, operating_reserve_bu,
                   profit_retained_bu, operating_budget_bu, committed_funds_bu, updated_at
               ) VALUES ('default_treasury', ?, ?, ?, ?, ?, 0, 0, ?, ?)""",
            (onchain_bu + seed_bu, seed_bu, onchain_bu, unalloc_bu, reserve_bu, committed_bu, time.time()),
        )
        conn.commit()


def _add_task(task_id, plan_cost, exec_cost, completed_ago_days):
    completed_at = time.time() - (completed_ago_days * 86400)
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO tasks (id, title, status, planning_cost_usd, completed_at) VALUES (?, 'T', 'COMPLETED', ?, ?)",
            (task_id, plan_cost, completed_at),
        )
        conn.execute(
            "INSERT OR IGNORE INTO task_steps (id, task_id, llm_cost_usd, status) VALUES (?, ?, ?, 'COMPLETED')",
            (f"s_{task_id}", task_id, exec_cost),
        )
        conn.commit()


def _old_history():
    """Insert an anchor task >30d ago to satisfy sufficient-history check."""
    _add_task("t_anchor", 0.0, 0.0, 35)


@pytest.fixture(autouse=True)
def reset():
    _reset_db()
    yield


# ---------------------------------------------------------------------------
# A. Virtual seed cannot improve forecast
# ---------------------------------------------------------------------------

def test_A_virtual_seed_cannot_improve_forecast():
    _setup_treasury(onchain_bu=0, seed_bu=500_000_000)
    _old_history()
    snap = generate_forecast()
    assert snap.available_liquidity_usd <= 0


# ---------------------------------------------------------------------------
# B. Virtual seed cannot improve runway
# ---------------------------------------------------------------------------

def test_B_virtual_seed_cannot_improve_runway():
    _old_history()
    _add_task("t_burn", 0.0, 1.0, 1)

    _setup_treasury(onchain_bu=0, seed_bu=500_000_000)
    snap1 = generate_forecast()

    _setup_treasury(onchain_bu=0, seed_bu=999_999_999_999)
    snap2 = generate_forecast()

    assert snap1.baseline.runway_days == snap2.baseline.runway_days
    assert snap1.best_case.runway_days == snap2.best_case.runway_days
    assert snap1.worst_case.runway_days == snap2.worst_case.runway_days


# ---------------------------------------------------------------------------
# C. Unallocated funds cannot improve forecast liquidity
# ---------------------------------------------------------------------------

def test_C_unallocated_funds_cannot_improve_forecast_liquidity():
    _setup_treasury(onchain_bu=0, unalloc_bu=999_999_999)
    _old_history()
    snap = generate_forecast()
    assert snap.available_liquidity_usd <= 0


# ---------------------------------------------------------------------------
# D. Reserve cannot be spent in forecast
# ---------------------------------------------------------------------------

def test_D_reserve_excluded_from_forecast():
    # 500M BU on-chain = 500 USDC, reserve = 300M BU = 300 USDC
    _setup_treasury(onchain_bu=500_000_000, reserve_bu=300_000_000)
    _old_history()
    _add_task("t_burn", 1.0, 0.0, 1)
    snap = generate_forecast()
    # available = (500M - 300M) / 1e6 = 200 USDC
    assert abs(snap.available_liquidity_usd - 200.0) < 0.001
    assert snap.operating_reserve_bu == 300_000_000


# ---------------------------------------------------------------------------
# E. Committed funds cannot be spent in forecast
# ---------------------------------------------------------------------------

def test_E_committed_funds_excluded_from_forecast():
    # 500M BU on-chain = 500 USDC, committed = 200M BU = 200 USDC
    _setup_treasury(onchain_bu=500_000_000, committed_bu=200_000_000)
    _old_history()
    _add_task("t_burn", 1.0, 0.0, 1)
    snap = generate_forecast()
    # available = (500M - 200M) / 1e6 = 300 USDC
    assert abs(snap.available_liquidity_usd - 300.0) < 0.001
    assert snap.committed_funds_bu == 200_000_000


# ---------------------------------------------------------------------------
# F. Negative liquidity produces zero runway
# ---------------------------------------------------------------------------

def test_F_negative_liquidity_produces_zero_runway():
    _setup_treasury(onchain_bu=0, reserve_bu=100_000_000)
    _old_history()
    _add_task("t_burn", 10.0, 0.0, 1)
    snap = generate_forecast()
    assert snap.baseline.runway_days == 0.0
    assert snap.best_case.runway_days == 0.0
    assert snap.worst_case.runway_days == 0.0


# ---------------------------------------------------------------------------
# G. Zero burn produces NO_MEASURED_BURN
# ---------------------------------------------------------------------------

def test_G_zero_burn_no_measured_burn():
    _setup_treasury(onchain_bu=1_000_000_000)
    _old_history()
    # No actual spend tasks
    snap = generate_forecast()
    assert snap.forecast_status == ForecastStatus.NO_MEASURED_BURN
    assert snap.baseline.runway_days == 0.0


# ---------------------------------------------------------------------------
# H. Insufficient history fails closed
# ---------------------------------------------------------------------------

def test_H_insufficient_history_fails_closed():
    _setup_treasury(onchain_bu=1_000_000_000)
    # Only 5 days of history - no anchor task
    _add_task("t_recent", 1.0, 0.0, 5)
    snap = generate_forecast()
    assert snap.forecast_status == ForecastStatus.INSUFFICIENT_DATA
    assert snap.confidence in (ForecastConfidence.LOW, ForecastConfidence.UNKNOWN)
    # Must NOT produce a fabricated runway
    assert snap.baseline.runway_days == 0.0 or snap.baseline.projected_daily_burn == 0.0


# ---------------------------------------------------------------------------
# I. Real measured costs increase projected burn
# ---------------------------------------------------------------------------

def test_I_real_costs_increase_projected_burn():
    _old_history()
    _setup_treasury(onchain_bu=1_000_000_000)

    # No spend
    snap_no_spend = generate_forecast()

    # Add real spend
    _add_task("t_spend", 5.0, 5.0, 1)
    snap_with_spend = generate_forecast()

    # 30d baseline should now be higher
    assert snap_with_spend.baseline.projected_daily_burn > snap_no_spend.baseline.projected_daily_burn


# ---------------------------------------------------------------------------
# J. Real revenue increases eligible liquidity
# ---------------------------------------------------------------------------

def test_J_real_revenue_increases_eligible_liquidity():
    _setup_treasury(onchain_bu=0, reserve_bu=0)
    snap_before = generate_forecast()
    avail_before = snap_before.available_liquidity_usd

    # Simulate reconciled on-chain payment
    with get_db() as conn:
        conn.execute(
            "UPDATE treasury_allocations SET on_chain_reconciled_bu = 500000000 WHERE id = 'default_treasury'"
        )
        conn.commit()

    snap_after = generate_forecast()
    assert snap_after.available_liquidity_usd > avail_before
    assert abs(snap_after.available_liquidity_usd - 500.0) < 0.001


# ---------------------------------------------------------------------------
# K. No USD oracle — valuation remains UNMEASURED
# ---------------------------------------------------------------------------

def test_K_no_usd_oracle():
    _setup_treasury(onchain_bu=1_000_000_000)
    snap = generate_forecast()
    assert snap.valuation_status == "UNMEASURED"
    for liq in snap.liquidity:
        assert liq.valuation_status == "UNMEASURED"


# ---------------------------------------------------------------------------
# L. Best/baseline/worst are deterministic
# ---------------------------------------------------------------------------

def test_L_scenarios_are_deterministic():
    _old_history()
    _setup_treasury(onchain_bu=1_000_000_000)
    _add_task("t_s", 3.0, 3.0, 1)

    snap1 = generate_forecast()
    snap2 = generate_forecast()

    assert snap1.baseline.projected_daily_burn == snap2.baseline.projected_daily_burn
    assert snap1.best_case.runway_days == snap2.best_case.runway_days
    assert snap1.worst_case.runway_days == snap2.worst_case.runway_days


def test_L_best_le_baseline_le_worst():
    _old_history()
    _setup_treasury(onchain_bu=1_000_000_000)
    _add_task("t_s1", 1.0, 1.0, 25)   # slower burn 30d ago
    _add_task("t_s2", 5.0, 5.0, 1)    # faster burn recently (24h)

    snap = generate_forecast()
    # best_case burn <= baseline <= worst_case
    assert snap.best_case.projected_daily_burn <= snap.baseline.projected_daily_burn <= snap.worst_case.projected_daily_burn


# ---------------------------------------------------------------------------
# M. Forecast persistence survives restart
# ---------------------------------------------------------------------------

def test_M_forecast_persistence():
    _setup_treasury(onchain_bu=500_000_000)
    snap = generate_forecast()

    from economic_core.forecast_persistence import get_latest_forecast
    row = get_latest_forecast()
    assert row is not None
    assert row["forecast_status"] == snap.forecast_status.value
    assert row["confidence"] == snap.confidence.value


# ---------------------------------------------------------------------------
# N–R: Regressions — prior phases unchanged
# ---------------------------------------------------------------------------

def test_N_phase_5b_listener_unchanged():
    import payment_service.listener as listener_mod
    import inspect
    src = inspect.getsource(listener_mod)
    assert "getSignaturesForAddress" in src   # still reads signatures
    for banned in ["sendTransaction", "sendRawTransaction", "sign_transaction"]:
        # sign_transaction exists in reconciliation.py but not listener.py
        assert banned not in src


def test_O_phase_6a_token_metering_unchanged():
    from llm.client import get_llm_provider
    provider = get_llm_provider()
    assert hasattr(provider, "generate_completion")


def test_P_phase_6b_accounting_unchanged():
    from accounting import aggregate_task_costs, CostStatus
    _add_task("t_acc", 0.01, 0.02, 1)
    result = aggregate_task_costs("t_acc")
    assert hasattr(result, "measured_llm_cost_usd")
    assert hasattr(result, "cost_status")


def test_Q_phase_6c_resource_metering_unchanged():
    from metering.resource_meter import ResourceMeter
    import time as _t
    with ResourceMeter("test_regression") as m:
        _t.sleep(0.01)
    assert m.sample is not None
    assert m.sample.wall_time_ms > 0


def test_R_phase_6d_runway_unchanged():
    _setup_treasury(onchain_bu=1_000_000_000)
    snap = generate_financial_snapshot()
    assert hasattr(snap, "runway_status")
    assert hasattr(snap, "financial_health")


# ---------------------------------------------------------------------------
# S. No policy bypass
# ---------------------------------------------------------------------------

def test_S_no_policy_bypass():
    import economic_core.forecasting as fc_mod
    import inspect
    src = inspect.getsource(fc_mod)
    for bypass in ["authorize_task_execution", "bypass", "FORCE_ALLOW"]:
        assert bypass not in src, f"Policy bypass found: {bypass}"


# ---------------------------------------------------------------------------
# T. No autonomous spending path
# ---------------------------------------------------------------------------

def test_T_no_autonomous_spending():
    import economic_core.forecasting as fc_mod
    import economic_core.forecast_persistence as fp_mod
    import inspect
    for mod in [fc_mod, fp_mod]:
        src = inspect.getsource(mod)
        for banned in [
            "sendTransaction", "sendRawTransaction", "sign_transaction",
            "Keypair", "private_key", "secret_key",
            "stage_usdc_transfer", "approve_transaction", "wallet",
        ]:
            assert banned not in src, f"Autonomous spending path found: '{banned}' in {mod.__name__}"
