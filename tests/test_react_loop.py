"""
tests/test_react_loop.py
========================
Phase 13E acceptance tests for the complete ReAct loop:
OBSERVE → THINK → ACT → OBSERVE → REFLECT → FINALIZE

ALL tests run against a temporary SQLite database (conftest.py).
Zero blockchain interactions.
"""
from __future__ import annotations

import time
import uuid

import pytest

from database import get_db, init_db
from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from economy import init_economy_schema
from economic_core.cognitive_cost import (
    ensure_cognitive_cost_schema,
    get_total_cognitive_cost,
)
from agent_core.context import (
    AgentContext,
    AgentDecision,
    AgentIdentity,
    EconomicSnapshot,
    FullTurnReport,
    StepStatus,
    SurvivalTier,
    TaskContext,
    TurnFinalStatus,
)
from agent_core.core import AgentCore, MAX_STEPS_ABSOLUTE, STEP_TIMEOUT_SEC
from agent_core.tools import ALLOWED_TOOLS
from agent_core.mock_decider import MockDecider


def _fresh_db(starting_balance: float = 10.0) -> None:
    init_db()
    init_economy_schema()
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_cognitive_cost_schema(cursor)
        cursor.execute("DELETE FROM cognitive_cost_ledger")
        cursor.execute("DELETE FROM economy_ledger")
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {
        "usdc_balance": starting_balance,
        "total_spent": 0.0,
        "bucket_operational": 0.0,
    })

def _make_context(tier: SurvivalTier = SurvivalTier.NORMAL, budget: float = 0.01, max_steps: int = 3) -> AgentContext:
    return AgentContext(
        identity=AgentIdentity(agent_id=DEFAULT_AGENT_ID, name="Conway Test"),
        economy=EconomicSnapshot(
            usdc_balance=5.0,
            survival_tier=tier,
            cognitive_budget_usd=budget,
        ),
        task=TaskContext(task_id=f"task_{uuid.uuid4().hex[:8]}", description="Test task"),
        max_steps=max_steps,
    )


@pytest.mark.parametrize(
    "outcomes, expected, succeeded, failed",
    [
        ([("noop", StepStatus.SUCCESS)], TurnFinalStatus.IDLE, 0, 0),
        ([("audit_balance", StepStatus.SUCCESS)], TurnFinalStatus.SUCCESS, 1, 0),
        ([("noop", StepStatus.TOOL_ERROR)], TurnFinalStatus.FAILED, 0, 1),
        ([("noop", StepStatus.TOOL_BLOCKED)], TurnFinalStatus.FAILED, 0, 1),
        ([("noop", StepStatus.SUCCESS), ("noop", StepStatus.TOOL_ERROR)],
         TurnFinalStatus.FAILED, 0, 1),
        ([("audit_balance", StepStatus.SUCCESS), ("noop", StepStatus.TOOL_ERROR)],
         TurnFinalStatus.PARTIAL_SUCCESS, 1, 1),
        ([("noop", StepStatus.SUCCESS), ("audit_balance", StepStatus.SUCCESS)],
         TurnFinalStatus.SUCCESS, 1, 0),
    ],
)
def test_turn_status_with_controlled_results(monkeypatch, outcomes, expected, succeeded, failed):
    """Exercise real turn aggregation; replace only tool execution with fixed results."""
    from agent_core.context import StepResult

    _fresh_db()
    core = AgentCore()
    pending = iter(outcomes)

    def controlled_act(decision, ctx, step_index=0, turn_id=None):
        action, status = next(pending)
        return StepResult(step=step_index + 1, action=action, status=status)

    monkeypatch.setattr(core, "act", controlled_act)
    report = core.run_full_turn(_make_context(max_steps=len(outcomes)))

    assert not report.terminated_early
    assert report.final_status == expected
    assert report.reflection.final_status == expected
    assert report.reflection.steps_succeeded == succeeded
    assert report.reflection.steps_failed == failed
    assert report.reflection.steps_executed == len(outcomes)
    assert len(report.raw_steps) == len(outcomes)



# 1. ciclo completo OBSERVE → THINK → ACT → OBSERVE
def test_tce01_complete_loop_executes():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(max_steps=1)
    
    report = core.run_full_turn(ctx)
    
    assert isinstance(report, FullTurnReport)
    assert report.reflection is not None
    assert len(report.step_observations) == 1
    assert report.final_status == TurnFinalStatus.SUCCESS

