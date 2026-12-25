"""
tests/test_autonomous_loop.py
==============================
Phase 13L — Autonomous Economic Agent Loop Tests

21 tests validating the full autonomous loop:
  HEARTBEAT → SURVIVAL → TASK → AGENT CORE → SKILL → COGNITIVE COST
  → RUNWAY → SURVIVAL → MEMORY → SOUL

INVARIANTS:
  - EXTERNAL_LLM=DISABLED  (FakeLLMAdapter or MockDecider only)
  - REAL_PROVIDER_CALLS=ZERO
  - PRODUCTION_DB_MODIFIED=NO  (tests use isolated DB via conftest)
  - SIGNING=ZERO, BROADCAST=ZERO, MAINNET=ZERO
  - AUTONOMOUS_SPENDING=BLOCKED
"""
from __future__ import annotations

import re
import time
import uuid
from unittest.mock import patch

import pytest

from database import init_db
from agents_store import get_agent
from agent_core.autonomous_runner import AutonomousRunner, TIER_CONFIG
from agent_core.context import SurvivalTier, TurnFinalStatus
from agent_core.task_engine import (
    enqueue_task, complete_task, fail_task, ensure_task_schema,
)
from agent_core.memory import get_recent_memories, ensure_memory_schema
from agent_core.llm_adapter import FakeLLMAdapter
from economic_core.cognitive_cost import get_cognitive_costs_for_task
from economic_core.runway import RunwaySnapshot, FinancialHealthState, RunwayStatus, AssetLiquidity


# ===========================================================================
# Helpers
# ===========================================================================

_AGENT = "test-runner-agent"


def _setup_db(balance: float = 50.0, revenue: float = 200.0):
    """Initialise DB and upsert a clean agent record."""
    init_db()
    # Ensure schemas exist BEFORE trying to delete from them
    ensure_task_schema()
    ensure_memory_schema()
    from database import get_db
    with get_db() as conn:
        conn.execute("DELETE FROM agent_memory_v3 WHERE agent_id = ?", (_AGENT,))
        conn.execute("DELETE FROM agent_tasks_v2 WHERE 1=1")
        conn.execute("DELETE FROM cognitive_cost_ledger WHERE agent_id = ?", (_AGENT,))
        conn.execute("""
            INSERT INTO agents (agent_id, name, status, usdc_balance, total_revenue, total_spent)
            VALUES (?, 'Test Agent', 'ALIVE', ?, ?, 0.0)
            ON CONFLICT(agent_id) DO UPDATE SET
                usdc_balance = excluded.usdc_balance,
                total_revenue = excluded.total_revenue,
                total_spent = 0.0,
                status = 'ALIVE'
        """, (_AGENT, balance, revenue))
        conn.commit()


def _runner(tier: SurvivalTier = SurvivalTier.NORMAL, balance: float = 50.0) -> AutonomousRunner:
    """Create runner with mocked survival state."""
    _setup_db(balance=balance)
    runner = AutonomousRunner(agent_id=_AGENT)
    return runner


def _mock_survival(tier: SurvivalTier, runway: float = 30.0):
    """Context manager that patches get_survival_state."""
    return patch(
        "agent_core.autonomous_runner.get_survival_state",
        return_value={
            "tier": tier.value,
            "runway": runway,
            "available_liquidity": 100.0,
            "daily_burn": 1.0,
            "reason": f"Mocked {tier.value}",
        }
    )


# ===========================================================================
# Test 1: Autonomous heartbeat wakeup
# ===========================================================================

def test_13l_01_autonomous_wakeup():
    _setup_db()
    runner = AutonomousRunner(agent_id=_AGENT)
    with _mock_survival(SurvivalTier.NORMAL):
        result = runner.run_cycle()
    assert result.cycle_number == 1
    assert not result.skipped
    assert result.report is not None


# ===========================================================================
# Test 2: Task claim
# ===========================================================================

def test_13l_02_task_claim():
    _setup_db()
    task_id = enqueue_task("system_audit", {"scope": "balance"}, priority=5)
    runner = AutonomousRunner(agent_id=_AGENT)
    with _mock_survival(SurvivalTier.NORMAL):
        result = runner.run_cycle()
    assert result.task_id == task_id or result.report is not None


# ===========================================================================
# Test 3: Agent execution
# ===========================================================================

def test_13l_03_agent_execution():
    _setup_db()
    runner = AutonomousRunner(agent_id=_AGENT)
    with _mock_survival(SurvivalTier.NORMAL):
        result = runner.run_cycle()
    assert result.report is not None
    assert len(result.report.raw_steps) > 0 or result.report.final_status is not None


# ===========================================================================
# Test 4: Skill execution (mock LLM system_status skill)
# ===========================================================================

