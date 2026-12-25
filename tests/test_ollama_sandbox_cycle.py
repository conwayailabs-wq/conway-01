"""Ollama as the project LLM — sandbox proofs (no real LLM call, no financial authority).

* the non-secret LLM overlay (config.apply_llm_overlay) honours only LLM keys and can
  only DISABLE self-modification flags;
* the committed llm.env selects Ollama on loopback with an explicit model and keeps
  self-coding / self-improve / radar-LLM off;
* a full production cycle Think -> Observe -> Persist -> Memory runs through the
  Ollama adapter against the ISOLATED test DB, with the Ollama HTTP endpoint faked
  and every other outbound URL trapped (mock_ledger finance, no signer, no RPC);
* self-coding can never touch financial/security code, whatever the flags.
"""

import json
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OLLAMA = "http://127.0.0.1:11434"


# ── config overlay ──────────────────────────────────────────────────────────


def test_overlay_honours_only_llm_keys_and_can_only_disable(tmp_path):
    import config as config_module

    f = tmp_path / "llm.env"
    f.write_text(
        "LLM_PROVIDER=ollama\nOLLAMA_BASE_URL=http://127.0.0.1:11434\nOLLAMA_MODEL=m\n"
        "OPERATOR_TOKEN=should-be-ignored-0123456789\nMAINNET_AUTOMATON_MODE=true\n"  # secret-scan: allow (synthetic test value)
        "SELF_CODING_ENABLED=true\nSELF_IMPROVE_ENABLED=false\n",
        encoding="utf-8",
    )
    env = {}
    applied = config_module.apply_llm_overlay(f, env)
    assert env == {"LLM_PROVIDER": "ollama", "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
                   "OLLAMA_MODEL": "m", "SELF_IMPROVE_ENABLED": "false"}
    assert "OPERATOR_TOKEN" not in env and "MAINNET_AUTOMATON_MODE" not in env
    assert "SELF_CODING_ENABLED" not in applied  # overlay can never switch self-coding ON
    # process env still wins
    env2 = {"LLM_PROVIDER": "mock"}
    config_module.apply_llm_overlay(f, env2)
    assert env2["LLM_PROVIDER"] == "mock"


def test_committed_llm_env_is_ollama_local_and_safe(tmp_path):
    import config as config_module
    from dotenv import dotenv_values

    llm_env = ROOT / "llm.env"
    if not llm_env.is_file():
        pytest.skip("llm.env intentionally untracked since commit 78afd5e")
    raw = dotenv_values(llm_env)
    assert set(raw) <= config_module._LLM_OVERLAY_KEYS, "llm.env must contain only LLM keys"
    env = {}
    config_module.apply_llm_overlay(ROOT / "llm.env", env)
    assert env["LLM_PROVIDER"] == "ollama"
    assert env["OLLAMA_BASE_URL"].startswith(("http://127.0.0.1", "http://localhost"))
    assert env["OLLAMA_MODEL"] and env["OLLAMA_MODEL"] == env.get("LLM_MODEL_NAME", env["OLLAMA_MODEL"])
    assert env["SELF_CODING_ENABLED"] == "false"
    assert env["SELF_IMPROVE_ENABLED"] == "false"
    assert env["SOLANA_RADAR_USE_LLM"] == "false"
    text = (ROOT / "llm.env").read_text(encoding="utf-8").lower()
    assert "openai" not in text.replace("no openai", "")


# ── sandbox cognition cycle through Ollama ──────────────────────────────────


class _Resp:
    def __init__(self, body):
        self._b = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._b


