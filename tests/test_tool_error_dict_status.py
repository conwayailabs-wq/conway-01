"""A tool that RETURNS {"error": ...} failed: AgentCore.act must not record it
as SUCCESS (Phase 1 soak, 2026-10-13: web_research refused by the egress
allowlist returned an error dict, the step counted as SUCCESS and the
KNOWLEDGE_WORK task was completed on a failed step)."""
import pytest

import agent_core.core as core_mod
from agent_core.context import AgentContext, AgentDecision, AgentIdentity, EconomicSnapshot, StepStatus
from agent_core.core import AgentCore


def _act(monkeypatch, output):
    monkeypatch.setattr(core_mod, "execute_tool", lambda *a, **k: output)
    core = AgentCore()
    ctx = AgentContext(identity=AgentIdentity(agent_id="test_agent", name="Test Agent"),
                       economy=EconomicSnapshot(usdc_balance=10.0))
    return core.act(AgentDecision(action="check_earnings", arguments={}, estimated_cost_usd=0.0),
                    ctx, step_index=0)


@pytest.mark.parametrize("output", [
    {"error": "web_research: host is not in the configured allowlist"},
    {"success": False, "error": "boom"},
    {"error": "x", "runway_days": 0.0, "financial_health": "UNKNOWN"},
])
def test_error_dict_is_a_tool_error(monkeypatch, output):
    r = _act(monkeypatch, output)
    assert r.status == StepStatus.TOOL_ERROR
    assert r.error == str(output["error"])
    assert r.output is None


@pytest.mark.parametrize("output", [
    {"total_revenue": 0.0, "open_invoices": 2},
    {"status": "SUCCESS", "error": None},
    {"error": ""},
    "plain text result",
    ["a", "b"],
    None,
])
def test_real_results_stay_success(monkeypatch, output):
    r = _act(monkeypatch, output)
    assert r.status == StepStatus.SUCCESS
    assert r.output == output
    assert r.error is None


def test_long_error_is_truncated(monkeypatch):
    r = _act(monkeypatch, {"error": "e" * 1000})
    assert r.status == StepStatus.TOOL_ERROR
    assert len(r.error) == 200


# deliver_work returns {"status": "FAILED", "reason": ...} with no "error" key
# (economic_core/value_delivery.py); scan_arbitrage returns {"success": False, ...}.
@pytest.mark.parametrize("output,expected", [
    ({"status": "FAILED", "reason": "TASK_NOT_FOUND"}, "TASK_NOT_FOUND"),
    ({"status": "error", "message": "rpc down", "success": False}, "rpc down"),
    ({"success": False}, "tool reported failure"),
    ({"status": "REFUSED"}, "REFUSED"),
    ({"status": "rejected", "reason": "policy"}, "policy"),
])
def test_failed_status_is_a_tool_error(monkeypatch, output, expected):
    r = _act(monkeypatch, output)
    assert r.status == StepStatus.TOOL_ERROR
    assert r.error == expected
    assert r.output is None


@pytest.mark.parametrize("output", [
    {"status": "no_opportunity", "profit_sol": 0.0},
    {"status": "PENDING"},
    {"status": "STORED"},
    {"success": True},
    {"success": None},
])
def test_non_failure_statuses_stay_success(monkeypatch, output):
    r = _act(monkeypatch, output)
    assert r.status == StepStatus.SUCCESS
    assert r.output == output
