"""Phase M1 — Memecoin Intelligence routes (read-only analysis).

All endpoints are GET-based with path/query parameters. No state is mutated;
these are pure analysis tools that fetch external data and score risk.
"""
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from models import MemecoinAnalyzeRequest, MemecoinReportRequest, MemecoinTrendingRequest
from security.auth import require_operator
from skills.memecoins.tools import (
    analyze_token_risk,
    detect_new_launches,
    fetch_new_launches,
    fetch_token_price,
    fetch_trending_tokens,
    generate_memecoin_report,
)

router = APIRouter(prefix="/api/memecoins", tags=["memecoins"])
_BASE58_MINT_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,64}$")


def _validate_mint(mint: str) -> str:
    clean = (mint or "").strip()
    if not _BASE58_MINT_RE.match(clean):
        raise HTTPException(status_code=400, detail="Invalid mint.")
    return clean


@router.get("/trending")
def trending(req: MemecoinTrendingRequest = Depends()):
    return fetch_trending_tokens(chain=req.chain, limit=req.limit)


@router.get("/price/{mint}")
def price(mint: str):
    return fetch_token_price(_validate_mint(mint))


@router.get("/analyze/{mint}")
def analyze(mint: str):
    return analyze_token_risk(_validate_mint(mint))


@router.get("/snipe")
def snipe(minutes_old: int = Query(5, ge=1, le=10080)):
    return detect_new_launches(minutes_old=minutes_old)


@router.get("/launches")
def launches(limit: int = Query(20, ge=1, le=100)):
    return fetch_new_launches(limit=limit)


@router.get("/report/{mint}")
def report(mint: str):
    return generate_memecoin_report(_validate_mint(mint))


@router.get("/health")
def health():
    return {"status": "ok", "skill": "memecoin_intelligence", "phase": "M1"}
