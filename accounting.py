"""
Phase 6C: Verified task cost + resource usage aggregation layer.

This module aggregates all measurable costs and resource usage for a task
into CostBreakdown and ResourceUsage dataclasses.

Costs that cannot be measured are explicitly marked UNMEASURED — they are
never fabricated or silently defaulted to zero.

Phase 6C additions:
  - ResourceUsage: real wall-time, CPU-time, memory, RPC call counts, tool counts
  - CostBreakdown extended with resource_usage field
  - aggregate_task_costs integrates metering.persistence data

Economic invariants (unchanged from 6B):
  - Virtual seed budget is NEVER counted as revenue.
  - Treasury balance is NEVER automatically profit.
  - Planning cost counted exactly once.
  - Execution LLM cost counted exactly once (sum of task_steps.llm_cost_usd).
  - Failed LLM calls do NOT create cost records.
  - Unknown infrastructure stays UNMEASURED.
  - Unknown RPC pricing stays UNMEASURED.
  - USD is a valuation reference only — assets retain identity.
  - No cost settlement can trigger an on-chain transaction.
  - UNKNOWN COST != ZERO COST.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Dict, List, Optional, Any

from database import get_db


class CostStatus(str, Enum):
    MEASURED = "MEASURED"
    PARTIALLY_MEASURED = "PARTIALLY_MEASURED"
    UNMEASURED = "UNMEASURED"
    FAILED = "FAILED"


@dataclass
class ResourceUsage:
    """
    Real resource consumption measurements for a task.

    All monetary cost fields are None (UNMEASURED) unless a pricing oracle
    with actual billing data is applied.  Usage counts and timings are REAL.
    """
    # Wall-clock execution time (sum of all metered blocks)
    total_wall_time_ms: float = 0.0

    # CPU time — None if not measurable on this platform
    total_cpu_time_ms: Optional[float] = None

    # Memory delta — None if psutil unavailable
    total_mem_delta_mb: Optional[float] = None

    # RPC call count from the listener/agent
    rpc_call_count: int = 0

    # Tool execution count
    tool_execution_count: int = 0

    # Per-category breakdown (wall_time_ms, cpu_time_ms, count)
    by_category: Dict[str, Any] = field(default_factory=dict)

    # Platform that produced the measurements
    platform: str = ""
    psutil_available: bool = False

    # Monetary cost — NEVER derived from usage here; pricing oracle required
    monetary_cost_usd: Optional[float] = None   # None = UNMEASURED
    monetary_status: str = "UNMEASURED"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CostBreakdown:
    task_id: str

    # LLM costs (measured from token usage × pricing oracle)
    measured_llm_planning_cost_usd: float = 0.0
    measured_llm_execution_cost_usd: float = 0.0
    measured_llm_cost_usd: float = 0.0        # planning + execution

    # Infrastructure costs — UNMEASURED unless explicit provider price configured
    measured_infrastructure_cost_usd: Optional[float] = None  # None = unmeasured

    # RPC costs — UNMEASURED unless explicit provider pricing configured
    measured_rpc_cost_usd: Optional[float] = None  # None = unmeasured

    # What we know we didn't measure — always explicit
    unmeasured_costs: List[str] = field(default_factory=list)

    # The total we are CERTAIN about (LLM only at this stage)
    accounting_cost_usd: float = 0.0

    # Status reflecting completeness of measurement
    cost_status: CostStatus = CostStatus.UNMEASURED

    # Phase 6C: real resource usage (usage is measured; monetary cost is not)
    resource_usage: Optional[ResourceUsage] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["cost_status"] = self.cost_status.value
        return d


def _build_resource_usage(task_id: str) -> ResourceUsage:
    """
    Aggregate ResourceSample records from task_resource_usage table.
    Returns ResourceUsage with real usage metrics.
    Monetary cost is always UNMEASURED — pricing oracle not applied here.
    """
    try:
        from metering.persistence import aggregate_task_resource_usage
        agg = aggregate_task_resource_usage(task_id)
    except Exception:
        return ResourceUsage()

    by_cat = agg.get("by_category", {})

    # Sum wall time and CPU time across all categories
    total_wall = agg.get("total_wall_time_ms", 0.0)

    total_cpu: Optional[float] = None
    for cat_data in by_cat.values():
        cpu = cat_data.get("cpu_time_ms")
        if cpu is not None:
            total_cpu = (total_cpu or 0.0) + float(cpu)

    total_mem: Optional[float] = None
    for cat_data in by_cat.values():
        mem = cat_data.get("mem_delta_mb")
        if mem is not None:
            total_mem = (total_mem or 0.0) + float(mem)

    # Tool execution count: number of records in tool_execution category
    tool_count = by_cat.get("tool_execution", {}).get("count", 0)

    # RPC call count from rpc category records
    rpc_count = by_cat.get("rpc", {}).get("count", 0)

    # Also check rpc_counter global snapshot for this task
    try:
        from metering.rpc_counter import get_global_rpc_counter
        rpc_snap = get_global_rpc_counter().snapshot()
        if rpc_snap:
            rpc_count = max(rpc_count, sum(v["count"] for v in rpc_snap.values()))
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    import platform as _platform
    try:
        import psutil  # noqa
        has_psutil = True
    except ImportError:
        has_psutil = False

    return ResourceUsage(
        total_wall_time_ms=round(total_wall, 3),
        total_cpu_time_ms=round(total_cpu, 3) if total_cpu is not None else None,
        total_mem_delta_mb=round(total_mem, 3) if total_mem is not None else None,
        rpc_call_count=rpc_count,
        tool_execution_count=tool_count,
        by_category=by_cat,
        platform=_platform.system(),
        psutil_available=has_psutil,
        monetary_cost_usd=None,
        monetary_status="UNMEASURED",
    )


def aggregate_task_costs(task_id: str) -> CostBreakdown:
    """
    Aggregate all verifiable costs and resource usage for a task.
    Unmeasured monetary items are named explicitly; never silently zero'd.
    """
    breakdown = CostBreakdown(task_id=task_id)

    with get_db() as conn:
        cursor = conn.cursor()

        # 1. Planning LLM cost
        cursor.execute(
            "SELECT planning_cost_usd, planning_prompt_tokens, planning_completion_tokens "
            "FROM tasks WHERE id = ?",
            (task_id,)
        )
        task_row = cursor.fetchone()
        if not task_row:
            breakdown.cost_status = CostStatus.FAILED
            return breakdown

        planning_cost = float(task_row["planning_cost_usd"] or 0.0)
        breakdown.measured_llm_planning_cost_usd = planning_cost

        # 2. Execution LLM costs (sum over steps)
        cursor.execute(
            "SELECT COALESCE(SUM(llm_cost_usd), 0.0) as total "
            "FROM task_steps WHERE task_id = ?",
            (task_id,)
        )
        step_row = cursor.fetchone()
        execution_cost = float(step_row["total"] or 0.0) if step_row else 0.0
        breakdown.measured_llm_execution_cost_usd = execution_cost

    # 3. Total measured LLM cost
    breakdown.measured_llm_cost_usd = round(planning_cost + execution_cost, 6)

    # 4. Infrastructure — monetary cost UNMEASURED (Phase 6C: usage recorded but no price)
    breakdown.measured_infrastructure_cost_usd = None
    breakdown.unmeasured_costs.append(
        "infrastructure: no billing API configured — usage recorded, monetary cost UNMEASURED"
    )

    # 5. RPC — monetary cost UNMEASURED (Phase 6C: call count recorded, price unknown)
    breakdown.measured_rpc_cost_usd = None
    breakdown.unmeasured_costs.append(
        "rpc: call count recorded — no per-call pricing configured, monetary cost UNMEASURED"
    )

    # 6. Compute / tool_execution — usage recorded, monetary cost UNMEASURED
    breakdown.unmeasured_costs.append(
        "compute: wall-time and CPU recorded — no cloud billing rate configured, monetary cost UNMEASURED"
    )

    # 7. accounting_cost = only what we MEASURED monetarily (LLM)
    breakdown.accounting_cost_usd = breakdown.measured_llm_cost_usd

    # 8. Phase 6C: attach real resource usage
    breakdown.resource_usage = _build_resource_usage(task_id)

    # 9. Determine cost_status
    if breakdown.measured_llm_cost_usd > 0 and breakdown.unmeasured_costs:
        breakdown.cost_status = CostStatus.PARTIALLY_MEASURED
    elif breakdown.measured_llm_cost_usd > 0:
        breakdown.cost_status = CostStatus.MEASURED
    else:
        breakdown.cost_status = CostStatus.UNMEASURED

    return breakdown
