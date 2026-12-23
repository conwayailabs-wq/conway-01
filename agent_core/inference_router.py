# Phase 33 — Inference Router (Model Selection & Token Budget Management)
#
# Selects the best model for a given task type + survival tier, enforces
# token budgets per-call/hourly/daily, and falls back to mock when no
# provider is available or budget is exhausted.
#
# Design: mirrors src/inference/router.ts from the original Conway automaton.
# Free providers (mock, ollama-local) are always available regardless of
# survival tier — the agent keeps cognitive ability even when broke.
import math
import os
from enum import Enum
from typing import Optional
from dataclasses import dataclass

from agent_core.context import AgentContext, AgentDecision, SurvivalTier
from agent_core.llm_adapter import (
    LLMProviderAdapter,
    OllamaProviderAdapter,
    FakeLLMAdapter,
    StructuredLLMResponse,
    LLMAdapterError,
    LLMTimeoutError,
    LLMParsingError,
)
from agent_core.mock_decider import MockDecider
from llm.local_llm_gate import (
    local_llm_base_url as _local_llm_base_url,
    local_llm_enabled as _local_llm_enabled,
    local_llm_model as _local_llm_model,
)


class ModelTaskType(str, Enum):
    COMPUTE_INTENSIVE = "compute_intensive"
    LIGHT = "light"
    ANALYSIS = "analysis"
    CREATIVE = "creative"


@dataclass
class ModelInfo:
    provider: str
    model: str
    task_types: list
    max_tokens: int
    estimated_cost_per_1k: float
    available: bool = True
    priority: int = 0


DEFAULT_MODEL_REGISTRY: list = [
    # Project LLM policy (llm/local_llm_gate.py): Ollama is the ONLY real
    # provider — no OpenAI/hosted entries. Free ($0.00/1k) local inference
    # takes priority (0) over deterministic mock (1) whenever explicitly
    # configured (LLM_PROVIDER=ollama + loopback URL + model), including in
    # CRITICAL tier so the agent keeps real reasoning without burning funds.
    {
        "provider": "ollama",
        "model": _local_llm_model(),
        "task_types": ["compute_intensive", "light", "analysis", "creative"],
        "max_tokens": 4_000,
        "estimated_cost_per_1k": 0.0,
        "available": _local_llm_enabled(),
        "priority": 0,
    },
    {
        "provider": "mock",
        "model": "mock-model-1",
        "task_types": ["compute_intensive", "light", "analysis", "creative"],
        "max_tokens": 1000,
        "estimated_cost_per_1k": 0.015,
        "priority": 1,
    },
]


class TokenBudget:
    max_per_call = 4_000
    max_hourly = 10_000
    max_daily = 50_000

    def __init__(self):
        # Env-overridable limits (defaults preserve the Phase-34 contract for
        # paid APIs). Local/free providers (Ollama) burn 3-8k PROMPT tokens per
        # decide() — briefing + memories + tools — which exhausted the fixed
        # 10k/hour budget after 1-2 calls ("token budget overflow" cascades,
        # all KNOWLEDGE_WORK tasks died until the hourly reset). Operators can
        # now size the budget via CONWAY_TOKEN_BUDGET_* env vars.
        import os

        self.max_per_call = int(
            os.getenv("CONWAY_TOKEN_BUDGET_PER_CALL", str(self.max_per_call))
        )
        self.max_hourly = int(
            os.getenv("CONWAY_TOKEN_BUDGET_HOURLY", str(self.max_hourly))
        )
        self.max_daily = int(
            os.getenv("CONWAY_TOKEN_BUDGET_DAILY", str(self.max_daily))
        )
        self._hourly = 0.0
        self._daily = 0.0
        self._count = 0
        self._last_h = __import__("time").time()
        self._last_d = self._last_h

    def can(self, t):
        if isinstance(t, bool):
            return False
        try:
            tokens = float(t)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(tokens) or tokens < 0.0:
            return False
        now = __import__("time").time()
        if now - self._last_h >= 3600:
            self._hourly = 0.0
            self._last_h = now
        if now - self._last_d >= 86400:
            self._daily = 0.0
            self._last_d = now
        return (
            tokens <= self.max_per_call
            and self._hourly + tokens <= self.max_hourly
            and self._daily + tokens <= self.max_daily
        )

    def record(self, t):
        if isinstance(t, bool):
            return
        try:
            tokens = float(t)
        except (TypeError, ValueError):
            return
        if not math.isfinite(tokens) or tokens < 0.0:
            return
        now = __import__("time").time()
        if now - self._last_h >= 3600:
            self._hourly = 0.0
            self._last_h = now
        if now - self._last_d >= 86400:
            self._daily = 0.0
            self._last_d = now
        self._hourly += tokens
        self._daily += tokens
        self._count += 1

    def reset(self):
        self._hourly = 0.0
        self._daily = 0.0
        self._count = 0
        self._last_h = __import__("time").time()
        self._last_d = self._last_h


