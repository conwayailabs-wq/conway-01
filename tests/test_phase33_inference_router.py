# Phase 33 Inference Router Tests
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from enum import Enum
from dataclasses import dataclass

from agent_core.context import AgentContext, AgentDecision, SurvivalTier
from agent_core.inference_router import (
    ModelTaskType,
    ModelInfo,
    TokenBudget,
    InferenceRouter,
    RoutingMatrix,
    DEFAULT_MODEL_REGISTRY,
    token_budget,
)


class TestModelTaskType:
    def test_enum_values(self):
        assert ModelTaskType.COMPUTE_INTENSIVE.value == "compute_intensive"
        assert ModelTaskType.LIGHT.value == "light"
        assert ModelTaskType.ANALYSIS.value == "analysis"
        assert ModelTaskType.CREATIVE.value == "creative"

    def test_enum_inheritance(self):
        assert isinstance(ModelTaskType.COMPUTE_INTENSIVE, Enum)
        assert isinstance(ModelTaskType.COMPUTE_INTENSIVE, str)


class TestModelInfo:
    def test_dataclass(self):
        m = ModelInfo(
            provider="openai",
            model="gpt-4o-mini",
            task_types=["compute_intensive", "light"],
            max_tokens=16_000,
            estimated_cost_per_1k=0.15,
        )
        assert m.provider == "openai"
        assert m.model == "gpt-4o-mini"
        assert m.task_types == ["compute_intensive", "light"]
        assert m.max_tokens == 16_000
        assert m.estimated_cost_per_1k == 0.15
        assert m.available is True
        assert m.priority == 0

    def test_dataclass_defaults(self):
        m = ModelInfo(
            provider="mock",
            model="mock-1",
            task_types=["light"],
            max_tokens=1000,
            estimated_cost_per_1k=0.015,
        )
        assert m.available is True
        assert m.priority == 0


class TestTokenBudget:
    def test_can_and_record(self):
        budget = TokenBudget()
        assert budget.can(3_500) is True
        budget.record(3_500)
        # After recording 3500, can we afford another 3500? Total would be 7000 <= 10000
        assert budget.can(3_500) is True
        budget.reset()
        assert budget.can(3_500) is True

    def test_hourly_reset(self):
        budget = TokenBudget()
        budget.record(3_500)
        # After recording 3500, can still afford 500 more before per-call limit
        assert budget.can(500) is True
        budget.reset()
        assert budget.can(3_500) is True

    def test_max_limits(self, monkeypatch):
        # Defaults (no env override) must preserve the Phase-34 contract.
        for var in ("CONWAY_TOKEN_BUDGET_PER_CALL", "CONWAY_TOKEN_BUDGET_HOURLY", "CONWAY_TOKEN_BUDGET_DAILY"):
            monkeypatch.delenv(var, raising=False)
        budget = TokenBudget()
        assert budget.max_per_call == 4_000
        assert budget.max_hourly == 10_000
        assert budget.max_daily == 50_000

    def test_env_override(self, monkeypatch):
        # Operators can raise the budget for local/free providers (Ollama
        # burns 3-8k PROMPT tokens per call and exhausted the fixed 10k/hour).
        monkeypatch.setenv("CONWAY_TOKEN_BUDGET_PER_CALL", "8000")
        monkeypatch.setenv("CONWAY_TOKEN_BUDGET_HOURLY", "250000")
        monkeypatch.setenv("CONWAY_TOKEN_BUDGET_DAILY", "2000000")
        budget = TokenBudget()
        assert budget.max_per_call == 8_000
        assert budget.max_hourly == 250_000
        assert budget.max_daily == 2_000_000


class TestRoutingMatrix:
    def test_normal_tier_allows_all(self):
        rm = RoutingMatrix()
        candidates = rm.get_candidates(SurvivalTier.NORMAL, ModelTaskType.LIGHT)
        assert len(candidates) > 0

    def test_low_compute_excludes_gpt4o(self):
        rm = RoutingMatrix()
        candidates = rm.get_candidates(SurvivalTier.LOW_COMPUTE, ModelTaskType.LIGHT)
        gpt4o_models = [c for c in candidates if "gpt-4o" in c["model"]]
        assert len(gpt4o_models) == 0

    def test_critical_tier_limits(self):
        rm = RoutingMatrix()
        candidates = rm.get_candidates(SurvivalTier.CRITICAL, ModelTaskType.LIGHT)
        for c in candidates:
            # Cost-control invariant: CRITICAL tier caps token spend on PAID
            # providers. Free providers (mock, ollama-local) are exempt —
            # they cost $0.00 regardless of max_tokens.
            is_free = c.get("estimated_cost_per_1k", 1.0) == 0.0
            assert c["max_tokens"] <= 1_000 or is_free

    def test_dead_tier_only_mock(self):
        rm = RoutingMatrix()
        candidates = rm.get_candidates(SurvivalTier.DEAD, ModelTaskType.LIGHT)
        for c in candidates:
            # DEAD tier: zero USD spend allowed. Mock and FREE local providers
            # (ollama, $0.00/1k) are still permitted — free cognition costs no
            # budget and is what keeps the agent alive (automaton: isFree
            # bypasses tier checks).
            assert (
                c["provider"] == "mock"
                or c.get("estimated_cost_per_1k", 1.0) == 0.0
            )

    def test_generic_task_type(self):
        rm = RoutingMatrix()
        candidates = rm.get_candidates(SurvivalTier.NORMAL, "generic")
        assert len(candidates) > 0


