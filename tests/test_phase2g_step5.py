"""
tests/test_phase2g_step5.py
============================
Phase 2G — Step 5: Controlled Runtime Integration

Tests the DurableScheduler integration into the FastAPI lifespan without:
- Replacing AutonomyLoop
- Altering financial execution
- Calling signer/broadcast/Jupiter
- Enabling Mainnet

Solana Scope: PRESERVED
"""
import os
import time
import threading
import json
from unittest.mock import patch, MagicMock

import pytest

os.environ.setdefault("TEST_ENV", "true")

from agent_core.scheduler_repo import (
    create_job,
    get_job,
    reclaim_expired_jobs,
    mark_unknown_recovery,
)
import agent_core.durable_scheduler as ds
from agent_core.scheduler_handlers import _HANDLERS, JobResultStatus
from database import get_db

# ── Singleton reset fixture ──────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def reset_scheduler_singleton():
    """
    Ensure the module-level singleton is always clean before and after each test.
    The conftest already clears scheduled_jobs rows; we additionally reset the
    in-process thread references.
    """
    # pre-test: force clean state
    with ds._startup_lock:
        if ds._worker_instance is not None:
            ds._worker_instance.stop()
            if ds._worker_thread and ds._worker_thread.is_alive():
                ds._worker_thread.join(timeout=3.0)
        ds._worker_instance = None
        ds._worker_thread = None

    yield

    # post-test: ensure we don't leak a running thread
    if ds._worker_instance is not None:
        ds.stop_scheduler()


@pytest.fixture()
def scheduler_enabled(monkeypatch):
    """Set DURABLE_SCHEDULER_ENABLED=True for the duration of this test."""
    from config import config
    monkeypatch.setattr(config, "DURABLE_SCHEDULER_ENABLED", True)
    yield


@pytest.fixture()
def scheduler_disabled(monkeypatch):
    """Set DURABLE_SCHEDULER_ENABLED=False for the duration of this test."""
    from config import config
    monkeypatch.setattr(config, "DURABLE_SCHEDULER_ENABLED", False)
    yield


# ── Helpers ──────────────────────────────────────────────────────────────────

def _make_job(job_type: str, payload: dict, run_now: bool = True) -> str:
    """Create a scheduled job using the real create_job API."""
    scheduled_at = time.time() if run_now else time.time() + 3600.0
    return create_job("agent-test", job_type, payload, scheduled_at, f"idem-{time.time()}-{id(payload)}")


