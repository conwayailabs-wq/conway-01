"""
Phase 6C: Persistence layer for ResourceSample records.

Stores raw resource usage in task_resource_usage table.
Monetary cost is never fabricated; it is always NULL in this table.
Billing must come from an external pricing oracle in a future phase.

Safety: read-write to local SQLite only.  No signing.  No broadcasting.
"""
from __future__ import annotations

import json
import math
import time
import uuid
from typing import Any, Dict, List, Optional

from database import get_db, init_db
from metering.resource_meter import ResourceSample


def _ensure_schema():
    """Idempotent: create task_resource_usage table if not present."""
    with get_db() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS task_resource_usage (
            id              TEXT PRIMARY KEY,
            task_id         TEXT,
            step_id         TEXT,
            label           TEXT,
            category        TEXT NOT NULL,
            wall_time_ms    REAL,
            cpu_time_ms     REAL,
            mem_start_mb    REAL,
            mem_end_mb      REAL,
            mem_delta_mb    REAL,
            platform        TEXT,
            psutil_available INTEGER DEFAULT 0,
            monetary_cost_usd REAL,       -- NULL = UNMEASURED (never 0 for unknown)
            monetary_status TEXT DEFAULT 'UNMEASURED',
            extra_json      TEXT,
            recorded_at     REAL NOT NULL,
            FOREIGN KEY (task_id) REFERENCES tasks(id)
        );
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_resusage_task ON task_resource_usage(task_id)"
        )
        conn.commit()


def record_step_usage(
    sample: ResourceSample,
    extra: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Persist a ResourceSample to task_resource_usage.
    Returns the generated record id.
    monetary_cost_usd is stored as NULL if UNMEASURED (never coerced to 0).
    """
    _ensure_schema()
    record_id = f"ru_{uuid.uuid4().hex[:12]}"
    monetary_usd = sample.monetary_cost_usd  # may be None

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO task_resource_usage (
                id, task_id, step_id, label, category,
                wall_time_ms, cpu_time_ms, mem_start_mb, mem_end_mb, mem_delta_mb,
                platform, psutil_available,
                monetary_cost_usd, monetary_status,
                extra_json, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_id,
                sample.task_id,
                sample.step_id,
                sample.label,
                sample.category,
                sample.wall_time_ms,
                sample.cpu_time_ms,
                sample.mem_start_mb,
                sample.mem_end_mb,
                sample.mem_delta_mb,
                sample.platform,
                1 if sample.psutil_available else 0,
                monetary_usd,        # NULL if unmeasured
                sample.monetary_status,
                json.dumps(extra) if extra else None,
                time.time(),
            ),
        )
        conn.commit()
    return record_id


def load_task_usage(task_id: str) -> List[Dict[str, Any]]:
    """Return all resource usage records for a task."""
    _ensure_schema()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM task_resource_usage WHERE task_id = ? ORDER BY recorded_at ASC",
            (task_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def _finite_float(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def aggregate_task_resource_usage(task_id: str) -> Dict[str, Any]:
    """
    Summarize resource usage across all steps for a task.
    Returns totals by category.  Monetary costs remain NULL/UNMEASURED.
    """
    records = load_task_usage(task_id)
    totals: Dict[str, Dict[str, Any]] = {}
    total_wall = 0.0
    for r in records:
        cat = r.get("category", "other")
        if cat not in totals:
            totals[cat] = {
                "wall_time_ms": 0.0,
                "cpu_time_ms": None,
                "mem_delta_mb": None,
                "count": 0,
                "monetary_cost_usd": None,
                "monetary_status": "UNMEASURED",
            }
        t = totals[cat]
        t["count"] += 1
        wall_v = max(0.0, _finite_float(r.get("wall_time_ms"), 0.0))
        t["wall_time_ms"] += wall_v
        total_wall += wall_v

        cpu = r.get("cpu_time_ms")
        if cpu is not None and not isinstance(cpu, bool):
            cpu_v = _finite_float(cpu, None)
            if cpu_v is not None:
                t["cpu_time_ms"] = (t["cpu_time_ms"] or 0.0) + max(0.0, cpu_v)

        mem = r.get("mem_delta_mb")
        if mem is not None and not isinstance(mem, bool):
            mem_v = _finite_float(mem, None)
            if mem_v is not None:
                t["mem_delta_mb"] = (t["mem_delta_mb"] or 0.0) + mem_v

    return {
        "task_id": task_id,
        "record_count": len(records),
        "by_category": totals,
        "total_wall_time_ms": total_wall,
        "monetary_cost_usd": None,      # UNMEASURED — requires pricing oracle
        "monetary_status": "UNMEASURED",
    }
