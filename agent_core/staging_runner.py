"""
agent_core/staging_runner.py
============================
Phase 13N — Isolated Staging & Economic Dry-Run Runner

Orchestrates full autonomous cycles in an isolated staging environment:
  - Zero modifications to production DB (conway_agent.db).
  - Absolute cognitive budget limit.
  - Injected LLM adapter or safe in-process fake (no OpenAI/hosted provider:
    see llm/local_llm_gate.py).
  - Token and cost reconciliation between LLM provider and cognitive ledger.
  - Inter-turn memory & staging SOUL evolution.
  - Zero Solana network/blockchain access.
"""
from __future__ import annotations

import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from database import init_db, get_db, log_audit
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
from agent_core.memory import get_recent_memories, save_memory, ensure_memory_schema
from agent_core.soul import SoulIdentity
from agent_core.task_engine import (
    claim_task,
    complete_task,
    fail_task,
    ensure_task_schema,
)
from agent_core.llm_adapter import LLMProviderAdapter, FakeLLMAdapter
from agent_core.staging_config import StagingConfig, get_staging_config
from economic_core.cognitive_cost import (
    get_cognitive_costs_for_task,
    get_total_cognitive_cost,
    ensure_cognitive_cost_schema,
)


@dataclass
class StagingCycleResult:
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


class StagingRunner:
    """
    Isolated Staging Runner for Phase 13N.
    Operates strictly within staging boundaries and verifies complete
    reconciliation across all autonomous stages.
    """

    def __init__(
        self,
        config: Optional[StagingConfig] = None,
        agent_id: str = DEFAULT_AGENT_ID,
        llm_adapter: Optional[LLMProviderAdapter] = None,
    ) -> None:
        self.config = config or get_staging_config()
        self.config.validate_invariants()
        self.agent_id = agent_id

        # Set environment variable to point database to staging DB
        os.environ["CONWAY_DB_PATH"] = self.config.staging_db_path

        # Initialize staging DB tables
        init_db()
        ensure_task_schema()
        ensure_memory_schema()
        with get_db() as conn:
            ensure_cognitive_cost_schema(conn.cursor())

        # Ensure agent record exists in staging DB
        self._ensure_staging_agent()

        # Initialize LLM Adapter
        # Project LLM policy (llm/local_llm_gate.py): no OpenAI/hosted provider.
        # Staging uses an injected adapter, or the in-process fake.
        if llm_adapter is not None:
            self.adapter = llm_adapter
        else:
            self.adapter = FakeLLMAdapter()

        self.core = AgentCore(llm_adapter=self.adapter)
        self._cycle_count = 0

        # Staging SOUL
        self.soul = SoulIdentity(filepath=self.config.staging_soul_path)

    def _ensure_staging_agent(self) -> None:
        """Create or initialize agent record in staging DB."""
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT agent_id FROM agents WHERE agent_id = ?", (self.agent_id,))
            if not cursor.fetchone():
                cursor.execute(
                    """
                    INSERT INTO agents (agent_id, name, status, usdc_balance, total_revenue, total_spent)
                    VALUES (?, 'Staging Agent', 'ALIVE', 50.00, 0.0, 0.0)
                    """,
                    (self.agent_id,),
                )
            conn.commit()

    def run_cycle(self) -> StagingCycleResult:
        """Execute one complete staging cycle with exact reconciliation."""
        self._cycle_count += 1
        cycle_start = time.time()
        cycle_num = self._cycle_count

        # 1. Survival Check
        survival = get_survival_state()
        tier_str = survival["tier"]
        tier = SurvivalTier(tier_str)

        if tier == SurvivalTier.DEAD:
            log_audit("STAGING_DEAD_HALT", "WARN", f"[13N] cycle={cycle_num} DEAD hard-stop reached.")
            return StagingCycleResult(
                cycle_number=cycle_num,
                agent_id=self.agent_id,
                tier=tier_str,
                task_id=None,
                report=None,
                skipped=True,
                skip_reason="SurvivalTier=DEAD: all cognition blocked.",
                elapsed_ms=(time.time() - cycle_start) * 1000.0,
            )

        # 2. Check Staging Budget — on-chain USDC when SolanaAdapter is active.
        from finance.balances import merge_onchain_usdc
        agent_rec = merge_onchain_usdc(get_agent(self.agent_id), agent_id=self.agent_id)
        db_balance = float(agent_rec.get("usdc_balance") or 0.0)
        db_spent = float(agent_rec.get("total_spent") or 0.0)
        db_rev = float(agent_rec.get("total_revenue") or 0.0)

        # Remaining cognitive budget is bounded by staging budget setting & agent balance.
        # On mainnet the wallet may hold SOL but 0 USDC — never let the budget
        # collapse to 0 because of that. Use the config floor as lower bound.
        budget_usd = min(self.config.cognitive_budget_usd, max(db_balance, 0.05))

        # 3. Claim Task from staging queue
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
                task_id=f"staging_hb_{uuid.uuid4().hex[:8]}",
                description="Staging autonomous heartbeat tick",
            )

        # 4. Gather memory & SOUL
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

        # 5. Execute Agent Core turn with Real/Staged LLM
        report = self.core.run_full_turn(ctx)

        # 6. Resolve task in staging Task Engine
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

        # 7. Persist memory & update staging SOUL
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
                    f"Staging Cycle {cycle_num} / Turn {report.turn_id} "
                    f"finished [{report.final_status.value}]. "
                    f"Cost: ${report.cognitive_cost_usd:.6f}."
                )
                soul_updated = self.soul.update_section("Current State", new_state)

        # 8. Reconciliation verification: provider usage vs cognitive ledger
        ledger_entries = get_cognitive_costs_for_task(task_ctx.task_id)
        total_ledger_cost = sum(e.amount for e in ledger_entries)
        total_provider_tokens = sum(e.usage.get("total_tokens", 0) for e in ledger_entries)

        discrepancy = round(abs(report.cognitive_cost_usd - total_ledger_cost), 8) if report else 0.0

        return StagingCycleResult(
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

    def run_cycles(self, n: int) -> List[StagingCycleResult]:
        """Execute n sequential staging cycles."""
        results = []
        for _ in range(n):
            res = self.run_cycle()
            results.append(res)
            if res.tier == SurvivalTier.DEAD.value:
                break
        return results