class TestInferenceRouter:
    def test_init_mock(self):
        router = InferenceRouter(provider_name="mock", model_name="mock-model-1")
        assert router.provider_name == "mock"
        assert router.model_name == "mock-model-1"
        assert router.max_retries == 2

    def test_init_fake(self):
        router = InferenceRouter(provider_name="fake", model_name="mock-model-1")
        assert router.provider_name == "fake"

    def test_init_openai_no_key(self, monkeypatch):
        import os
        monkeypatch.setenv("OPENAI_API_KEY", "")
        router = InferenceRouter(provider_name="openai", model_name="gpt-4o-mini")
        assert router.adapter is None

    def test_select_model(self):
        router = InferenceRouter(provider_name="mock", model_name="mock-model-1")
        model = router.select_model(SurvivalTier.NORMAL, ModelTaskType.LIGHT)
        assert model is not None
        assert model["model"] == "mock-model-1"  # pylint: disable=unsubscriptable-object

    def test_select_model_generic(self):
        router = InferenceRouter(provider_name="mock", model_name="mock-model-1")
        model = router.select_model(SurvivalTier.NORMAL, "generic")
        assert model is not None

    def test_select_model_unknown_task(self):
        router = InferenceRouter(provider_name="mock", model_name="mock-model-1")
        model = router.select_model(SurvivalTier.NORMAL, "unknown_task")
        assert model is not None

    def test_decide_budget_overflow(self):
        from agent_core.context import SurvivalTier

        # Use dict-based mocks (cleaner, avoids class scope issues)
        mock_task = type("MockTask", (), {"description": "compute_intensive"})()
        mock_economy = type("MockEconomy", (), {"survival_tier": SurvivalTier.NORMAL})()

        context = AgentContext(
            task=mock_task,
            economy=mock_economy,
            memory=[],
        )

        router = InferenceRouter(provider_name="mock", model_name="mock-model-1")
        token_budget.record(50_000)  # Exhaust daily budget
        dec = router.decide(context, [], "step1")
        assert dec.llm_metadata["request_id"] == "budget_overflow"

    def test_decide_no_adapter(self):
        router = InferenceRouter(provider_name="mock", model_name="mock-model-1")
        dec = router.decide(None, [], "step1")
        assert dec.llm_metadata["provider"] == "mock_fallback"
        assert dec.llm_metadata["request_id"] == "no_adapter"

    def test_decay_tier_routing(self):
        token_budget.reset()
        router = InferenceRouter(provider_name="mock", model_name="mock-model-1")

        class MockTask:
            description = "compute_intensive"

        class MockEconomy:
            survival_tier = SurvivalTier.NORMAL

        context = AgentContext(
            task=MockTask(),
            economy=MockEconomy(),
            memory=[],
        )

        dec = router.decide(context, [], "step1")
        assert dec.llm_metadata["request_id"] != "budget_overflow"

    def test_estimate_cost(self):
        router = InferenceRouter(provider_name="mock", model_name="mock-model-1")
        cost = router.estimate_cost(500, 200, "gpt-4o-mini")
        assert cost == 0.105

        cost2 = router.estimate_cost(500, 200, "gpt-4o")
        assert cost2 == 2.1

        cost3 = router.estimate_cost(500, 200, "mock-model-1")
        assert cost3 == 0.0105

    def test_get_budget_limits(self):
        router = InferenceRouter(provider_name="mock", model_name="mock-model-1")
        assert router.get_per_call() == 4_000
        assert router.get_hourly() == 10_000
        assert router.get_daily() == 50_000

    def test_reset_budgets(self):
        router = InferenceRouter(provider_name="mock", model_name="mock-model-1")
        router.reset_budgets()
        assert token_budget._hourly == 0.0
        assert token_budget._daily == 0.0


class TestDEFAULT_MODEL_REGISTRY:
    def test_has_mock_model(self):
        assert len(DEFAULT_MODEL_REGISTRY) > 0
        mock_entries = [e for e in DEFAULT_MODEL_REGISTRY if e["provider"] == "mock"]
        assert len(mock_entries) > 0

    def test_openai_entries_have_available(self):
        for e in DEFAULT_MODEL_REGISTRY:
            if e["provider"] == "openai":
                assert "available" in e

    def test_registry_priority_ordering(self):
        priorities = [e.get("priority", 999) for e in DEFAULT_MODEL_REGISTRY]
        assert priorities == sorted(priorities)