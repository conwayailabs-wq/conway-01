import json
import math
import sqlite3
import time
import uuid
from typing import Optional, Dict, Any, Tuple
from database import get_db

_MAX_JOB_PAYLOAD_BYTES = 65536
_MAX_LEASE_DURATION_S = 86400.0
_MAX_ERROR_MSG_CHARS = 1000
_MAX_JOB_ATTEMPTS = 100


def _begin_immediate(conn) -> None:
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        pass


def create_job(
    agent_id: str,
    job_type: str,
    payload: Dict[str, Any],
    next_run_at: float,
    idempotency_key: str,
    max_attempts: int = 3
) -> Optional[str]:
    """Create a new scheduled job. Returns job_id or None if idempotency_key already exists."""
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise ValueError("agent_id must be a non-empty string")
    if not isinstance(job_type, str) or not job_type.strip():
        raise ValueError("job_type must be a non-empty string")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise ValueError("idempotency_key must be a non-empty string")
    if not isinstance(payload, dict):
        raise ValueError("payload must be a dict")
    if not math.isfinite(float(next_run_at)):
        raise ValueError("next_run_at must be finite")
    if not isinstance(max_attempts, int) or not (1 <= max_attempts <= _MAX_JOB_ATTEMPTS):
        raise ValueError(f"max_attempts must be between 1 and {_MAX_JOB_ATTEMPTS}")

    payload_json = json.dumps(payload)
    if len(payload_json.encode("utf-8")) > _MAX_JOB_PAYLOAD_BYTES:
        raise ValueError(f"payload exceeds {_MAX_JOB_PAYLOAD_BYTES} bytes")

    job_id = str(uuid.uuid4())
    now = time.time()
    try:
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO scheduled_jobs (
                    id, agent_id, job_type, payload, status, next_run_at, 
                    attempt_count, max_attempts, idempotency_key, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id, agent_id.strip(), job_type.strip(), payload_json, 'SCHEDULED', float(next_run_at),
                    0, max_attempts, idempotency_key.strip(), now, now
                )
            )
            conn.commit()
            return job_id
    except Exception as exc:
        # SQLite constraint violation (idempotency key)
        if "UNIQUE constraint" in str(exc) or "scheduled_jobs.idempotency_key" in str(exc):
            return None
        raise


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM scheduled_jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None


def claim_job(worker_id: str, lease_duration_s: float = 300.0) -> Optional[Dict[str, Any]]:
    """
    Atomically claims one eligible SCHEDULED job.
    """
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("worker_id must be a non-empty string")
    if not math.isfinite(float(lease_duration_s)) or float(lease_duration_s) <= 0.0:
        raise ValueError("lease_duration_s must be a positive finite number")
    bounded_lease = min(float(lease_duration_s), _MAX_LEASE_DURATION_S)
    now = time.time()
    locked_until = now + bounded_lease
    clean_worker = worker_id.strip()

    with get_db() as conn:
        _begin_immediate(conn)
        # Find one eligible job. It must be SCHEDULED and due to run.
        row = conn.execute(
            "SELECT id FROM scheduled_jobs WHERE status = 'SCHEDULED' AND next_run_at <= ? ORDER BY next_run_at ASC LIMIT 1",
            (now,)
        ).fetchone()

        if not row:
            conn.rollback()
            return None

        job_id = row["id"]

        # Atomically update
        cur = conn.execute(
            """
            UPDATE scheduled_jobs 
            SET status = 'RUNNING', locked_until = ?, locked_by = ?, updated_at = ?, attempt_count = attempt_count + 1
            WHERE id = ? AND status = 'SCHEDULED' AND next_run_at <= ?
            """,
            (locked_until, clean_worker, now, job_id, now)
        )

        if cur.rowcount == 1:
            claimed = conn.execute("SELECT * FROM scheduled_jobs WHERE id = ?", (job_id,)).fetchone()
            conn.commit()
            return dict(claimed) if claimed else None
        conn.rollback()
    return None


def reclaim_expired_jobs() -> int:
    """
    Finds jobs that are RUNNING but their locked_until has expired.
    Transitions them to UNKNOWN_RECOVERY.
    Returns the number of jobs reclaimed.
    """
    now = time.time()
    with get_db() as conn:
        _begin_immediate(conn)
        cur = conn.execute(
            """
            UPDATE scheduled_jobs
            SET status = 'UNKNOWN_RECOVERY', last_error = 'Lease expired without explicit completion/failure.', updated_at = ?
            WHERE status = 'RUNNING' AND locked_until < ?
            """,
            (now, now)
        )
        conn.commit()
        return cur.rowcount


def complete_job(job_id: str, worker_id: str) -> bool:
    """Marks a RUNNING job as SUCCEEDED. Fails if worker_id is not the owner."""
    now = time.time()
    with get_db() as conn:
        _begin_immediate(conn)
        cur = conn.execute(
            """
            UPDATE scheduled_jobs
            SET status = 'SUCCEEDED', updated_at = ?, locked_until = NULL, locked_by = NULL
            WHERE id = ? AND status = 'RUNNING' AND locked_by = ?
            """,
            (now, job_id, worker_id)
        )
        conn.commit()
        return cur.rowcount == 1


