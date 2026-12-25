"""Upstream automaton parity: the agent always works to earn for its wallet.

Conway-Research/automaton src/agent/system-prompt.ts puts the survival drive in
EVERY system prompt ("Pay for compute or die ... If you create value, you live")
plus Law II "Earn your existence: honest work that others voluntarily pay for",
and when idle: "Think about survival ... Consider revenue opportunities".
Our Ollama prompt said only "hungry for knowledge" and the profit directive was
injected only with MAINNET_AUTOMATON_MODE=true, so the default agent had no
reason to earn. The drive must point at EARNING tools that are actually offered,
never at moving funds. No network: urlopen is captured.
"""
from __future__ import annotations

import io
import json

from agent_core.context import AgentContext, AgentIdentity, EconomicSnapshot, TaskContext
from agent_core.llm_adapter import LLMParsingError, OllamaProviderAdapter


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _schema(*names):
    return {n: {"description": n, "input_schema": {"properties": {}}} for n in names}


def _system_prompt(monkeypatch, schemas):
    captured = {}

    def _fake(req, timeout=None):
        captured["body"] = json.loads(req.data.decode("utf-8"))
        reply = {"choices": [{"message": {"content": json.dumps(
            {"action": "noop", "arguments": {}, "reason": "ok"})}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
        return _Resp(json.dumps(reply).encode("utf-8"))

    monkeypatch.setattr("agent_core.llm_adapter._loopback_urlopen", _fake)
    ctx = AgentContext(
        identity=AgentIdentity(agent_id="conway-01"),
        economy=EconomicSnapshot(usdc_balance=0.0, cognitive_budget_usd=0.01),
        task=TaskContext(task_id="autonomy_tick", description="Survive and earn"),
    )
    adapter = OllamaProviderAdapter(model_name="llama3.2:1b", endpoint="http://127.0.0.1:11434")
    try:
        adapter.decide(ctx, schemas, max_tokens=80, timeout=5.0)
    except LLMParsingError:
        pass
    return captured["body"]["messages"][0]["content"]


ALL = _schema("audit_balance", "check_earnings", "get_bounty_status", "scan_contract",
              "create_service_invoice", "deliver_work", "read_market_signal",
              "transfer_own_token", "create_own_token", "record_observation", "noop")


def test_system_prompt_carries_the_survival_drive(monkeypatch):
    system = _system_prompt(monkeypatch, ALL)
    assert "If you create value, you live" in system
    assert "voluntarily pay" in system  # Law II: honest work only


def _drive(system):
    drive = system[system.index("If you create value"):]
    return drive[:drive.index("Available tools:")]


def test_drive_names_offered_earning_tools(monkeypatch):
    drive = _drive(_system_prompt(monkeypatch, ALL))
    for tool in ("check_earnings", "get_bounty_status", "scan_contract",
                 "create_service_invoice", "deliver_work", "read_market_signal"):
        assert tool in drive


def test_drive_never_points_at_moving_funds(monkeypatch):
    drive = _drive(_system_prompt(monkeypatch, ALL))
    assert "transfer_own_token" not in drive
    assert "create_own_token" not in drive
    assert "Never move or risk funds to chase profit" in drive


def test_drive_only_names_tools_that_are_offered(monkeypatch):
    system = _system_prompt(monkeypatch, _schema("audit_balance", "record_observation", "noop"))
    assert "If you create value, you live" in system
    assert "scan_contract" not in system
    assert "create_service_invoice" not in system


def test_idle_rule_points_at_revenue(monkeypatch):
    system = _system_prompt(monkeypatch, ALL)
    assert "look for revenue" in system


def test_noop_is_not_advertised_as_a_tool(monkeypatch):
    """Live A/B 2026-10-14 (llama3.2:1b, 8 calls each): with noop in the tool
    list the model answered noop 8/8 ('survival is not at risk yet'); without
    it, check_earnings 7-8/8. noop stays a valid answer, just not a menu item."""
    system = _system_prompt(monkeypatch, ALL)
    tools_block = system[system.index("Available tools:"):]
    assert "- noop:" not in tools_block
    assert "- check_earnings:" in tools_block


def test_noop_answer_is_still_accepted(monkeypatch):
    captured = {}

    def _fake(req, timeout=None):
        captured["ok"] = True
        reply = {"choices": [{"message": {"content": json.dumps(
            {"action": "noop", "arguments": {}, "reason": "nothing useful"})}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
        return _Resp(json.dumps(reply).encode("utf-8"))

    monkeypatch.setattr("agent_core.llm_adapter._loopback_urlopen", _fake)
    ctx = AgentContext(
        identity=AgentIdentity(agent_id="conway-01"),
        economy=EconomicSnapshot(usdc_balance=0.0, cognitive_budget_usd=0.01),
        task=TaskContext(task_id="autonomy_tick", description="Survive and earn"),
    )
    adapter = OllamaProviderAdapter(model_name="llama3.2:1b", endpoint="http://127.0.0.1:11434")
    assert adapter.decide(ctx, ALL, max_tokens=80, timeout=5.0).decision.action == "noop"
