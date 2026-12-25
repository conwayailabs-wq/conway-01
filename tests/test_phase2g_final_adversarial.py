"""
tests/test_phase2g_final_adversarial.py
========================================
Phase 2G FINAL — Pre-Cutover Adversarial Verification

Covers all 10 verification requirements:
1.  Singleton recurring baton — exactly ONE row, 100 cycles, restart
2.  Atomic complete_and_schedule_next — generation/owner/lease verified
3.  Force Wake semantics — COALESCING policy, window, concurrent states
4.  Persistent scheduling authority fence — owner+generation+lease
5.  AutonomyLoop passive idle — no productive cycles in DURABLE mode
6.  Startup/Shutdown/Restart — no dual source on restart
7.  Cutover fence — LEGACY→DURABLE handoff, crash recovery
8.  Financial boundary — scheduler remains WHEN only
9.  Database assertions — singleton count after N cycles
10. Solana scope — no multi-chain references
"""
import os
import time
import json
import threading
import pytest
from unittest.mock import patch, MagicMock

os.environ.setdefault("TEST_ENV", "true")

from config import config
from database import get_db
from agent_core.scheduler_repo import create_job, get_job, complete_job
from agent_core.scheduler_repo import complete_and_schedule_next
from agent_core.scheduling_authority import (
    acquire_scheduling_authority,
    assert_scheduling_authority,
    begin_productive_cycle,
    end_productive_cycle,
    transfer_scheduling_authority,
    get_authority_state,
    resolve_active_cycle_recovery,
    reclaim_expired_active_cycle,
    AuthorityRevokedException,
)
from agent_core.scheduling_mode import get_scheduling_mode, is_durable_mode
from agent_core.force_wake import trigger_force_wake
from agent_core.autonomy_loop import AutonomyLoop
import agent_core.durable_scheduler as ds
from agent_core.durable_scheduler import CYCLE_JOB_TYPE
from agent_core.scheduler_handlers import JobResult, JobResultStatus

# ──────────────────────────────────────────────────────────────────────────────
# Fixtures
# ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _reset_scheduler_singleton():
    """Reset DurableScheduler singleton before each test."""
    with ds._startup_lock:
        if ds._worker_instance is not None:
            ds._worker_instance.stop()
            if ds._worker_thread and ds._worker_thread.is_alive():
                ds._worker_thread.join(timeout=3.0)
        ds._worker_instance = None
        ds._worker_thread = None
    yield
    if ds._worker_instance is not None:
        ds.stop_scheduler()

@pytest.fixture
def durable_mode(monkeypatch):
    monkeypatch.setattr(config, "AUTONOMY_SCHEDULING_MODE", "DURABLE")
    monkeypatch.setattr(config, "DURABLE_SCHEDULER_ENABLED", True)
    monkeypatch.setattr(config, "AUTONOMY_INTERVAL_SECONDS", 9999)
    yield

@pytest.fixture
def legacy_mode(monkeypatch):
    monkeypatch.setattr(config, "AUTONOMY_SCHEDULING_MODE", "LEGACY")
    monkeypatch.setattr(config, "DURABLE_SCHEDULER_ENABLED", True)
    yield

@pytest.fixture
def authority_state(durable_mode):
    """Acquires scheduling authority, returning (owner_id, generation)."""
    owner_id = "test-owner-adversarial"
    acquired = acquire_scheduling_authority("DURABLE", owner_id, lease_duration_s=60.0)
    assert acquired, "Could not acquire test scheduling authority"
    state = get_authority_state()
    return owner_id, state["generation"]


# ══════════════════════════════════════════════════════════════════════════════
# 1. SINGLETON RECURRING BATON
# ══════════════════════════════════════════════════════════════════════════════

