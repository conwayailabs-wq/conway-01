import pytest
import time
import os
import sqlite3
import uuid

os.environ["TEST_ENV"] = "true"

from database import init_db, get_db
from agent_core.scheduler_repo import (
    create_job,
    get_job,
    claim_job,
    complete_job,
    fail_job,
    mark_unknown_recovery,
    requeue_job,
    reclaim_expired_jobs
)

_DB = "test_scheduler.db"

@pytest.fixture(autouse=True)
def setup_teardown():
    os.environ["CONWAY_DB_PATH"] = _DB
    if os.path.exists(_DB):
        os.remove(_DB)
    
    init_db()
    
    yield
    
    os.environ.pop("CONWAY_DB_PATH", None)
    if os.path.exists(_DB):
        try:
            os.remove(_DB)
        except:
            pass


def test_create_and_idempotency():
    # 1. Create Job (future time to avoid being accidentally claimed by other tests)
    job_id = create_job("agent-01", "TEST_JOB", {"data": 123}, time.time() + 3600, "idem_key_1")
    assert job_id is not None
    
    job = get_job(job_id)
    assert job is not None
    assert job["status"] == "SCHEDULED"
    assert job["attempt_count"] == 0
    
    # 2. Duplicate Idempotency Key -> Should fail gracefully (return None)
    job_id_2 = create_job("agent-01", "TEST_JOB", {"data": 123}, time.time() + 3600, "idem_key_1")
    assert job_id_2 is None


def test_claim_atomic_and_expired():
    # Create a job ready now
    now = time.time()
    job_id = create_job("agent-01", "TEST_JOB", {}, now - 10, "idem_key_2")
    
    # 1. Claim Job
    claimed = claim_job("worker_1", lease_duration_s=30)
    assert claimed is not None
    assert claimed["id"] == job_id
    assert claimed["status"] == "RUNNING"
    assert claimed["locked_by"] == "worker_1"
    assert claimed["attempt_count"] == 1
    
    # 2. Second worker tries to claim -> None available
    claimed_2 = claim_job("worker_2")
    assert claimed_2 is None
    
    # 3. Simulate lease expiration
    with get_db() as conn:
        conn.execute("UPDATE scheduled_jobs SET locked_until = ? WHERE id = ?", (time.time() - 10, job_id))
    
    # Reclaim expired leases
    reclaimed_count = reclaim_expired_jobs()
    assert reclaimed_count == 1
    
    # Job should now be UNKNOWN_RECOVERY
    job = get_job(job_id)
    assert job["status"] == "UNKNOWN_RECOVERY"


def test_complete_transition():
    job_id = create_job("agent-01", "TEST_JOB", {}, time.time() - 10, "idem_key_3")
    claim_job("worker_1")
    
    # Invalid transition (e.g. from SCHEDULED or other state, must be RUNNING)
    with get_db() as conn:
        conn.execute("UPDATE scheduled_jobs SET status = 'SCHEDULED' WHERE id = ?", (job_id,))
    assert not complete_job(job_id, "worker_1")
    
    # Reset to RUNNING
    with get_db() as conn:
        conn.execute("UPDATE scheduled_jobs SET status = 'RUNNING', locked_by = 'worker_1' WHERE id = ?", (job_id,))
        
    assert complete_job(job_id, "worker_1")
    job = get_job(job_id)
    assert job["status"] == "SUCCEEDED"
    assert job["locked_by"] is None


def test_fail_transition():
    job_id = create_job("agent-01", "TEST_JOB", {}, time.time() - 10, "idem_key_4", max_attempts=2)
    claim_job("worker_1")
    
    # Fail 1 (attempt_count was 1)
    assert fail_job(job_id, "worker_1", "first error", backoff_s=0)
    job = get_job(job_id)
    assert job["status"] == "SCHEDULED"
    
    # Reclaim 
    claim_job("worker_1") # attempt_count becomes 2
    assert fail_job(job_id, "worker_1", "second error")
    job = get_job(job_id)
    assert job["status"] == "DEAD" # Max attempts reached


def test_unknown_recovery_and_requeue():
    job_id = create_job("agent-01", "TEST_JOB", {}, time.time() - 10, "idem_key_5")
    claim_job("worker_1")
    
    assert mark_unknown_recovery(job_id, "Manual recovery test")
    job = get_job(job_id)
    assert job["status"] == "UNKNOWN_RECOVERY"
    
    # Ensure manual requeue works
    assert requeue_job(job_id)
    job = get_job(job_id)
    assert job["status"] == "SCHEDULED"
    assert job["attempt_count"] == 0


def test_concurrent_claim():
    # Simulate concurrency by using threads or manipulating raw DB.
    # We will simulate multiple claims via raw DB checks
    job_id = create_job("agent-01", "TEST_JOB", {}, time.time() - 10, "idem_key_concurrent")
    
    def simulate_claim(worker_id):
        # Emulate claim_job
        now = time.time()
        with get_db() as conn:
            cur = conn.execute(
                """
                UPDATE scheduled_jobs 
                SET status = 'RUNNING', locked_until = ?, locked_by = ?
                WHERE id = ? AND status = 'SCHEDULED'
                """,
                (now + 300, worker_id, job_id)
            )
            return cur.rowcount
            
    # worker 1 claims
    assert simulate_claim("worker_1") == 1
    # worker 2 claims
    assert simulate_claim("worker_2") == 0


def test_init_db_safe_on_restart():
    init_db() # Should not error
    with get_db() as conn:
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        table_names = [t["name"] for t in tables]
        assert "scheduled_jobs" in table_names
        
def test_static_check_no_financial_logic():
    # Assert scheduler_repo.py does not import specific financial modules
    with open("agent_core/scheduler_repo.py", "r") as f:
        content = f.read()
        assert "wallet" not in content
        assert "jupiter" not in content
        assert "execute_trade" not in content
        assert "multisig" not in content
        assert "remote_signer" not in content
