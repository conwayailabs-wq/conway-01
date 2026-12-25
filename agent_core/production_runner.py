"""
agent_core/production_runner.py
===============================
Phase 13P — Controlled Production Agent Runner

Executes the promoted Agent Core in production under strict guardrails:
  - Non-destructive idempotent schema initialization.
  - Strict cognitive budget enforcement (0.05 USDC default).
  - Exact token and cost reconciliation.
  - Inter-turn memory & SOUL evolution with immutable constitution protection.
  - Zero private key, wallet, or Solana broadcast capabilities.
"""
from __future__ import annotations

import logging
import math
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)


def _safe_nonneg_float(value: Any, default: float = 0.0) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num) or num < 0.0:
        return default
    return num


def _llm_tick_enabled() -> bool:
    """True only when PRODUCTION_LLM_TICK_ENABLED is explicitly enabled (default OFF)."""
    return os.getenv("PRODUCTION_LLM_TICK_ENABLED", "false").strip().lower() in ("true", "1", "yes")

from database import init_db, get_db, log_audit
from agents_store import get_agent, DEFAULT_AGENT_ID, seed_default_agent_if_needed, ensure_agents_schema
from agent_core.context import (
    AgentContext,
    AgentIdentity,
    EconomicSnapshot,
    MemoryEntry,
    SurvivalTier,
    TaskContext,
    FullTurnReport,
    TurnFinalStatus,
)
from agent_core.core import AgentCore
from agent_core.survival import get_survival_state
from agent_core.memory import get_recent_memories, save_memory, ensure_memory_schema
from agent_core.soul import SoulIdentity
from agent_core.task_engine import (
    claim_task,
    complete_task,
    fail_task,
    ensure_task_schema,
)
from agent_core.llm_adapter import LLMProviderAdapter, FakeLLMAdapter
from agent_core.production_config import ProductionConfig, get_production_config
from economic_core.cognitive_cost import (
    get_cognitive_costs_for_task,
    ensure_cognitive_cost_schema,
)


@dataclass
class ProductionCycleResult:
    cycle_number: int
    agent_id: str
    tier: str
    task_id: Optional[str]
    report: Optional[FullTurnReport]
    provider_tokens: int = 0
    provider_cost_usd: float = 0.0
    ledger_debited_usd: float = 0.0
    reconciliation_discrepancy: float = 0.0
    skipped: bool = False
    skip_reason: str = ""
    elapsed_ms: float = 0.0
    memories_saved: int = 0
    soul_updated: bool = False


