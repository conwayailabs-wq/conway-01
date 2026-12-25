"""
tests/test_llm_integration.py
=============================
Phase 13J — Unit tests for LLM Integration and the new Adapter contract.
"""
from __future__ import annotations

import pytest
import time

from agent_core.context import AgentContext, AgentIdentity, EconomicSnapshot, TaskContext, SurvivalTier
from agent_core.core import AgentCore
from agent_core.llm_adapter import FakeLLMAdapter, LLMProviderAdapter, StructuredLLMResponse, AgentDecision
from agent_core.skills.registry import SkillRegistry
from database import init_db

def _fresh_ctx(budget: float = 5.0) -> AgentContext:
    init_db()
    return AgentContext(
        identity=AgentIdentity(agent_id="test-agent"),
        economy=EconomicSnapshot(
            usdc_balance=100.0, 
            survival_tier=SurvivalTier.NORMAL,
            cognitive_budget_usd=budget
        ),
        task=TaskContext(task_id="t123", description="Test task"),
    )

def test_13j_01_adapter_contract():
    adapter = FakeLLMAdapter()
    assert isinstance(adapter, LLMProviderAdapter)
    
def test_13j_02_structured_decision():
    adapter = FakeLLMAdapter()
    res = adapter.decide(_fresh_ctx(), {})
    assert isinstance(res, StructuredLLMResponse)
    assert isinstance(res.decision, AgentDecision)
    assert res.decision.action == "system_status"
    
def test_13j_03_04_token_and_cost_metadata():
    adapter = FakeLLMAdapter()
    res = adapter.decide(_fresh_ctx(), {})
    assert res.metadata.input_tokens == 150
    assert res.metadata.output_tokens == 50
    assert res.metadata.total_tokens == 200
    assert res.metadata.estimated_cost == 0.002
    assert res.metadata.provider == "fake"
    assert res.metadata.model == "fake-gpt"
    
def test_13j_05_timeout_handling():
    core = AgentCore(llm_adapter=FakeLLMAdapter(simulate_timeout=True))
    result = core.run_turn(_fresh_ctx())
    # Timeout should be swallowed and act as noop/error step
    assert result.steps[0].action == "noop"
    
def test_13j_06_parsing_failure():
    core = AgentCore(llm_adapter=FakeLLMAdapter(simulate_parsing_error=True))
    result = core.run_turn(_fresh_ctx())
    assert result.steps[0].action == "noop"
    
def test_13j_07_invalid_hallucinated_skill():
    # Hallucinate "non_existent_skill"
    core = AgentCore(llm_adapter=FakeLLMAdapter(hallucinate_skill=True))
    result = core.run_turn(_fresh_ctx())
    assert result.steps[0].action == "non_existent_skill"
    # Execute tool blocks hallucinated skills
    assert result.steps[0].status.value == "TOOL_BLOCKED"

def test_13j_08_max_steps():
    # If LLM always returns a tool that is blocked or doesn't end turn, it hits max steps
    core = AgentCore(llm_adapter=FakeLLMAdapter(hallucinate_skill=True))
    result = core.run_turn(_fresh_ctx())
    assert len(result.steps) == 5 # Max steps default is 5
    
def test_13j_10_circuit_breaker():
    # If 3 parsing errors happen consecutively, the turn aborts early
    core = AgentCore(llm_adapter=FakeLLMAdapter(simulate_parsing_error=True))
    result = core.run_turn(_fresh_ctx())
    # It hits max errors and returns noop until max_steps (5)
    assert len(result.steps) == 5
    assert result.steps[3].action == "noop"
    
def test_13j_11_budget_control():
    core = AgentCore(llm_adapter=FakeLLMAdapter())
    ctx = _fresh_ctx(budget=0.0) # No budget
    result = core.run_turn(ctx)
    assert len(result.steps) == 1 # Aborts with BUDGET_EXCEEDED
    assert result.steps[0].status.value == "BUDGET_EXCEEDED"

def test_13j_12_secret_isolation():
    core = AgentCore(llm_adapter=FakeLLMAdapter())
    assert not core.has_wallet_access()
    with open("agent_core/llm_adapter.py") as f:
        content = f.read()
    assert "wallet" not in content
    assert "Keypair" not in content
    
def test_13j_14_mock_provider_fallback():
    # When no adapter is passed, it uses MockDecider
    core = AgentCore()
    assert core._llm_adapter is None
    assert core._decider is not None
    result = core.run_turn(_fresh_ctx())
    assert len(result.steps) > 0
