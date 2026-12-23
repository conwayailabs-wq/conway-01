import time
from typing import Optional, List, Dict, Any
from database import get_db
from agent_core.scheduler_repo import create_job

def convert_wake_event_to_job(event_id: int, agent_id: str, reason: str) -> Optional[str]:
    """
    Translates a single legacy wake_event into a scheduled_job.
    Does not delete the wake_event.
    Uses deterministic idempotency_key to avoid double conversion.
    """
    # Deterministic idempotency key specific to this bridge
    idempotency_key = f"legacy_wake_{event_id}"
    
    payload = {
        "payload_version": 1,
        "source": "wake_events",
        "original_id": event_id,
        "reason": reason
    }
    
    # We want these converted events to execute immediately
    next_run_at = time.time()
    
    # "WAKE_EVENT_MIGRATION" or "CYCLE_AUTONOMOUS_EXECUTION"?
    # For now, let's just map it to CYCLE_AUTONOMOUS_EXECUTION 
    # since wake_events basically triggered a generic cycle.
    job_id = create_job(
        agent_id=agent_id,
        job_type="CYCLE_AUTONOMOUS_EXECUTION",
        payload=payload,
        next_run_at=next_run_at,
        idempotency_key=idempotency_key,
        max_attempts=3
    )
    
    return job_id

def bridge_pending_wake_events(agent_id: str) -> int:
    """
    Finds all active wake_events for the agent and attempts to convert them.
    Since this is a bridge, it doesn't delete them; it just ensures
    that scheduled_jobs contains a corresponding entry.
    """
    converted = 0
    with get_db() as conn:
        events = conn.execute(
            "SELECT id, reason FROM wake_events WHERE agent_id = ?",
            (agent_id,)
        ).fetchall()
        
    for evt in events:
        job_id = convert_wake_event_to_job(evt["id"], agent_id, evt["reason"])
        if job_id:
            converted += 1
            
    return converted
