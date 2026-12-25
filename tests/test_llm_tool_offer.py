"""The LLM is only offered tools it may run autonomously; HIGH-risk tools stay
behind the policy engine's quarantine."""
from agent_core.core import AgentCore
from agent_core.policy_engine import PolicyEngine, tool_risk_level
from agent_core.tools import ALLOWED_TOOLS


def test_no_high_risk_tool_is_offered_to_the_llm():
    offered = AgentCore()._build_tool_schemas()
    assert offered, "the model must still get a tool list"
    assert "noop" in offered
    assert all(tool_risk_level(n) != "HIGH" for n in offered)
    assert set(offered) <= set(ALLOWED_TOOLS)


def test_high_risk_tools_still_quarantined_by_policy():
    high = [n for n in ALLOWED_TOOLS if tool_risk_level(n) == "HIGH"]
    assert high
    for name in high:
        verdict, _ = PolicyEngine.evaluate_tool(name, {}, task_type="autonomy_tick")
        assert verdict in ("quarantine", "deny"), name


def test_web_research_not_offered_while_allowlist_empty(monkeypatch):
    """Phase 1 soak (2026-10-13): with WEB_RESEARCH_ALLOWED_HOSTS empty every
    web_research call is refused, and one failed step fails the whole task."""
    from config import config
    monkeypatch.setattr(config, "WEB_RESEARCH_ALLOWED_HOSTS", "")
    assert "web_research" not in AgentCore()._build_tool_schemas()
    monkeypatch.setattr(config, "WEB_RESEARCH_ALLOWED_HOSTS", " , ")
    assert "web_research" not in AgentCore()._build_tool_schemas()


def test_web_research_offered_once_a_host_is_allowed(monkeypatch):
    from config import config
    monkeypatch.setattr(config, "WEB_RESEARCH_ALLOWED_HOSTS", "docs.solana.com")
    offered = AgentCore()._build_tool_schemas()
    assert "url" in offered["web_research"]["input_schema"]["properties"]
