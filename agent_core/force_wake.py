"""
agent_core/force_wake.py
=========================
Phase 2G Step 7 — Force Wake Cutover

Provides a unified Force Wake API that routes intention to the correct
scheduling engine based on AUTONOMY_SCHEDULING_MODE.

- LEGACY mode: delegates to database.insert_wake_event
- DURABLE mode: emits a CYCLE_AUTONOMOUS_EXECUTION job via DurableScheduler
"""
import time
import uuid
import logging
from typing import Union

from agent_core.scheduling_mode import is_durable_mode
from database import insert_wake_event
from agent_core.scheduler_repo import create_job
from agent_core.durable_scheduler import CYCLE_JOB_TYPE

logger = logging.getLogger(__name__)


def trigger_force_wake(reason: str, source: str = "operator") -> Union[int, str]:
    """
    Trigger an immediate cycle execution.
    
    In LEGACY mode, returns the wake_event ID (int).
    In DURABLE mode, returns the scheduled job ID (str).
    
    Semantics:
    In DURABLE mode, we use a COALESCING policy. 
    There is EXACTLY ONE row in the scheduled_jobs table for the baton
    (idempotency_key = "singleton-cycle-baton").
    If it is SCHEDULED in the future, we update next_run_at to now().
    If it is RUNNING or SUCCEEDED/FAILED (in transition), we do nothing and let it 
    finish and reschedule itself. We NEVER create multiple baton rows.
    """
    clean_reason = (str(reason or "").strip() or "unspecified")[:256]
    clean_source = (str(source or "").strip() or "operator")[:64]

    if is_durable_mode():
        idem_key = "singleton-cycle-baton"
        now = time.time()
        
        from database import get_db
        job_id_found = None
        with get_db() as conn:
            # 1. Bring next_run_at to now() if it's waiting in the future
            conn.execute(
                """
                UPDATE scheduled_jobs 
                SET next_run_at = ?, updated_at = ?
                WHERE idempotency_key = ? AND status = 'SCHEDULED' AND next_run_at > ?
                """,
                (now, now, idem_key, now)
            )
            
            # 2. Get the job ID
            row = conn.execute("SELECT id FROM scheduled_jobs WHERE idempotency_key = ?", (idem_key,)).fetchone()
            if row:
                job_id_found = row["id"]
        
        if job_id_found:
            logger.info("Force wake (DURABLE) coalesced into existing cycle job: %s (reason: %s)", job_id_found, reason)
            return job_id_found
            
        # 3. If it doesn't exist, create it (bootstrap)
        job_id = create_job(
            agent_id="conway",
            job_type=CYCLE_JOB_TYPE,
            payload={"reason": clean_reason, "source": clean_source, "force_wake": True},
            next_run_at=now,
            idempotency_key=idem_key
        )
        if not job_id:
            # Race condition fallback
            with get_db() as conn:
                row = conn.execute("SELECT id FROM scheduled_jobs WHERE idempotency_key = ?", (idem_key,)).fetchone()
            job_id = row["id"] if row else "unknown"
            
        logger.info("Force wake (DURABLE) created singleton cycle job: %s (reason: %s)", job_id, clean_reason)
        return job_id
    else:
        # LEGACY mode
        event_id = insert_wake_event(clean_source, clean_reason)
        logger.info("Force wake (LEGACY) inserted wake event: %s (reason: %s)", event_id, clean_reason)
        return event_id
