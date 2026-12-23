"""
agent_core/task_engine.py
=========================
Phase 13H — Task Engine

Provides a controlled queue for tasks destined to the Agent Core.
Ensures no double execution, tracks retries, states, and errors.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from typing import Dict, Any, Optional

from database import get_db

_MAX_TASK_PAYLOAD_BYTES = 65536
_MAX_TASK_ERROR_CHARS = 1000

def ensure_task_schema():
    with get_db() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS agent_tasks_v2 (
            task_id TEXT PRIMARY KEY,
            created_at REAL NOT NULL,
            status TEXT NOT NULL, -- QUEUED, RUNNING, COMPLETED, FAILED, CANCELLED
            priority INTEGER NOT NULL DEFAULT 0,
            task_type TEXT NOT NULL,
            payload TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            result TEXT,
            error TEXT,
            completed_at REAL
        )
        """)
        # Stale-claim reclaim needs the claim timestamp (created_at is not
        # enough: an old task freshly claimed would look stale immediately).
        cols = {row[1] for row in conn.execute("PRAGMA table_info(agent_tasks_v2)").fetchall()}
        if "claimed_at" not in cols:
            conn.execute("ALTER TABLE agent_tasks_v2 ADD COLUMN claimed_at REAL")
        conn.commit()

def enqueue_task(task_type: str, payload: Dict[str, Any], priority: int = 0, max_attempts: int = 3) -> str:
    """Enqueues a new task."""
    if not isinstance(task_type, str) or not task_type.strip() or len(task_type.strip()) > 64:
        raise ValueError("task_type must be 1..64 chars")
    if not isinstance(payload, dict):
        raise ValueError("payload must be a dict")
    if not isinstance(max_attempts, int) or not (1 <= max_attempts <= 20):
        raise ValueError("max_attempts must be between 1 and 20")
    payload_json = json.dumps(payload)
    if len(payload_json.encode("utf-8")) > _MAX_TASK_PAYLOAD_BYTES:
        raise ValueError(f"payload exceeds {_MAX_TASK_PAYLOAD_BYTES} bytes")

    ensure_task_schema()
    task_id = f"task_{uuid.uuid4().hex[:12]}"
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO agent_tasks_v2 (
                task_id, created_at, status, priority, task_type, payload, attempts, max_attempts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (task_id, time.time(), "QUEUED", int(priority), task_type.strip(), payload_json, 0, max_attempts)
        )
        conn.commit()
    return task_id

STALE_RUNNING_TIMEOUT_SEC = 20 * 60  # RUNNING tasks older than this are reclaimed

def _reclaim_stale_running(cursor) -> int:
    """Requeue/FAIL tasks stuck in RUNNING past the stale timeout.

    Happens when the process dies or restarts mid-task (deploy, crash,
    OOM): without this the task is never completed nor retried and the
    customer request is lost forever. Tasks with attempts < max_attempts
    go back to QUEUED; exhausted ones are marked FAILED so they don't
    spin forever.
    """
    cutoff = time.time() - STALE_RUNNING_TIMEOUT_SEC
    # claimed_at set: normal stale path. claimed_at IS NULL: legacy rows
    # orphaned before the column existed — fall back to created_at once.
    cursor.execute(
        """
        SELECT task_id, attempts, max_attempts FROM agent_tasks_v2
        WHERE status = 'RUNNING'
          AND (
            (claimed_at IS NOT NULL AND claimed_at < ?)
            OR (claimed_at IS NULL AND created_at < ?)
          )
        """,
        (cutoff, cutoff),
    )
    reclaimed = 0
    now = time.time()
    for row in cursor.fetchall():
        new_status = "QUEUED" if row["attempts"] < row["max_attempts"] else "FAILED"
        cursor.execute(
            "UPDATE agent_tasks_v2 SET status = ?, error = ?, completed_at = ? WHERE task_id = ?",
            (new_status, "stale_running_reclaimed", now if new_status == "FAILED" else None, row["task_id"]),
        )
        reclaimed += 1
    return reclaimed

def claim_task() -> Optional[Dict[str, Any]]:
    """Claims the highest priority QUEUED task. Concurrency-safe via SQLite transaction."""
    ensure_task_schema()
    with get_db() as conn:
        # We use an EXCLUSIVE transaction lock to prevent race conditions on claim
        cursor = conn.cursor()
        cursor.execute("BEGIN EXCLUSIVE")
        try:
            # Safety net: reclaim tasks orphaned by a crash/restart first
            _reclaim_stale_running(cursor)

            cursor.execute(
                """
                SELECT * FROM agent_tasks_v2 
                WHERE status = 'QUEUED'
                ORDER BY priority DESC, created_at ASC
                LIMIT 1
                """
            )
            row = cursor.fetchone()
            if not row:
                conn.commit()
                return None
            
            task_id = row["task_id"]
            new_attempts = row["attempts"] + 1
            
            cursor.execute(
                "UPDATE agent_tasks_v2 SET status = 'RUNNING', attempts = ?, claimed_at = ? WHERE task_id = ?",
                (new_attempts, time.time(), task_id)
            )
            conn.commit()
            
            task_dict = dict(row)
            task_dict["payload"] = json.loads(task_dict["payload"])
            task_dict["status"] = "RUNNING"
            task_dict["attempts"] = new_attempts
            return task_dict
        except Exception:
            conn.rollback()
            raise

def complete_task(task_id: str, result: Dict[str, Any]) -> None:
    ensure_task_schema()
    with get_db() as conn:
        conn.execute(
            "UPDATE agent_tasks_v2 SET status = 'COMPLETED', result = ?, completed_at = ? WHERE task_id = ?",
            (json.dumps(result), time.time(), task_id)
        )
        conn.commit()

def fail_task(task_id: str, error_msg: str) -> None:
    ensure_task_schema()
    bounded_err = (str(error_msg or "").strip() or "unknown_failure")[:_MAX_TASK_ERROR_CHARS]
    with get_db() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            pass
        cursor = conn.cursor()
        cursor.execute("SELECT attempts, max_attempts FROM agent_tasks_v2 WHERE task_id = ?", (task_id,))
        row = cursor.fetchone()
        if not row:
            conn.rollback()
            return

        # If we haven't exceeded max attempts, requeue, otherwise FAIL
        if row["attempts"] < row["max_attempts"]:
            new_status = "QUEUED"
        else:
            new_status = "FAILED"

        cursor.execute(
            "UPDATE agent_tasks_v2 SET status = ?, error = ?, completed_at = ? WHERE task_id = ?",
            (new_status, bounded_err, time.time() if new_status == "FAILED" else None, task_id)
        )
        conn.commit()

def cancel_task(task_id: str) -> None:
    ensure_task_schema()
    with get_db() as conn:
        conn.execute(
            "UPDATE agent_tasks_v2 SET status = 'CANCELLED', completed_at = ? WHERE task_id = ?",
            (time.time(), task_id)
        )
        conn.commit()
