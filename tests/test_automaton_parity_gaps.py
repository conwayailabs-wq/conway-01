"""Regressions for gaps found by comparing with the upstream Automaton
(Conway-Research/automaton, src/agent/tools.ts executeTool +
src/agent/policy-rules/path-protection.ts).

  * upstream blocks every tool call whose policy decision is not "allow";
    our ACT phase swallowed a policy-gate EXCEPTION at DEBUG level and ran the
    tool on the whitelist alone (a broken gate became no gate);
  * upstream protects the policy/DB/config/constitution files from
    self-modification; our self-coding denylist protected finance/security
    but not the policy engine, the tool executor, the DB layer or the tests,
    and compared paths case-sensitively (Windows paths are not).

Hermetic: no LLM, no network, no signing.
"""
import pytest

from agent_core.context import AgentContext, AgentDecision, AgentIdentity, EconomicSnapshot, StepStatus, \
    SurvivalTier, TaskContext
from agents_store import DEFAULT_AGENT_ID


def _ctx():
    return AgentContext(
        identity=AgentIdentity(agent_id=DEFAULT_AGENT_ID, name="Parity Test"),
        economy=EconomicSnapshot(usdc_balance=5.0, survival_tier=SurvivalTier.NORMAL, cognitive_budget_usd=1.0),
        task=TaskContext(task_id="task_parity", description="parity"),
        max_steps=3,
    )


def test_policy_gate_exception_blocks_the_tool(monkeypatch):
    import agent_core.policy_engine as pe
    import agent_core.tools as tools
    from agent_core.core import AgentCore

    def broken(*a, **k):
        raise RuntimeError("policy store unavailable")

    executed = []
    monkeypatch.setattr(pe.policy_engine, "evaluate_tool", broken)
    monkeypatch.setattr(tools, "execute_tool", lambda *a, **k: executed.append(a) or {"ok": True})
    import agent_core.core as core_mod
    monkeypatch.setattr(core_mod, "execute_tool", lambda *a, **k: executed.append(a) or {"ok": True})

    result = AgentCore().act(AgentDecision(action="audit_balance", arguments={"agent_id": DEFAULT_AGENT_ID},
                                           reason="t", estimated_cost_usd=0.0), _ctx(), step_index=0)
    assert result.status == StepStatus.TOOL_BLOCKED
    assert "fail-closed" in (result.error or "")
    assert executed == []


@pytest.mark.parametrize("target", [
    "agent_core/core.py", "agent_core/policy_engine.py", "agent_core/tools.py",
    "agent_core/injection_defense.py", "agent_core/scheduler_handlers.py", "agent_core/scheduler_repo.py",
    "agent_core/soul.py", "policy/action_policy.py", "database.py", "audit/hash_chain.py", "replication.py",
    "llm/local_llm_gate.py", "tests/test_signer_e2e.py", ".github/workflows/tests.yml",
    "requirements.txt", "pytest.ini",
    # case variants (Windows filesystems are case-insensitive)
    "Finance/signing.py", "SECURITY/signer_policy.py", "Agent_Core/Core.py", "WALLET.PY",
])
def test_self_coding_cannot_touch_policy_execution_or_verification_code(target):
    import agent_core.self_coding as sc

    assert sc.is_financially_protected(target), target


def test_self_coding_still_allows_ordinary_modules():
    import agent_core.self_coding as sc

    assert not sc.is_financially_protected("agent_core/heartbeat.py")
    assert not sc.is_financially_protected("skills/community/content.py")
