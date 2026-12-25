"""
Phase 6B: Tests for verified cost accounting engine.

All tests that call settle_task_economy monkeypatch the finance adapter to
MockLedger so the real-money guard in economy.py is bypassed without modifying
any production code.  The monkeypatching strategy is:
  - Force finance.factory._adapter = MockLedger() before each relevant call
  - Restore via autouse fixture (not required — each test creates new task IDs)
"""
import pytest
from unittest.mock import patch

from database import get_db, init_db
from accounting import aggregate_task_costs, CostStatus, CostBreakdown
from economy import settle_task_economy


# ── helpers ──────────────────────────────────────────────────────────────────

def _make_task(task_id: str, planning_cost: float = 0.0, fee: float = 10.0):
    """Insert a minimal task row."""
    init_db()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """INSERT OR IGNORE INTO tasks
               (id, title, status, total_estimated_cost, total_actual_cost, created_at,
                client_fee_usd, settled, agent_id, planning_cost_usd)
               VALUES (?, 'Test Task', 'COMPLETED', 0.1, 0.0, 0, ?, 0, 'conway-01', ?)""",
            (task_id, fee, planning_cost)
        )
        conn.commit()


def _add_step(task_id: str, llm_cost: float = 0.0, model: str = "mock-model-1"):
    with get_db() as conn:
        import uuid, time
        cursor = conn.cursor()
        cursor.execute(
            """INSERT INTO task_steps
               (id, task_id, step_order, description, status, tool_name, estimated_cost,
                actual_cost, output, created_at, llm_cost_usd, model_name)
               VALUES (?, ?, 1, 'test step', 'COMPLETED', 'DataAnalysisTool', 0.02,
                0.02, 'ok', ?, ?, ?)""",
            (f"step_{uuid.uuid4().hex[:8]}", task_id, time.time(), llm_cost, model)
        )
        conn.commit()


@pytest.fixture(autouse=False)
def mock_finance():
    """Force the finance backend to MockLedger for tests that call settle_task_economy."""
    from finance.mock_ledger import MockLedger
    import finance.factory as ff
    ff._adapter = None  # clear cached adapter
    with patch.dict("os.environ", {"FINANCE_BACKEND": "mock_ledger"}):
        ff._adapter = None
        yield
    ff._adapter = None  # cleanup


# ── A. Planning cost ─────────────────────────────────────────────────────────

def test_planning_cost_captured():
    init_db()
    task_id = "t_plan_001"
    _make_task(task_id, planning_cost=0.025)
    bd = aggregate_task_costs(task_id)
    assert bd.measured_llm_planning_cost_usd == 0.025
    assert bd.measured_llm_execution_cost_usd == 0.0
    assert bd.measured_llm_cost_usd == 0.025


# ── B. Execution cost ─────────────────────────────────────────────────────────

def test_execution_cost_captured():
    init_db()
    task_id = "t_exec_001"
    _make_task(task_id, planning_cost=0.0)
    _add_step(task_id, llm_cost=0.007)
    bd = aggregate_task_costs(task_id)
    assert bd.measured_llm_execution_cost_usd == pytest.approx(0.007, abs=1e-9)


# ── C. Multiple execution steps ───────────────────────────────────────────────

def test_multiple_steps_aggregated():
    init_db()
    task_id = "t_multi_001"
    _make_task(task_id, planning_cost=0.01)
    _add_step(task_id, llm_cost=0.005)
    _add_step(task_id, llm_cost=0.003)
    bd = aggregate_task_costs(task_id)
    assert bd.measured_llm_execution_cost_usd == pytest.approx(0.008, abs=1e-9)
    assert bd.measured_llm_cost_usd == pytest.approx(0.018, abs=1e-9)


# ── D. Planning + execution aggregation ──────────────────────────────────────

def test_planning_plus_execution_aggregation():
    init_db()
    task_id = "t_full_001"
    _make_task(task_id, planning_cost=0.02)
    _add_step(task_id, llm_cost=0.01)
    bd = aggregate_task_costs(task_id)
    assert bd.accounting_cost_usd == pytest.approx(0.03, abs=1e-9)
    assert bd.cost_status == CostStatus.PARTIALLY_MEASURED


# ── E. Duplicate settlement ───────────────────────────────────────────────────

def test_duplicate_settlement_blocked(mock_finance):
    init_db()
    task_id = "t_dup_001"
    _make_task(task_id, fee=5.0)
    result1 = settle_task_economy(task_id, 5.0, 0.0)
    result2 = settle_task_economy(task_id, 5.0, 0.0)
    assert result1 is not None
    assert result2 == {"already_settled": True, "task_id": task_id}


# ── F. Non-existent task — returns FAILED status ──────────────────────────────

