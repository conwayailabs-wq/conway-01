"""
tests/test_cognitive_economic_integration.py
============================================
Phase 13K — Unit and Integration tests for Cognitive Cost Accounting
"""
import pytest
import time
from unittest.mock import patch

from database import init_db
from agents_store import get_agent
from agent_core.context import AgentContext, AgentIdentity, EconomicSnapshot, TaskContext, SurvivalTier
from agent_core.core import AgentCore
from agent_core.llm_adapter import FakeLLMAdapter
from economic_core.cognitive_cost import get_total_cognitive_cost, get_cognitive_costs_for_task
from economic_core.runway import generate_financial_snapshot
from agent_core.survival import get_survival_state

def _setup_agent(balance: float = 100.0) -> AgentContext:
    init_db()
    
    # Force agent balance for testing
    from database import get_db
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM cognitive_cost_ledger WHERE agent_id = 'test-agent'")
        cursor.execute("UPDATE agents SET usdc_balance = ?, total_revenue = 500.0 WHERE agent_id = 'test-agent'", (balance,))
        if cursor.rowcount == 0:
            cursor.execute("INSERT INTO agents (agent_id, name, status, usdc_balance, total_revenue) VALUES ('test-agent', 'Test Agent', 'ALIVE', ?, 500.0)", (balance,))
        conn.commit()

    import uuid
    t_id = f"t_cog_{uuid.uuid4().hex[:6]}"
    return AgentContext(
        identity=AgentIdentity(agent_id="test-agent"),
        economy=EconomicSnapshot(
            usdc_balance=balance, 
            survival_tier=SurvivalTier.NORMAL,
            cognitive_budget_usd=balance # Make budget equal to balance
        ),
        task=TaskContext(task_id=t_id, description="Cognitive Test"),
    )

def test_13k_01_02_03_inference_generates_cost_and_metadata():
    ctx = _setup_agent(1.0)
    core = AgentCore(llm_adapter=FakeLLMAdapter())
    
    # Run turn
    result = core.run_turn(ctx)
    assert len(result.steps) > 0
    
    costs = get_cognitive_costs_for_task(ctx.task.task_id)
    assert len(costs) > 0
    
    first_cost = costs[0]
    # Check correct amount
    assert first_cost.amount == 0.002
    assert first_cost.provider == "fake"
    assert first_cost.model == "fake-gpt"
    
    # Check token metadata is preserved
    assert first_cost.usage["input_tokens"] == 150
    assert first_cost.usage["output_tokens"] == 50
    assert first_cost.usage["total_tokens"] == 200

def test_13k_04_idempotency_prevents_double_billing():
    # If the exact same operation ID is passed, no double billing
    from economic_core.cognitive_cost import record_cognitive_cost
    ctx = _setup_agent(1.0)
    
    r1 = record_cognitive_cost(
        amount=0.01,
        provider="test",
        model="test-m",
        usage_metadata={},
        task_id="t_idempotent",
        operation_id="op_123",
        agent_id="test-agent"
    )
    assert not r1.idempotent
    
    r2 = record_cognitive_cost(
        amount=0.01,
        provider="test",
        model="test-m",
        usage_metadata={},
        task_id="t_idempotent",
        operation_id="op_123",
        agent_id="test-agent"
    )
    assert r2.idempotent # The second one was ignored!
    
    costs = get_cognitive_costs_for_task("t_idempotent")
    assert len(costs) == 1

def test_13k_05_06_budget_blocks_inference():
    ctx_sufficient = _setup_agent(0.01)
    core = AgentCore(llm_adapter=FakeLLMAdapter())
    
    # Should work
    res = core.run_turn(ctx_sufficient)
    assert res.steps[0].status.value != "BUDGET_EXCEEDED"
    
    ctx_insufficient = _setup_agent(0.0001)
    # Should block
    res_blocked = core.run_turn(ctx_insufficient)
    assert res_blocked.steps[0].status.value == "BUDGET_EXCEEDED"

def test_13k_07_cost_reduces_runway():
    _setup_agent(100.0)
    from agents_store import get_agent
    balance1 = get_agent("test-agent")["usdc_balance"]
    assert balance1 == 100.0
    
    # Deduct huge cost via LLM Mock
    from economic_core.cognitive_cost import record_cognitive_cost
    record_cognitive_cost(
        amount=50.0,
        provider="test",
        model="test-m",
        usage_metadata={},
        task_id="t_runway",
        operation_id="op_runway",
        agent_id="test-agent"
    )
    # Balance is now 50.0 => affects snapshot
    balance2 = get_agent("test-agent")["usdc_balance"]
    assert balance2 == 50.0

def test_13k_08_survival_tier_changes():
    # To test survival tier logic, we mock the snapshot returned by generate_financial_snapshot
    from economic_core.runway import RunwaySnapshot, FinancialHealthState, AssetLiquidity, RunwayStatus
    from agent_core.survival import get_survival_state
    import time

    liquidity = [AssetLiquidity(
        asset="USDC_BASE_UNITS",
        total_amount=100000,
        available_amount=100000,
        reserved_amount=0,
        committed_amount=0,
        valuation_status="STABLE",
    )]

    with patch("agent_core.survival.generate_financial_snapshot") as mock_snap:
        mock_snap.return_value = RunwaySnapshot(
            timestamp=time.time(),
            liquidity=liquidity,
            measured_burn_24h=1.0,
            measured_burn_7d=7.0,
            measured_burn_30d=30.0,
            runway_basis_days=30,
            unmeasured_cost_categories=[],
            runway_days_measured=0.1,
            runway_status=RunwayStatus.MEASURED,
            financial_health=FinancialHealthState.CRITICAL,
        )
        state = get_survival_state()
        assert state["tier"] == SurvivalTier.CRITICAL.value

    
def test_13k_11_revenue_intact():
    ctx = _setup_agent(10.0)
    core = AgentCore(llm_adapter=FakeLLMAdapter())
    core.run_turn(ctx)
    
    agent = get_agent("test-agent")
    assert agent["total_revenue"] == 500.0 # Revenue unaffected by spending

def test_13k_13_14_15_no_blockchain_access():
    core = AgentCore(llm_adapter=FakeLLMAdapter())
    assert not core.has_wallet_access()
    
    import re
    with open("agent_core/core.py") as f:
        content = f.read()
    assert not re.search(r'\bimport wallet\b', content)
    assert not re.search(r'\bfrom wallet\b', content)
    assert not re.search(r'\bKeypair\b', content)
    
    with open("economic_core/cognitive_cost.py") as f:
        content = f.read()
    assert not re.search(r'\bimport wallet\b', content)
    assert not re.search(r'\bfrom wallet\b', content)
    assert not re.search(r'\bKeypair\b', content)
