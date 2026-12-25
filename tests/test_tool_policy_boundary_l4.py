"""L-4 regressions (2026-10): the per-tool policy is mandatory at the tool boundary.

Before: only core.act() consulted policy_engine.evaluate_tool. Direct calls to
agent_core.tools.execute_tool ran HIGH-risk tools that cognition quarantines,
learned-skill steps ran on registry.execute without any policy, and the
`__stepN__` input let a caller rewrite a learned skill's persisted arguments.

Hermetic: temp DB (conftest), no network, no money.
"""
import uuid

import pytest

import agent_core.policy_engine as pe
from agent_core.policy_engine import ToolClearance, issue_clearance
from agent_core.tools import ToolBlockedError, _ensure_registry, execute_tool


def _name(prefix):
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


@pytest.fixture
def evaluations(monkeypatch):
    calls = []
    real = pe.policy_engine.evaluate_tool

    def spy(tool, args=None, **kw):
        calls.append(tool)
        return real(tool, args, **kw)

    monkeypatch.setattr(pe.policy_engine, "evaluate_tool", spy)
    return calls


# ── direct calls to the tool boundary ─────────────────────────────────────


@pytest.mark.parametrize("tool,args", [
    ("store_lesson", {"name": "x_lesson", "summary": "s", "provenance": []}),
    ("learn_skill", {"name": "x_skill", "description": "d", "recipe": [{"skill": "noop"}]}),
    ("create_service_invoice", {"task_id": "t", "amount": 1.0}),
    ("transfer_own_token", {"amount": 1}),
])
def test_direct_call_to_a_high_risk_tool_is_quarantined(tool, args, evaluations):
    with pytest.raises(ToolBlockedError, match="Policy quarantine"):
        execute_tool(tool, args)
    assert evaluations == [tool]


def test_direct_call_to_a_non_whitelisted_skill_is_denied():
    with pytest.raises(ToolBlockedError, match="Policy deny"):
        execute_tool("some_learned_skill_name", {})


def test_direct_call_to_a_low_risk_tool_is_evaluated_once_and_runs(evaluations):
    out = execute_tool("noop", {})
    assert out["action"] == "noop" and evaluations == ["noop"]


def test_a_clearance_only_covers_the_exact_call_it_was_issued_for(evaluations):
    cl = issue_clearance("noop", {})
    assert execute_tool("noop", {}, clearance=cl)["action"] == "noop"
    assert evaluations == []                                  # not evaluated twice
    with pytest.raises(ToolBlockedError, match="Policy quarantine"):
        execute_tool("store_lesson", {}, clearance=cl)        # other tool: re-evaluated
    with pytest.raises(ToolBlockedError, match="Policy quarantine"):
        execute_tool("learn_skill", {"name": "a"}, clearance=ToolClearance("learn_skill", "0" * 16))
    assert evaluations == ["store_lesson", "learn_skill"]
    assert execute_tool("noop", {"x": 1}, clearance=cl)["action"] == "noop"   # other args: re-evaluated
    assert evaluations[-1] == "noop"


def test_a_failing_policy_never_runs_the_tool(monkeypatch):
    ran = []
    monkeypatch.setattr(pe.policy_engine, "evaluate_tool", lambda *a, **k: ("deny", "store down"))
    import agent_core.tools as tools
    monkeypatch.setitem(tools.ALLOWED_TOOLS, "noop", lambda args: ran.append(args) or {"ok": True})
    with pytest.raises(ToolBlockedError, match="store down"):
        execute_tool("noop", {})

    def broken(*a, **k):
        raise RuntimeError("policy engine crashed")

    monkeypatch.setattr(pe.policy_engine, "evaluate_tool", broken)
    with pytest.raises(RuntimeError):
        execute_tool("noop", {})
    assert ran == []


def _ctx():
    from agent_core.context import AgentContext, AgentIdentity, EconomicSnapshot, SurvivalTier, TaskContext
    from agents_store import DEFAULT_AGENT_ID

    return AgentContext(
        identity=AgentIdentity(agent_id=DEFAULT_AGENT_ID, name="L4 Test"),
        economy=EconomicSnapshot(usdc_balance=5.0, survival_tier=SurvivalTier.NORMAL, cognitive_budget_usd=1.0),
        task=TaskContext(task_id="task_l4", description="l4"),
        max_steps=3,
    )


def test_core_act_evaluates_each_decision_exactly_once(evaluations):
    from agent_core.context import AgentDecision, StepStatus
    from agent_core.core import AgentCore

    core = AgentCore()
    ok = core.act(AgentDecision(action="noop", arguments={}, reason="t", estimated_cost_usd=0.0), _ctx(), 0)
    assert ok.status == StepStatus.SUCCESS and evaluations == ["noop"]
    blocked = core.act(AgentDecision(action="store_lesson", arguments={}, reason="t", estimated_cost_usd=0.0),
                       _ctx(), 1)
    assert blocked.status == StepStatus.TOOL_BLOCKED and evaluations == ["noop", "store_lesson"]


# ── learned skills ────────────────────────────────────────────────────────


def _learn(name, recipe):
    return _ensure_registry().execute("learn_skill", {"name": name, "description": "t", "recipe": recipe})


def test_learned_skill_steps_go_through_the_policy(evaluations):
    name = _name("mix")
    _learn(name, [{"skill": "noop", "args": {}},
                  {"skill": "store_lesson", "args": {"name": "abc_lesson", "summary": "s", "provenance": []}}])
    evaluations.clear()
    # the registry wraps handler errors: the policy block is the cause
    with pytest.raises(RuntimeError, match=rf"Learned skill '{name}' step 1 blocked: Policy quarantine") as exc:
        _ensure_registry().execute(name, {})
    assert isinstance(exc.value.__cause__, ToolBlockedError)
    assert evaluations == ["noop", "store_lesson"]


def test_learned_skill_of_allowed_steps_runs_with_its_learned_arguments(evaluations):
    name = _name("ok")
    _learn(name, [{"skill": "noop", "args": {}}, {"skill": "audit_balance", "args": {}}])
    evaluations.clear()
    out = _ensure_registry().execute(name, {})
    assert [s["skill"] for s in out["steps"]] == ["noop", "audit_balance"]
    assert evaluations == ["noop", "audit_balance"]


@pytest.mark.parametrize("override", [{"__step0__": {"content": "x"}}, {"__step9__": {}}, {"__steps__": 1}])
def test_external_inputs_cannot_rewrite_learned_steps(override, evaluations):
    name = _name("ovr")
    _learn(name, [{"skill": "record_observation", "args": {"content": "learned text"}}])
    evaluations.clear()
    with pytest.raises(RuntimeError, match="does not accept step overrides") as exc:
        _ensure_registry().execute(name, override)
    assert isinstance(exc.value.__cause__, ValueError)
    assert evaluations == []                                  # nothing evaluated, nothing ran


def test_a_recipe_cannot_reach_a_skill_cognition_cannot_call():
    """memory_append is registered but not whitelisted: a recipe used to run it."""
    name = _name("esc")
    _learn(name, [{"skill": "memory_append", "args": {"content": "x"}}])
    with pytest.raises(RuntimeError, match="Policy deny: Tool 'memory_append' not whitelisted"):
        _ensure_registry().execute(name, {})


# ── system callers no longer use the LLM tool boundary ───────────────────


def test_system_lesson_callers_use_the_internal_entry_point():
    import inspect

    import agent_core.income_learner as il
    import agent_core.self_knowledge as sk

    for mod in (il, sk):
        src = inspect.getsource(mod)
        assert 'execute_tool("store_lesson"' not in src
        assert "store_lesson_internal(" in src