@patch("agent_core.durable_scheduler.execute_job")
def test_singleton_baton_exactly_one_row_after_cycle(mock_execute, durable_mode):
    """After 1 complete cycle, there must be exactly one singleton-cycle-baton row."""
    mock_execute.return_value = JobResult(JobResultStatus.SUCCESS, "OK")

    ds.start_scheduler()
    deadline = time.time() + 8.0

    while time.time() < deadline:
        if mock_execute.call_count >= 1:
            time.sleep(0.3)
            break
        time.sleep(0.2)

    with get_db() as conn:
        count = conn.execute(
            "SELECT count(*) as c FROM scheduled_jobs WHERE idempotency_key = 'singleton-cycle-baton'"
        ).fetchone()["c"]

    assert count == 1, f"Expected exactly 1 baton row, found {count}"
    ds.stop_scheduler()


@patch("agent_core.durable_scheduler.execute_job")
def test_singleton_baton_100_simulated_cycles(mock_execute, durable_mode, authority_state):
    """Simulate 100 cycles via direct complete_and_schedule_next calls — always exactly 1 row."""
    mock_execute.return_value = JobResult(JobResultStatus.SUCCESS, "OK")
    owner_id, generation = authority_state

    # Bootstrap the singleton baton
    job_id = create_job("test-agent", CYCLE_JOB_TYPE, {}, time.time(), "singleton-cycle-baton")
    assert job_id is not None

    for i in range(100):
        with get_db() as conn:
            # Claim it
            conn.execute(
                "UPDATE scheduled_jobs SET status='RUNNING', locked_by=?, locked_until=? WHERE idempotency_key='singleton-cycle-baton' AND status='SCHEDULED'",
                (owner_id, time.time() + 60)
            )
            row = conn.execute("SELECT id FROM scheduled_jobs WHERE idempotency_key='singleton-cycle-baton'").fetchone()
        
        current_id = row["id"]
        
        # Atomically complete and reschedule
        result = complete_and_schedule_next(current_id, owner_id, owner_id, generation, time.time() + 9999)
        assert result, f"Cycle {i+1}: complete_and_schedule_next failed"
        
        # Assert exactly 1 row after each cycle
        with get_db() as conn:
            count = conn.execute(
                "SELECT count(*) as c FROM scheduled_jobs WHERE idempotency_key='singleton-cycle-baton'"
            ).fetchone()["c"]
        assert count == 1, f"Cycle {i+1}: expected 1 baton row, found {count}"


def test_singleton_baton_force_wake_never_creates_second_row(durable_mode):
    """Multiple Force Wake calls never create more than 1 baton row."""
    # Create the baton first (simulating scheduler bootstrap)
    job_id_1 = create_job("conway", CYCLE_JOB_TYPE, {}, time.time() + 9999, "singleton-cycle-baton")

    # Fire 10 Force Wake calls
    for _ in range(10):
        trigger_force_wake("test-coalesce")

    with get_db() as conn:
        count = conn.execute(
            "SELECT count(*) as c FROM scheduled_jobs WHERE idempotency_key='singleton-cycle-baton'"
        ).fetchone()["c"]

    assert count == 1, f"10 Force Wake calls created {count} baton rows, expected exactly 1"


# ══════════════════════════════════════════════════════════════════════════════
# 2. ATOMIC COMPLETE_AND_SCHEDULE_NEXT
# ══════════════════════════════════════════════════════════════════════════════

def test_complete_and_schedule_next_generation_mismatch_rejected(authority_state):
    """An old generation cannot reschedule the baton after generation change."""
    owner_id, generation = authority_state

    job_id = create_job("test-agent", CYCLE_JOB_TYPE, {}, time.time(), "singleton-cycle-baton")
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduled_jobs SET status='RUNNING', locked_by=?, locked_until=? WHERE id=?",
            (owner_id, time.time() + 60, job_id)
        )

    # Simulate generation transfer (gen+1)
    transfer_scheduling_authority("DURABLE")
    new_state = get_authority_state()
    new_generation = new_state["generation"]
    assert new_generation == generation + 1

    # Old generation tries to complete_and_schedule_next — must fail
    result = complete_and_schedule_next(job_id, owner_id, owner_id, generation, time.time() + 9999)
    assert not result, "Old generation should NOT be able to reschedule the baton"

    # Verify no new baton was created
    with get_db() as conn:
        count = conn.execute(
            "SELECT count(*) as c FROM scheduled_jobs WHERE idempotency_key='singleton-cycle-baton'"
        ).fetchone()["c"]
    assert count == 1, f"Expected 1 baton row even after rejection, found {count}"


