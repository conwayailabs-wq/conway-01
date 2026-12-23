"""Phase R2C — Conway Compute Credits routes (devnet-sim fuel).

Renamed from the TS automaton's credits/x402 surface: USDC → credits topups,
windowed spend rationing, survival tiers, and funding-strategy reminders.
Mutating endpoints are operator-gated; reads are safe.
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from agents_store import DEFAULT_AGENT_ID
from economic_core.credits import (
    bootstrap_topup,
    can_run_inference,
    check_resources,
    credits_summary,
    execute_funding_strategies,
    record_credit_spend,
    topup_credits,
    topup_for_shortfall,
)
from models import SpendCreditsRequest, TopupCreditsRequest
from security.auth import require_operator

router = APIRouter(prefix="/api/credits", tags=["credits"])


@router.get("/status")
def api_credits_status(agent_id: Optional[str] = Query(None, min_length=1, max_length=64)) -> Dict[str, Any]:
    return check_resources(agent_id or DEFAULT_AGENT_ID)


@router.get("/summary")
def api_credits_summary(agent_id: Optional[str] = Query(None, min_length=1, max_length=64)) -> Dict[str, Any]:
    return credits_summary(agent_id or DEFAULT_AGENT_ID)


@router.post("/topup")
def api_credits_topup(
    req: TopupCreditsRequest,
    _auth: None = Depends(require_operator),
) -> Dict[str, Any]:
    try:
        return topup_credits(req.agent_id or DEFAULT_AGENT_ID, req.amount_usd)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/topup/shortfall")
def api_credits_topup_shortfall(
    req: SpendCreditsRequest,
    _auth: None = Depends(require_operator),
) -> Dict[str, Any]:
    """Auto-topup: smallest tier covering the requested credits shortfall."""
    try:
        return topup_for_shortfall(req.agent_id or DEFAULT_AGENT_ID, req.amount_cents)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/bootstrap")
def api_credits_bootstrap(
    agent_id: Optional[str] = Query(None, min_length=1, max_length=64),
    _auth: None = Depends(require_operator),
) -> Dict[str, Any]:
    return bootstrap_topup(agent_id or DEFAULT_AGENT_ID)


@router.post("/spend")
def api_credits_spend(
    req: SpendCreditsRequest,
    _auth: None = Depends(require_operator),
) -> Dict[str, Any]:
    try:
        return record_credit_spend(
            req.agent_id or DEFAULT_AGENT_ID, req.amount_cents, category=req.category, note=req.note
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/funding-strategies")
def api_credits_funding(
    agent_id: Optional[str] = Query(None, min_length=1, max_length=64),
    _auth: None = Depends(require_operator),
) -> Dict[str, Any]:
    return execute_funding_strategies(agent_id or DEFAULT_AGENT_ID)


@router.get("/can-infer")
def api_credits_can_infer(agent_id: Optional[str] = Query(None, min_length=1, max_length=64)) -> Dict[str, Any]:
    return {"can_run_inference": can_run_inference(agent_id or DEFAULT_AGENT_ID)}