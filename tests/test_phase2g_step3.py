import pytest
import time
import os
import threading
import json

os.environ["TEST_ENV"] = "true"

from database import init_db, get_db
from agent_core.scheduler_repo import create_job, get_job, complete_job, fail_job
from agent_core.durable_scheduler import DurableSchedulerWorker
from agent_core.scheduler_handlers import register_handler, JobResult, JobResultStatus

# ---- Module-level test handlers (registered once at import time) ----

_call_counts = {"success": 0, "retry": 0, "terminal": 0, "unknown": 0, "slow": 0}

@register_handler("TEST_SUCCESS")
def handle_success(payload):
    _call_counts["success"] += 1
    return JobResult(JobResultStatus.SUCCESS, "Did success")

@register_handler("TEST_RETRY")
def handle_retry(payload):
    _call_counts["retry"] += 1
    return JobResult(JobResultStatus.RETRYABLE_FAILURE, "Try again")

@register_handler("TEST_TERMINAL")
def handle_terminal(payload):
    _call_counts["terminal"] += 1
    return JobResult(JobResultStatus.TERMINAL_FAILURE, "Dead")

@register_handler("TEST_UNKNOWN_RECOVERY")
def handle_unknown_rec(payload):
    _call_counts["unknown"] += 1
    return JobResult(JobResultStatus.UNKNOWN_RECOVERY, "Manual intervention")

@register_handler("TEST_SLOW")
def handle_slow(payload):
    _call_counts["slow"] += 1
    time.sleep(0.2)
    return JobResult(JobResultStatus.SUCCESS, "Done slow")


_DB = "test_step3.db"

@pytest.fixture(autouse=True)
def setup_teardown():
    os.environ["CONWAY_DB_PATH"] = _DB
    if os.path.exists(_DB):
        try:
            os.remove(_DB)
        except:
            pass

    init_db()

    for k in _call_counts:
        _call_counts[k] = 0

    yield

    os.environ.pop("CONWAY_DB_PATH", None)
    if os.path.exists(_DB):
        try:
            os.remove(_DB)
        except:
            pass


# ---- Tests ----

def test_worker_claims_due_job():
    job_id = create_job("agent-01", "TEST_SUCCESS", {"payload_version": 1}, time.time() - 10, "idem_1")

    worker = DurableSchedulerWorker(interval_s=1.0)
    worker._tick()

    job = get_job(job_id)
    assert job["status"] == "SUCCEEDED"
    assert _call_counts["success"] >= 1


def test_worker_skips_future_job():
    job_id = create_job("agent-01", "TEST_SUCCESS", {"payload_version": 1}, time.time() + 100, "idem_2")

    worker = DurableSchedulerWorker(interval_s=1.0)
    worker._tick()

    job = get_job(job_id)
    assert job["status"] == "SCHEDULED"
    assert _call_counts["success"] == 0


def test_lease_owner_enforced():
    job_id = create_job("agent-01", "TEST_SUCCESS", {"payload_version": 1}, time.time() - 10, "idem_3")

    # Manually claim it for another worker with a valid (non-expired) lease
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduled_jobs SET status = 'RUNNING', locked_by = 'other_worker', locked_until = ? WHERE id = ?",
            (time.time() + 300, job_id)
        )

    worker = DurableSchedulerWorker(interval_s=1.0)
    worker._tick()

    job = get_job(job_id)
    assert job["status"] == "RUNNING"
    assert job["locked_by"] == "other_worker"

    # complete_job / fail_job must reject wrong owner
    assert not complete_job(job_id, worker.worker_id)
    assert not fail_job(job_id, worker.worker_id, "err")


def test_lease_expiration():
    job_id = create_job("agent-01", "TEST_SUCCESS", {"payload_version": 1}, time.time() - 10, "idem_4")

    # Manually claim with expired lease
    with get_db() as conn:
        conn.execute(
            "UPDATE scheduled_jobs SET status = 'RUNNING', locked_by = 'other_worker', locked_until = ? WHERE id = ?",
            (time.time() - 10, job_id)
        )

    worker = DurableSchedulerWorker(interval_s=1.0)
    worker._tick()  # reclaim_expired_jobs moves it to UNKNOWN_RECOVERY

    job = get_job(job_id)
    assert job["status"] == "UNKNOWN_RECOVERY"


