from __future__ import annotations

import logging
import math
import os

from .provider import BaseLLMProvider
from .mock_provider import MockProvider
from .openai_provider import OpenAIProvider  # OpenAI-compatible PROTOCOL client, pointed at local Ollama only
from .local_llm_gate import (
    ALLOWED_PROVIDERS,
    llm_provider,
    local_llm_base_url,
    local_llm_enabled,
    local_llm_model,
)

_MOCK_MODEL = "mock-model-1"


def _has_api_version(url: str) -> bool:
    """True when an OpenAI-compatible base URL already carries a ``/vN`` prefix."""
    tail = url.rstrip("/").rsplit("/", 1)[-1]
    return len(tail) > 1 and tail[0] == "v" and tail[1:].isdigit()


def _make_ollama_provider() -> BaseLLMProvider:
    """Wire the explicitly configured LOCAL Ollama through the OpenAI-compatible
    protocol (Ollama serves /v1/chat/completions). Nothing is sent to OpenAI:
    the base URL is always the loopback OLLAMA_BASE_URL from the gate.

    Fail-closed: incomplete configuration or an unreachable server yields
    MockProvider (no LLM call) — never another provider.
    """
    if not local_llm_enabled():
        logging.getLogger("llm").warning(
            "LLM_PROVIDER=ollama but OLLAMA_BASE_URL/OLLAMA_MODEL are not both "
            "explicitly set to a loopback URL + model — no LLM call (mock)."
        )
        return MockProvider(model_name=_MOCK_MODEL)

    base = local_llm_base_url()
    model = local_llm_model()
    from urllib.parse import urlparse

    parsed = urlparse(base)
    host = parsed.hostname or ""
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        import socket

        with socket.create_connection((host, port), timeout=0.4):
            pass
    except (OSError, ValueError):
        logging.getLogger("llm").warning(
            "Ollama unreachable at %s — no LLM call (mock).", base
        )
        return MockProvider(model_name=_MOCK_MODEL)

    compat_base = base
    if not compat_base.endswith("/chat/completions") and not _has_api_version(compat_base):
        compat_base = f"{compat_base}/v1"

    raw_timeout = os.getenv("OLLAMA_TIMEOUT_SEC") or os.getenv("LLM_TIMEOUT_SEC") or ""
    try:
        timeout = float(raw_timeout)
        if not math.isfinite(timeout) or timeout <= 0.0:
            timeout = 60.0
    except ValueError:
        timeout = 60.0

    return OpenAIProvider(
        api_key="ollama-local-placeholder",
        model_name=model,
        base_url=compat_base,
        timeout=timeout,
    )


def get_llm_provider() -> BaseLLMProvider:
    """Return the configured LLM provider. Only "mock" and "ollama" exist;
    anything else (e.g. "openai") is a configuration error (fail-closed)."""
    provider_name = llm_provider()

    if provider_name in ("mock", "local"):
        return MockProvider(model_name=_MOCK_MODEL)

    if provider_name == "ollama":
        return _make_ollama_provider()

    raise ValueError(
        f"CONFIGURATION_ERROR: Unsupported LLM_PROVIDER '{provider_name}'. "
        f"This project only supports {', '.join(ALLOWED_PROVIDERS)} (Ollama is the only real LLM)."
    )
