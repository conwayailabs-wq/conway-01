"""Phase R2B — company-governance routes for the autonomous agent.

Exposes the business brain (economic_core/business.py): health snapshot,
lineage + thresholds, branch remittance, and survival cost optimization.
All mutating endpoints are operator-gated; reads are safe.
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from economic_core.business import (
    business_summary,
    child_pays_parent,
    evaluate_business_health,
    optimize_costs,
    should_create_child,
    should_prune_child,
)
from models import RemitChildRequest
from agents_store import DEFAULT_AGENT_ID
from security.auth import require_operator

router = APIRouter(prefix="/api/business", tags=["business"])


@router.get("/health")
def api_business_health(agent_id: Optional[str] = Query(None, min_length=1, max_length=64)) -> Dict[str, Any]:
    """Company health: mode (SURVIVAL/NORMAL/GROWTH), runway, profit, reserve."""
    return evaluate_business_health(agent_id or DEFAULT_AGENT_ID)


@router.get("/summary")
def api_business_summary(agent_id: Optional[str] = Query(None, min_length=1, max_length=64)) -> Dict[str, Any]:
    """Company dashboard: health + lineage counts + active policy thresholds."""
    return business_summary(agent_id or DEFAULT_AGENT_ID)


@router.get("/decisions/spawn")
def api_should_spawn(parent_id: Optional[str] = Query(None, min_length=1, max_length=64)) -> Dict[str, Any]:
    """Advisory decision: can (and should) the company open a new branch now?"""
    return should_create_child(parent_id or DEFAULT_AGENT_ID)


@router.get("/decisions/prune/{child_id}")
def api_should_prune(child_id: str) -> Dict[str, Any]:
    """Advisory decision: is this branch a liability worth pruning?"""
    if not child_id or len(child_id) > 64:
        raise HTTPException(status_code=400, detail="Invalid child_id")
    try:
        return should_prune_child(child_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/children/{child_id}/remit")
def api_child_remit(
    child_id: str,
    req: RemitChildRequest,
    _auth: None = Depends(require_operator),
) -> Dict[str, Any]:
    """Branch remits profit to the parent company (90/10 default split)."""
    if not child_id or len(child_id) > 64:
        raise HTTPException(status_code=400, detail="Invalid child_id")
    try:
        return child_pays_parent(child_id, req.amount, note=req.note)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/optimize-costs")
def api_optimize_costs(
    agent_id: Optional[str] = Query(None, min_length=1, max_length=64),
    _auth: None = Depends(require_operator),
) -> Dict[str, Any]:
    """SURVIVAL-mode: halve operating budgets (idempotent, audited)."""
    return optimize_costs(agent_id or DEFAULT_AGENT_ID)