def test_retry_transition():
    job_id = create_job("agent-01", "TEST_RETRY", {"payload_version": 1}, time.time() - 10, "idem_5")

    worker = DurableSchedulerWorker(interval_s=1.0)
    worker._tick()

    job = get_job(job_id)
    assert job["status"] == "SCHEDULED"
    assert job["attempt_count"] == 1
    assert job["next_run_at"] > time.time()  # Backoff applied


def test_max_attempts_to_dead():
    job_id = create_job("agent-01", "TEST_RETRY", {"payload_version": 1}, time.time() - 10, "idem_6", max_attempts=1)

    worker = DurableSchedulerWorker(interval_s=1.0)
    worker._tick()

    job = get_job(job_id)
    assert job["status"] == "DEAD"


def test_unknown_recovery_is_not_auto_retried():
    job_id = create_job("agent-01", "TEST_UNKNOWN_RECOVERY", {"payload_version": 1}, time.time() - 10, "idem_7")

    worker = DurableSchedulerWorker(interval_s=1.0)
    worker._tick()

    job = get_job(job_id)
    assert job["status"] == "UNKNOWN_RECOVERY"

    # Second tick must not re-process
    worker._tick()
    job = get_job(job_id)
    assert job["status"] == "UNKNOWN_RECOVERY"


def test_unknown_job_type_fail_closed():
    job_id = create_job("agent-01", "WEIRD_JOB_XYZ", {"payload_version": 1}, time.time() - 10, "idem_8")

    worker = DurableSchedulerWorker(interval_s=1.0)
    worker._tick()

    job = get_job(job_id)
    assert job["status"] == "DEAD"
    assert "Unknown job_type" in job["last_error"]


def test_payload_version_fail_closed():
    job_id = create_job("agent-01", "TEST_SUCCESS", {"payload_version": 999}, time.time() - 10, "idem_9")

    worker = DurableSchedulerWorker(interval_s=1.0)
    worker._tick()

    job = get_job(job_id)
    assert job["status"] == "DEAD"
    assert "Unsupported payload version" in job["last_error"]


def test_liveness_ping():
    worker = DurableSchedulerWorker(interval_s=1.0)
    worker._tick()

    with get_db() as conn:
        val = conn.execute("SELECT value FROM autonomy_kv WHERE key = 'scheduler_liveness_ping'").fetchone()
        assert val is not None


def test_graceful_shutdown():
    worker = DurableSchedulerWorker(interval_s=0.1)

    def run_worker():
        worker.start()

    t = threading.Thread(target=run_worker, daemon=True)
    t.start()

    time.sleep(0.5)
    worker.stop()
    t.join(timeout=3.0)
    assert not t.is_alive()


def test_only_one_worker_claims():
    # Create a slow job so two concurrent workers race to claim it.
    job_id = create_job("agent-01", "TEST_SLOW", {"payload_version": 1}, time.time() - 10, "idem_slow")

    w1 = DurableSchedulerWorker(interval_s=1.0)
    w2 = DurableSchedulerWorker(interval_s=1.0)

    def run_tick(w):
        w._tick()

    t1 = threading.Thread(target=run_tick, args=(w1,))
    t2 = threading.Thread(target=run_tick, args=(w2,))

    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # Exactly one handler execution
    assert _call_counts["slow"] == 1
    job = get_job(job_id)
    assert job["status"] == "SUCCEEDED"


def test_static_check_no_financial_logic_in_step3():
    with open("agent_core/durable_scheduler.py", "r") as f:
        content = f.read()
        assert "wallet" not in content
        assert "jupiter" not in content
        assert "execute_trade" not in content
        assert "remote_signer" not in content