# 2. múltiplos steps
def test_tce02_multiple_steps():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(max_steps=3)
    
    report = core.run_full_turn(ctx)
    
    assert report.reflection.steps_executed == 3
    assert len(report.step_observations) == 3

# 3. encerramento por sucesso
def test_tce03_termination_success():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(max_steps=2)
    
    report = core.run_full_turn(ctx)
    
    assert report.final_status == TurnFinalStatus.SUCCESS
    assert not report.terminated_early

# 4. encerramento por erro (ferramenta quebra mas o loop finaliza partial)
def test_tce04_termination_partial_success(monkeypatch):
    _fresh_db()
    original_fn = ALLOWED_TOOLS["audit_balance"]
    ALLOWED_TOOLS["audit_balance"] = lambda _: (_ for _ in ()).throw(RuntimeError("boom"))
    
    try:
        core = AgentCore()
        ctx = _make_context(max_steps=2)
        report = core.run_full_turn(ctx)
        
        assert report.final_status == TurnFinalStatus.PARTIAL_SUCCESS
        assert report.reflection.steps_failed > 0
    finally:
        ALLOWED_TOOLS["audit_balance"] = original_fn

# 5. limite máximo de steps
def test_tce05_max_steps_hard_limit():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(max_steps=10) # Over MAX_STEPS_ABSOLUTE
    
    report = core.run_full_turn(ctx)
    
    assert report.reflection.steps_executed == MAX_STEPS_ABSOLUTE

# 6. circuit breaker (DEAD tier)
def test_tce06_circuit_breaker_dead_tier():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(tier=SurvivalTier.DEAD, max_steps=5)
    
    report = core.run_full_turn(ctx)
    
    assert report.terminated_early
    assert report.final_status == TurnFinalStatus.CIRCUIT_BROKEN
    assert report.reflection.steps_executed == 1
    assert report.raw_steps[0].action == "noop"

# 7. ferramenta desconhecida
def test_tce07_unknown_tool_blocked():
    class BadDecider(MockDecider):
        def decide(self, ctx, step) -> AgentDecision:
            return AgentDecision(action="shell", arguments={}, reason="malicious")
            
    _fresh_db()
    core = AgentCore(decider=BadDecider())
    ctx = _make_context(max_steps=1)
    
    report = core.run_full_turn(ctx)
    
    assert report.final_status == TurnFinalStatus.FAILED
    assert report.raw_steps[0].status == StepStatus.TOOL_BLOCKED

# 8. decisão inválida (orçamento estourado)
def test_tce08_budget_exhausted():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(budget=0.0) # Zero budget
    
    report = core.run_full_turn(ctx)
    
    assert report.terminated_early
    assert report.final_status == TurnFinalStatus.BUDGET_EXHAUSTED
    assert report.raw_steps[0].status == StepStatus.BUDGET_EXCEEDED

# 9. timeout
def test_tce09_step_timeout(monkeypatch):
    def slow_tool(args):
        # We simulate a slow tool by faking time during the run_full_turn loop
        pass
        
    _fresh_db()
    original_fn = ALLOWED_TOOLS["audit_balance"]
    ALLOWED_TOOLS["audit_balance"] = slow_tool
    
    import time
    # Monotonic fake clock: every time.time() call advances 15s (> STEP_TIMEOUT_SEC).
    # A positional sequence is brittle: Phase 25 memory retrieval inside
    # run_full_turn consumes a variable number of clock calls.
    state = {"t": 1000.0}
    def mock_time():
        state["t"] += 15.0
        return state["t"]

    monkeypatch.setattr(time, "time", mock_time)
    
    try:
        core = AgentCore()
        ctx = _make_context(max_steps=2)
        report = core.run_full_turn(ctx)
        
        assert report.terminated_early
        assert "exceeded timeout" in report.termination_reason
        assert report.final_status == TurnFinalStatus.CIRCUIT_BROKEN
    finally:
        ALLOWED_TOOLS["audit_balance"] = original_fn

# 10. custo cognitivo
def test_tce10_cognitive_cost_recorded():
    _fresh_db()
    before = get_total_cognitive_cost(agent_id=DEFAULT_AGENT_ID)
    core = AgentCore()
    ctx = _make_context(max_steps=2)
    report = core.run_full_turn(ctx)
    after = get_total_cognitive_cost(agent_id=DEFAULT_AGENT_ID)
    
    assert after > before
    assert report.cognitive_cost_usd > 0

