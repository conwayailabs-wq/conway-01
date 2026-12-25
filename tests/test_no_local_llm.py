"""Project LLM policy (2026-09-28): Ollama is the ONLY real LLM; mock = no LLM.

Proves that with LLM_PROVIDER=mock NOTHING calls an LLM: no socket to :11434,
no urlopen, no hardcoded default model (gemma3:1b / llama3.2) — every caller
takes its deterministic / fail-closed path, and the production cognition runs
every cycle on the MockDecider. Ollama is used only with explicit
LLM_PROVIDER=ollama + loopback OLLAMA_BASE_URL + OLLAMA_MODEL (positive
controls), and no OpenAI/hosted provider or cross-provider fallback exists.
"""

import socket
import urllib.request

import pytest

from llm.local_llm_gate import local_llm_enabled, local_llm_model


class _Trap:
    def __init__(self, name):
        self.name, self.calls = name, []

    def __call__(self, *a, **k):
        self.calls.append(a)
        raise AssertionError(f"TRAP fired: {self.name}")


@pytest.fixture
def no_network(monkeypatch):
    """Any attempt to reach Ollama (socket or HTTP) is recorded and fails."""
    t = {"socket": _Trap("socket.create_connection"), "urlopen": _Trap("urllib.request.urlopen")}
    monkeypatch.setattr(socket, "create_connection", t["socket"])
    monkeypatch.setattr(urllib.request, "urlopen", t["urlopen"])
    return t


@pytest.fixture
def mock_llm_env(monkeypatch):
    """The operator's real configuration after the fix."""
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("OLLAMA_MODEL", "")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")  # even if a URL lingers


def _assert_untouched(t):
    assert t["socket"].calls == [] and t["urlopen"].calls == [], "a local LLM endpoint was contacted"


# ── gate ────────────────────────────────────────────────────────────────────


LOOPBACK = "http://127.0.0.1:11434"


@pytest.mark.parametrize(
    "provider,model,base,expected",
    [
        ("mock", "", LOOPBACK, False),
        ("mock", "some-model", LOOPBACK, False),  # a stray OLLAMA_MODEL alone is not opt-in
        ("", "some-model", LOOPBACK, False),
        ("openai", "some-model", LOOPBACK, False),  # OpenAI is not a supported provider
        ("ollama", "", LOOPBACK, False),  # no hardcoded default model
        ("ollama", "some-model", "", False),  # no hardcoded default URL
        ("ollama", "some-model", "http://evil.example.com:11434", False),  # loopback only
        ("ollama", "some-model", "https://api.openai.com/v1", False),
        ("ollama", "some-model", LOOPBACK, True),
        ("OLLAMA", " some-model ", "http://localhost:11434/", True),
    ],
)
def test_local_llm_gate_requires_explicit_opt_in(monkeypatch, provider, model, base, expected):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv("OLLAMA_MODEL", model)
    monkeypatch.setenv("OLLAMA_BASE_URL", base)
    assert local_llm_enabled() is expected
    assert local_llm_model() == (model.strip() if expected else "")


# ── every direct Ollama caller stays offline in mock mode ───────────────────


def test_solana_radar_ranking_is_deterministic_without_llm(mock_llm_env, no_network):
    from economic_core.solana_radar import _ollama_rank

    cands = [
        {"symbol": "A", "liquidity_usd": 1000, "volume_24h": 10, "risk_score": 5, "source": "boosts"},
        {"symbol": "B", "liquidity_usd": 50000, "volume_24h": 900, "risk_score": 2, "source": "launches"},
    ]
    ranked = _ollama_rank(cands)
    assert [c["llm_note"] for c in ranked] == ["deterministic", "deterministic"]
    _assert_untouched(no_network)


def test_self_improve_never_asks_llm(mock_llm_env, no_network):
    from economic_core.self_improve import ask_llm_for_tuning

    assert ask_llm_for_tuning({"win_loss": "0W/5L"}) == {}
    _assert_untouched(no_network)


