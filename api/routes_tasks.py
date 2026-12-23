import math
import time
from typing import Dict, Any
from fastapi import APIRouter, HTTPException, Depends
from models import TaskCreateRequest
from security.auth import require_operator
from database import get_agent_state, update_agent_state, get_db, log_audit
from agent import conway_agent

router = APIRouter(prefix="/api")

@router.post("/tasks")
def create_and_run_task(req: TaskCreateRequest, _auth: None = Depends(require_operator)):
    if not str(req.title or "").strip():
        raise HTTPException(status_code=400, detail="Task title is required.")
    if req.client_fee_usd is not None and (not math.isfinite(float(req.client_fee_usd)) or float(req.client_fee_usd) < 0):
        raise HTTPException(status_code=400, detail="client_fee_usd must be finite and non-negative.")
    state = get_agent_state()
    if state.get("is_paused") or state.get("status") in ["PAUSED", "KILLED"]:
        raise HTTPException(status_code=400, detail="Agent is paused or deactivated. Resume the agent to submit tasks.")
        
    result = conway_agent.run_entire_task(
        req.title,
        client_fee_usd=req.client_fee_usd,
        is_simulated=bool(getattr(req, "is_simulated", False)),
    )
    return result

@router.get("/tasks")
def list_tasks():
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM tasks ORDER BY created_at DESC LIMIT 20")
        tasks = [dict(t) for t in cursor.fetchall()]
        
        for task in tasks:
            cursor.execute("SELECT * FROM task_steps WHERE task_id = ? ORDER BY step_order ASC", (task["id"],))
            task["steps"] = [dict(s) for s in cursor.fetchall()]
            
        return tasks

def resume_task_after_approval_impl() -> Dict[str, Any]:
    """Internal implementation — no FastAPI Depends (A7 fix)."""
    state = get_agent_state()
    if state.get("is_killed"):
        return {"resumed": False, "message": "Agent deactivated."}

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT DISTINCT t.id FROM tasks t
            JOIN task_steps ts ON ts.task_id = t.id
            WHERE t.status = 'IN_PROGRESS' AND ts.status = 'PENDING'
            ORDER BY t.created_at DESC LIMIT 1
        """)
        row = cursor.fetchone()

    if not row:
        return {"resumed": False, "message": "No task with pending steps found."}

    task_id = row["id"]
    results = []
    for _ in range(10):
        res = conway_agent.execute_next_step(task_id)
        results.append(res)
        if res.get("status") in ["PAUSED", "FAILED", "AWAITING_APPROVAL", "COMPLETED"]:
            break

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE tasks
            SET status = 'COMPLETED', completed_at = ?
            WHERE id = ?
              AND NOT EXISTS (
                  SELECT 1 FROM task_steps
                  WHERE task_id = ?
                    AND status IN ('PENDING', 'AWAITING_APPROVAL', 'FAILED')
              )
        """, (time.time(), task_id, task_id))
        conn.commit()

    log_audit("TASK_AUTO_RESUMED", "INFO", f"Task {task_id} auto-resumed after approval. {len(results)} step(s) executed.")
    return {"resumed": True, "task_id": task_id, "results": results}


@router.post("/resume-task")
def resume_task_after_approval(_auth: None = Depends(require_operator)):
    """FastAPI endpoint wrapper — delegates to internal implementation (A7 fix)."""
    return resume_task_after_approval_impl()