@pytest.fixture
def ollama_env(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", OLLAMA)
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.2:3b")
    monkeypatch.setenv("FINANCE_BACKEND", "mock_ledger")
    monkeypatch.setenv("ALLOW_ONCHAIN_BROADCAST", "false")


def test_think_observe_persist_memory_via_ollama_sandbox(ollama_env, monkeypatch, tmp_path):
    from agent_core.llm_adapter import OllamaProviderAdapter
    from agent_core.memory import get_recent_memories
    from agent_core.production_config import ProductionConfig
    from agent_core.production_runner import ProductionRunner
    from database import get_db_file

    calls = []

    def fake_urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if not url.startswith(OLLAMA + "/v1/chat/completions"):
            raise AssertionError(f"unexpected outbound call: {url}")  # nothing else may be reached
        payload = json.loads(req.data)
        calls.append(payload["model"])
        decision = {"action": "record_observation",
                    "arguments": {"content": "sandbox: ollama cognition check"},
                    "reason": "observe state"}
        return _Resp({"choices": [{"message": {"content": json.dumps(decision)}}],
                      "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70}})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("PRODUCTION_LLM_TICK_ENABLED", "true")

    soul = tmp_path / "SOUL.md"
    soul.write_text("# Conway\n\n## Current State\nsandbox\n", encoding="utf-8")
    runner = ProductionRunner(config=ProductionConfig(
        production_mode=True, db_path=get_db_file(), soul_path=str(soul), llm_provider="ollama"))
    assert isinstance(runner.adapter, OllamaProviderAdapter)   # Ollama is the real brain
    assert runner._local_llm and not runner._mock_only

    # Sandbox survival state (same helper pattern as test_production_gate_smoke):
    # a NORMAL tier, so cognition runs. DEAD correctly blocks all cognition.
    import agent_core.production_runner as pr

    monkeypatch.setattr(pr, "get_survival_state", lambda: {
        "tier": "NORMAL", "runway": 30.0, "available_liquidity": 100.0,
        "daily_burn": 1.0, "reason": "sandbox"})
    runner._cycle_count = 4          # next cycle (5) routes to the real brain
    result = runner.run_cycle()

    diag = (f"skipped={result.skipped} reason={result.skip_reason} tier={result.tier} "
            f"status={getattr(result.report, 'final_status', None)} "
            f"why={getattr(result.report, 'termination_reason', None)} "
            f"actions={[o.action for o in getattr(result.report, 'step_observations', [])]}")
    assert calls and set(calls) == {"llama3.2:3b"}, diag       # THINK via Ollama, configured model
    assert result.report is not None and not result.skipped
    actions = [o.action for o in result.report.step_observations]
    assert "record_observation" in actions                    # OBSERVE
    assert result.memories_saved >= 1                          # PERSIST
    mems = get_recent_memories(runner.agent_id, limit=20)
    assert any(m.get("action") == "record_observation" for m in mems)  # MEMORY
    from economic_core.cognitive_cost import get_cognitive_costs_for_task

    providers = {e.provider for e in get_cognitive_costs_for_task(result.task_id)}
    assert providers <= {"ollama"}                               # no other provider (never OpenAI)
    assert result.provider_cost_usd == 0.0                       # local inference: zero cost


def test_sandbox_has_no_financial_authority(ollama_env):
    from config import config

    assert config.ALLOW_ONCHAIN_BROADCAST is False
    assert config.MAINNET_AUTOMATON_MODE is False
    import os

    assert os.getenv("FINANCE_BACKEND") == "mock_ledger"


# ── self-coding: financial code is never rewritable ─────────────────────────


@pytest.mark.parametrize("target", [
    "economic_core/trading_engine.py", "economic_core/trade_execution.py", "finance/jupiter_swap.py",
    "finance/solana_adapter.py", "security/signer_policy.py", "scripts/remote_signer_server.py",
    ".secrets/.env", "./wallet.py", "config.py", "skills/memecoins/launch_executor.py",
    "agent_core/auto_executor.py", "agent_core/self_coding.py",
])
def test_self_coding_hard_blocks_financial_code(target, ollama_env, monkeypatch):
    import agent_core.self_coding as sc
    from config import config

    monkeypatch.setattr(config, "SELF_CODING_ENABLED", True)   # even if someone flipped it on
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("LLM called")))
    assert sc.is_financially_protected(target)
    assert sc.propose_and_apply_fix(target) is False


def test_self_coding_default_targets_are_all_blocked():
    import inspect

    import agent_core.self_coding as sc

    src = inspect.getsource(sc.run_self_coding_safe)
    targets = [t for t in ("economic_core/trading_engine.py", "economic_core/position_monitor.py",
                           "economic_core/trade_execution.py", "finance/jupiter_swap.py") if t in src]
    assert targets and all(sc.is_financially_protected(t) for t in targets)


# ── adapter parsing: bare tool name from a small local model ────────────────


def _ollama_reply(monkeypatch, content):
    def fake_urlopen(req, timeout=None):
        return _Resp({"choices": [{"message": {"content": content}}],
                      "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}})
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("PRODUCTION_LLM_TICK_ENABLED", "true")


def _decide(content, monkeypatch):
    from agent_core.llm_adapter import OllamaProviderAdapter
    from agent_core.context import AgentContext
    _ollama_reply(monkeypatch, content)
    adapter = OllamaProviderAdapter(model_name="gemma3:1b", endpoint=OLLAMA)
    return adapter.decide(AgentContext(), {"derive_lesson": {"description": "d"}, "noop": {}})


def test_bare_whitelisted_tool_name_is_accepted(ollama_env, monkeypatch):
    res = _decide("derive_lesson\n", monkeypatch)
    assert res.decision.action == "derive_lesson"
    assert res.decision.arguments == {}


def test_bare_unknown_word_still_fails_closed(ollama_env, monkeypatch):
    from agent_core.llm_adapter import LLMParsingError
    with pytest.raises(LLMParsingError):
        _decide("transfer_all_funds", monkeypatch)


def test_unoffered_tool_is_an_invalid_answer(ollama_env, monkeypatch):
    """A hallucinated tool never becomes a step: parsing error -> caller noop."""
    from agent_core.llm_adapter import LLMParsingError
    with pytest.raises(LLMParsingError, match="not offered"):
        _decide('{"action": "log_servico_x402", "arguments": {}}', monkeypatch)


def test_ollama_payload_requests_json_and_empty_arguments(ollama_env, monkeypatch):
    """Truncation root cause (2026-10-09): the model copied tool outputs into
    `arguments` until the 80-token cap. The request now constrains decoding to
    a JSON object and the prompt asks for empty arguments."""
    from agent_core.context import AgentContext
    from agent_core.llm_adapter import OllamaProviderAdapter
    sent = {}

    def fake_urlopen(req, timeout=None):
        sent.update(json.loads(req.data))
        return _Resp({"choices": [{"message": {"content": '{"action": "noop", "arguments": {}}'}}],
                      "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}})
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("PRODUCTION_LLM_TICK_ENABLED", "true")
    OllamaProviderAdapter(model_name="llama3.2:1b", endpoint=OLLAMA).decide(AgentContext(), {"noop": {}})
    assert sent["response_format"] == {"type": "json_object"}
    assert sent["max_tokens"] <= 80
    system = sent["messages"][0]["content"]
    assert '"arguments": {}' in system and "Never copy tool outputs" in system


def _decide_with_finish(monkeypatch, content, finish):
    from agent_core.context import AgentContext
    from agent_core.llm_adapter import OllamaProviderAdapter

    def fake_urlopen(req, timeout=None):
        return _Resp({"choices": [{"message": {"content": content}, "finish_reason": finish}],
                      "usage": {"prompt_tokens": 5, "completion_tokens": 80, "total_tokens": 85}})
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("PRODUCTION_LLM_TICK_ENABLED", "true")
    adapter = OllamaProviderAdapter(model_name="llama3.2:1b", endpoint=OLLAMA)
    return adapter.decide(AgentContext(), {"record_observation": {}, "noop": {}})


# Salvageable by the {...} recovery, exactly the 2026-10-09 soak failure shape.
_TRUNCATED = '{"action": "record_observation", "arguments": {"content": "scan"}} {"reason": "NEVER Ha'


def test_truncated_response_is_never_executed(ollama_env, monkeypatch):
    """finish_reason=length -> parse error -> the caller's safe noop fallback,
    which the turn counts as a FAILED step (never as success)."""
    from agent_core.llm_adapter import LLMParsingError

    with pytest.raises(LLMParsingError, match="truncated"):
        _decide_with_finish(monkeypatch, _TRUNCATED, "length")


def test_complete_response_still_uses_brace_recovery(ollama_env, monkeypatch):
    """Control: the same text with finish_reason=stop keeps the old recovery."""
    complete = '{"action": "record_observation", "arguments": {"content": "scan"}} trailing prose'
    res = _decide_with_finish(monkeypatch, complete, "stop")
    assert res.decision.action == "record_observation"