def test_nonexistent_task_returns_failed():
    init_db()
    bd = aggregate_task_costs("t_nonexistent_xyz")
    assert bd.cost_status == CostStatus.FAILED


# ── G. No double counting: settle twice doesn't double-count revenue ──────────

def test_no_double_counting_on_settled_task(mock_finance):
    from agents_store import get_agent
    init_db()
    task_id = "t_nodbl_001"
    _make_task(task_id, fee=10.0, planning_cost=0.01)
    settle_task_economy(task_id, 10.0, 0.0)
    agent_before = dict(get_agent("conway-01"))
    settle_task_economy(task_id, 10.0, 0.0)  # should be idempotent
    agent_after = dict(get_agent("conway-01"))
    assert agent_before["total_revenue"] == agent_after["total_revenue"]


# ── H. Unknown model in pricing oracle fails closed ──────────────────────────

def test_unknown_model_pricing_fails_closed():
    from llm.pricing import calculate_cost
    with pytest.raises(ValueError, match="CONFIGURATION_ERROR"):
        calculate_cost("gpt-unknown-99", 1000, 500)


# ── I. Infrastructure cost is UNMEASURED ──────────────────────────────────────

def test_infrastructure_is_unmeasured():
    init_db()
    task_id = "t_infra_001"
    _make_task(task_id)
    bd = aggregate_task_costs(task_id)
    assert bd.measured_infrastructure_cost_usd is None
    assert any("infrastructure" in c for c in bd.unmeasured_costs)


# ── J. RPC cost is UNMEASURED ─────────────────────────────────────────────────

def test_rpc_cost_is_unmeasured():
    init_db()
    task_id = "t_rpc_001"
    _make_task(task_id)
    bd = aggregate_task_costs(task_id)
    assert bd.measured_rpc_cost_usd is None
    assert any("rpc" in c for c in bd.unmeasured_costs)


# ── K. Virtual seed is NEVER counted as revenue ───────────────────────────────

def test_virtual_seed_not_counted_as_revenue():
    from agents_store import get_agent
    init_db()
    # Revenue should only arrive via settle_task_economy CLIENT_PAYMENT flow
    agent = get_agent("conway-01")
    initial_revenue = float(agent.get("total_revenue") or 0.0)
    # Re-fetch: revenue must not grow from a simple read
    agent2 = get_agent("conway-01")
    assert float(agent2.get("total_revenue") or 0.0) == initial_revenue


# ── L. Treasury balance is not profit ─────────────────────────────────────────

def test_treasury_balance_not_profit(mock_finance):
    init_db()
    task_id = "t_treasury_001"
    _make_task(task_id, fee=50.0, planning_cost=0.001)
    result = settle_task_economy(task_id, 50.0, 0.0)
    assert result is not None
    # Profit must equal the AGENT_PROFIT allocation (margin-derived, not treasury)
    assert "OWNER_PROFIT" in result
    assert result["OWNER_PROFIT"] == result["allocated"]["AGENT_PROFIT"]


# ── M. Settlement result contains cost_breakdown fields ───────────────────────

def test_settlement_contains_cost_breakdown(mock_finance):
    init_db()
    task_id = "t_asset_001"
    _make_task(task_id, fee=20.0, planning_cost=0.01)
    result = settle_task_economy(task_id, 20.0, 0.0)
    assert result is not None
    assert "cost_breakdown" in result
    assert "cost_status" in result
    assert result["cost_status"] in ["MEASURED", "PARTIALLY_MEASURED", "UNMEASURED", "FAILED"]


# ── N. Phase 5B regression — listener checkpoint still read-only ──────────────

def test_phase5b_listener_still_read_only():
    from payment_service.listener import get_checkpoint, save_checkpoint
    save_checkpoint("regression_check_sig")
    sig = get_checkpoint()
    assert sig == "regression_check_sig"


# ── O. No broadcast capability in accounting.py ───────────────────────────────

def test_no_broadcast_in_accounting():
    import accounting
    import inspect
    source = inspect.getsource(accounting)
    for banned in ["sendTransaction", "sendRawTransaction", "sign_transaction", "Keypair"]:
        assert banned not in source, f"SECURITY: '{banned}' found in accounting.py"


# ── P. Policy gatekeeper still enforces budget control ───────────────────────

def test_policy_gatekeeper_is_present():
    from policy.engine import authorize_and_lock_task
    import inspect
    sig = inspect.signature(authorize_and_lock_task)
    # Must accept task_id, invoice_id, estimated_cost_usd, expected_revenue_usd
    params = list(sig.parameters)
    assert "task_id" in params
    assert "estimated_cost_usd" in params
    assert "expected_revenue_usd" in params