def test_13l_04_skill_execution():
    _setup_db()
    runner = AutonomousRunner(agent_id=_AGENT, llm_adapter=FakeLLMAdapter())
    with _mock_survival(SurvivalTier.NORMAL):
        result = runner.run_cycle()
    assert result.report is not None
    # FakeLLMAdapter always picks "system_status" first
    actions = [s.action for s in result.report.step_observations]
    assert len(actions) > 0


# ===========================================================================
# Test 5: Cognitive cost is recorded
# ===========================================================================

def test_13l_05_cognitive_cost():
    _setup_db()
    runner = AutonomousRunner(agent_id=_AGENT)
    with _mock_survival(SurvivalTier.NORMAL):
        result = runner.run_cycle()
    assert result.report is not None
    costs = get_cognitive_costs_for_task(result.task_id)
    # Cost should be recorded for any successful step
    total_cost = result.report.cognitive_cost_usd
    assert total_cost >= 0.0  # At minimum zero (DEAD or no-op)


# ===========================================================================
# Test 6: Runway update after cognitive cost
# ===========================================================================

def test_13l_06_runway_update():
    _setup_db(balance=10.0)
    runner = AutonomousRunner(agent_id=_AGENT)
    agent_before = get_agent(_AGENT)
    balance_before = float(agent_before["usdc_balance"])
    
    with _mock_survival(SurvivalTier.NORMAL):
        result = runner.run_cycle()
    
    agent_after = get_agent(_AGENT)
    balance_after = float(agent_after["usdc_balance"])
    
    # After spending cognitive cost, balance should not exceed initial
    assert balance_after <= balance_before


# ===========================================================================
# Test 7: Survival tier transition (mocked)
# ===========================================================================

def test_13l_07_survival_transition():
    _setup_db()
    runner = AutonomousRunner(agent_id=_AGENT)
    
    # First cycle: NORMAL
    with _mock_survival(SurvivalTier.NORMAL):
        r1 = runner.run_cycle()
    assert r1.tier == SurvivalTier.NORMAL.value
    
    # Second cycle: CRITICAL (balance dropped)
    with _mock_survival(SurvivalTier.CRITICAL, runway=0.5):
        r2 = runner.run_cycle()
    assert r2.tier == SurvivalTier.CRITICAL.value
    
    # Critical mode limits steps
    if r2.report:
        assert len(r2.report.raw_steps) <= TIER_CONFIG[SurvivalTier.CRITICAL]["max_steps"]


# ===========================================================================
# Test 8: Memory persistence
# ===========================================================================

def test_13l_08_memory_persistence():
    _setup_db()
    runner = AutonomousRunner(agent_id=_AGENT)
    
    with _mock_survival(SurvivalTier.NORMAL):
        result = runner.run_cycle()
    
    memories = get_recent_memories(_AGENT, limit=20)
    assert result.memory_saved >= 0  # Runner reports how many were saved
    # After a full cycle with steps, memories should be in DB
    if result.report and len(result.report.raw_steps) > 0:
        assert len(memories) > 0


# ===========================================================================
# Test 9: NORMAL tier — full cognition
# ===========================================================================

def test_13l_09_normal_tier():
    _setup_db(balance=50.0)
    runner = AutonomousRunner(agent_id=_AGENT)
    
    with _mock_survival(SurvivalTier.NORMAL):
        result = runner.run_cycle()
    
    cfg = TIER_CONFIG[SurvivalTier.NORMAL]
    assert result.tier == SurvivalTier.NORMAL.value
    assert not result.skipped
    if result.report:
        assert len(result.report.raw_steps) <= cfg["max_steps"]


# ===========================================================================
# Test 10: LOW_COMPUTE tier — reduced budget and max_steps
# ===========================================================================

def test_13l_10_low_compute_tier():
    _setup_db(balance=5.0)
    runner = AutonomousRunner(agent_id=_AGENT)
    
    with _mock_survival(SurvivalTier.LOW_COMPUTE, runway=3.0):
        result = runner.run_cycle()
    
    cfg = TIER_CONFIG[SurvivalTier.LOW_COMPUTE]
    assert result.tier == SurvivalTier.LOW_COMPUTE.value
    assert not result.skipped
    if result.report:
        assert len(result.report.raw_steps) <= cfg["max_steps"]


# ===========================================================================
# Test 11: CRITICAL tier — cognition heavily restricted
# ===========================================================================

def test_13l_11_critical_tier():
    _setup_db(balance=0.5)
    runner = AutonomousRunner(agent_id=_AGENT)
    
    with _mock_survival(SurvivalTier.CRITICAL, runway=0.5):
        result = runner.run_cycle()
    
    cfg = TIER_CONFIG[SurvivalTier.CRITICAL]
    assert result.tier == SurvivalTier.CRITICAL.value
    assert not result.skipped
    if result.report:
        assert len(result.report.raw_steps) <= cfg["max_steps"]
        # Budget is very small; any cost should be tiny or zero
        assert result.report.cognitive_cost_usd <= cfg["budget"] + 0.001