def test_livestream_chat_does_not_probe_ollama(mock_llm_env, no_network):
    from skills.memecoins.livestream import _try_ollama_chat_response

    assert _try_ollama_chat_response("u", "quanto é 2+2?", 0.01, 0.1) is None
    _assert_untouched(no_network)


def test_self_coding_needs_local_llm_opt_in_too(mock_llm_env, no_network, monkeypatch):
    """Even if SELF_CODING_ENABLED were flipped on, mock mode makes no LLM call."""
    import agent_core.self_coding as sc
    from config import config

    monkeypatch.setattr(config, "SELF_CODING_ENABLED", True)
    assert sc.propose_and_apply_fix("economic_core/trading_engine.py") is False
    _assert_untouched(no_network)


def test_work_fulfillment_has_no_llm_endpoint(mock_llm_env):
    from agent_core.work_fulfillment import _ollama_endpoint

    assert _ollama_endpoint() is None


def test_community_content_llm_is_off(mock_llm_env, no_network):
    from skills.community.content import _llm

    assert _llm("hello") == ""
    _assert_untouched(no_network)


def test_inference_router_does_not_wire_ollama(mock_llm_env, monkeypatch):
    from agent_core.inference_router import InferenceRouter

    # A lingering OLLAMA_MODEL without LLM_PROVIDER=ollama must not wire it.
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.2:3b")
    router = InferenceRouter()
    assert router.ollama_adapter is None


def test_llm_client_returns_mock_provider(mock_llm_env, monkeypatch):
    from config import config
    from llm.client import MockProvider, get_llm_provider

    monkeypatch.setattr(config, "LLM_PROVIDER", "mock", raising=False)
    assert isinstance(get_llm_provider(), MockProvider)


# ── production cognition: MockDecider every cycle ───────────────────────────


def test_production_runner_mock_mode_uses_mock_decider(mock_llm_env, tmp_path):
    from agent_core.mock_decider import MockDecider
    from agent_core.production_config import ProductionConfig
    from agent_core.production_runner import ProductionRunner
    from database import get_db_file

    soul = tmp_path / "SOUL.md"
    soul.write_text("# test soul\n", encoding="utf-8")
    runner = ProductionRunner(
        config=ProductionConfig(
            production_mode=True,
            db_path=get_db_file(),  # the isolated test DB (never production)
            soul_path=str(soul),
            llm_provider="mock",
        )
    )
    assert runner._mock_only is True
    assert runner._local_llm is False
    assert isinstance(runner._mock_decider, MockDecider)


def test_production_runner_injected_adapter_is_not_mock_only(mock_llm_env, tmp_path):
    """Tests/staging that inject an adapter keep their existing behaviour."""
    from agent_core.llm_adapter import FakeLLMAdapter
    from agent_core.production_config import ProductionConfig
    from agent_core.production_runner import ProductionRunner
    from database import get_db_file

    soul = tmp_path / "SOUL.md"
    soul.write_text("# test soul\n", encoding="utf-8")
    runner = ProductionRunner(
        config=ProductionConfig(production_mode=True, db_path=get_db_file(), soul_path=str(soul), llm_provider="mock"),
        llm_adapter=FakeLLMAdapter(),
    )
    assert runner._mock_only is False


# ── positive control: explicit opt-in still reaches the (mocked) endpoint ───


def test_explicit_opt_in_reaches_local_llm(monkeypatch, no_network):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "some-model")
    from economic_core.self_improve import ask_llm_for_tuning

    # The trap fires -> the function fails closed ({}), proving it DID try.
    assert ask_llm_for_tuning({"win_loss": "0W/5L"}) == {}
    assert len(no_network["urlopen"].calls) == 1


# ── Ollama-only project policy (2026-09-28) ─────────────────────────────────

RUNTIME_DIRS = ["agent_core", "economic_core", "finance", "skills", "api", "llm", "payment_service", "security", "chain", "policy"]


def _runtime_sources():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    files = [root / "config.py", root / "agent.py", root / "main.py", root / "config_validator.py"]
    for d in RUNTIME_DIRS:
        files += list((root / d).rglob("*.py"))
    return [(p, p.read_text(encoding="utf-8", errors="ignore")) for p in files if p.exists()]


