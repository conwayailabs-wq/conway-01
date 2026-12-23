"""OpenAPI-documented API routes and web UI for the Cognitive Reasoning Index (CRI)."""

from __future__ import annotations

import ipaddress
import logging
import os
from typing import Literal, Optional

_log = logging.getLogger(__name__)

from fastapi import APIRouter, Header, HTTPException, Path, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from cognitive_index import (
    BETA_NOTE_EN,
    BETA_NOTE_PT,
    DISCLAIMER_EN,
    DISCLAIMER_PT,
    FEATURE_STATUSES,
    MATURITY,
    PRIVACY_NOTICE_EN,
    PRIVACY_NOTICE_PT,
)
from cognitive_index.calibration import (
    calibration_report,
    run_misspecified_calibration_simulation,
    run_synthetic_calibration_simulation,
)
from cognitive_index.generators import DOMAINS, DOMAIN_LABELS, GENERATOR_VERSION
from cognitive_index.session_store import PersistentRateLimiter, SessionError, SessionStore

router = APIRouter(tags=["Cognitive Reasoning Index"])

_store = SessionStore()
_rate_limiter = PersistentRateLimiter(db_path=_store.db_path, max_requests=30, window_sec=60.0)

_FRONTEND_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "frontend",
    "cognitive_index.html",
)

# Only trust forwarding headers from real loopback proxy; never include "testclient" in production.
_TRUSTED_PROXY_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def get_session_store() -> SessionStore:
    return _store


def get_rate_limiter() -> PersistentRateLimiter:
    return _rate_limiter


def _normalize_ip(raw_ip: str) -> str:
    ip = (raw_ip or "").strip()
    if not ip:
        return "unknown"
    if ":" in ip:
        try:
            addr = ipaddress.ip_address(ip)
            net = ipaddress.ip_network(f"{addr}/64", strict=False)
            return str(net.network_address)
        except ValueError as exc:
            _log.debug("cri: invalid IPv6 address %r: %s", ip, exc)
    return ip


def _client_key(request: Request) -> str:
    """Resolve client IP safely behind Cloudflare + public_gateway.py.

    public_gateway.py strips X-Forwarded-For/X-Real-IP and forwards CF-Connecting-IP
    over loopback (127.0.0.1). To prevent header spoofing when FastAPI is hit
    directly, proxy headers (CF-Connecting-IP, X-Forwarded-For) are trusted ONLY
    when the TCP peer is a trusted local proxy/loopback host. IPv6 is collapsed
    to /64 to prevent bucket rotation.
    """
    peer = (request.client.host if request.client and request.client.host else "").strip()
    if peer in _TRUSTED_PROXY_HOSTS:
        cf = (request.headers.get("CF-Connecting-IP") or "").strip()
        if cf:
            return _normalize_ip(cf)
        xff = (request.headers.get("X-Forwarded-For") or "").strip()
        if xff:
            first_hop = xff.split(",", 1)[0].strip()
            if first_hop:
                return _normalize_ip(first_hop)
    return _normalize_ip(peer or "unknown")


def _extract_token(x_cri_token: Optional[str], authorization: Optional[str]) -> str:
    tok = ""
    if x_cri_token and x_cri_token.strip():
        tok = x_cri_token.strip()
    elif authorization and authorization.lower().startswith("bearer "):
        tok = authorization[7:].strip()
    if len(tok) > 256:
        raise HTTPException(status_code=400, detail="CRI token exceeds maximum length")
    return tok


class CreateSessionRequest(BaseModel):
    lang: Literal["pt", "en"] = Field(default="pt", description="Interface and item language")
    mode: Literal["human", "agent"] = Field(default="human", description="Session mode")


class SubmitAnswerRequest(BaseModel):
    item_id: str = Field(..., min_length=4, max_length=128)
    selected_index: int = Field(..., ge=0, le=3)


@router.get("/cri", response_class=HTMLResponse, include_in_schema=False)
def serve_cri_ui():
    """Serve the Cognitive Reasoning Index single-page web UI."""
    if not os.path.exists(_FRONTEND_PATH):
        raise HTTPException(status_code=404, detail="CRI UI not found")
    with open(_FRONTEND_PATH, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read(), headers={"Cache-Control": "no-store"})


@router.get("/api/cri/status")
def cri_status(lang: Literal["pt", "en"] = Query(default="pt")):
    """Public capability, honesty disclaimer, privacy notice, and feature status matrix."""
    return {
        "name": "Cognitive Reasoning Index",
        "maturity": MATURITY,
        "beta_note_pt": BETA_NOTE_PT,
        "beta_note_en": BETA_NOTE_EN,
        "beta_note": BETA_NOTE_EN if lang == "en" else BETA_NOTE_PT,
        "discrimination_assumption": "Domain-level discrimination_a held fixed pending empirical calibration.",
        "generator_version": GENERATOR_VERSION,
        "pricing": {
            "model": "free",
            "amount": 0.0,
            "x402_required": False,
        },
        "domains": [
            {"id": d, "label": DOMAIN_LABELS[d][lang]} for d in DOMAINS
        ],
        "disclaimer_pt": DISCLAIMER_PT,
        "disclaimer_en": DISCLAIMER_EN,
        "disclaimer": DISCLAIMER_EN if lang == "en" else DISCLAIMER_PT,
        "privacy_notice_pt": PRIVACY_NOTICE_PT,
        "privacy_notice_en": PRIVACY_NOTICE_EN,
        "privacy_notice": PRIVACY_NOTICE_EN if lang == "en" else PRIVACY_NOTICE_PT,
        "feature_statuses": FEATURE_STATUSES,
    }


