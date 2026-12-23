"""
agent_core/autonomous_runner.py
================================
Phase 13L — Synchronous Autonomous Cycle Runner

Wraps the HeartbeatScheduler logic into a synchronous, testable
"cycle runner" that does NOT require asyncio in the test environment.

This does NOT replace the async HeartbeatScheduler used in production.
It is a deterministic test harness that executes the same decision flow
in a controlled, repeatable manner.

INVARIANTS:
  - NO private key, wallet, or Solana access.
  - NO autonomous spending.
  - NO LLM external calls (Mock only).
  - Uses only isolated in-memory or test DB.
  - DEAD tier always hard-stops execution — zero cognition.
"""
from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass
from typing import Any, List, Optional

from database import log_audit
from agents_store import get_agent, DEFAULT_AGENT_ID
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
from agent_core.memory import get_recent_memories, save_memory
from agent_core.soul import SoulIdentity
from agent_core.task_engine import (
    claim_task,
    complete_task,
    fail_task,
    ensure_task_schema,
)
from agent_core.llm_adapter import LLMProviderAdapter


# ---------------------------------------------------------------------------
# Tier configuration
# ---------------------------------------------------------------------------

TIER_CONFIG = {
    SurvivalTier.NORMAL:      {"budget": 0.10, "max_steps": 5},
    SurvivalTier.LOW_COMPUTE: {"budget": 0.02, "max_steps": 3},
    SurvivalTier.CRITICAL:    {"budget": 0.005, "max_steps": 1},
    SurvivalTier.DEAD:        {"budget": 0.0,  "max_steps": 0},
    SurvivalTier.UNKNOWN:     {"budget": 0.0,  "max_steps": 1},
}


# ---------------------------------------------------------------------------
# Cycle result
# ---------------------------------------------------------------------------

@dataclass
class CycleResult:
    cycle_number: int
    agent_id: str
    tier: str
    task_id: Optional[str]
    report: Optional[FullTurnReport]
    skipped: bool = False           # True when tier is DEAD
    skip_reason: str = ""
    elapsed_ms: float = 0.0
    memory_saved: int = 0
    soul_updated: bool = False


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

