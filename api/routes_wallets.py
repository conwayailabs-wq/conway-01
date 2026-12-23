"""Phase 5 — Multi-wallet + role-aware API routes.

Wallets hold PUBLIC keys only (label + base58 address). Registration and
removal require an operator; listing is open to viewers.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from security.roles import require_role
from security.wallet_registry import (
    get_primary_wallet,
    list_wallets,
    register_wallet,
    remove_wallet,
)

router = APIRouter()


class WalletRegisterRequest(BaseModel):
    agent_id: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=64)
    public_key: str = Field(..., min_length=32, max_length=64)
    make_primary: bool = False


class WalletRemoveRequest(BaseModel):
    agent_id: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=64)


@router.get("/api/wallets")
def api_list_wallets(
    agent_id: Optional[str] = Query(None, min_length=1, max_length=64),
    _role: str = Depends(require_role("viewer")),
):
    """Read-only wallet registry (public keys only)."""
    wallets = list_wallets(agent_id)
    return {
        "count": len(wallets),
        "wallets": wallets,
        "primary": next((w for w in wallets if w["is_primary"]), None),
    }


@router.post("/api/wallets")
def api_register_wallet(
    req: WalletRegisterRequest,
    _role: str = Depends(require_role("operator")),
):
    clean_agent = req.agent_id.strip()
    clean_label = req.label.strip()
    clean_pk = req.public_key.strip()
    if not clean_agent or not clean_label or not clean_pk:
        raise HTTPException(status_code=400, detail="agent_id, label, and public_key must not be blank.")
    try:
        wallet = register_wallet(
            agent_id=clean_agent,
            label=clean_label,
            public_key=clean_pk,
            make_primary=req.make_primary,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "REGISTERED", "wallet": wallet}


@router.delete("/api/wallets")
def api_remove_wallet(
    req: WalletRemoveRequest,
    _role: str = Depends(require_role("operator")),
):
    clean_agent = req.agent_id.strip()
    clean_label = req.label.strip()
    if not clean_agent or not clean_label:
        raise HTTPException(status_code=400, detail="agent_id and label must not be blank.")
    try:
        removed = remove_wallet(clean_agent, clean_label)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not removed:
        raise HTTPException(status_code=404, detail="Wallet not found.")
    return {"status": "REMOVED", "agent_id": clean_agent, "label": clean_label}


@router.get("/api/wallets/primary")
def api_primary_wallet(
    agent_id: str = Query(..., min_length=1, max_length=64),
    _role: str = Depends(require_role("viewer")),
):
    wallet = get_primary_wallet(agent_id)
    if not wallet:
        raise HTTPException(status_code=404, detail="No wallets registered for this agent.")
    return wallet