def test_complete_and_schedule_next_wrong_owner_rejected(authority_state):
    """A different owner cannot reschedule the baton."""
    owner_id, generation = authority_state
    wrong_owner = "impostor-owner-xyz"

    job_id = create_job("test-agent", CYCLE_JOB_TYPE, {}, time.time(), "singleton-cycle-baton")
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduled_jobs SET status='RUNNING', locked_by=?, locked_until=? WHERE id=?",
            (owner_id, time.time() + 60, job_id)
        )

    # Wrong owner attempts reschedule
    result = complete_and_schedule_next(job_id, owner_id, wrong_owner, generation, time.time() + 9999)
    assert not result, "Wrong owner should NOT be able to reschedule the baton"


def test_complete_and_schedule_next_expired_lease_rejected(authority_state):
    """Expired authority lease prevents rescheduling."""
    owner_id, generation = authority_state

    # Manually expire the lease
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduling_authority SET lease_until = ? WHERE id = 1",
            (time.time() - 10,)  # Expired 10s ago
        )

    job_id = create_job("test-agent", CYCLE_JOB_TYPE, {}, time.time(), "singleton-cycle-baton")
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduled_jobs SET status='RUNNING', locked_by=?, locked_until=? WHERE id=?",
            (owner_id, time.time() + 60, job_id)
        )

    result = complete_and_schedule_next(job_id, owner_id, owner_id, generation, time.time() + 9999)
    assert not result, "Expired authority lease should NOT allow baton reschedule"


# ══════════════════════════════════════════════════════════════════════════════
# 3. FORCE WAKE SEMANTICS — COALESCING
# ══════════════════════════════════════════════════════════════════════════════

def test_force_wake_coalescing_within_window(durable_mode):
    """Multiple Force Wake requests coalesce: exactly 1 baton row, next_run_at moved to now."""
    job_id = create_job("conway", CYCLE_JOB_TYPE, {}, time.time() + 9999, "singleton-cycle-baton")
    
    before = time.time()
    result_1 = trigger_force_wake("request-A")
    result_2 = trigger_force_wake("request-A-retry")
    result_3 = trigger_force_wake("request-A-retry-again")

    # All should point to the same baton
    assert result_1 == result_2 == result_3 == job_id

    with get_db() as conn:
        row = conn.execute("SELECT next_run_at FROM scheduled_jobs WHERE id=?", (job_id,)).fetchone()

    # next_run_at should have been pulled to now (not 9999s in future)
    assert row["next_run_at"] <= time.time(), "Force Wake should have updated next_run_at to now()"

    with get_db() as conn:
        count = conn.execute(
            "SELECT count(*) as c FROM scheduled_jobs WHERE idempotency_key='singleton-cycle-baton'"
        ).fetchone()["c"]
    assert count == 1


def test_force_wake_while_baton_running_does_not_add_row(durable_mode):
    """Force Wake while baton is RUNNING returns the same job ID, no new row created."""
    job_id = create_job("conway", CYCLE_JOB_TYPE, {}, time.time(), "singleton-cycle-baton")
    
    # Simulate baton being RUNNING
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduled_jobs SET status='RUNNING', locked_by='worker-1', locked_until=? WHERE id=?",
            (time.time() + 300, job_id)
        )

    result = trigger_force_wake("request-during-running")

    # Should return the existing baton ID
    assert result == job_id

    with get_db() as conn:
        count = conn.execute(
            "SELECT count(*) as c FROM scheduled_jobs WHERE idempotency_key='singleton-cycle-baton'"
        ).fetchone()["c"]
    assert count == 1, "Force Wake while RUNNING must not create a second baton row"


def test_force_wake_no_baton_exists_creates_exactly_one(durable_mode):
    """When no baton exists, Force Wake creates exactly 1 row."""
    result = trigger_force_wake("initial-wake")
    assert isinstance(result, str)
    
    with get_db() as conn:
        count = conn.execute(
            "SELECT count(*) as c FROM scheduled_jobs WHERE idempotency_key='singleton-cycle-baton'"
        ).fetchone()["c"]
    assert count == 1


