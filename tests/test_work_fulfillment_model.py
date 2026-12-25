"""Paid work uses its own (bigger) local model with thinking disabled
(2026-10-14 quality check: llama3.2:1b invented risks and missed impermanent
loss; qwen3:8b with reasoning on timed out at 120s). Hermetic: urlopen stub."""
import json

import pytest

import agent_core.work_fulfillment as wf
from config import config


class _Resp:
    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self._body).encode()


@pytest.fixture
def captured(monkeypatch):
    seen = {}
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.2:1b")
    monkeypatch.setattr(wf, "_ollama_endpoint", lambda: "http://127.0.0.1:11434/v1/chat/completions")

    def fake_urlopen(req, timeout):
        seen["body"] = json.loads(req.data.decode())
        seen["timeout"] = timeout
        return _Resp({"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(wf.urllib.request, "urlopen", fake_urlopen)
    return seen


def test_paid_work_model_overrides_the_loop_model(monkeypatch, captured):
    monkeypatch.setattr(config, "WORK_FULFILLMENT_MODEL", "qwen3:8b", raising=False)
    assert wf._run_ollama("x") == "ok"
    assert captured["body"]["model"] == "qwen3:8b"


def test_without_override_uses_the_loop_model(monkeypatch, captured):
    monkeypatch.setattr(config, "WORK_FULFILLMENT_MODEL", "", raising=False)
    wf._run_ollama("x")
    assert captured["body"]["model"] == "llama3.2:1b"


def test_thinking_is_disabled_and_timeout_configurable(monkeypatch, captured):
    monkeypatch.setattr(config, "WORK_FULFILLMENT_TIMEOUT_SECONDS", 240.0, raising=False)
    wf._run_ollama("x")
    assert captured["body"]["reasoning_effort"] == "none"
    assert captured["timeout"] == 240.0


def test_config_defaults():
    assert config.WORK_FULFILLMENT_MODEL == ""
    assert config.WORK_FULFILLMENT_TIMEOUT_SECONDS == 240.0
