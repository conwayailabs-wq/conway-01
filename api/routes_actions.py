"""Solana Actions / Blinks endpoints (non-custodial, unsigned client transactions only).

Implements:
- GET /.well-known/actions.json
- GET /api/actions/conway
- POST /api/actions/conway

Security invariants:
- Strictly non-custodial: builds unsigned transactions for client wallets to sign.
- Never touches private keys, remote signer, or treasury funds.
- Bounded SOL amount [0.001, 10.0] and strict base58 pubkey validation.
- Fails closed (503) when Solana RPC blockhash is unavailable; never fabricates blockhashes.
"""
from __future__ import annotations

import base64
import logging
import math
from typing import Any, Dict

_log = logging.getLogger("solana_actions")

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from solders.hash import Hash
from solders.message import Message
from solders.pubkey import Pubkey
from solders.system_program import TransferParams, transfer
from solders.transaction import Transaction

from config import config

router = APIRouter(tags=["Solana Actions"])

_MIN_ACTION_SOL = 0.001
_MAX_ACTION_SOL = 10.0
_LAMPORTS_PER_SOL = 1_000_000_000


def _action_headers() -> Dict[str, str]:
    chain_id = (
        "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"
        if getattr(config, "IS_MAINNET", True)
        else "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
    )
    return {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, Authorization, Accept-Encoding",
        "X-Action-Version": "2.2.1",
        "X-Blockchain-Ids": chain_id,
    }


def _treasury_destination() -> str:
    pk = (getattr(config, "MAINNET_SIGNER_PUBKEY", "") or "").strip()
    return pk or "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"


@router.api_route("/.well-known/actions.json", methods=["GET", "HEAD"])
def get_actions_manifest() -> JSONResponse:
    """Return the Solana Actions discovery rules manifest."""
    payload = {
        "rules": [
            {"pathPattern": "/api/actions/**", "apiPath": "/api/actions/**"},
            {"pathPattern": "/", "apiPath": "/api/actions/conway"},
        ]
    }
    return JSONResponse(content=payload, headers=_action_headers())


@router.get("/api/actions/conway")
def get_conway_action() -> JSONResponse:
    """Return Solana Action metadata for supporting Conway-01 infrastructure on-chain."""
    locked_str = "13.52M+"
    locks_cnt = 6
    try:
        from agent_core.onchain_telemetry import get_live_treasury_metrics

        tm = get_live_treasury_metrics()
        locked_val = float(tm.get("jupiter_locked_tokens") or 0.0)
        if locked_val > 0:
            locked_str = f"{locked_val:,.2f}"
        locks_cnt = int(tm.get("jupiter_locks_count") or locks_cnt)
    except Exception as exc:
        _log.debug("actions metadata live treasury metrics skipped: %s", exc)

    payload = {
        "type": "action",
        "icon": "https://conwayagent.net/static/token_image.png",
        "title": "Conway-01 · Sovereign AI & DePIN Infra",
        "description": (
            f"Non-custodial on-chain support for Conway-01 Solana infra "
            f"({locked_str} $Conway-Sol locked across {locks_cnt} Jupiter Lock escrows). "
            "Unsigned transaction signed strictly by your wallet."
        ),
        "label": "Support Conway-01",
        "links": {
            "actions": [
                {
                    "type": "transaction",
                    "label": "Support 0.01 SOL",
                    "href": "/api/actions/conway?amount=0.01",
                },
                {
                    "type": "transaction",
                    "label": "Support 0.05 SOL",
                    "href": "/api/actions/conway?amount=0.05",
                },
                {
                    "type": "transaction",
                    "label": "Support 0.1 SOL",
                    "href": "/api/actions/conway?amount=0.1",
                },
                {
                    "type": "transaction",
                    "label": "Custom SOL",
                    "href": "/api/actions/conway?amount={amount}",
                    "parameters": [
                        {
                            "name": "amount",
                            "label": "SOL amount (0.001 - 10)",
                            "required": True,
                            "type": "number",
                            "min": _MIN_ACTION_SOL,
                            "max": _MAX_ACTION_SOL,
                        }
                    ],
                },
            ]
        },
    }
    return JSONResponse(content=payload, headers=_action_headers())


@router.post("/api/actions/conway")
async def post_conway_action(
    request: Request,
    amount: float = Query(default=0.01),
) -> JSONResponse:
    """Build an unsigned SOL transfer transaction for a Solana Actions / Blink wallet."""
    if not math.isfinite(amount) or amount < _MIN_ACTION_SOL or amount > _MAX_ACTION_SOL:
        raise HTTPException(
            status_code=400,
            detail=f"amount must be between {_MIN_ACTION_SOL} and {_MAX_ACTION_SOL} SOL",
        )

    try:
        body: Dict[str, Any] = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body") from None

    account_str = str((body or {}).get("account") or "").strip()
    if not account_str:
        raise HTTPException(status_code=400, detail="Missing 'account' public key")

    try:
        payer_pk = Pubkey.from_string(account_str)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid Solana 'account' public key") from None

    dest_str = _treasury_destination()
    try:
        dest_pk = Pubkey.from_string(dest_str)
    except Exception:
        raise HTTPException(status_code=500, detail="Invalid treasury destination configuration") from None

    from api.routes_storefront_api import get_rpc_blockhash

    bh_payload = await get_rpc_blockhash()
    blockhash_str = str((bh_payload or {}).get("blockhash") or "").strip()
    if not blockhash_str:
        raise HTTPException(status_code=503, detail="Unable to retrieve latest Solana blockhash")

    lamports = int(round(amount * _LAMPORTS_PER_SOL))
    if lamports <= 0:
        raise HTTPException(status_code=400, detail="Transfer amount must be positive")

    ix = transfer(TransferParams(from_pubkey=payer_pk, to_pubkey=dest_pk, lamports=lamports))
    msg = Message.new_with_blockhash([ix], payer_pk, Hash.from_string(blockhash_str))
    tx = Transaction.new_unsigned(msg)
    tx_b64 = base64.b64encode(bytes(tx)).decode("ascii")

    return JSONResponse(
        content={
            "type": "transaction",
            "transaction": tx_b64,
            "message": f"Send {amount:g} SOL to Conway-01 Treasury ({dest_str[:6]}...{dest_str[-4:]})",
        },
        headers=_action_headers(),
    )