class AutonomousRunner:
    """
    Synchronous single-cycle runner for the Conway agent.

    Mirrors what HeartbeatScheduler._execute_cycle() does, but runs
    synchronously so tests don't need asyncio.

    Args:
        agent_id:    The agent whose DB record is used for economic state.
        llm_adapter: Optional real/fake LLM adapter.  Defaults to MockDecider.
    """

    def __init__(
        self,
        agent_id: str = DEFAULT_AGENT_ID,
        llm_adapter: Optional[LLMProviderAdapter] = None,
        inference_router: Optional[Any] = None,
    ) -> None:
        self.agent_id = agent_id
        from agent_core.inference_router import InferenceRouter
        self.core = AgentCore(llm_adapter=llm_adapter, inference_router=inference_router or InferenceRouter("fake"))
        self._cycle_count = 0
        self._consecutive_dead = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run_cycle(self) -> CycleResult:
        """Execute one complete autonomous cycle synchronously."""
        self._cycle_count += 1
        cycle_start = time.time()
        cycle_num = self._cycle_count

        # Step 1 — Survival check
        try:
            survival = get_survival_state()
        except Exception as exc:
            log_audit("RUNNER_SURVIVAL_ERROR", "ERROR", str(exc))
            return CycleResult(
                cycle_number=cycle_num,
                agent_id=self.agent_id,
                tier="UNKNOWN",
                task_id=None,
                report=None,
                skipped=True,
                skip_reason=f"Survival engine error: {exc}",
                elapsed_ms=(time.time() - cycle_start) * 1000,
            )

        tier_str = survival["tier"]
        tier = SurvivalTier(tier_str)
        cfg = TIER_CONFIG[tier]

        # Step 2 — DEAD hard-stop
        if tier == SurvivalTier.DEAD:
            self._consecutive_dead += 1
            log_audit(
                "RUNNER_DEAD_SKIP", "WARN",
                f"[13L] cycle={cycle_num} SurvivalTier=DEAD — cognition blocked."
            )
            return CycleResult(
                cycle_number=cycle_num,
                agent_id=self.agent_id,
                tier=tier_str,
                task_id=None,
                report=None,
                skipped=True,
                skip_reason="SurvivalTier=DEAD: cognition suspended.",
                elapsed_ms=(time.time() - cycle_start) * 1000,
            )

        self._consecutive_dead = 0

        # Step 3 — Read economic state (on-chain USDC when SolanaAdapter is active).
        def _finite_float(val: Any, default: float = 0.0) -> float:
            if isinstance(val, bool) or val is None:
                return default
            try:
                num = float(val)
            except (TypeError, ValueError):
                return default
            return num if math.isfinite(num) else default

        from finance.balances import merge_onchain_usdc
        agent_rec = merge_onchain_usdc(get_agent(self.agent_id), agent_id=self.agent_id) or {}
        db_balance = _finite_float(agent_rec.get("usdc_balance"), 0.0)
        db_spent   = max(0.0, _finite_float(agent_rec.get("total_spent"), 0.0))
        db_rev     = max(0.0, _finite_float(agent_rec.get("total_revenue"), 0.0))

        # Step 4 — Claim task
        ensure_task_schema()
        claimed = claim_task()

        if claimed:
            task_ctx = TaskContext(
                task_id=claimed["task_id"],
                description=f"Type: {claimed['task_type']}",
                priority=claimed["priority"],
                payload=claimed["payload"],
            )
        else:
            task_ctx = TaskContext(
                task_id=f"heartbeat_{uuid.uuid4().hex[:8]}",
                description="Autonomous heartbeat tick",
            )

        # Step 5 — Load memory & soul
        recent_mems = get_recent_memories(self.agent_id, limit=5)
        memory_entries = [
            MemoryEntry(
                role="observation",
                content=str(m.get("observation") or ""),
                timestamp=float(m.get("timestamp") or time.time()),
            )
            for m in recent_mems
        ]

        soul_identity = SoulIdentity()
        soul_text = soul_identity.read_soul()

        # Step 6 — Build context
        ctx = AgentContext(
            identity=AgentIdentity(agent_id=self.agent_id),
            economy=EconomicSnapshot(
                usdc_balance=db_balance,
                total_spent=db_spent,
                total_revenue=db_rev,
                runway_days=survival["runway"],
                survival_tier=tier,
                cognitive_budget_usd=cfg["budget"],
            ),
            task=task_ctx,
            memory=memory_entries,
            soul=soul_text,
            max_steps=cfg["max_steps"],
        )

        # Step 7 — Run AgentCore full turn
        report = self.core.run_full_turn(ctx)

        # Step 8 — Resolve task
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

        # Step 9 — Persist memory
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
                    reflection=str(report.reflection.learnings),
                    cost_usd=0.0,
                    survival_tier=tier.value,
                )

                new_state = (
                    f"Cycle {cycle_num} / Turn {report.turn_id} "
                    f"finished [{report.final_status.value}]. "
                    f"Cost: ${report.cognitive_cost_usd:.4f}."
                )
                soul_updated = soul_identity.update_section("Current State", new_state)
                if report.reflection.learnings:
                    soul_identity.update_section(
                        "Evolution Log",
                        f"- Cycle {cycle_num}: {report.reflection.learnings[0]}"
                    )

        log_audit(
            "RUNNER_CYCLE_COMPLETE", "INFO",
            f"[13L] cycle={cycle_num} tier={tier_str} task={task_ctx.task_id} "
            f"status={report.final_status.value if report else 'N/A'} "
            f"memories={memories_saved}",
            details={
                "cycle": cycle_num,
                "agent_id": self.agent_id,
                "tier": tier_str,
                "cost_usd": report.cognitive_cost_usd if report else 0.0,
            },
        )

        return CycleResult(
            cycle_number=cycle_num,
            agent_id=self.agent_id,
            tier=tier_str,
            task_id=task_ctx.task_id,
            report=report,
            skipped=False,
            elapsed_ms=(time.time() - cycle_start) * 1000,
            memory_saved=memories_saved,
            soul_updated=soul_updated,
        )

    def run_cycles(self, n: int) -> List[CycleResult]:
        """Run n autonomous cycles synchronously. Stops on DEAD."""
        if isinstance(n, bool) or n is None:
            count = 0
        else:
            try:
                if isinstance(n, float) and not math.isfinite(n):
                    count = 0
                else:
                    count = max(0, min(int(n), 1000))
            except (TypeError, ValueError, OverflowError):
                count = 0
        results = []
        for _ in range(count):
            result = self.run_cycle()
            results.append(result)
            if result.tier == SurvivalTier.DEAD.value:
                break  # Hard stop — no more cycles
        return results