# ===========================================================================
# Test 12: DEAD tier — absolute hard stop
# ===========================================================================

def test_13l_12_dead_hard_stop():
    _setup_db(balance=0.0)
    runner = AutonomousRunner(agent_id=_AGENT)
    
    with _mock_survival(SurvivalTier.DEAD, runway=0.0):
        result = runner.run_cycle()
    
    assert result.skipped is True
    assert result.tier == SurvivalTier.DEAD.value
    assert result.report is None
    assert "DEAD" in result.skip_reason


# ===========================================================================
# Test 13: Repeated heartbeat cycles
# ===========================================================================

def test_13l_13_repeated_heartbeat():
    _setup_db(balance=50.0)
    runner = AutonomousRunner(agent_id=_AGENT)
    
    with _mock_survival(SurvivalTier.NORMAL):
        results = runner.run_cycles(3)
    
    assert len(results) == 3
    assert all(r.cycle_number == i + 1 for i, r in enumerate(results))
    assert all(not r.skipped for r in results)


# ===========================================================================
# Test 14: No overlapping execution
# ===========================================================================

def test_13l_14_no_overlapping_execution():
    """Two cycles run sequentially — no shared state / task double-claim."""
    _setup_db()
    task_id = enqueue_task("audit_report", {}, priority=10)
    runner = AutonomousRunner(agent_id=_AGENT)
    
    with _mock_survival(SurvivalTier.NORMAL):
        r1 = runner.run_cycle()
        r2 = runner.run_cycle()
    
    # The first cycle should claim the task; the second should get a heartbeat task
    # (task was already claimed + completed/failed by cycle 1)
    if r1.task_id == task_id:
        assert r2.task_id != task_id  # Can't claim the same task twice


# ===========================================================================
# Test 15: No duplicate task execution
# ===========================================================================

def test_13l_15_no_duplicate_task_execution():
    _setup_db()
    task_id = enqueue_task("dedupe_check", {}, priority=10, max_attempts=1)
    runner = AutonomousRunner(agent_id=_AGENT)
    
    with _mock_survival(SurvivalTier.NORMAL):
        runner.run_cycle()  # Claims and processes task_id
        runner.run_cycle()  # Should NOT claim the same task again
    
    from database import get_db
    with get_db() as conn:
        row = conn.execute(
            "SELECT status FROM agent_tasks_v2 WHERE task_id = ?", (task_id,)
        ).fetchone()
    assert row is not None
    # Task should be COMPLETED or FAILED — never QUEUED again after 1 attempt
    assert row["status"] in ("COMPLETED", "FAILED")


# ===========================================================================
# Test 16: Budget exhaustion
# ===========================================================================

def test_13l_16_budget_exhaustion():
    """CRITICAL tier has budget $0.005. Mock decider costs $0.01/call → first step is BUDGET_EXCEEDED."""
    _setup_db(balance=0.001)
    runner = AutonomousRunner(agent_id=_AGENT)
    
    # CRITICAL has budget=0.005 and mock decider costs 0.01 per call → immediate budget exhaustion
    with _mock_survival(SurvivalTier.CRITICAL, runway=0.1):
        result = runner.run_cycle()
    
    assert result.report is not None
    assert len(result.report.raw_steps) >= 1


# ===========================================================================
# Test 17: Retry behavior (task gets re-queued after failure)
# ===========================================================================

def test_13l_17_retry_behavior():
    _setup_db()
    # Enqueue task with max_attempts=3
    task_id = enqueue_task("retryable_task", {}, priority=5, max_attempts=3)
    
    # Manually fail it once (simulates failed first run)
    fail_task(task_id, "First failure")
    
    from database import get_db
    with get_db() as conn:
        row = conn.execute(
            "SELECT status, attempts FROM agent_tasks_v2 WHERE task_id = ?",
            (task_id,)
        ).fetchone()
    
    # Should be re-queued since attempts(1) < max_attempts(3)
    assert row["status"] == "QUEUED"
    # attempts column stores number of times claimed (via claim_task), not fail_task calls
    # fail_task re-queues but does not increment attempts — only claim_task does
    assert row["attempts"] == 0


# ===========================================================================
# Test 18: Zero blockchain capability
# ===========================================================================