@router.post("/api/cri/sessions", status_code=201)
def create_cri_session(payload: CreateSessionRequest, request: Request):
    """Start a new free adaptive Cognitive Reasoning Index session (no x402 receipt required)."""
    try:
        _rate_limiter.check_and_record(_client_key(request))
        session = _store.create_session(lang=payload.lang, mode=payload.mode)
        session["pricing"] = {"model": "free", "amount": 0.0, "x402_required": False}
        session["disclaimer_pt"] = DISCLAIMER_PT
        session["disclaimer_en"] = DISCLAIMER_EN
        session["disclaimer"] = DISCLAIMER_EN if payload.lang == "en" else DISCLAIMER_PT
        session["privacy_notice"] = PRIVACY_NOTICE_EN if payload.lang == "en" else PRIVACY_NOTICE_PT
        session["feature_status"] = "LIVE"
        return JSONResponse(status_code=201, content=session)
    except SessionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get("/api/cri/sessions/{session_id}/next")
def get_next_cri_item(
    request: Request,
    session_id: str = Path(..., min_length=4, max_length=64, pattern="^[A-Za-z0-9_-]+$"),
    lang: Optional[Literal["pt", "en"]] = Query(default=None),
    x_cri_token: Optional[str] = Header(default=None, alias="X-CRI-Token"),
    authorization: Optional[str] = Header(default=None),
):
    """Fetch the next adaptive item for an active session (never includes correct_index)."""
    try:
        _rate_limiter.check_and_record(_client_key(request))
        token = _extract_token(x_cri_token, authorization)
        return _store.get_next_item(session_id=session_id, token=token, lang=lang)
    except SessionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


@router.post("/api/cri/sessions/{session_id}/answer")
def submit_cri_answer(
    payload: SubmitAnswerRequest,
    request: Request,
    session_id: str = Path(..., min_length=4, max_length=64, pattern="^[A-Za-z0-9_-]+$"),
    x_cri_token: Optional[str] = Header(default=None, alias="X-CRI-Token"),
    authorization: Optional[str] = Header(default=None),
):
    """Submit an answer for the current item; verified server-side against deadline and key."""
    try:
        _rate_limiter.check_and_record(_client_key(request))
        token = _extract_token(x_cri_token, authorization)
        return _store.submit_answer(
            session_id=session_id,
            token=token,
            item_id=payload.item_id,
            selected_index=payload.selected_index,
        )
    except SessionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get("/api/cri/sessions/{session_id}/result")
def get_cri_result(
    request: Request,
    session_id: str = Path(..., min_length=4, max_length=64, pattern="^[A-Za-z0-9_-]+$"),
    lang: Optional[Literal["pt", "en"]] = Query(default=None),
    x_cri_token: Optional[str] = Header(default=None, alias="X-CRI-Token"),
    authorization: Optional[str] = Header(default=None),
):
    """Return estimated Cognitive Reasoning Index (100/15), 95% CI, domain strengths, and timing."""
    try:
        _rate_limiter.check_and_record(_client_key(request))
        token = _extract_token(x_cri_token, authorization)
        res = _store.get_result(session_id=session_id, token=token, lang=lang)
        res["cri_attestation"] = build_cri_attestation(res)
        return res
    except SessionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


def build_cri_attestation(result: dict) -> dict:
    """Build deterministic SHA3-256 attestation metadata for Cartório Passport binding."""
    import hashlib
    import json

    canonical_payload = {
        "session_id": str(result.get("session_id") or ""),
        "mode": str(result.get("mode") or ""),
        "status": str(result.get("status") or ""),
        "cri_score": result.get("cri"),
        "theta": result.get("theta"),
        "se": result.get("se"),
        "items_answered": int(result.get("items_answered") or 0),
        "maturity": MATURITY,
    }
    proof_hash = hashlib.sha3_256(
        json.dumps(canonical_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    certifiable = str(result.get("status") or "").upper() == "COMPLETED"
    return {
        "certifiable": certifiable,
        "seal_algorithm": "SHA3-256",
        "cri_proof_hash": proof_hash,
        "maturity": MATURITY,
        "passport_checkout": {
            "order_endpoint": "/api/x402/cards/native/order",
            "settle_endpoint": "/api/x402/cards/native/settle",
            "currency": "USDC",
        },
    }


@router.get("/api/cri/calibration/report")
def get_calibration_report(
    respondent_type: Optional[Literal["human", "agent"]] = Query(default=None),
):
    """Return anonymous item calibration diagnostics separated by respondent_type (human | agent)."""
    return calibration_report(
        db_path=_store.calibration_db_path,
        respondent_type=respondent_type,
    )


@router.get("/api/cri/calibration/simulation")
def get_calibration_simulation(
    request: Request = None,
    n_respondents: int = Query(default=1000, ge=100, le=2000),
    seed: int = Query(default=42, ge=1, le=999999),
):
    """Run synthetic 2PL CAT calibration recovery benchmark."""
    if request is not None:
        try:
            _rate_limiter.check_and_record(_client_key(request))
        except SessionError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc))
    return run_synthetic_calibration_simulation(n_respondents=n_respondents, seed=seed)


@router.get("/api/cri/calibration/misspecified")
def get_misspecified_simulation(
    request: Request = None,
    n_respondents: int = Query(default=1000, ge=100, le=2000),
    seed: int = Query(default=42, ge=1, le=999999),
):
    """Run misspecified parameter stress-test (biased/noisy item difficulties & discriminations)."""
    if request is not None:
        try:
            _rate_limiter.check_and_record(_client_key(request))
        except SessionError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc))
    return run_misspecified_calibration_simulation(n_respondents=n_respondents, seed=seed)
