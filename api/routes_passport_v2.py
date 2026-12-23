"""Phase 1 Universal Participant & Scoped Delegation API routes (api/routes_passport_v2.py)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from database import get_db
from security import passport_v2 as pv2

router = APIRouter(prefix="/api/v2", tags=["Passport v2"])


class ParticipantCreateRequest(BaseModel):
    category: str = Field(..., min_length=3, max_length=32)
    display_name: str = Field(..., min_length=2, max_length=100)
    legal_entity_name: str = Field(default="", max_length=160)
    solana_pubkey: str = Field(default="", max_length=64)
    ed25519_pubkey: str = Field(default="", max_length=128)
    owner_participant_id: str = Field(default="", max_length=64)
    operator_participant_id: str = Field(default="", max_length=64)
    legacy_passport_id: str = Field(default="", max_length=64)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class OrgMemberAddRequest(BaseModel):
    participant_id: str = Field(..., min_length=4, max_length=64)
    role: str = Field(default="MEMBER", min_length=2, max_length=40)


class DelegationGrantRequest(BaseModel):
    grantor_participant_id: str = Field(..., min_length=4, max_length=64)
    delegate_participant_id: str = Field(..., min_length=4, max_length=64)
    scopes: List[str] = Field(..., min_length=1)
    max_spend_usdc: float = Field(default=0.0, ge=0.0, le=1_000_000.0)
    expires_at: Optional[float] = None


class SuspendParticipantRequest(BaseModel):
    reason: str = Field(default="", max_length=300)
    actor_id: str = Field(default="", max_length=64)


@router.post("/participants")
def api_create_participant(req: ParticipantCreateRequest, request: Request = None) -> Dict[str, Any]:
    with get_db() as conn:
        try:
            if (req.owner_participant_id or "").strip():
                pv2.verify_v2_caller(
                    conn,
                    request,
                    action="create_owned_participant",
                    target_participant_id=req.owner_participant_id.strip(),
                )
            participant = pv2.create_participant(
                conn,
                category=req.category,
                display_name=req.display_name,
                legal_entity_name=req.legal_entity_name,
                solana_pubkey=req.solana_pubkey,
                ed25519_pubkey=req.ed25519_pubkey,
                owner_participant_id=req.owner_participant_id,
                operator_participant_id=req.operator_participant_id,
                legacy_passport_id=req.legacy_passport_id,
                metadata=req.metadata,
            )
            return {"ok": True, "participant": participant}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/participants/{participant_id}")
def api_get_participant(participant_id: str) -> Dict[str, Any]:
    with get_db() as conn:
        try:
            return {"ok": True, "participant": pv2.get_participant(conn, participant_id)}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/organizations/{org_id}/members")
def api_add_org_member(org_id: str, req: OrgMemberAddRequest, request: Request = None) -> Dict[str, Any]:
    with get_db() as conn:
        try:
            org_owner = pv2.get_organization_owner(conn, org_id)
            pv2.verify_v2_caller(
                conn,
                request,
                action="org_add_member",
                target_participant_id=org_owner["owner_participant_id"],
            )
            return pv2.add_organization_member(conn, org_id=org_id, participant_id=req.participant_id, role=req.role)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/delegations")
def api_grant_delegation(req: DelegationGrantRequest, request: Request = None) -> Dict[str, Any]:
    with get_db() as conn:
        try:
            pv2.verify_v2_caller(
                conn,
                request,
                action="grant_delegation",
                target_participant_id=req.grantor_participant_id,
            )
            delegation = pv2.grant_delegation(
                conn,
                grantor_participant_id=req.grantor_participant_id,
                delegate_participant_id=req.delegate_participant_id,
                scopes=req.scopes,
                max_spend_usdc=req.max_spend_usdc,
                expires_at=req.expires_at,
            )
            return {"ok": True, "delegation": delegation}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/delegations/{delegation_id}/revoke")
def api_revoke_delegation(delegation_id: str, request: Request = None) -> Dict[str, Any]:
    with get_db() as conn:
        try:
            grantor_id = pv2.get_delegation_grantor(conn, delegation_id)
            pv2.verify_v2_caller(
                conn,
                request,
                action="revoke_delegation",
                target_participant_id=grantor_id,
            )
            return pv2.revoke_delegation(conn, delegation_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/participants/{participant_id}/suspend")
def api_suspend_participant(participant_id: str, req: SuspendParticipantRequest, request: Request = None) -> Dict[str, Any]:
    with get_db() as conn:
        try:
            actor_id = pv2.verify_v2_caller(
                conn,
                request,
                action="suspend_participant",
                target_participant_id=participant_id,
            )
            return pv2.suspend_participant(conn, participant_id, reason=req.reason, actor_id=actor_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