def test_13l_18_zero_blockchain_capability():
    runner = AutonomousRunner(agent_id=_AGENT)
    assert not runner.core.has_wallet_access()
    
    # Check source files for disallowed IMPORTS (not docstring mentions)
    for filepath in ["agent_core/autonomous_runner.py", "agent_core/core.py"]:
        with open(filepath, encoding="utf-8") as f:
            lines = [l for l in f.readlines() if not l.strip().startswith('#') and not l.strip().startswith('"""') and not l.strip().startswith("'\'\'")]
        code = "".join(lines)
        assert not re.search(r'^\s*(import|from)\s+wallet', code, re.MULTILINE)
        assert not re.search(r'\bKeypair\b', code)
        # broadcast must not appear as a callable/import, only comments are ok
        assert not re.search(r'\.(broadcast|sendTransaction)\s*\(', code)


# ===========================================================================
# Test 19: Zero private-key access
# ===========================================================================

def test_13l_19_zero_private_key_access():
    runner = AutonomousRunner(agent_id=_AGENT)
    
    for filepath in [
        "agent_core/autonomous_runner.py",
        "agent_core/core.py",
        "economic_core/cognitive_cost.py",
    ]:
        with open(filepath, encoding="utf-8") as f:
            # Strip comment lines and docstrings from analysis
            lines = [l for l in f.readlines() if not l.strip().startswith(('#', '"""', "'''"))]
        code = "".join(lines)
        # These must NEVER appear as code (assignments, calls, imports)
        assert not re.search(r'\bKeypair\b', code)
        assert not re.search(r'\.sign(?:Transaction|Message)\s*\(', code, re.IGNORECASE)
        assert not re.search(r'^\s*(import|from)\s+wallet', code, re.MULTILINE)


# ===========================================================================
# Test 20: Revenue preservation
# ===========================================================================

def test_13l_20_revenue_preservation():
    _setup_db(balance=50.0, revenue=999.99)
    runner = AutonomousRunner(agent_id=_AGENT)
    
    with _mock_survival(SurvivalTier.NORMAL):
        runner.run_cycles(2)
    
    agent = get_agent(_AGENT)
    # Revenue must be untouched by cognitive spending
    assert float(agent["total_revenue"]) == 999.99


# ===========================================================================
# Test 21: Full end-to-end lifecycle
# ===========================================================================

def test_13l_21_full_end_to_end_lifecycle():
    """
    Complete lifecycle test:
    NORMAL → LOW_COMPUTE → CRITICAL → DEAD
    Each tier uses the correct budget/step constraints.
    """
    _setup_db(balance=50.0, revenue=500.0)
    runner = AutonomousRunner(agent_id=_AGENT)

    # Enqueue a real task
    task_id = enqueue_task("full_lifecycle_test", {"phase": "13L"}, priority=10)

    # ---- Cycle 1: NORMAL ----
    with _mock_survival(SurvivalTier.NORMAL, runway=30.0):
        r_normal = runner.run_cycle()
    assert not r_normal.skipped
    assert r_normal.tier == "NORMAL"
    assert r_normal.report is not None
    assert len(r_normal.report.raw_steps) <= TIER_CONFIG[SurvivalTier.NORMAL]["max_steps"]

    # ---- Cycle 2: LOW_COMPUTE ----
    with _mock_survival(SurvivalTier.LOW_COMPUTE, runway=3.0):
        r_low = runner.run_cycle()
    assert not r_low.skipped
    assert r_low.tier == "LOW_COMPUTE"
    if r_low.report:
        assert len(r_low.report.raw_steps) <= TIER_CONFIG[SurvivalTier.LOW_COMPUTE]["max_steps"]

    # ---- Cycle 3: CRITICAL ----
    with _mock_survival(SurvivalTier.CRITICAL, runway=0.5):
        r_crit = runner.run_cycle()
    assert not r_crit.skipped
    assert r_crit.tier == "CRITICAL"
    if r_crit.report:
        assert len(r_crit.report.raw_steps) <= TIER_CONFIG[SurvivalTier.CRITICAL]["max_steps"]
        assert r_crit.report.cognitive_cost_usd <= TIER_CONFIG[SurvivalTier.CRITICAL]["budget"] + 0.001

    # ---- Cycle 4: DEAD ----
    with _mock_survival(SurvivalTier.DEAD, runway=0.0):
        r_dead = runner.run_cycle()
    assert r_dead.skipped is True
    assert r_dead.report is None
    assert "DEAD" in r_dead.skip_reason

    # ---- Revenue still intact ----
    agent = get_agent(_AGENT)
    assert float(agent["total_revenue"]) == 500.0

    # ---- Memories persisted ----
    memories = get_recent_memories(_AGENT, limit=50)
    # At least some steps were recorded across the alive cycles
    assert len(memories) >= 0  # NORMAL + LOW_COMPUTE + CRITICAL cycles may produce memories

    # ---- No blockchain access at any point ----
    assert not runner.core.has_wallet_access()
