"""Phase R1 — logical replication endpoints (operator-gated).

Children are logical agents in the same DB/process: no sandbox, no shell,
no autonomous signer. Spawn/fund/prune require the operator token; funding
enters the standard human approval queue; everything is hash-chain audited.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Any, Dict, Optional

from agents_store import DEFAULT_AGENT_ID
from models import FundChildRequest, PruneChildRequest, SpawnChildRequest
from replication import (
    fund_child,
    get_child,
    health_check_child,
    lineage_summary,
    list_child_events,
    list_children,
    prune_child,
    spawn_child,
)
from security.auth import require_operator

router = APIRouter(prefix="/api/replication", tags=["replication"])


def _validate_child_id(child_id: str) -> str:
    clean = (child_id or "").strip()
    if not clean or len(clean) > 64:
        raise HTTPException(status_code=400, detail="Invalid child_id")
    return clean


@router.post("/children")
def api_spawn_child(
    req: SpawnChildRequest, _auth: None = Depends(require_operator)
) -> Dict[str, Any]:
    """Spawn a logical child agent (inherits budgets × multiplier)."""
    try:
        child = spawn_child(
            name=req.name,
            genesis_prompt=req.genesis_prompt,
            parent_id=req.parent_id,
            budget_multiplier=req.budget_multiplier,
            initial_usd=req.initial_usd,
            enforce_business_gate=req.enforce_business_gate,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "status": "SPAWNED",
        "message": "Child created (logical replication). Funding requires human approval.",
        "child": child,
    }


@router.get("/children")
def api_list_children(
    parent_id: Optional[str] = Query(None, min_length=1, max_length=64),
    only_active: bool = True,
) -> Dict[str, Any]:
    pid = parent_id or DEFAULT_AGENT_ID
    children = list_children(parent_id=pid, only_active=only_active)
    return {
        "parent_id": pid,
        "count": len(children),
        "children": children,
        "lineage": lineage_summary(pid),
    }


@router.get("/children/{child_id}")
def api_get_child(child_id: str) -> Dict[str, Any]:
    cid = _validate_child_id(child_id)
    child = get_child(cid)
    if not child:
        raise HTTPException(status_code=404, detail="Child not found.")
    return {"child": child, "events": list_child_events(cid, limit=20)}


@router.post("/children/{child_id}/fund")
def api_fund_child(
    child_id: str,
    req: FundChildRequest,
    _auth: None = Depends(require_operator),
) -> Dict[str, Any]:
    """Stage parent→child funding. Parent is resolved from the child row so a
    request can never fund across lineages."""
    cid = _validate_child_id(child_id)
    child = get_child(cid)
    if not child:
        raise HTTPException(status_code=404, detail="Child not found.")
    try:
        tx = fund_child(
            parent_id=child["parent_id"], child_id=cid, amount=req.amount
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "status": "AWAITING_HUMAN_APPROVAL",
        "child_id": cid,
        "transaction": {
            "id": tx.get("id"),
            "amount": tx.get("amount"),
            "recipient": tx.get("recipient"),
            "tx_type": tx.get("tx_type"),
        },
    }


@router.post("/children/{child_id}/health", dependencies=[Depends(require_operator)])
def api_health_child(child_id: str) -> Dict[str, Any]:
    cid = _validate_child_id(child_id)
    try:
        return health_check_child(cid)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/children/{child_id}/prune")
def api_prune_child(
    child_id: str,
    req: PruneChildRequest,
    _auth: None = Depends(require_operator),
) -> Dict[str, Any]:
    cid = _validate_child_id(child_id)
    try:
        return prune_child(cid, reason=req.reason)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/children/{child_id}/events")
def api_child_events(child_id: str, limit: int = Query(50, ge=1, le=500)) -> Dict[str, Any]:
    cid = _validate_child_id(child_id)
    return {"child_id": cid, "events": list_child_events(cid, limit=limit)}


@router.get("/lineage")
def api_lineage(parent_id: Optional[str] = Query(None, min_length=1, max_length=64)) -> Dict[str, Any]:
    return lineage_summary(parent_id or DEFAULT_AGENT_ID)