token_budget = TokenBudget()


TIER_MODEL_FILTER = {
    SurvivalTier.NORMAL: lambda entry: True,
    SurvivalTier.LOW_COMPUTE: lambda entry: "gpt-4o" not in entry["model"]
    and entry["max_tokens"] <= 16_000,
    # Free models (Ollama / mock) are always allowed — mirror of automaton
    # "if (isFree || tierOk)" in src/inference/router.ts.
    SurvivalTier.CRITICAL: lambda entry: entry["max_tokens"] <= 1_000
    or entry["provider"] == "mock"
    or entry.get("estimated_cost_per_1k", 1.0) == 0.0,
    SurvivalTier.DEAD: lambda entry: entry["provider"] == "mock"
    or entry.get("estimated_cost_per_1k", 1.0) == 0.0,
    SurvivalTier.UNKNOWN: lambda entry: entry["provider"] == "mock"
    or entry.get("estimated_cost_per_1k", 1.0) == 0.0,
}


class RoutingMatrix:
    def get_candidates(self, tier, task_type):
        try:
            tt = ModelTaskType(task_type)
        except ValueError:
            tt = ModelTaskType.LIGHT
        filter_fn = TIER_MODEL_FILTER.get(tier, TIER_MODEL_FILTER[SurvivalTier.NORMAL])
        candidates = []
        for entry in DEFAULT_MODEL_REGISTRY:
            if entry.get("provider") == "ollama":
                if not _local_llm_enabled():
                    continue
                entry = {**entry, "model": _local_llm_model(), "available": True}
            elif not entry.get("available", True):
                continue
            if not filter_fn(entry):
                continue
            if tt in entry.get("task_types", []):
                candidates.append(entry)
        if not candidates:
            return []
        candidates.sort(key=lambda e: e.get("priority", 999))
        return candidates


routing_matrix = RoutingMatrix()