def test_llm_client_rejects_openai_provider(monkeypatch):
    from llm.client import get_llm_provider

    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with pytest.raises(ValueError, match="Unsupported LLM_PROVIDER"):
        get_llm_provider()


def test_llm_client_ollama_incomplete_config_is_no_llm(monkeypatch, no_network):
    from llm.client import MockProvider, get_llm_provider

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "")  # incomplete -> fail-closed, no call
    assert isinstance(get_llm_provider(), MockProvider)
    _assert_untouched(no_network)


def test_inference_router_never_builds_a_hosted_adapter(mock_llm_env, monkeypatch):
    from agent_core.inference_router import InferenceRouter

    monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-" + "a1" * 40)  # even if a key is present
    router = InferenceRouter(provider_name="openai")
    assert router.adapter is None
    assert router.ollama_adapter is None


def test_model_registry_has_no_hosted_entries_or_hardcoded_model():
    from agent_core.inference_router import DEFAULT_MODEL_REGISTRY

    providers = {e["provider"] for e in DEFAULT_MODEL_REGISTRY}
    assert providers <= {"mock", "ollama"}
    for e in DEFAULT_MODEL_REGISTRY:
        if e["provider"] == "ollama" and not e["available"]:
            assert e["model"] == ""  # no default model when Ollama is not configured


def test_production_runner_openai_config_runs_without_llm(mock_llm_env, monkeypatch, tmp_path):
    from agent_core.production_config import ProductionConfig
    from agent_core.production_runner import ProductionRunner
    from database import get_db_file

    soul = tmp_path / "SOUL.md"
    soul.write_text("# test soul\n", encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-" + "b2" * 40)
    runner = ProductionRunner(
        config=ProductionConfig(production_mode=True, db_path=get_db_file(), soul_path=str(soul), llm_provider="openai")
    )
    assert runner._mock_only is True
    assert type(runner.adapter).__name__ != "OpenAIProviderAdapter"


def test_openai_compatible_client_refuses_hosted_endpoints():
    from llm.openai_provider import OpenAIProvider

    for base in ("", "https://api.openai.com/v1", "https://integrate.api.nvidia.com/v1"):
        with pytest.raises(ValueError, match="loopback"):
            OpenAIProvider(api_key="x", model_name="m", base_url=base)
    OpenAIProvider(api_key="x", model_name="m", base_url="http://127.0.0.1:11434/v1")  # local Ollama OK


def test_ollama_adapter_requires_explicit_model_and_url(mock_llm_env, monkeypatch):
    from agent_core.llm_adapter import LLMAdapterError, OllamaProviderAdapter

    with pytest.raises(LLMAdapterError):
        OllamaProviderAdapter()  # no hardcoded model
    monkeypatch.setenv("OLLAMA_BASE_URL", "")
    with pytest.raises(LLMAdapterError):
        OllamaProviderAdapter(model_name="m")  # no hardcoded URL


def test_config_does_not_load_openai_key():
    from config import config

    assert not hasattr(config, "OPENAI_API_KEY")


def test_funding_strategies_have_no_hardcoded_model():
    from agent_core.funding import TIER_STRATEGIES

    assert all(s.model_override is None for s in TIER_STRATEGIES.values())


def test_no_runtime_module_wires_a_hosted_llm():
    """Static: no runtime module instantiates the hosted adapter, targets a
    hosted LLM endpoint, or reads a hosted-LLM key."""
    import re

    offenders = []
    for path, src in _runtime_sources():
        code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        if path.name == "llm_adapter.py":
            # the legacy adapter CLASS may exist (unreachable); nobody may build it
            code = code.split("class OpenAIProviderAdapter", 1)[0] + code.split("class OllamaProviderAdapter", 1)[-1]
        for pat in (r"OpenAIProviderAdapter\(", r"api\.openai\.com", r"integrate\.api\.nvidia", r"getenv\(\s*[\"'](OPENAI_API_KEY|NVIDIA_API_KEY|OPENAI_BASE_URL|NVIDIA_BASE_URL)"):
            if re.search(pat, code):
                offenders.append(f"{path.name}: {pat}")
    assert offenders == []
