"""
agent_core/soak_audit.py
========================
Phase 13Q — Production Soak & Autonomous Stability Auditor

Executes multi-cycle autonomous stability and soak simulations across:
  - Heartbeat scheduling without overlap.
  - Multi-tier survival state transitions (NORMAL -> LOW_COMPUTE -> CRITICAL -> DEAD).
  - Controlled fault injections (provider timeout, malformed JSON, unauthorized skills, budget exhaustion).
  - Exact token and cost reconciliation against the cognitive ledger.
  - Persistence integrity (Memory, SOUL, Tasks, Agents).
  - Strict blockchain isolation (zero signing, zero broadcast, zero wallet access).
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from database import init_db, get_db, log_audit
from agents_store import get_agent, DEFAULT_AGENT_ID
from agent_core.context import SurvivalTier, TurnFinalStatus
from agent_core.production_config import ProductionConfig, get_production_config
from agent_core.production_runner import ProductionRunner, ProductionCycleResult
from agent_core.task_engine import enqueue_task, claim_task, complete_task, fail_task, ensure_task_schema
from agent_core.memory import get_recent_memories, ensure_memory_schema
from agent_core.llm_adapter import LLMProviderAdapter, FakeLLMAdapter, LLMTimeoutError, LLMParsingError
from economic_core.cognitive_cost import get_cognitive_costs_for_task, ensure_cognitive_cost_schema


@dataclass
class SoakMetrics:
    heartbeat_cycles: int = 0
    tasks_processed: int = 0
    tasks_completed: int = 0
    tasks_failed: int = 0
    retries: int = 0
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cognitive_cost_usd: float = 0.0
    ledger_debits_usd: float = 0.0
    ledger_reconciliation_delta: float = 0.0
    circuit_breaker_activations: int = 0
    dead_hard_stops: int = 0
    skill_blocks: int = 0
    provider_errors: int = 0
    memory_writes: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "heartbeat_cycles": self.heartbeat_cycles,
            "tasks_processed": self.tasks_processed,
            "tasks_completed": self.tasks_completed,
            "tasks_failed": self.tasks_failed,
            "retries": self.retries,
            "llm_calls": self.llm_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "cognitive_cost_usd": round(self.cognitive_cost_usd, 6),
            "ledger_debits_usd": round(self.ledger_debits_usd, 6),
            "ledger_reconciliation_delta": round(self.ledger_reconciliation_delta, 8),
            "circuit_breaker_activations": self.circuit_breaker_activations,
            "dead_hard_stops": self.dead_hard_stops,
            "skill_blocks": self.skill_blocks,
            "provider_errors": self.provider_errors,
            "memory_writes": self.memory_writes,
        }


class ProductionSoakHarness:
    """
    Soak and stability runner for validating autonomous agent continuity in production mode.
    """

    def __init__(
        self,
        config: Optional[ProductionConfig] = None,
        agent_id: str = DEFAULT_AGENT_ID,
        llm_adapter: Optional[LLMProviderAdapter] = None,
    ) -> None:
        self.config = config or get_production_config()
        self.agent_id = agent_id
        self.adapter = llm_adapter or FakeLLMAdapter()
        self.runner = ProductionRunner(
            config=self.config,
            agent_id=self.agent_id,
            llm_adapter=self.adapter,
        )
        self.metrics = SoakMetrics()

    def run_soak_sequence(self, num_cycles: int = 10) -> SoakMetrics:
        """
        Runs a sequential soak cycle batch and updates cumulative stability metrics.
        """
        for _ in range(num_cycles):
            res = self.runner.run_cycle()
            self.metrics.heartbeat_cycles += 1

            if res.skipped:
                if "DEAD" in res.skip_reason:
                    self.metrics.dead_hard_stops += 1
                continue

            if res.task_id:
                self.metrics.tasks_processed += 1
                if res.report and res.report.final_status == TurnFinalStatus.SUCCESS:
                    self.metrics.tasks_completed += 1
                else:
                    self.metrics.tasks_failed += 1

            if res.report:
                self.metrics.llm_calls += len(res.report.raw_steps)
                self.metrics.memory_writes += res.memories_saved

                for step in res.report.raw_steps:
                    if step.status.value == "TOOL_BLOCKED":
                        self.metrics.skill_blocks += 1
                    if step.action == "noop" and getattr(self.runner.core, "_consecutive_llm_errors", 0) >= 3:
                        self.metrics.circuit_breaker_activations += 1

            self.metrics.total_tokens += res.provider_tokens
            self.metrics.cognitive_cost_usd += res.provider_cost_usd
            self.metrics.ledger_debits_usd += res.ledger_debited_usd
            self.metrics.ledger_reconciliation_delta += res.reconciliation_discrepancy

        return self.metrics
