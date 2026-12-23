import math
import time
import uuid
from typing import Dict, Any, Optional
from database import get_db


def _safe_opt_cost(val: Optional[float]) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num < 0.0:
        return None
    return num


def record_task_cost(
    task_id: str,
    customer_id: Optional[str],
    started_at: float,
    completed_at: float,
    tool_calls: int,
    rpc_calls: int,
    tokens_usage: int,
    compute_cost_estimate: Optional[float],
    rpc_cost_estimate: Optional[float],
    infrastructure_cost_estimate: Optional[float],
) -> Dict[str, Any]:
    try:
        s_at = float(started_at) if not isinstance(started_at, bool) else 0.0
        c_at = float(completed_at) if not isinstance(completed_at, bool) else 0.0
        execution_time_ms = max(0.0, (c_at - s_at) * 1000.0) if (math.isfinite(s_at) and math.isfinite(c_at)) else 0.0
    except (TypeError, ValueError):
        s_at, c_at, execution_time_ms = 0.0, 0.0, 0.0

    compute_c = _safe_opt_cost(compute_cost_estimate)
    rpc_c = _safe_opt_cost(rpc_cost_estimate)
    infra_c = _safe_opt_cost(infrastructure_cost_estimate)

    total_cost_estimate = 0.0
    valid_costs = 0
    for c_val in (compute_c, rpc_c, infra_c):
        if c_val is not None:
            total_cost_estimate += c_val
            valid_costs += 1

    measurement_status = "unavailable"
    if valid_costs > 0:
        measurement_status = "estimated"
        # We don't have real cost tracking right now, so it's always estimated if we have some data

    if valid_costs == 0:
        total_cost_estimate = None

    cost_id = f"tc_{uuid.uuid4().hex[:12]}"

    with get_db() as conn:
        conn.execute("""
        INSERT INTO task_costs (
            id, task_id, customer_id, started_at, completed_at, execution_time_ms,
            tool_calls, rpc_calls, tokens_usage, compute_cost_estimate,
            rpc_cost_estimate, infrastructure_cost_estimate, total_cost_estimate, measurement_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            cost_id, task_id, customer_id, s_at, c_at, execution_time_ms,
            max(0, int(tool_calls or 0)) if not isinstance(tool_calls, bool) else 0,
            max(0, int(rpc_calls or 0)) if not isinstance(rpc_calls, bool) else 0,
            max(0, int(tokens_usage or 0)) if not isinstance(tokens_usage, bool) else 0,
            compute_c, rpc_c, infra_c, total_cost_estimate, measurement_status
        ))
        conn.commit()
        
        row = conn.execute("SELECT * FROM task_costs WHERE id = ?", (cost_id,)).fetchone()
        return dict(row)
