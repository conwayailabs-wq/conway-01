"""Phase 10 tests: Master Roadmap completion (#7 Contextual Tool Pruning, #17 RAM Guard, #18 KV Prefix)."""

from __future__ import annotations

import json
import pathlib

from agent_core.context import AgentContext, AgentIdentity, EconomicSnapshot, TaskContext
from agent_core.llm_adapter import (
    CORE_PROMPT_TOOLS,
    LLMParsingError,
    OllamaProviderAdapter,
    STATIC_SYSTEM_PREFIX,
    select_contextual_tool_schemas,
)


def _dummy_schemas(extra_count: int = 16) -> dict:
    schemas = {
        name: {"description": f"Core tool {name}", "input_schema": {"properties": {}}}
        for name in CORE_PROMPT_TOOLS
    }
    schemas["cyber_ssrf_probe_guard"] = {
        "description": "Security scan SSRF protection audit URL internal network",
        "input_schema": {"properties": {"url": {"type": "string"}}},
    }
    schemas["cyber_wallet_acl_check"] = {
        "description": "Security defense firewall ACL permissions check",
        "input_schema": {"properties": {}},
    }
    for i in range(extra_count):
        schemas[f"misc_tool_{i:02d}"] = {
            "description": f"Miscellaneous maintenance utility routine number {i}",
            "input_schema": {"properties": {}},
        }
    return schemas


def test_contextual_tool_pruning_keeps_core_and_relevant_tools():
    all_schemas = _dummy_schemas(extra_count=16)  # 30 tools total
    pruned = select_contextual_tool_schemas(
        all_schemas,
        query_text="Run security scan SSRF internal network audit",
        max_tools=15,
    )
    non_noop = [k for k in pruned if k != "noop"]
    assert len(non_noop) == 15
    assert "noop" in pruned
    assert (CORE_PROMPT_TOOLS - {"noop"}) <= set(non_noop)
    assert "cyber_ssrf_probe_guard" in non_noop


def test_ollama_prompt_has_static_prefix_and_deterministic_sorted_tools(monkeypatch):
    schemas_a = {
        "z_custom_tool": {"description": "Zeta tool", "input_schema": {"properties": {}}},
        "audit_balance": {"description": "Audit balance", "input_schema": {"properties": {}}},
        "a_custom_tool": {"description": "Alpha tool", "input_schema": {"properties": {}}},
        "noop": {"description": "No operation", "input_schema": {"properties": {}}},
    }
    schemas_b = {
        "a_custom_tool": schemas_a["a_custom_tool"],
        "noop": schemas_a["noop"],
        "z_custom_tool": schemas_a["z_custom_tool"],
        "audit_balance": schemas_a["audit_balance"],
    }

    captured_prompts = []

    class _FakeResp:
        def __init__(self, body: bytes):
            self._body = body

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_urlopen(req, timeout=None):
        payload = json.loads(req.data.decode("utf-8"))
        captured_prompts.append(payload["messages"][0]["content"])
        reply = {
            "choices": [
                {"message": {"content": json.dumps({"action": "audit_balance", "arguments": {}, "reason": "ok"})}}
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }
        return _FakeResp(json.dumps(reply).encode("utf-8"))

    monkeypatch.setattr("agent_core.llm_adapter._loopback_urlopen", _fake_urlopen)
    ctx = AgentContext(
        identity=AgentIdentity(agent_id="conway-01"),
        economy=EconomicSnapshot(usdc_balance=5.0, cognitive_budget_usd=0.01),
        task=TaskContext(task_id="t1", description="Check system balance"),
    )
    adapter = OllamaProviderAdapter(model_name="llama3.2:1b", endpoint="http://127.0.0.1:11434")
    adapter.decide(ctx, schemas_a, max_tokens=80, timeout=5.0)
    adapter.decide(ctx, schemas_b, max_tokens=80, timeout=5.0)

    assert len(captured_prompts) == 2
    assert captured_prompts[0].startswith(STATIC_SYSTEM_PREFIX)
    assert captured_prompts[0] == captured_prompts[1]
    assert (
        captured_prompts[0].index("- a_custom_tool:")
        < captured_prompts[0].index("- audit_balance:")
        < captured_prompts[0].index("- z_custom_tool:")
    )


def test_supervisor_has_ram_guard_for_p2pool_and_xmrig_transition():
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    ps_src = (repo_root / "scripts" / "conway_supervisor.ps1").read_text(encoding="utf-8")
    assert "Win32_OperatingSystem" in ps_src
    assert "FreePhysicalMemory" in ps_src
    assert "$freeRamMb" in ps_src
    assert "$syncedRandomxMode" in ps_src
    assert "$freeRamMb -lt 2500" in ps_src

