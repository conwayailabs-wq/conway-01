"""
tests/test_phase2g_step7_cutover.py
====================================
Phase 2G Step 7 — Cutover Verification

Verifies the AUTONOMY_SCHEDULING_MODE config switch safely routes execution
without removing legacy code.

Coverage:
1. LEGACY mode (default) -> AutonomyLoop active, Force Wake = wake_events, DurableScheduler skips cycle
2. DURABLE mode -> AutonomyLoop passive, Force Wake = cycle job, DurableScheduler executes cycle and emits baton
"""
import os
import time
import json
import pytest
from unittest.mock import patch

from config import config
from agent_core.scheduling_mode import get_scheduling_mode
from agent_core.force_wake import trigger_force_wake
from database import get_db
from agent_core.scheduler_repo import get_job, create_job
from agent_core.durable_scheduler import CYCLE_JOB_TYPE
import agent_core.durable_scheduler as ds
from agent_core.autonomy_loop import AutonomyLoop

os.environ.setdefault("TEST_ENV", "true")

@pytest.fixture(autouse=True)
def _reset_scheduler_singleton():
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
def legacy_mode(monkeypatch):
    monkeypatch.setattr(config, "AUTONOMY_SCHEDULING_MODE", "LEGACY")
    monkeypatch.setattr(config, "DURABLE_SCHEDULER_ENABLED", True)
    yield

@pytest.fixture
def durable_mode(monkeypatch):
    monkeypatch.setattr(config, "AUTONOMY_SCHEDULING_MODE", "DURABLE")
    monkeypatch.setattr(config, "DURABLE_SCHEDULER_ENABLED", True)
    yield

# ── Force Wake Routing ────────────────────────────────────────────────────────

def test_force_wake_routes_to_wake_events_in_legacy_mode(legacy_mode):
    assert get_scheduling_mode() == "LEGACY"
    result = trigger_force_wake("test legacy")
    assert isinstance(result, int), "LEGACY force_wake should return event ID (int)"
    
    with get_db() as conn:
        row = conn.execute("SELECT id, reason FROM autonomy_wake_events WHERE id = ?", (result,)).fetchone()
        assert row is not None
        assert row["reason"] == "test legacy"

def test_force_wake_routes_to_scheduler_in_durable_mode(durable_mode):
    assert get_scheduling_mode() == "DURABLE"
    result = trigger_force_wake("test durable")
    assert isinstance(result, str), "DURABLE force_wake should return job ID (str)"
    
    # Coalescing policy: may either create the baton or return the existing one.
    # Either way, job_type must be CYCLE and exactly one row must exist.
    job = get_job(result)
    assert job is not None
    assert job["job_type"] == CYCLE_JOB_TYPE
    
    # Ensure there is exactly ONE singleton-cycle-baton row (core invariant)
    with get_db() as conn:
        count = conn.execute(
            "SELECT count(*) as c FROM scheduled_jobs WHERE idempotency_key = 'singleton-cycle-baton'"
        ).fetchone()["c"]
    assert count == 1, f"Expected exactly 1 singleton baton, found {count}"

# ── AutonomyLoop Passive Idle ────────────────────────────────────────────────

def test_autonomy_loop_passive_idle_in_durable_mode(durable_mode):
    """When mode is DURABLE, AutonomyLoop._run() enters a sleep loop and does not process events."""
    loop = AutonomyLoop(agent_id="test-agent")
    loop.start()
    time.sleep(1.0)
    
    status = loop.status_snapshot()
    assert status["idle"] is True
    assert "PASSIVE_IDLE: scheduling_mode=DURABLE" in status["idle_reason"]
    
    loop.stop(timeout_s=3.0)

# ── DurableScheduler Behaviors ────────────────────────────────────────────────

def test_durable_scheduler_skips_cycles_in_legacy_mode(legacy_mode):
    """In LEGACY mode, DurableScheduler refuses to run CYCLE jobs but stays healthy."""
    job_id = create_job("test-agent", CYCLE_JOB_TYPE, {}, time.time(), "idem-legacy-1")
    
    ds.start_scheduler()
    
    # Wait for job to fail
    deadline = time.time() + 8.0
    final_status = None
    while time.time() < deadline:
        job = get_job(job_id)
        if job and job["status"] in ("FAILED", "SCHEDULED") and job["attempt_count"] > 0:
            final_status = job["status"]
            break
        time.sleep(0.2)
        
    assert final_status is not None, "Job was not processed"
    job = get_job(job_id)
    # The fail_job call uses backoff, so it should be back to SCHEDULED or FAILED depending on attempt_count
    assert job["last_error"] == "MODE_MISMATCH_LEGACY"
    
    ds.stop_scheduler()

@patch("agent_core.durable_scheduler.execute_job")
def test_durable_scheduler_executes_cycle_and_emits_baton_in_durable_mode(mock_execute, durable_mode):
    """In DURABLE mode, scheduler runs the cycle job and emits the recurring baton as exactly one row."""
    from agent_core.scheduler_handlers import JobResult, JobResultStatus
    mock_execute.return_value = JobResult(JobResultStatus.SUCCESS, "Cycle executed")
    
    # We don't need to manually create the job, DurableScheduler bootstraps it!
    ds.start_scheduler()
    
    deadline = time.time() + 8.0
    baton_scheduled = False
    baton_id = None
    
    while time.time() < deadline:
        with get_db() as conn:
            # Check for the singleton baton
            baton_jobs = conn.execute(
                "SELECT id, status, attempt_count FROM scheduled_jobs WHERE idempotency_key = 'singleton-cycle-baton'"
            ).fetchall()
            
        if len(baton_jobs) == 1:
            job = baton_jobs[0]
            baton_id = job["id"]
            # It starts SCHEDULED, goes RUNNING, and then back to SCHEDULED.
            # When execute_job has been called, the attempt_count is reset to 0 and it's SCHEDULED.
            # Actually, execute_job was mocked to return SUCCESS, which resets status to SCHEDULED with next_run_at in future.
            if job["status"] == "SCHEDULED" and mock_execute.call_count >= 1:
                baton_scheduled = True
                break
        time.sleep(0.2)
        
    assert baton_scheduled, "Singleton baton job was not correctly rescheduled"
    
    # Prove exactly ONE row exists
    with get_db() as conn:
        count = conn.execute(
            "SELECT count(*) as c FROM scheduled_jobs WHERE job_type = ?", (CYCLE_JOB_TYPE,)
        ).fetchone()["c"]
        
    assert count == 1, f"Expected exactly 1 singleton baton row, found {count}"
    
    ds.stop_scheduler()
