"""Single LLM policy for the project: Ollama is the ONLY real provider.

Project decision (2026-09-28):
  * Allowed providers: "mock" (no LLM at all) and "ollama" (local inference).
  * OpenAI (or any hosted/OpenAI-compatible remote) is NOT part of the agent
    runtime. No code path may fall back Ollama -> OpenAI or OpenAI -> Ollama.
  * Ollama is used ONLY when explicitly and completely configured:
        LLM_PROVIDER=ollama
        OLLAMA_BASE_URL=<loopback http(s) URL>   (no hardcoded default)
        OLLAMA_MODEL=<model name>                 (no hardcoded default)
    Anything missing/invalid => fail-closed: no LLM call; callers use their
    deterministic fallback (MockDecider / template / {}).
  * LLM_PROVIDER=mock => no module may contact Ollama, OpenAI or any LLM.

Every LLM caller in the codebase must go through this module.
"""
from __future__ import annotations

import os
from urllib.parse import urlparse

ALLOWED_PROVIDERS = ("mock", "ollama")
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def llm_provider() -> str:
    """Normalized LLM_PROVIDER ("mock" when unset)."""
    return (os.getenv("LLM_PROVIDER") or "mock").strip().lower() or "mock"


def provider_allowed(name: str | None = None) -> bool:
    return (llm_provider() if name is None else (name or "").strip().lower()) in ALLOWED_PROVIDERS


def local_llm_base_url() -> str:
    """Explicit loopback OLLAMA_BASE_URL (no trailing slash), or "".

    No default: an unset URL means Ollama is not configured. Non-loopback
    hosts are refused (local inference only)."""
    raw = (os.getenv("OLLAMA_BASE_URL") or "").strip().rstrip("/")
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        _ = parsed.port
    except ValueError:
        return ""
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme not in ("http", "https")
        or parsed.username
        or parsed.password
        or host not in _LOOPBACK_HOSTS
    ):
        return ""
    return raw


def local_llm_enabled() -> bool:
    """True only when the operator explicitly and completely configured Ollama."""
    return (
        llm_provider() == "ollama"
        and bool((os.getenv("OLLAMA_MODEL") or "").strip())
        and bool(local_llm_base_url())
    )


def local_llm_model() -> str:
    """The explicitly configured Ollama model, or "" when local LLM is off."""
    return (os.getenv("OLLAMA_MODEL") or "").strip() if local_llm_enabled() else ""


def local_llm_endpoint() -> str:
    """OpenAI-compatible chat endpoint of the configured LOCAL Ollama, or ""."""
    if not local_llm_enabled():
        return ""
    base = local_llm_base_url()
    return base if base.endswith("/chat/completions") else f"{base}/v1/chat/completions"


__all__ = [
    "ALLOWED_PROVIDERS",
    "llm_provider",
    "provider_allowed",
    "local_llm_base_url",
    "local_llm_enabled",
    "local_llm_model",
    "local_llm_endpoint",
]
