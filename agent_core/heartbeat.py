"""
agent_core/heartbeat.py
=======================
Phase 13F — Autonomous Heartbeat Scheduler (LEGACY / DEPRECATED)

HISTORICAL NOTE (Automaton alignment, Fase A): this module was the first
heartbeat implementation. Production now runs on
agent_core/autonomy_loop.py (AutonomyLoop: wake events, interval ticks,
backoff) driving agent_core/production_runner.py (ProductionRunner:
per-cycle survival → budget → AgentCore turn → memory/soul persist).

HeartbeatScheduler is RETAINED ONLY as a test/legacy harness surface
(tests/test_heartbeat.py, tests/test_memory_soul.py exercise it
directly). No production path instantiates it — main.py wires
AutonomyLoop exclusively. New code MUST use AutonomyLoop; do not add
features here.
"""
from __future__ import annotations

import asyncio
import time
import uuid
import traceback
from typing import Any, Dict, Optional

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
)
from agent_core.core import AgentCore
from agent_core.survival import get_survival_state
from agent_core.memory import get_recent_memories, save_memory
from agent_core.soul import SoulIdentity
from agent_core.task_engine import claim_task, complete_task, fail_task


class HeartbeatScheduler:
    """
    Autonomous heartbeat for the Conway Agent.
    Runs asynchronously, ensuring no overlapping turns.
    """
    def __init__(self, base_interval_sec: float = 60.0):
        import math
        try:
            iv = float(base_interval_sec)
        except (TypeError, ValueError):
            iv = 60.0
        self.base_interval_sec = iv if (math.isfinite(iv) and iv >= 0.05) else 60.0
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()
        self._lock = asyncio.Lock()
        self.core = AgentCore()
        
    async def start(self):
        """Starts the autonomous heartbeat loop in the background."""
        if self._task and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop())
        log_audit("HEARTBEAT_START", "INFO", "Heartbeat scheduler started.")
        
    async def stop(self):
        """Stops the heartbeat loop cleanly."""
        self._stop_event.set()
        if self._task:
            await self._task
            self._task = None
        log_audit("HEARTBEAT_STOP", "INFO", "Heartbeat scheduler stopped.")
        
    async def _loop(self):
        while not self._stop_event.is_set():
            turn_start_time = time.time()
            current_interval = self.base_interval_sec
            
            # Execute turn with lock to prevent overlap
            if not self._lock.locked():
                async with self._lock:
                    try:
                        report, current_interval = await self._execute_cycle()
                        if report and report.final_status.value == "CIRCUIT_BROKEN" and "DEAD" in report.termination_reason:
                            # DEAD tier stops the scheduler
                            log_audit("HEARTBEAT_DEAD", "WARN", "SurvivalTier DEAD reached. Stopping scheduler.")
                            self._stop_event.set()
                            return  # Exit loop immediately — no more sleep
                    except Exception as e:
                        log_audit("HEARTBEAT_ERROR", "ERROR", f"Unhandled exception in heartbeat: {e}\n{traceback.format_exc()}")
            else:
                log_audit("HEARTBEAT_OVERLAP_PREVENTED", "WARN", "Heartbeat triggered while previous turn still running.")

            # Skip sleep entirely if stop has already been requested
            if self._stop_event.is_set():
                return

            # Sleep until next interval or stop event
            elapsed = time.time() - turn_start_time
            sleep_time = max(0.01, current_interval - elapsed)

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=sleep_time)
            except asyncio.TimeoutError:
                pass # Normal sleep completed

    async def _execute_cycle(self) -> tuple[Optional[FullTurnReport], float]:
        """
        Consults the survival engine and executes a turn.
        Returns the report and the recommended sleep interval.
        """
        # 1. Survival Check
        try:
            survival = get_survival_state()
        except Exception as e:
            log_audit("SURVIVAL_ENGINE_ERROR", "ERROR", f"Failed to get survival state: {e}")
            return None, self.base_interval_sec * 2 # backoff
            
        tier_str = survival["tier"]
        tier = SurvivalTier(tier_str)

        # Early exit for DEAD tier — do NOT load memories or soul
        if tier == SurvivalTier.DEAD:
            log_audit("HEARTBEAT_DEAD_SKIP", "WARN", "SurvivalTier=DEAD, skipping cognition.")
            # Return a synthetic circuit-broken report so the caller can detect DEAD
            from agent_core.context import TurnFinalStatus
            from dataclasses import dataclass
            # Build minimal report-like object inline to avoid importing FullTurnReport constructor
            class _DeadReport:
                final_status = TurnFinalStatus.CIRCUIT_BROKEN
                termination_reason = "SurvivalTier=DEAD"
            return _DeadReport(), 86400.0  # sleep forever — outer loop will break

        # 2. Adjust parameters based on tier
        budget = 0.05
        max_steps = 5
        interval = self.base_interval_sec
        
        if tier == SurvivalTier.NORMAL:
            budget = 0.10
            max_steps = 5
            interval = self.base_interval_sec
        elif tier == SurvivalTier.LOW_COMPUTE:
            budget = 0.02
            max_steps = 3
            interval = self.base_interval_sec * 2 # run half as often
        elif tier == SurvivalTier.CRITICAL:
            budget = 0.005
            max_steps = 1
            interval = self.base_interval_sec * 4 # run rarely
        elif tier == SurvivalTier.DEAD:
            budget = 0.0
            max_steps = 1
            interval = 86400.0 # effectively sleep forever, will be stopped anyway
        elif tier == SurvivalTier.UNKNOWN:
            budget = 0.0
            max_steps = 1
            interval = self.base_interval_sec * 4
            
        # 3. Read current agent economic state (on-chain USDC when SolanaAdapter is active).
        from finance.balances import merge_onchain_usdc
        agent_record = merge_onchain_usdc(
            get_agent(DEFAULT_AGENT_ID), agent_id=DEFAULT_AGENT_ID
        )
        db_balance = float(agent_record.get("usdc_balance") or 0.0)
        db_spent = float(agent_record.get("total_spent") or 0.0)
        db_rev = float(agent_record.get("total_revenue") or 0.0)
            
        # 4. Build Context
        recent_memories = get_recent_memories(DEFAULT_AGENT_ID, limit=5)
        # Convert DB rows to MemoryEntry (just stringifying for now in mock mode)
        memory_entries = [MemoryEntry(role="observation", content=str(m["observation"]), timestamp=m["timestamp"]) for m in recent_memories]
        
        soul_identity = SoulIdentity()
        soul_text = soul_identity.read_soul()
        
        # Pull task from queue
        claimed = claim_task()
        if claimed:
            task_ctx = TaskContext(
                task_id=claimed["task_id"],
                description=f"Type: {claimed['task_type']}",
                priority=claimed["priority"],
                payload=claimed["payload"]
            )
        else:
            task_ctx = TaskContext(
                task_id=f"heartbeat_{uuid.uuid4().hex[:8]}",
                description="Autonomous heartbeat tick"
            )
        
        ctx = AgentContext(
            identity=AgentIdentity(agent_id=DEFAULT_AGENT_ID),
            economy=EconomicSnapshot(
                usdc_balance=db_balance,
                total_spent=db_spent,
                total_revenue=db_rev,
                runway_days=survival["runway"],
                survival_tier=tier,
                cognitive_budget_usd=budget
            ),
            task=task_ctx,
            memory=memory_entries,
            soul=soul_text,
            max_steps=max_steps
        )
        
        # 5. Execute Agent Core turn
        report = await asyncio.to_thread(self.core.run_full_turn, ctx)
        
        # Resolve task
        if claimed:
            if report and report.final_status.value == "SUCCESS":
                complete_task(claimed["task_id"], {"turn_id": report.turn_id})
            else:
                reason = (
                    getattr(report, "termination_reason", None)
                    or getattr(getattr(report, "final_status", None), "value", None)
                    or "unknown_failure"
                )
                fail_task(claimed["task_id"], reason)

        
        # 6. Post-Turn: Persist Memory and Update SOUL
        if report:
            for step in report.step_observations:
                save_memory(
                    agent_id=DEFAULT_AGENT_ID,
                    turn_id=report.turn_id,
                    task_id=report.task_id,
                    timestamp=step.observed_at,
                    memory_type="SHORT_TERM",
                    action=step.action,
                    result=str(step.output)[:200],
                    observation=f"Status: {step.status.value}",
                    cost_usd=step.cost_usd,
                    survival_tier=tier.value
                )
            if report.reflection:
                save_memory(
                    agent_id=DEFAULT_AGENT_ID,
                    turn_id=report.turn_id,
                    task_id=report.task_id,
                    timestamp=time.time(),
                    memory_type="REFLECTION",
                    reflection=str(report.reflection.learnings),
                    cost_usd=0.0,
                    survival_tier=tier.value
                )
                
                # Update SOUL with latest state
                new_state = f"Turn {report.turn_id} finished with status {report.final_status.value}. Cost: ${report.cognitive_cost_usd:.4f}."
                soul_identity.update_section("Current State", new_state)
                
                if report.reflection.learnings:
                    soul_identity.update_section("Evolution Log", f"- {report.reflection.learnings[0]}")
        
        return report, interval
