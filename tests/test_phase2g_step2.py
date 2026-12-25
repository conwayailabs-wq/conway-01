import pytest
import time
import os

os.environ["TEST_ENV"] = "true"

from database import init_db, get_db
from agent_core.scheduler_repo import create_job, claim_job, get_job
from agent_core.scheduler_handlers import execute_job, register_handler, JobResultStatus
from agent_core.wake_bridge import convert_wake_event_to_job, bridge_pending_wake_events

_DB = "test_step2.db"

@pytest.fixture(autouse=True)
def setup_teardown():
    os.environ["CONWAY_DB_PATH"] = _DB
    if os.path.exists(_DB):
        try:
            os.remove(_DB)
        except:
            pass
            
    init_db()
    with get_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS wake_events (id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT, reason TEXT, timestamp REAL)")
        
    yield
    
    os.environ.pop("CONWAY_DB_PATH", None)
    if os.path.exists(_DB):
        try:
            os.remove(_DB)
        except:
            pass


def test_future_job_cannot_be_claimed():
    # Future job (+100s)
    job_id = create_job("agent-01", "DUMMY", {}, time.time() + 100, "idem_future")
    
    claimed = claim_job("worker_1")
    assert claimed is None
    
    job = get_job(job_id)
    assert job["status"] == "SCHEDULED"


def test_due_job_can_be_claimed():
    # Past job (-10s)
    job_id = create_job("agent-01", "DUMMY", {}, time.time() - 10, "idem_past")
    
    claimed = claim_job("worker_1")
    assert claimed is not None
    assert claimed["id"] == job_id
    assert claimed["status"] == "RUNNING"


def test_handler_registry_unknown():
    res = execute_job("UNKNOWN_TYPE_XYZ", {"payload_version": 1})
    assert res.status == JobResultStatus.TERMINAL_FAILURE
    assert "Unknown job_type" in res.message


def test_payload_version_mismatch():
    res = execute_job("CYCLE_AUTONOMOUS_EXECUTION", {"payload_version": 999})
    assert res.status == JobResultStatus.TERMINAL_FAILURE
    assert "Unsupported payload version" in res.message


def test_handler_success():
    res = execute_job("CYCLE_AUTONOMOUS_EXECUTION", {"payload_version": 1})
    assert res.status == JobResultStatus.SUCCESS


def test_wake_event_bridge_idempotency():
    # Insert dummy event
    with get_db() as conn:
        conn.execute("INSERT INTO wake_events (agent_id, reason, timestamp) VALUES (?, ?, ?)", ("agent-01", "TEST", time.time()))
        event_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        
    # Convert first time
    job_1 = convert_wake_event_to_job(event_id, "agent-01", "TEST")
    assert job_1 is not None
    
    # Convert second time -> should be None
    job_2 = convert_wake_event_to_job(event_id, "agent-01", "TEST")
    assert job_2 is None
    
    # Bridge multiple
    converted = bridge_pending_wake_events("agent-01")
    assert converted == 0 # Already converted


def test_wake_event_bridge_batch():
    # Insert 3 events
    with get_db() as conn:
        for i in range(3):
            conn.execute("INSERT INTO wake_events (agent_id, reason, timestamp) VALUES (?, ?, ?)", ("agent-batch", "BATCH", time.time()))
            
    converted = bridge_pending_wake_events("agent-batch")
    assert converted == 3
    
    # Run again
    converted_2 = bridge_pending_wake_events("agent-batch")
    assert converted_2 == 0


def test_handler_exception_to_retryable():
    # Create dynamic failing handler just for this test
    @register_handler("THROW_ERROR")
    def thrower(payload):
        raise ValueError("Simulated network drop")
        
    res = execute_job("THROW_ERROR", {"payload_version": 1})
    assert res.status == JobResultStatus.RETRYABLE_FAILURE
    assert "Simulated network drop" in res.message


def test_static_check_no_financial_logic_in_step2():
    with open("agent_core/scheduler_handlers.py", "r") as f:
        content = f.read()
        assert "wallet" not in content
        assert "jupiter" not in content
        assert "execute_trade" not in content
        assert "remote_signer" not in content

    with open("agent_core/wake_bridge.py", "r") as f:
        content = f.read()
        assert "wallet" not in content
        assert "jupiter" not in content
        assert "remote_signer" not in content
