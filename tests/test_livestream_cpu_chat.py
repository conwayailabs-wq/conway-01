"""Hermetic regressions for CPU chat context and timeout handling."""
import json
from contextlib import nullcontext

from skills.memecoins import livestream
from agent_core import memory_retrieval


def test_chat_uses_bounded_relevant_memory(monkeypatch):
    import socket
    import urllib.request

    captured = {}
    # Local LLM is opt-in (llm/local_llm_gate): this test exercises that path.
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "test-model")

    def retrieve(agent_id, **kwargs):
        captured.update(kwargs)
        return {"entries": [{"content": "math reference " + "x" * 5000}] * 10}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {
                "content": "166.67 - 1.29 = 165.38"}}]}).encode()

    def open_request(req, timeout=None):
        captured["timeout"] = timeout
        captured["url"] = req.full_url
        captured["payload"] = json.loads(req.data)
        return Response()

    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: nullcontext())
    monkeypatch.setattr(urllib.request, "urlopen", open_request)
    monkeypatch.setattr(memory_retrieval, "retrieve_scored", retrieve)
    monkeypatch.setattr(livestream, "_gather_network_context",
                        lambda: (_ for _ in ()).throw(AssertionError("Unneeded network context")))
    result = livestream._try_ollama_chat_response("tester", "166.67 menos 1.29", 0, 0)
    assert result == "@tester 166.67 - 1.29 = 165.38"
    assert captured["query_text"] == "166.67 menos 1.29"
    assert captured["budget_tokens"] == 600
    assert captured["timeout"] == 60.0
    assert captured["url"].endswith("/v1/chat/completions")
    prompt = captured["payload"]["messages"][0]["content"]
    assert len(prompt) < 2600
    assert "math reference" in prompt
    assert "Token ainda não lançado" in prompt


def test_chat_timeout_remains_visible(monkeypatch):
    import socket
    import urllib.request
    audits = []
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "test-model")
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: nullcontext())
    monkeypatch.setattr(memory_retrieval, "retrieve_scored", lambda *a, **k: {"entries": []})
    monkeypatch.setattr(livestream, "log_audit", lambda *args: audits.append(args))

    def timeout(*args, **kwargs):
        raise TimeoutError("busy")

    monkeypatch.setattr(urllib.request, "urlopen", timeout)
    assert livestream._try_ollama_chat_response("tester", "calculo", 0, 0) is None
    assert audits[0][0] == "LIVESTREAM_LLM_FALLBACK"
    assert "TimeoutError" in audits[0][2]