def _wait_for_status(job_id: str, expected: str, timeout_s: float = 8.0) -> dict:
    """Poll until the job reaches expected status or timeout."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        job = get_job(job_id)
        if job and job["status"] == expected:
            return job
        time.sleep(0.2)
    return get_job(job_id)


# ── Test A: Scheduler startup normal ─────────────────────────────────────────

def test_scheduler_runtime_start(scheduler_enabled):
    assert ds._worker_instance is None
    ds.start_scheduler()
    assert ds._worker_instance is not None
    assert ds._worker_thread is not None
    assert ds._worker_thread.is_alive()
    ds.stop_scheduler()


# ── Test B: Duplicate startup ─────────────────────────────────────────────────

def test_scheduler_singleton_start(scheduler_enabled):
    ds.start_scheduler()
    first_instance = ds._worker_instance
    first_thread = ds._worker_thread

    # A second call must be a no-op
    ds.start_scheduler()

    assert ds._worker_instance is first_instance
    assert ds._worker_thread is first_thread
    ds.stop_scheduler()


def test_scheduler_duplicate_start(scheduler_enabled):
    ds.start_scheduler()
    first_thread = ds._worker_thread

    ds.start_scheduler()

    assert ds._worker_thread is first_thread
    ds.stop_scheduler()


# ── Test C: Scheduler shutdown ────────────────────────────────────────────────

def test_scheduler_runtime_stop(scheduler_enabled):
    ds.start_scheduler()
    assert ds._worker_instance is not None

    ds.stop_scheduler()

    assert ds._worker_instance is None
    assert ds._worker_thread is None


# ── Test D: Worker crash / handler exception ──────────────────────────────────

def test_scheduler_processes_noop_job(scheduler_enabled):
    """Non-financial job succeeds end-to-end."""
    job_id = _make_job("TEST_CONTROL_PLANE", {"echo": "hello"})
    ds.start_scheduler()

    job = _wait_for_status(job_id, "SUCCEEDED")
    assert job["status"] == "SUCCEEDED", f"Final status: {job['status']}"
    ds.stop_scheduler()


# ── Test E: DB unavailable → graceful skip (no crash) ────────────────────────

def test_scheduler_persists_result(scheduler_enabled):
    """RETRYABLE_FAILURE is persisted as SCHEDULED with attempt_count incremented."""
    job_id = _make_job("TEST_CONTROL_PLANE", {"fail": True})
    ds.start_scheduler()

    # After first attempt: RETRYABLE → back to SCHEDULED with backoff
    # We only check the first state change, not the backoff execution.
    def _reached_scheduled_again():
        deadline = time.time() + 8.0
        while time.time() < deadline:
            job = get_job(job_id)
            if job and job["status"] == "SCHEDULED" and job["attempt_count"] >= 1:
                return job
            time.sleep(0.2)
        return get_job(job_id)

    job = _reached_scheduled_again()
    assert job["status"] == "SCHEDULED"
    assert job["attempt_count"] >= 1

    ds.stop_scheduler()


# ── Test F: Unknown job type ──────────────────────────────────────────────────

def test_scheduler_unknown_job_type(scheduler_enabled):
    """Unknown job_type goes DEAD (fail-closed, no retry)."""
    job_id = _make_job("NONEXISTENT_JOB", {})
    ds.start_scheduler()

    job = _wait_for_status(job_id, "DEAD")
    assert job["status"] == "DEAD"
    ds.stop_scheduler()


# ── Test G: Handler exception ─────────────────────────────────────────────────

def test_scheduler_handler_exception(scheduler_enabled):
    """Unhandled exception in handler → RETRYABLE (wrapped in fail_job)."""
    job_id = _make_job("TEST_CONTROL_PLANE", {"crash": True})
    ds.start_scheduler()

    # After crash: should be SCHEDULED (retryable) or DEAD (if max attempts)
    def _check():
        deadline = time.time() + 8.0
        while time.time() < deadline:
            job = get_job(job_id)
            if job and job["status"] in ("SCHEDULED", "DEAD") and job["attempt_count"] >= 1:
                return job
            time.sleep(0.2)
        return get_job(job_id)

    job = _check()
    assert job["status"] in ("SCHEDULED", "DEAD")
    assert job["attempt_count"] >= 1
    ds.stop_scheduler()


# ── Test H: Retryable failure ─────────────────────────────────────────────────

def test_scheduler_retryable_failure(scheduler_enabled):
    """RETRYABLE_FAILURE stays retryable until max_attempts → DEAD."""
    # Create with max_attempts=1 so it goes DEAD after one attempt
    job_id = create_job(
        "agent-test", "TEST_CONTROL_PLANE", {"fail": True},
        time.time(), f"idem-dead-{time.time()}", max_attempts=1
    )
    ds.start_scheduler()

    job = _wait_for_status(job_id, "DEAD", timeout_s=10.0)
    assert job["status"] == "DEAD"
    ds.stop_scheduler()


# ── Test I: Graceful application shutdown ─────────────────────────────────────

def test_scheduler_graceful_shutdown(scheduler_enabled):
    """stop_scheduler joins the thread cleanly within timeout."""
    ds.start_scheduler()
    t = ds._worker_thread
    assert t.is_alive()

    ds.stop_scheduler()

    assert not t.is_alive()
    assert ds._worker_instance is None


# ── Test J: Restart application ───────────────────────────────────────────────

def test_scheduler_restart_recovery(scheduler_enabled):
    """
    Simulate a stale RUNNING job left by a crashed worker.
    On scheduler restart, reclaim_expired_jobs() transitions it to UNKNOWN_RECOVERY.
    """
    now = time.time()
    # Insert a fake RUNNING job with an expired lease
    job_id = create_job(
        "agent-test", "TEST_CONTROL_PLANE", {"echo": "restart-test"},
        now, f"idem-restart-{now}", max_attempts=3
    )
    # Manually force it to RUNNING with expired lease
    with get_db() as conn:
        conn.execute(
            """
            UPDATE scheduled_jobs
            SET status = 'RUNNING', locked_until = ?, locked_by = ?, attempt_count = 1, updated_at = ?
            WHERE id = ?
            """,
            (now - 100.0, "dead-worker-id", now, job_id)
        )

    # Now start the scheduler — it calls reclaim_expired_jobs() on startup
    ds.start_scheduler()
    time.sleep(1.5)  # let first tick run

    job = get_job(job_id)
    # Reclaimed expired lease → UNKNOWN_RECOVERY (fail-closed policy)
    assert job["status"] == "UNKNOWN_RECOVERY", f"Expected UNKNOWN_RECOVERY, got {job['status']}"

    ds.stop_scheduler()


# ── Test K: Scheduler disabled ────────────────────────────────────────────────

def test_scheduler_disabled(scheduler_disabled):
    """When DURABLE_SCHEDULER_ENABLED=False, no thread is created."""
    ds.start_scheduler()

    assert ds._worker_instance is None
    assert ds._worker_thread is None


# ── Test L: Scheduler stale → watchdog detects ───────────────────────────────

def test_scheduler_stale_watchdog_runtime(tmp_path, monkeypatch, scheduler_enabled):
    """Watchdog reads stale ping → server_healthy() returns False."""
    import scripts.watchdog as watchdog
    import json as _json

    monkeypatch.setattr(watchdog, "LOG_FILE", tmp_path / "watchdog.log")

    # Inject a stale ping directly into the DB
    stale_ts = time.time() - 400.0
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO autonomy_kv (key, value, updated_at) VALUES ('scheduler_liveness_ping', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (str(stale_ts), stale_ts)
        )

    # Simulate what the health endpoint returns
    fake_body = _json.dumps({
        "ok": True,
        "scheduler_health": {
            "state": "STALE",
            "last_ping_at": stale_ts,
            "age_s": 400.0,
            "expected_active": True,
        },
        "autonomy_health": {
            "state": "NOT_STARTED",
            "expected_active": False,
        },
    }).encode()

    class _FakeResp:
        status = 200
        def read(self):
            return fake_body
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc_val, exc_tb):
            pass

    with patch.object(watchdog.urllib.request, "urlopen", return_value=_FakeResp()):
        is_healthy = watchdog.server_healthy()

    assert is_healthy is False
    log_text = (tmp_path / "watchdog.log").read_text()
    assert "SCHEDULER STALL DETECTED" in log_text


# ── UNKNOWN_RECOVERY hard barrier ─────────────────────────────────────────────

def test_unknown_recovery_not_executed(scheduler_enabled):
    """UNKNOWN_RECOVERY is a hard barrier — no auto-retry."""
    job_id = _make_job("TEST_CONTROL_PLANE", {"unknown": True})
    ds.start_scheduler()

    job = _wait_for_status(job_id, "UNKNOWN_RECOVERY")
    assert job["status"] == "UNKNOWN_RECOVERY"

    # Let the worker run more ticks — must NOT change the state
    time.sleep(3.0)
    job2 = get_job(job_id)
    assert job2["status"] == "UNKNOWN_RECOVERY", "UNKNOWN_RECOVERY must not be auto-retried"

    ds.stop_scheduler()


# ── Health runtime ─────────────────────────────────────────────────────────────

def test_scheduler_health_runtime(scheduler_enabled):
    """With scheduler enabled and running, /api/health shows FRESH."""
    from fastapi.testclient import TestClient
    from main import app

    # init_learner (lifespan) writes <repo>/.quantusafe + logs/sync.log
    with patch("agent_core.learner.init_learner"), TestClient(app) as client:
        resp = client.get("/api/health")

    assert resp.status_code == 200
    data = resp.json()

    assert "scheduler_health" in data
    sh = data["scheduler_health"]
    assert sh["expected_active"] is True
    # State should be FRESH since the worker pinged during lifespan startup
    assert sh["state"] == "FRESH", f"Expected FRESH, got {sh['state']}"


# ── Liveness runtime ──────────────────────────────────────────────────────────

def test_scheduler_liveness_runtime(scheduler_enabled):
    """Worker writes liveness ping to DB on each tick."""
    ds.start_scheduler()
    time.sleep(1.5)  # allow at least one tick

    with get_db() as conn:
        row = conn.execute(
            "SELECT value FROM autonomy_kv WHERE key = 'scheduler_liveness_ping'"
        ).fetchone()

    assert row is not None
    ping_ts = float(row[0])
    age = time.time() - ping_ts
    assert age < 30.0, f"Liveness ping is too old: {age:.1f}s"

    ds.stop_scheduler()


# ── MOCK safety: zero external processes ─────────────────────────────────────

def test_mock_runtime_zero_external_process(monkeypatch, scheduler_enabled):
    """
    Verifies that starting/stopping the scheduler and making a health call
    never spawns external processes (subprocess, PowerShell).
    """
    import subprocess
    calls = []

    def _fake_popen(*args, **kwargs):
        calls.append(("Popen", args))
        raise RuntimeError("Subprocess forbidden in MOCK")

    def _fake_run(*args, **kwargs):
        calls.append(("run", args))
        raise RuntimeError("Subprocess forbidden in MOCK")

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)
    monkeypatch.setattr(subprocess, "run", _fake_run)

    from fastapi.testclient import TestClient
    from main import app

    with patch("agent_core.learner.init_learner"), TestClient(app) as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200

    assert calls == [], f"Unexpected subprocess calls: {calls}"


# ── Static financial boundary check ──────────────────────────────────────────

def test_static_financial_boundary_step5():
    """
    Confirm that the scheduler start/stop paths do NOT import or call
    any financial execution module.

    We inspect the durable_scheduler module's import chain statically.
    """
    import agent_core.durable_scheduler as _ds_mod
    import agent_core.scheduler_handlers as _sh_mod

    # Neither module should reference these financial executors
    forbidden = [
        "economic_core.trade_execution",
        "economic_core.launch_executor",
        "economic_core.profit_remit",
        "economic_core.wallet_execution",
        "chain.signer",
        "chain.broadcast",
        "chain.jupiter",
    ]

    for mod in (_ds_mod, _sh_mod):
        source_path = mod.__file__
        with open(source_path, "r", encoding="utf-8") as f:
            src = f.read().lower()
        for term in forbidden:
            assert term not in src, (
                f"Financial boundary violation: '{term}' found in {source_path}"
            )


# ── AutonomyLoop coexistence ──────────────────────────────────────────────────

def test_autonomyloop_not_modified():
    """
    AutonomyLoop is untouched: its module still defines AutonomyLoop and
    _autonomy_gate_enabled without any DurableScheduler dependency.
    """
    from agent_core.autonomy_loop import AutonomyLoop, _autonomy_gate_enabled

    # Confirm neither AutonomyLoop imports nor calls durable_scheduler
    import agent_core.autonomy_loop as al_mod
    with open(al_mod.__file__, "r", encoding="utf-8") as f:
        src = f.read()
    assert "durable_scheduler" not in src, "AutonomyLoop must not reference DurableScheduler"
    assert "start_scheduler" not in src, "AutonomyLoop must not call start_scheduler"