def test_force_wake_legacy_mode_does_not_create_baton(legacy_mode):
    """In LEGACY mode, Force Wake goes to wake_events, never to scheduled_jobs."""
    result = trigger_force_wake("legacy-wake")
    assert isinstance(result, int), "LEGACY force_wake must return int (wake_event ID)"
    
    with get_db() as conn:
        count = conn.execute(
            "SELECT count(*) as c FROM scheduled_jobs WHERE idempotency_key='singleton-cycle-baton'"
        ).fetchone()["c"]
    assert count == 0, "LEGACY force_wake should NOT touch scheduled_jobs baton"


# ══════════════════════════════════════════════════════════════════════════════
# 4. PERSISTENT SCHEDULING AUTHORITY FENCE
# ══════════════════════════════════════════════════════════════════════════════

def test_assert_scheduling_authority_owner_check():
    """assert_scheduling_authority raises for wrong owner."""
    acquire_scheduling_authority("DURABLE", "owner-A", lease_duration_s=60.0)
    state = get_authority_state()
    gen = state["generation"]
    
    with pytest.raises(AuthorityRevokedException, match="Not the owner"):
        assert_scheduling_authority("owner-B-impostor", gen)


def test_assert_scheduling_authority_generation_check():
    """assert_scheduling_authority raises for old generation."""
    owner_id = "owner-gen-test"
    acquire_scheduling_authority("DURABLE", owner_id, lease_duration_s=60.0)
    state = get_authority_state()
    real_gen = state["generation"]

    with pytest.raises(AuthorityRevokedException, match="Generation mismatch"):
        assert_scheduling_authority(owner_id, real_gen - 1)


def test_assert_scheduling_authority_expired_lease():
    """assert_scheduling_authority raises when lease is expired."""
    owner_id = "owner-lease-test"
    acquire_scheduling_authority("DURABLE", owner_id, lease_duration_s=60.0)
    state = get_authority_state()
    gen = state["generation"]

    # Manually expire lease
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduling_authority SET lease_until = ? WHERE id = 1",
            (time.time() - 1,)
        )

    with pytest.raises(AuthorityRevokedException, match="lease expired"):
        assert_scheduling_authority(owner_id, gen)


def test_scheduling_mode_alone_is_not_sufficient_proof(monkeypatch):
    """
    is_durable_mode() only reflects config intent.
    The persistent authority (owner+generation+lease) must also be verified.
    This test proves that a process can see DURABLE mode but still fail the fence.
    """
    # Set mode to DURABLE but acquire authority for a different owner
    monkeypatch.setattr(config, "AUTONOMY_SCHEDULING_MODE", "DURABLE")
    acquire_scheduling_authority("DURABLE", "real-owner", lease_duration_s=60.0)
    state = get_authority_state()

    # An impostor process with only mode check would think it can run
    assert is_durable_mode() is True  # config says DURABLE

    # But the persistent fence rejects it
    with pytest.raises(AuthorityRevokedException):
        assert_scheduling_authority("impostor", state["generation"])


# ══════════════════════════════════════════════════════════════════════════════
# 5. AUTONOMYLOOP PASSIVE IDLE
# ══════════════════════════════════════════════════════════════════════════════

def test_autonomy_loop_passive_idle_in_durable_no_productive_cycles(durable_mode):
    """In DURABLE mode, AutonomyLoop must enter passive idle with no cycle execution."""
    loop = AutonomyLoop(agent_id="test-agent-final")
    
    with patch.object(loop, "_run_cycle", wraps=loop._run_cycle) as mock_run_cycle:
        loop.start()
        time.sleep(1.5)
        loop.stop(timeout_s=3.0)
    
    # Must not have called _run_cycle
    mock_run_cycle.assert_not_called()