class ProductionRunner:
    """
    Production Agent Runner promoted in Phase 13P.
    Executes autonomous cognitive cycles exclusively within verified safe boundaries.
    """

    def __init__(
        self,
        config: Optional[ProductionConfig] = None,
        agent_id: str = DEFAULT_AGENT_ID,
        llm_adapter: Optional[LLMProviderAdapter] = None,
    ) -> None:
        self.config = config or get_production_config()
        self.config.validate_invariants()
        self.agent_id = agent_id

        # Set environment variable to target production DB
        os.environ["CONWAY_DB_PATH"] = self.config.db_path

        # Idempotently ensure all schemas exist in production DB
        init_db()
        ensure_task_schema()
        ensure_memory_schema()
        with get_db() as conn:
            ensure_agents_schema(conn.cursor())
            ensure_cognitive_cost_schema(conn.cursor())
            seed_default_agent_if_needed(conn.cursor())
            conn.commit()

        # Initialize LLM Adapter
        # Project LLM policy (llm/local_llm_gate.py): Ollama is the ONLY real
        # provider, and only when fully configured. OpenAI is not supported;
        # an unsupported or incomplete configuration fails closed to the
        # deterministic MockDecider (no LLM call) — see _mock_only below.
        from llm.local_llm_gate import local_llm_base_url, local_llm_enabled, local_llm_model

        _provider = (self.config.llm_provider or "mock").strip().lower()
        if llm_adapter is not None:
            self.adapter = llm_adapter
        elif _provider == "ollama" and local_llm_enabled():
            from agent_core.llm_adapter import OllamaProviderAdapter
            self.adapter = OllamaProviderAdapter(
                model_name=local_llm_model(), endpoint=local_llm_base_url()
            )
        else:
            if _provider not in ("mock", "local", "", "ollama"):
                log_audit(
                    "LLM_PROVIDER_UNSUPPORTED",
                    "WARN",
                    f"LLM_PROVIDER={_provider!r} is not supported (only mock/ollama); "
                    "running with no LLM (MockDecider).",
                )
            self.adapter = FakeLLMAdapter()

        # Local-brain fast path (mainnet autonomy 2026-09-11): gemma4:12b on
        # CPU takes minutes per decide(). Letting the HEARTBEAT cycle burn that
        # every 60s makes the loop useless (every cycle CIRCUIT_BROKEN on the
        # step timeout). When the configured brain is a LOCAL Ollama model, the
        # heartbeat tick runs on the deterministic MockDecider (instant, $0)
        # and Ollama is reserved for REAL work tasks (knowledge/customer work)
        # where a slower, smarter decision is worth it. Explicitly injected
        # adapters (FakeLLMAdapter / paid providers in tests or staging) keep
        # the existing all-adapter behavior.
        # NOTE (boot crash fix 2026-09-14): the name was previously only bound
        # inside the `ollama` branch above, so with provider=openai this line
        # raised UnboundLocalError at startup. Unconditional import here.
        from agent_core.llm_adapter import OllamaProviderAdapter as _OllamaAdapter
        self._local_llm = isinstance(self.adapter, _OllamaAdapter)
        # No-LLM mode (2026-09-28): provider "mock" (the operator's real setup)
        # runs EVERY cycle on the deterministic MockDecider, exactly what the
        # live agent already did (ledger: mock/mock-model-1). FakeLLMAdapter is
        # kept only for explicitly injected test adapters: its fixed
        # "system_status" action is not an allowed tool.
        # Any configuration that did not produce the local Ollama adapter
        # (mock, unsupported provider, or incomplete Ollama config) runs on the
        # MockDecider only — FakeLLMAdapter is never used for decisions.
        self._mock_only = llm_adapter is None and not self._local_llm
        self._mock_decider = None
        if self._local_llm or self._mock_only:
            from agent_core.mock_decider import MockDecider
            self._mock_decider = MockDecider()

        self.core = AgentCore(llm_adapter=self.adapter)
        self.soul = SoulIdentity(filepath=self.config.soul_path)
        self._cycle_count = 0

    def run_cycle(self) -> ProductionCycleResult:
        """Execute one complete controlled production cycle."""
        self._cycle_count += 1
        cycle_start = time.time()
        cycle_num = self._cycle_count

        # 1. Survival Check
        survival = get_survival_state()
        tier_str = survival["tier"]
        tier = SurvivalTier(tier_str)

        if tier == SurvivalTier.DEAD:
            log_audit("PROD_DEAD_HALT", "WARN", f"[13P] cycle={cycle_num} DEAD hard-stop active.")
            return ProductionCycleResult(
                cycle_number=cycle_num,
                agent_id=self.agent_id,
                tier=tier_str,
                task_id=None,
                report=None,
                skipped=True,
                skip_reason="SurvivalTier=DEAD: all cognition blocked.",
                elapsed_ms=(time.time() - cycle_start) * 1000.0,
            )

        # 2. Economic Budget Bound — on-chain USDC when SolanaAdapter is active.
        from finance.balances import merge_onchain_usdc
        agent_rec = merge_onchain_usdc(get_agent(self.agent_id), agent_id=self.agent_id) or {}
        db_balance = _safe_nonneg_float(agent_rec.get("usdc_balance"), 0.0)
        db_spent = _safe_nonneg_float(agent_rec.get("total_spent"), 0.0)
        from database import get_real_revenue_summary
        real_rev = get_real_revenue_summary() or {}
        db_rev = _safe_nonneg_float(real_rev.get("realized_usdc"), 0.0)

        # Budget bounded by tier and configuration.
        # On mainnet the wallet may hold SOL but 0 USDC — never let the budget
        # collapse to 0 because of that. Use the config floor as lower bound.
        budget_usd = min(float(self.config.cognitive_budget_usd), max(db_balance, 0.05))

        # 3. Claim Task
        claimed = claim_task()
        if claimed and tier == SurvivalTier.CRITICAL:
            # Under critical survival pressure, prioritize income-generating opportunities
            task_type = str(claimed.get("task_type") or "")
            if task_type not in {"CUSTOMER_REQUEST", "KNOWLEDGE_WORK", "MEMECOIN_LAUNCH", "INCOME_TASK"}:
                claimed = None

        if claimed:
            task_ctx = TaskContext(
                task_id=claimed["task_id"],
                description=f"Type: {claimed['task_type']}",
                priority=claimed["priority"],
                payload=claimed["payload"],
            )
        else:
            task_ctx = TaskContext(
                task_id=f"prod_hb_{uuid.uuid4().hex[:8]}",
                description="Production autonomous heartbeat tick",
            )

        # 4. Context Assembly
        recent_mems = get_recent_memories(self.agent_id, limit=5)
        memory_entries = [
            MemoryEntry(
                role="observation",
                content=str(m.get("observation") or ""),
                timestamp=float(m.get("timestamp") or time.time()),
            )
            for m in recent_mems
        ]
        soul_text = self.soul.read_soul()

        ctx = AgentContext(
            identity=AgentIdentity(agent_id=self.agent_id),
            economy=EconomicSnapshot(
                usdc_balance=db_balance,
                total_spent=db_spent,
                total_revenue=db_rev,
                runway_days=survival["runway"],
                survival_tier=tier,
                cognitive_budget_usd=budget_usd,
            ),
            task=task_ctx,
            memory=memory_entries,
            soul=soul_text,
            max_steps=self.config.max_steps_per_turn,
        )

        # Local-brain task routing: ONLY real work (knowledge/customer/assignment)
        # gets the slow local LLM; heartbeat ticks use the deterministic
        # MockDecider so the loop stays fast and never trips the step timeout.
        if self._mock_only and self._mock_decider is not None:
            self.core._llm_adapter = None
            self.core._decider = self._mock_decider
        elif self._local_llm and self._mock_decider is not None:
            is_work = bool(claimed and str(claimed.get("task_type") or "") in {
                "KNOWLEDGE_WORK", "TASK_ASSIGNMENT", "CUSTOMER_REQUEST", "INCOME_TASK"
            })
            # Enable the real brain every 5 idle ticks only when explicitly opted-in via
            # PRODUCTION_LLM_TICK_ENABLED=true (default OFF to avoid CIRCUIT_BROKEN under RAM pressure).
            if is_work or (_llm_tick_enabled() and self._cycle_count % 5 == 0):
                self.core._llm_adapter = self.adapter
                self.core._decider = None
                if not claimed:
                    task_ctx.description = "Autonomous Market Scan & MEV Arbitrage Tick (Self-Initiated)"
            else:
                self.core._llm_adapter = None
                self.core._decider = self._mock_decider

        # 5. Core Turn Execution
        # Sprint A fix: loop detector must be reset per-cycle so idle ticks don't accumulate across wakes
        if hasattr(self.core, "_loop_detector"):
            self.core._loop_detector.reset()
        report = self.core.run_full_turn(ctx)

        # 6. Task Resolution
        if claimed:
            if report and report.final_status == TurnFinalStatus.SUCCESS:
                complete_task(claimed["task_id"], {"turn_id": report.turn_id})
            else:
                reason = (
                    getattr(report, "termination_reason", None)
                    or getattr(getattr(report, "final_status", None), "value", None)
                    or "execution_failed"
                )
                fail_task(claimed["task_id"], reason)

        # 7. Memory & SOUL Evolution
        memories_saved = 0
        soul_updated = False

        if report:
            for step_obs in report.step_observations:
                save_memory(
                    agent_id=self.agent_id,
                    turn_id=report.turn_id,
                    task_id=report.task_id,
                    timestamp=step_obs.observed_at,
                    memory_type="SHORT_TERM",
                    action=step_obs.action,
                    result=str(step_obs.output)[:200],
                    observation=f"Status: {step_obs.status.value}",
                    cost_usd=step_obs.cost_usd,
                    survival_tier=tier.value,
                )
                memories_saved += 1

            if report.reflection and report.reflection.learnings:
                save_memory(
                    agent_id=self.agent_id,
                    turn_id=report.turn_id,
                    task_id=report.task_id,
                    timestamp=time.time(),
                    memory_type="REFLECTION",
                    reflection=str(report.reflection.learnings)[:4000],
                    cost_usd=0.0,
                    survival_tier=tier.value,
                )
                new_state = (
                    f"Production Cycle {cycle_num} / Turn {report.turn_id} "
                    f"finished [{report.final_status.value}]. "
                    f"Cost: ${report.cognitive_cost_usd:.6f}."
                )
                soul_updated = self.soul.update_section("Current State", new_state)

            # 7b. UCBE Neural Policy, Checkpoint Persistence & Automatic Cognitive Sleep (Fail-Closed)
            try:
                from agent_core.cognitive.brain import cognitive_brain
                is_ok = report.final_status == TurnFinalStatus.SUCCESS
                rew = 0.90 if is_ok else 0.15
                cognitive_brain.neural_policy.train_step(
                    text=str(task_ctx.description or "Production cycle"),
                    action_taken="TOOL_CALL" if claimed else "GATHER_FACT",
                    reward=rew,
                    cost_usd=float(report.cognitive_cost_usd or 0.0),
                )
                if cycle_num == 1 or cycle_num % 10 == 0:
                    from agent_core.cognitive.brain import simulation_persistence_enabled
                    if simulation_persistence_enabled():
                        cognitive_brain.run_city_multi_agent_simulation(num_agents=100)
                    cognitive_brain.consolidate_memory(max_episodes=200)
                elif cycle_num % 5 == 0 and getattr(cognitive_brain, "_checkpoint_path", None):
                    cognitive_brain.neural_policy.save_to_disk(cognitive_brain._checkpoint_path)
            except Exception as exc:
                _log.warning("production_runner: cognitive_brain update failed: %s", exc)

        # 8. Reconciliation verification
        ledger_entries = get_cognitive_costs_for_task(task_ctx.task_id)
        total_ledger_cost = sum(e.amount for e in ledger_entries)
        total_provider_tokens = sum(e.usage.get("total_tokens", 0) for e in ledger_entries)
        discrepancy = round(abs(report.cognitive_cost_usd - total_ledger_cost), 8) if report else 0.0

        return ProductionCycleResult(
            cycle_number=cycle_num,
            agent_id=self.agent_id,
            tier=tier_str,
            task_id=task_ctx.task_id,
            report=report,
            provider_tokens=total_provider_tokens,
            provider_cost_usd=report.cognitive_cost_usd if report else 0.0,
            ledger_debited_usd=total_ledger_cost,
            reconciliation_discrepancy=discrepancy,
            skipped=False,
            elapsed_ms=(time.time() - cycle_start) * 1000.0,
            memories_saved=memories_saved,
            soul_updated=soul_updated,
        )
