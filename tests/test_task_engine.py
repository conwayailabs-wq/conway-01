"""
tests/test_task_engine.py
=========================
Phase 13H — Unit tests for the Task Engine
"""
from __future__ import annotations

import pytest
import time
from database import get_db, init_db
from agent_core.task_engine import ensure_task_schema, enqueue_task, claim_task, complete_task, fail_task, cancel_task

def _fresh_tasks():
    init_db()
    ensure_task_schema()
    with get_db() as conn:
        conn.execute("DELETE FROM agent_tasks_v2")
        conn.commit()

def test_tch01_enqueue_and_claim():
    _fresh_tasks()
    task_id = enqueue_task("research", {"topic": "solana"})
    claimed = claim_task()
    assert claimed is not None
    assert claimed["task_id"] == task_id
    assert claimed["status"] == "RUNNING"
    assert claimed["attempts"] == 1
    assert claimed["payload"] == {"topic": "solana"}
    
    # Second claim should return None (concurrency protection mock check)
    second = claim_task()
    assert second is None

def test_tch02_priority_claim():
    _fresh_tasks()
    enqueue_task("low", {}, priority=0)
    high_id = enqueue_task("high", {}, priority=10)
    enqueue_task("mid", {}, priority=5)
    
    claimed = claim_task()
    assert claimed["task_id"] == high_id

def test_tch03_complete_task():
    _fresh_tasks()
    task_id = enqueue_task("work", {})
    claim_task()
    complete_task(task_id, {"done": True})
    
    with get_db() as conn:
        row = conn.execute("SELECT status, result FROM agent_tasks_v2 WHERE task_id = ?", (task_id,)).fetchone()
    assert row["status"] == "COMPLETED"
    assert "done" in row["result"]

def test_tch04_fail_retry_limit():
    _fresh_tasks()
    task_id = enqueue_task("fail_task", {}, max_attempts=2)
    
    # Attempt 1
    claim_task()
    fail_task(task_id, "error 1")
    with get_db() as conn:
        status1 = conn.execute("SELECT status FROM agent_tasks_v2 WHERE task_id = ?", (task_id,)).fetchone()["status"]
    assert status1 == "QUEUED"
    
    # Attempt 2
    claim_task()
    fail_task(task_id, "error 2")
    with get_db() as conn:
        status2 = conn.execute("SELECT status FROM agent_tasks_v2 WHERE task_id = ?", (task_id,)).fetchone()["status"]
    assert status2 == "FAILED"

def test_tch05_cancel_task():
    _fresh_tasks()
    task_id = enqueue_task("work", {})
    cancel_task(task_id)
    assert claim_task() is None
    with get_db() as conn:
        status = conn.execute("SELECT status FROM agent_tasks_v2 WHERE task_id = ?", (task_id,)).fetchone()["status"]
    assert status == "CANCELLED"


def test_tch06_fail_empty_error_records_fallback():
    _fresh_tasks()
    task_id = enqueue_task("fail_empty", {}, max_attempts=1)
    claim_task()
    fail_task(task_id, "")
    with get_db() as conn:
        row = conn.execute("SELECT status, error FROM agent_tasks_v2 WHERE task_id = ?", (task_id,)).fetchone()
    assert row["status"] == "FAILED"
    assert row["error"] == "unknown_failure"