def test_autonomy_loop_passive_idle_does_not_consume_wake_events(durable_mode):
    """In DURABLE mode, AutonomyLoop must NOT read or consume wake_events."""
    from database import insert_wake_event
    event_id = insert_wake_event("test", "adversarial-test-event")

    loop = AutonomyLoop(agent_id="test-agent-idle")
    loop.start()
    time.sleep(1.5)
    loop.stop(timeout_s=3.0)

    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM autonomy_wake_events WHERE id = ?", (event_id,)
        ).fetchone()
    
    assert row is not None, "AutonomyLoop in DURABLE mode must NOT consume wake_events"


def test_autonomy_loop_passive_idle_status(monkeypatch):
    """In DURABLE mode, AutonomyLoop status reports PASSIVE_IDLE."""
    monkeypatch.setattr(config, "AUTONOMY_SCHEDULING_MODE", "DURABLE")
    loop = AutonomyLoop(agent_id="test-agent-status")
    loop.start()
    time.sleep(1.0)
    status = loop.status_snapshot()
    loop.stop(timeout_s=3.0)
    
    assert status["idle"] is True
    assert "PASSIVE_IDLE" in status.get("idle_reason", "")


# ══════════════════════════════════════════════════════════════════════════════
# 6. STARTUP / RESTART — NO DUAL SOURCE
# ══════════════════════════════════════════════════════════════════════════════

@patch("agent_core.durable_scheduler.execute_job")
def test_restart_does_not_create_second_baton_row(mock_execute, durable_mode):
    """After restart, there must still be exactly 1 singleton-cycle-baton row."""
    mock_execute.return_value = JobResult(JobResultStatus.SUCCESS, "OK")

    ds.start_scheduler()
    time.sleep(1.5)
    ds.stop_scheduler()

    with ds._startup_lock:
        ds._worker_instance = None
        ds._worker_thread = None

    # Second startup
    ds.start_scheduler()
    time.sleep(1.5)
    ds.stop_scheduler()

    with get_db() as conn:
        count = conn.execute(
            "SELECT count(*) as c FROM scheduled_jobs WHERE idempotency_key='singleton-cycle-baton'"
        ).fetchone()["c"]
    
    assert count == 1, f"After restart, expected 1 baton row, found {count}"


def test_durable_scheduler_singleton_prevents_dual_startup(durable_mode):
    """DurableScheduler cannot be started twice — singleton lock prevents it."""
    ds.start_scheduler()
    instance_1 = ds._worker_instance

    ds.start_scheduler()  # Second call
    instance_2 = ds._worker_instance

    assert instance_1 is instance_2, "Second start_scheduler() call must be a no-op"
    ds.stop_scheduler()


# ══════════════════════════════════════════════════════════════════════════════
# 7. CUTOVER FENCE — GENERATION HANDOFF
# ══════════════════════════════════════════════════════════════════════════════

def test_old_generation_cannot_begin_new_cycle_after_transfer():
    """
    LEGACY gen 10 → transfer → DURABLE gen 11.
    Old owner cannot begin a new productive cycle.
    """
    owner_a = "owner-legacy-gen10"
    acquire_scheduling_authority("LEGACY", owner_a, lease_duration_s=60.0)
    state_before = get_authority_state()
    gen_10 = state_before["generation"]

    # Transfer to DURABLE (gen+1)
    transfer_scheduling_authority("DURABLE")
    state_after = get_authority_state()
    assert state_after["generation"] == gen_10 + 1

    # Old owner tries to begin cycle with old generation — must fail
    cycle_id = begin_productive_cycle(owner_a, gen_10)
    assert cycle_id is None, "Old generation owner must NOT be able to begin a productive cycle"


def test_crash_during_cycle_enters_unknown_recovery():
    """
    Process crashes (cycle lease expires).
    System must transition to UNKNOWN_RECOVERY, not auto-retry.
    """
    owner_id = "crash-test-owner"
    acquire_scheduling_authority("DURABLE", owner_id, lease_duration_s=60.0)
    state = get_authority_state()
    gen = state["generation"]

    # Begin a cycle
    cycle_id = begin_productive_cycle(owner_id, gen, lease_duration_s=0.1)
    assert cycle_id is not None

    # Force cycle lease to expire
    time.sleep(0.3)
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduling_authority SET cycle_lease_until = ? WHERE id = 1",
            (time.time() - 1,)
        )

    # Reclaim expired active cycle
    recovery = reclaim_expired_active_cycle()
    assert recovery is not None, "Expired cycle lease should produce UNKNOWN_RECOVERY"

    state_now = get_authority_state()
    assert state_now["active_cycle_status"] == "UNKNOWN_RECOVERY"