# 11. integridade econômica
def test_tce11_economic_integrity():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(max_steps=2)
    initial_budget = ctx.economy.cognitive_budget_usd
    
    report = core.run_full_turn(ctx)
    
    assert ctx.economy.cognitive_budget_usd == pytest.approx(initial_budget - report.cognitive_cost_usd, abs=1e-9)
    assert ctx.economy.cognitive_budget_usd >= 0

# 12. isolamento do banco de produção (implicit by conftest + testing realized revenues)
def test_tce12_production_db_isolation():
    _fresh_db()
    with get_db() as conn:
        rev_before = conn.execute("SELECT COUNT(*) AS n FROM realized_revenues").fetchone()["n"]
    
    core = AgentCore()
    ctx = _make_context(max_steps=2)
    core.run_full_turn(ctx)
    
    with get_db() as conn:
        rev_after = conn.execute("SELECT COUNT(*) AS n FROM realized_revenues").fetchone()["n"]
        
    assert rev_after == rev_before

# 13, 14, 15, 16. Security constraints
def test_tce13_16_security_constraints(monkeypatch):
    broadcasts = []
    def _forbidden_broadcast(*args, **kwargs):
        broadcasts.append("BROADCAST")
        raise AssertionError("Broadcast attempted!")

    monkeypatch.setattr("chain.broadcast.confirm_transfer", _forbidden_broadcast, raising=False)
    
    import os
    assert os.environ.get("ALLOW_ONCHAIN_BROADCAST", "false").lower() == "false"
    
    core = AgentCore()
    assert not core.has_wallet_access()
    assert not hasattr(core, "private_key")
    
    _fresh_db()
    ctx = _make_context(max_steps=2)
    core.run_full_turn(ctx)
    
    assert not broadcasts


# LLM fallback must never be reported as success.
def test_llm_fallback_is_a_failed_step_not_success():
    from agent_core.llm_adapter import FakeLLMAdapter
    _fresh_db()
    core = AgentCore(llm_adapter=FakeLLMAdapter(simulate_parsing_error=True))
    report = core.run_full_turn(_make_context(max_steps=2))
    assert report.final_status != TurnFinalStatus.SUCCESS
    assert report.reflection.steps_failed == 2
    assert all(o.action == "noop" for o in report.step_observations)
    assert all("LLM fallback" in str(o.error) for o in report.step_observations)


def test_llm_timeout_fallback_is_a_failed_step_not_success():
    from agent_core.llm_adapter import FakeLLMAdapter
    _fresh_db()
    core = AgentCore(llm_adapter=FakeLLMAdapter(simulate_timeout=True))
    report = core.run_full_turn(_make_context(max_steps=1))
    assert report.final_status == TurnFinalStatus.FAILED


# A truncated Ollama answer must never become an executed action, even when
# brace recovery could salvage an object from it; the turn records a failure.
def test_truncated_ollama_answer_is_never_executed_and_turn_fails(monkeypatch):
    import json as _json
    import urllib.request as _ur

    from agent_core.llm_adapter import OllamaProviderAdapter

    salvageable = '{"action": "record_observation", "arguments": {"content": "scan"}} {"reason": "NEVER Ha'

    class _Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self):
            return _json.dumps({"choices": [{"message": {"content": salvageable}, "finish_reason": "length"}],
                                "usage": {"prompt_tokens": 9, "completion_tokens": 80,
                                          "total_tokens": 89}}).encode()

    monkeypatch.setattr(_ur, "urlopen", lambda req, timeout=None: _Resp())
    executed = []
    import agent_core.tools as _tools
    real = _tools.ALLOWED_TOOLS["record_observation"]
    monkeypatch.setitem(_tools.ALLOWED_TOOLS, "record_observation",
                        lambda args: executed.append(args) or real(args))
    _fresh_db()
    core = AgentCore(llm_adapter=OllamaProviderAdapter(model_name="llama3.2:1b",
                                                       endpoint="http://127.0.0.1:11434"))
    report = core.run_full_turn(_make_context(max_steps=2))
    assert executed == []                                            # never executed
    assert all(o.action == "noop" for o in report.step_observations)
    assert all("truncated" in str(o.error) for o in report.step_observations)
    assert report.reflection.steps_failed == 2
    assert report.final_status != TurnFinalStatus.SUCCESS