def fail_job(job_id: str, worker_id: str, error_msg: str, backoff_s: float = 60.0) -> bool:
    """
    Marks a RUNNING job as FAILED. If attempts < max_attempts, it returns to SCHEDULED with backoff.
    Otherwise, it becomes DEAD. Fails if worker_id is not the owner.
    """
    if not math.isfinite(float(backoff_s)) or float(backoff_s) < 0.0:
        raise ValueError("backoff_s must be non-negative and finite")
    bounded_backoff = min(float(backoff_s), _MAX_LEASE_DURATION_S)
    bounded_err = str(error_msg or "")[:_MAX_ERROR_MSG_CHARS]
    now = time.time()

    with get_db() as conn:
        _begin_immediate(conn)
        job = conn.execute("SELECT attempt_count, max_attempts FROM scheduled_jobs WHERE id = ? AND locked_by = ?", (job_id, worker_id)).fetchone()
        if not job:
            conn.rollback()
            return False

        if job["attempt_count"] >= job["max_attempts"]:
            # Max attempts reached -> DEAD
            cur = conn.execute(
                """
                UPDATE scheduled_jobs
                SET status = 'DEAD', last_error = ?, updated_at = ?, locked_until = NULL, locked_by = NULL
                WHERE id = ? AND status = 'RUNNING' AND locked_by = ?
                """,
                (bounded_err, now, job_id, worker_id)
            )
        else:
            # Retry -> SCHEDULED
            cur = conn.execute(
                """
                UPDATE scheduled_jobs
                SET status = 'SCHEDULED', last_error = ?, next_run_at = ?, updated_at = ?, locked_until = NULL, locked_by = NULL
                WHERE id = ? AND status = 'RUNNING' AND locked_by = ?
                """,
                (bounded_err, now + bounded_backoff, now, job_id, worker_id)
            )
        conn.commit()
        return cur.rowcount == 1

def renew_job_lease(job_id: str, worker_id: str, extra_lease_s: float = 300.0) -> bool:
    """Renews the lease of a RUNNING job if the worker is the owner."""
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("worker_id must be a non-empty string")
    if not math.isfinite(float(extra_lease_s)) or float(extra_lease_s) <= 0.0:
        raise ValueError("extra_lease_s must be positive and finite")
    now = time.time()
    locked_until = now + min(float(extra_lease_s), _MAX_LEASE_DURATION_S)
    with get_db() as conn:
        _begin_immediate(conn)
        cur = conn.execute(
            """
            UPDATE scheduled_jobs
            SET locked_until = ?, updated_at = ?
            WHERE id = ? AND status = 'RUNNING' AND locked_by = ?
            """,
            (locked_until, now, job_id, worker_id.strip())
        )
        conn.commit()
        return cur.rowcount == 1


def mark_unknown_recovery(job_id: str, reason: str) -> bool:
    """Explicitly mark a RUNNING job as UNKNOWN_RECOVERY."""
    now = time.time()
    with get_db() as conn:
        cur = conn.execute(
            """
            UPDATE scheduled_jobs
            SET status = 'UNKNOWN_RECOVERY', last_error = ?, updated_at = ?, locked_until = NULL, locked_by = NULL
            WHERE id = ? AND status = 'RUNNING'
            """,
            (reason, now, job_id)
        )
        return cur.rowcount == 1


def requeue_job(job_id: str) -> bool:
    """
    Manually requeue a DEAD or UNKNOWN_RECOVERY job back to SCHEDULED.
    This is an explicit administrative action.
    """
    now = time.time()
    with get_db() as conn:
        cur = conn.execute(
            """
            UPDATE scheduled_jobs
            SET status = 'SCHEDULED', next_run_at = ?, updated_at = ?, attempt_count = 0, last_error = NULL
            WHERE id = ? AND status IN ('DEAD', 'UNKNOWN_RECOVERY')
            """,
            (now, now, job_id),   # Block 3: the bindings were missing (ProgrammingError on every requeue)
        )
        return cur.rowcount == 1


def complete_and_schedule_next(job_id: str, worker_id: str, owner_id: str, generation: int, next_run_at: float) -> bool:
    """
    Atomically completes the current execution and reschedules the job for the next interval.
    Ensures that the calling worker holds the scheduling authority lease and the correct generation.
    """
    now = time.time()
    with get_db() as conn:
        # Atomic transition: we update the job to SCHEDULED with the new next_run_at
        # only if the worker is the current locked_by, AND the scheduling_authority
        # still matches owner_id, generation, and has a valid lease.
        cur = conn.execute(
            """
            UPDATE scheduled_jobs
            SET status = 'SCHEDULED', next_run_at = ?, attempt_count = 0, last_error = NULL, 
                locked_by = NULL, locked_until = NULL, updated_at = ?
            WHERE id = ? AND status = 'RUNNING' AND locked_by = ?
              AND EXISTS (
                  SELECT 1 FROM scheduling_authority 
                  WHERE id = 1 AND owner_id = ? AND generation = ? AND lease_until >= ?
              )
            """,
            (next_run_at, now, job_id, worker_id, owner_id, generation, now)
        )
        return cur.rowcount == 1