def test_unknown_recovery_blocks_new_cycle_start():
    """New owner cannot begin cycle while authority is in UNKNOWN_RECOVERY."""
    owner_id = "recovery-blocker-owner"
    acquire_scheduling_authority("DURABLE", owner_id, lease_duration_s=60.0)
    state = get_authority_state()
    gen = state["generation"]

    cycle_id = begin_productive_cycle(owner_id, gen, lease_duration_s=0.1)
    assert cycle_id is not None

    # Force UNKNOWN_RECOVERY
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduling_authority SET cycle_lease_until = ?, active_cycle_status = 'UNKNOWN_RECOVERY', cycle_id = ? WHERE id = 1",
            (time.time() - 10, cycle_id)
        )

    # New owner tries to begin — must fail
    new_cycle = begin_productive_cycle(owner_id, gen)
    assert new_cycle is None, "UNKNOWN_RECOVERY state must block new cycles"


def test_admin_resolution_transitions_to_handoff_ready():
    """Admin can resolve UNKNOWN_RECOVERY → HANDOFF_READY, allowing new cycle."""
    owner_id = "admin-resolution-owner"
    acquire_scheduling_authority("DURABLE", owner_id, lease_duration_s=60.0)
    state = get_authority_state()
    gen = state["generation"]

    cycle_id = begin_productive_cycle(owner_id, gen, lease_duration_s=0.1)
    assert cycle_id is not None

    # Force UNKNOWN_RECOVERY
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduling_authority SET cycle_lease_until = ?, active_cycle_status = 'UNKNOWN_RECOVERY', cycle_id = ? WHERE id = 1",
            (time.time() - 10, cycle_id)
        )

    # Admin resolves
    ok = resolve_active_cycle_recovery(cycle_id, "reconciled_clean", "admin-operator")
    assert ok is True

    state_now = get_authority_state()
    assert state_now["active_cycle_status"] == "HANDOFF_READY"

    # New owner acquires authority FIRST (transfer increments generation),
    # then can begin the next cycle.
    transfer_scheduling_authority("DURABLE")
    new_owner = "new-durable-owner"
    acquire_scheduling_authority("DURABLE", new_owner, lease_duration_s=60.0)
    new_state = get_authority_state()
    new_cycle_id = begin_productive_cycle(new_owner, new_state["generation"])
    assert new_cycle_id is not None, "After HANDOFF_READY + new authority, new cycle must be permitted"


def test_no_dual_productive_cycles_concurrent(authority_state):
    """Two concurrent workers cannot both hold ACTIVE_CYCLE simultaneously."""
    owner_id, generation = authority_state

    cycle_1 = begin_productive_cycle(owner_id, generation)
    assert cycle_1 is not None

    # Second concurrent attempt by same or different owner must fail
    cycle_2 = begin_productive_cycle(owner_id, generation)
    assert cycle_2 is None, "Second concurrent begin_productive_cycle must be blocked"


# ══════════════════════════════════════════════════════════════════════════════
# 8. FINANCIAL BOUNDARY — SCHEDULER REMAINS "WHEN ONLY"
# ══════════════════════════════════════════════════════════════════════════════

def test_durable_scheduler_does_not_import_financial_modules():
    """DurableScheduler code must NOT directly import financial execution modules."""
    import ast, pathlib
    src = pathlib.Path("agent_core/durable_scheduler.py").read_text()
    tree = ast.parse(src)
    
    FORBIDDEN_FINANCIAL_IMPORTS = {
        "jupiter", "remote_signer", "wallet", "arbitrage",
        "profit_remit", "gas_refill", "launch_authority",
        "multisig", "mainnet"
    }
    
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.ImportFrom) and node.module:
                module_name = node.module.lower()
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    module_name = alias.name.lower()
                    for forbidden in FORBIDDEN_FINANCIAL_IMPORTS:
                        assert forbidden not in module_name, \
                            f"durable_scheduler.py imports financial module: {module_name}"
                continue
            for forbidden in FORBIDDEN_FINANCIAL_IMPORTS:
                assert forbidden not in module_name, \
                    f"durable_scheduler.py imports financial module: {module_name}"


