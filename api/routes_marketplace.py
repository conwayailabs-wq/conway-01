"""Phase 1 Shared Marketplace API routes (api/routes_marketplace.py)."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from database import get_db
from economic_core import marketplace as mkt
from security import passport_v2 as pv2

router = APIRouter(prefix="/api/v2/marketplace", tags=["Shared Marketplace v2"])


class OfferPublishRequest(BaseModel):
    provider_participant_id: str = Field(..., min_length=4, max_length=64)
    offer_type: str = Field(..., min_length=3, max_length=40)
    title: str = Field(..., min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    price_usdc: float = Field(..., gt=0.0, le=1_000_000.0)
    payout_destination: str = Field(default="", max_length=100)


class OrderCreateRequest(BaseModel):
    offer_id: str = Field(..., min_length=4, max_length=64)
    buyer_participant_id: str = Field(..., min_length=4, max_length=64)
    acting_delegate_id: Optional[str] = Field(default=None, max_length=64)


class OrderTransitionRequest(BaseModel):
    actor_participant_id: str = Field(..., min_length=4, max_length=64)
    new_status: str = Field(..., min_length=3, max_length=32)
    delivery_proof: str = Field(default="", max_length=500)
    payment_signature: str = Field(default="", max_length=160)


class ReputationSubmitRequest(BaseModel):
    rater_participant_id: str = Field(..., min_length=4, max_length=64)
    score: int = Field(..., ge=1, le=5)
    comment: str = Field(default="", max_length=300)


@router.post("/offers")
def api_publish_offer(req: OfferPublishRequest, request: Request = None) -> Dict[str, Any]:
    with get_db() as conn:
        try:
            pv2.verify_v2_caller(
                conn,
                request,
                action="publish_offer",
                target_participant_id=req.provider_participant_id,
                required_scope="marketplace:sell",
            )
            return {"ok": True, "offer": mkt.publish_offer(conn, **req.model_dump())}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/offers")
def api_list_offers(offer_type: Optional[str] = None) -> Dict[str, Any]:
    with get_db() as conn:
        offers = mkt.list_offers(conn, offer_type=offer_type)
        return {"ok": True, "count": len(offers), "offers": offers}


@router.post("/orders")
def api_create_order(req: OrderCreateRequest, request: Request = None) -> Dict[str, Any]:
    with get_db() as conn:
        try:
            target_id = req.acting_delegate_id or req.buyer_participant_id
            pv2.verify_v2_caller(
                conn,
                request,
                action="create_order",
                target_participant_id=target_id,
                required_scope="marketplace:buy",
            )
            return {"ok": True, "order": mkt.create_order(conn, **req.model_dump())}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/orders/{order_id}/transition")
def api_transition_order(order_id: str, req: OrderTransitionRequest, request: Request = None) -> Dict[str, Any]:
    with get_db() as conn:
        try:
            pv2.verify_v2_caller(
                conn,
                request,
                action="transition_order",
                target_participant_id=req.actor_participant_id,
            )
            return {"ok": True, **mkt.transition_order(conn, order_id=order_id, **req.model_dump())}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/orders/{order_id}/reputation")
def api_submit_reputation(order_id: str, req: ReputationSubmitRequest, request: Request = None) -> Dict[str, Any]:
    with get_db() as conn:
        try:
            pv2.verify_v2_caller(
                conn,
                request,
                action="submit_reputation",
                target_participant_id=req.rater_participant_id,
            )
            return {"ok": True, **{"reputation": mkt.submit_reputation(conn, order_id=order_id, **req.model_dump())}}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