class InferenceRouter:
    def __init__(
        self,
        provider_name="mock",
        model_name="mock-model-1",
        max_retries=2,
        max_per_call=None,
        max_hourly=None,
        max_daily=None,
        timeout_sec: Optional[float] = None,
    ):
        self.provider_name = provider_name
        self.model_name = model_name
        if isinstance(max_retries, bool) or max_retries is None:
            self.max_retries = 2
        else:
            try:
                self.max_retries = max(0, min(int(max_retries), 10))
            except (TypeError, ValueError, OverflowError):
                self.max_retries = 2
        self.max_per_call = token_budget.max_per_call if max_per_call is None else max_per_call
        self.max_hourly = token_budget.max_hourly if max_hourly is None else max_hourly
        self.max_daily = token_budget.max_daily if max_daily is None else max_daily
        # Base LLM request timeout (per attempt). NVIDIA cold start needs more;
        # configurable via LLM_TIMEOUT_SEC / OLLAMA_TIMEOUT_SEC (tests keep 10s default).
        raw_timeout = (
            timeout_sec
            if timeout_sec is not None
            else (os.getenv("LLM_TIMEOUT_SEC") or os.getenv("OLLAMA_TIMEOUT_SEC") or "10.0")
        )
        if isinstance(raw_timeout, bool):
            self.timeout_sec = 10.0
        else:
            try:
                t_val = float(raw_timeout)
                self.timeout_sec = t_val if math.isfinite(t_val) and t_val > 0.0 else 10.0
            except (TypeError, ValueError):
                self.timeout_sec = 10.0
        self.fallback = MockDecider()
        if max_per_call is not None:
            token_budget.max_per_call = max_per_call
        if max_hourly is not None:
            token_budget.max_hourly = max_hourly
        if max_daily is not None:
            token_budget.max_daily = max_daily
        self.adapter = None
        # Project LLM policy (llm/local_llm_gate.py): Ollama is the ONLY real
        # provider. It is wired only when fully and explicitly configured
        # (LLM_PROVIDER=ollama + loopback OLLAMA_BASE_URL + OLLAMA_MODEL); no
        # hardcoded model/URL, and never any OpenAI/hosted adapter.
        self.ollama_adapter = None
        if _local_llm_enabled():
            try:
                self.ollama_adapter = OllamaProviderAdapter(
                    model_name=_local_llm_model(), endpoint=_local_llm_base_url()
                )
            except Exception:  # noqa: BLE001 — never fail router construction on a bad URL
                self.ollama_adapter = None
        if provider_name == "fake":
            # Test/staging harness only: deterministic in-process adapter.
            self.adapter = FakeLLMAdapter()
        # "mock" (and any unsupported name such as "openai") installs NO primary
        # adapter: decide() uses the local Ollama adapter when the gate enabled
        # it, otherwise the deterministic MockDecider. No hosted provider exists.

    def select_model(self, tier, task_type):
        from agent_core.inference_router import ModelTaskType as MT

        try:
            tt = MT(task_type) if task_type else ModelTaskType.LIGHT
        except (ValueError, TypeError):
            tt = ModelTaskType.LIGHT
        cand = routing_matrix.get_candidates(tier, tt)
        return cand[0] if cand else None

    @property
    def primary_adapter(self):
        """The configured provider adapter, or None when the provider has no
        credentials/config (e.g. InferenceRouter("openai") without an API key).
        Callers must fall back to the deterministic MockDecider when None."""
        return self.adapter

    def decide(self, context, schemas, step):
        self._tried_ollama_this_decide = False
        if context is None:
            dec = self.fallback.decide(None, step)
            dec.llm_metadata = {
                "provider": "mock_fallback",
                "model": "mock",
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "request_duration": 0.01,
                "request_id": "no_adapter",
            }
            token_budget.record(0)
            return dec
        tier = context.economy.survival_tier
        desc = getattr(context.task, "description", "") or ""
        tt = desc.split(":", 1)[1].strip() if ":" in desc else "generic"
        est = self._est_tokens(context)
        if not token_budget.can(est):
            dec = self.fallback.decide(context, step)
            dec.llm_metadata = {
                "provider": "mock_fallback",
                "model": "mock",
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "request_duration": 0.01,
                "request_id": "budget_overflow",
            }
            return dec
        model = self.select_model(tier, tt)
        for attempt in range(self.max_retries + 1):
            try:
                if not self.adapter:
                    # No paid provider → use free local inference when available.
                    if self.ollama_adapter:
                        resp = self.ollama_adapter.decide(context, schemas, timeout=min(self.timeout_sec, 60.0))
                        dec = resp.decision
                        dec.estimated_cost_usd = 0.0
                        dec.llm_metadata = {
                            "provider": "ollama",
                            "model": resp.metadata.model,
                            "input_tokens": resp.metadata.input_tokens,
                            "output_tokens": resp.metadata.output_tokens,
                            "total_tokens": resp.metadata.total_tokens,
                            "request_duration": resp.metadata.request_duration,
                            "request_id": resp.metadata.request_id,
                        }
                        token_budget.record(est if est > 0 else resp.metadata.total_tokens)
                        return dec
                    dec = self.fallback.decide(context, step)
                    dec.llm_metadata = {
                        "provider": "mock_fallback",
                        "model": "mock",
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "total_tokens": 0,
                        "request_duration": 0.01,
                        "request_id": "no_adapter",
                    }
                    token_budget.record(est if est > 0 else 0)
                    return dec
                timeout = self.timeout_sec + attempt * 5.0
                resp = self.adapter.decide(context, schemas, timeout=timeout)
                dec = resp.decision
                dec.estimated_cost_usd = resp.metadata.estimated_cost
                dec.llm_metadata = {
                    "provider": resp.metadata.provider,
                    "model": resp.metadata.model,
                    "input_tokens": resp.metadata.input_tokens,
                    "output_tokens": resp.metadata.output_tokens,
                    "total_tokens": resp.metadata.total_tokens,
                    "request_duration": resp.metadata.request_duration,
                    "request_id": resp.metadata.request_id,
                }
                token_budget.record(
                    est if est > 0 else resp.metadata.total_tokens
                )
                return dec
            except (LLMTimeoutError, LLMParsingError):
                # No cross-provider fallback (project LLM policy): a failing
                # primary adapter retries itself, then degrades to the
                # deterministic mock — never to another LLM provider.
                pass  # continue retry loop / fall to mock
            except LLMAdapterError:
                break
            except Exception:
                break
        dec = self.fallback.decide(context, step)
        dec.llm_metadata = {
            "provider": "mock_fallback",
            "model": "mock",
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "request_duration": 0.01,
            "request_id": "router_error",
        }
        return dec

    def _est_tokens(self, context):
        d = len(getattr(context.task, "description", "") or "")
        m = sum(len(str(c.content)) for c in getattr(context, "memory", []))
        return min(int((d + m) / 4), self.max_per_call)

    def reset_budgets(self):
        token_budget.reset()

    def get_per_call(self):
        return token_budget.max_per_call

    def get_hourly(self):
        return token_budget.max_hourly

    def get_daily(self):
        return token_budget.max_daily

    def estimate_cost(self, inp, out, model="mock-model-1"):
        total = inp + out
        if model.startswith("gpt-4o-mini"):
            return round(total / 1_000 * 0.15, 6)
        if model.startswith("gpt-4o"):
            return round(total / 1_000 * 3.00, 6)
        return round(total / 1_000 * 0.015, 6)