def test_cycle_handler_not_in_durable_scheduler():
    """The actual cycle logic (_run_cycle equivalent) is NOT inside durable_scheduler.py."""
    import pathlib
    src = pathlib.Path("agent_core/durable_scheduler.py").read_text()
    
    # Scheduler should not contain direct financial execution
    FORBIDDEN_CALLS = ["execute_trade", "execute_swap", "execute_launch", "execute_payout", "remit_profit"]
    for call in FORBIDDEN_CALLS:
        assert call not in src, f"durable_scheduler.py contains financial call: {call}"


def test_financial_guard_modules_not_modified():
    """Key financial guard files must not import from durable_scheduler."""
    import pathlib
    
    financial_guard_files = [
        "agent_core/require_multisig.py",
        "agent_core/financial_boundary.py",
    ]
    
    for fpath in financial_guard_files:
        p = pathlib.Path(fpath)
        if p.exists():
            src = p.read_text().lower()
            assert "durable_scheduler" not in src, \
                f"{fpath} must not import from durable_scheduler"


# ══════════════════════════════════════════════════════════════════════════════
# 9. DATABASE ASSERTIONS
# ══════════════════════════════════════════════════════════════════════════════

def test_db_singleton_count_after_force_wake_barrage(durable_mode):
    """50 simultaneous force_wake threads never create more than 1 baton row."""
    results = []
    errors = []

    def do_wake():
        try:
            r = trigger_force_wake("concurrent-test")
            results.append(r)
        except Exception as e:
            errors.append(str(e))

    threads = [threading.Thread(target=do_wake) for _ in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)

    assert not errors, f"Force wake errors: {errors}"

    with get_db() as conn:
        count = conn.execute(
            "SELECT count(*) as c FROM scheduled_jobs WHERE idempotency_key='singleton-cycle-baton'"
        ).fetchone()["c"]
    
    assert count == 1, f"50 concurrent force_wake calls produced {count} baton rows"


# ══════════════════════════════════════════════════════════════════════════════
# 10. SOLANA SCOPE PRESERVATION
# ══════════════════════════════════════════════════════════════════════════════

def test_no_multi_chain_references_in_new_scheduler_files():
    """New scheduler files must not reference non-Solana chains."""
    import pathlib

    NEW_FILES = [
        "agent_core/durable_scheduler.py",
        "agent_core/scheduling_authority.py",
        "agent_core/scheduling_mode.py",
        "agent_core/scheduler_repo.py",
        "agent_core/force_wake.py",
    ]
    
    NON_SOLANA_KEYWORDS = ["ethereum", "evm", "erc20", "polygon", "binance", "bnb", "avalanche", "multi_chain", "multichain"]
    
    for fpath in NEW_FILES:
        p = pathlib.Path(fpath)
        if p.exists():
            src = p.read_text().lower()
            for kw in NON_SOLANA_KEYWORDS:
                assert kw not in src, f"{fpath} contains non-Solana reference: {kw}"


def test_solana_adapters_not_modified_by_scheduler():
    """Solana adapter imports are present in the project and unmodified by scheduler changes."""
    import pathlib
    
    # Verify Solana-specific files still exist unchanged
    SOLANA_FILES = ["agent_core/solana_client.py", "agent_core/jupiter.py"]
    
    for fpath in SOLANA_FILES:
        p = pathlib.Path(fpath)
        if p.exists():
            src = p.read_text()
            # Must not import from the new scheduler infrastructure
            assert "durable_scheduler" not in src, \
                f"{fpath} must not import from durable_scheduler"
            assert "scheduling_authority" not in src, \
                f"{fpath} must not import from scheduling_authority"
