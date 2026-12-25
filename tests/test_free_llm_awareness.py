"""The agent's inference is FREE (local Ollama) — economics must know it.

Before this fix:
  * mock/ollama inference rows in unified_spend_ledger counted as real burn;
  * survival took the tier from the USDC-only runway health even when the REAL
    wallet (SOL included) was readable — $5.52 of SOL and 0 USDC = CRITICAL;
  * the per-step budget gate charged MIN_LLM_CALL_COST_USD for a $0 provider;
  * the prompt never told the model that inference costs nothing.
No network, no wallet, isolated DB (CONWAY_DB_PATH).
"""
from __future__ import annotations

import json
import time
from types import SimpleNamespace

from agent_core import survival as survival_mod
from agent_core.context import (
    AgentContext, AgentIdentity, EconomicSnapshot, SurvivalTier, TaskContext,
)
from agent_core.core import AgentCore
from agent_core.llm_adapter import (
    AgentDecision, LLMExecutionMetadata, LLMProviderAdapter,
    OllamaProviderAdapter, StructuredLLMResponse, _build_user_prompt,
)
from database import get_db, init_db
from economic_core.runway import FinancialHealthState, calculate_measured_burn


# ---------------------------------------------------------------- burn ----

def _ledger(rows):
    init_db()
    from economic_core.spend import ensure_spend_schema
    with get_db() as conn:
        cur = conn.cursor()
        ensure_spend_schema(cur)
        cur.execute("DELETE FROM unified_spend_ledger")
        now = time.time()
        for i, (cat, amount, provider) in enumerate(rows):
            meta = json.dumps({"provider": provider}) if provider else "{}"
            cur.execute(
                "INSERT INTO unified_spend_ledger (id, task_id, category, amount_usd,"
                " agent_id, metadata, recorded_at) VALUES (?, 'free_llm_task', ?, ?, 'conway-01', ?, ?)",
                (f"free_llm_{i}", cat, amount, meta, now - 60),
            )
        conn.commit()


def test_free_provider_inference_is_not_burn():
    _ledger([("inference", 0.4, "mock"), ("inference", 0.3, "ollama")])
    burn, _, _ = calculate_measured_burn(30)
    assert burn == 0.0


def test_paid_inference_and_onchain_fees_still_count():
    _ledger([("inference", 0.4, "mock"), ("inference", 0.25, "openai"),
             ("onchain_fee", 0.01, None)])
    burn, _, _ = calculate_measured_burn(30)
    assert abs(burn - 0.26) < 1e-9


# ------------------------------------------------------------ survival ----

def _snapshot_usdc_zero():
    return SimpleNamespace(
        liquidity=[SimpleNamespace(asset="USDC_BASE_UNITS", available_amount=0.0)],
        financial_health=FinancialHealthState.CRITICAL,
        runway_days_measured=0.0,
        runway_status="MEASURED",
        measured_burn_30d=0.40,
    )


def _real_wallet(monkeypatch, sol, usdc):
    snap = {"SOL": {"value": sol, "source": "onchain"},
            "USDC": {"value": usdc, "source": "onchain"}}
    monkeypatch.setattr(survival_mod, "agent_wallet",
                        SimpleNamespace(get_balance_snapshot=lambda: snap))
    monkeypatch.setattr(survival_mod, "get_finance_adapter",
                        lambda: SimpleNamespace(is_real_money=True))
    monkeypatch.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", True)
    monkeypatch.setattr(survival_mod.config, "SOL_USD_PRICE", 150.0)
    monkeypatch.setattr(survival_mod, "generate_financial_snapshot", _snapshot_usdc_zero)


def test_sol_only_wallet_with_tiny_burn_is_not_critical(monkeypatch):
    _real_wallet(monkeypatch, sol=5.52 / 150.0, usdc=0.0)  # ~$5.52, 0 USDC
    state = survival_mod.get_survival_state()
    assert state["liquidity_source"] == "onchain"
    assert state["tier"] == SurvivalTier.NORMAL.value  # 5.52 / (0.40/30) = 414 days


def test_real_wallet_with_heavy_burn_is_still_critical(monkeypatch):
    _real_wallet(monkeypatch, sol=5.52 / 150.0, usdc=0.0)
    monkeypatch.setattr(survival_mod, "generate_financial_snapshot", lambda: SimpleNamespace(
        **{**vars(_snapshot_usdc_zero()), "measured_burn_30d": 60.0}))  # $2/day -> 2.8 days
    assert survival_mod.get_survival_state()["tier"] == SurvivalTier.CRITICAL.value


def test_empty_real_wallet_is_still_dead(monkeypatch):
    _real_wallet(monkeypatch, sol=0.0, usdc=0.0)
    assert survival_mod.get_survival_state()["tier"] == SurvivalTier.DEAD.value


# ---------------------------------------------------------- budget gate ----

class _FreeAdapter(LLMProviderAdapter):
    is_free = True

    def decide(self, context, available_schemas, max_tokens=500, timeout=10.0):
        return StructuredLLMResponse(
            decision=AgentDecision(action="system_status", arguments={}),
            metadata=LLMExecutionMetadata(provider="ollama", model="local", estimated_cost=0.0),
        )


def _ctx(budget, tier=SurvivalTier.CRITICAL):
    init_db()
    return AgentContext(
        identity=AgentIdentity(agent_id="test-agent"),
        economy=EconomicSnapshot(usdc_balance=0.0, survival_tier=tier, cognitive_budget_usd=budget),
        task=TaskContext(task_id="t_free", description="Survive"),
        max_steps=1,
    )


def test_free_adapter_is_not_blocked_by_cognitive_budget():
    result = AgentCore(llm_adapter=_FreeAdapter()).run_turn(_ctx(budget=0.0))
    assert result.steps[0].status.value != "BUDGET_EXCEEDED"


def test_ollama_adapter_declares_itself_free():
    assert OllamaProviderAdapter.is_free is True
    assert LLMProviderAdapter.is_free is False


# -------------------------------------------------------------- prompt ----

def test_prompt_tells_the_model_inference_is_free():
    prompt = _build_user_prompt(_ctx(budget=0.005), context_chars=500, free_inference=True)
    assert "Inference is FREE" in prompt
    assert "Cognitive Budget Remaining" not in prompt


def test_paid_prompt_keeps_the_budget_line():
    prompt = _build_user_prompt(_ctx(budget=0.005), context_chars=500)
    assert "Cognitive Budget Remaining" in prompt


def test_free_adapter_is_not_throttled_by_token_budget():
    """Live sandbox cycle 2026-10-14: cycle 2 ended BUDGET_EXHAUSTED 'token budget
    overflow' — the 10k/hour token cap (meant for paid APIs) throttled free Ollama."""
    core = AgentCore(llm_adapter=_FreeAdapter())
    core._token_budget.record(10**9)  # hourly/daily window already exhausted
    report = core.run_full_turn(_ctx(budget=0.0))
    assert report.termination_reason != "token budget overflow"


def test_paid_adapter_still_throttled_by_token_budget():
    class _Paid(_FreeAdapter):
        is_free = False

    core = AgentCore(llm_adapter=_Paid())
    core._token_budget.record(10**9)
    report = core.run_full_turn(_ctx(budget=5.0))
    assert report.termination_reason == "token budget overflow"
