"""Phase M2.5-B — Trading proposal human-approval queue (STAGE-ONLY).

The engine NEVER moves money: it stages `trade_proposals` rows (status
PENDING_APPROVAL). These routes give the human operator:

  - visibility (GET  /api/trading/proposals)  — read-only, dashboard-ready;
  - explicit accept/reject of a staged proposal (POST .../approve | /reject) —
    operator-gated, mirroring /api/approve-tx.

Accepting (READY) only authorizes the staged INTENT; the actual on-chain swap
remains a separate, future, human-gated executor step (fail-closed by design).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from security.auth import require_operator
from economic_core.trading_engine import (
    approve_proposal,
    list_proposals,
    reject_proposal,
)

router = APIRouter(prefix="/api/trading", tags=["trading"])


@router.get("/proposals")
def proposals(status: str = Query(None, pattern="^(PENDING_APPROVAL|READY|REJECTED)$")):
    """List staged trade proposals (optionally filtered by status)."""
    items = list_proposals(status=status or None)
    return {"proposals": items, "count": len(items)}


@router.post("/proposals/{proposal_id}/approve")
def approve(proposal_id: str, _auth: None = Depends(require_operator)):
    """Human approval: PENDING_APPROVAL -> READY (STAGE-ONLY, no funds move)."""
    if not proposal_id or len(proposal_id) > 64:
        raise HTTPException(status_code=400, detail="Invalid proposal_id")
    try:
        updated = approve_proposal(proposal_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "APPROVED", "proposal": updated}


@router.post("/proposals/{proposal_id}/reject")
def reject(proposal_id: str, _auth: None = Depends(require_operator)):
    """Human rejection: PENDING_APPROVAL -> REJECTED (no funds ever move)."""
    if not proposal_id or len(proposal_id) > 64:
        raise HTTPException(status_code=400, detail="Invalid proposal_id")
    try:
        updated = reject_proposal(proposal_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "REJECTED", "proposal": updated}