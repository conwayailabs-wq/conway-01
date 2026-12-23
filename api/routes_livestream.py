"""Livestream API routes — stream status, chat interaction, and session management.

Exposes the Pump.fun livestream engine to the frontend dashboard.
"""

from collections import OrderedDict
import threading
import time
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from security.auth import require_operator

router = APIRouter()

_CHAT_RATE_LOCK = threading.Lock()
_CHAT_IP_HISTORY: "OrderedDict[str, List[float]]" = OrderedDict()
_CHAT_RATE_MAX_IPS = 2048
_CHAT_RATE_WINDOW_SEC = 60.0
_CHAT_RATE_MAX_PER_WINDOW = 15
_TRUSTED_LOOPBACK_PROXIES = frozenset({"127.0.0.1", "::1", "localhost"})


def _extract_chat_client_ip(request: Any) -> Optional[str]:
    if request is None:
        return None
    client = getattr(request, "client", None)
    peer = str(getattr(client, "host", "") or "").strip() if client is not None else ""
    headers = getattr(request, "headers", None) or {}
    if peer in _TRUSTED_LOOPBACK_PROXIES and hasattr(headers, "get"):
        cf_ip = str(headers.get("CF-Connecting-IP") or headers.get("cf-connecting-ip") or "").strip()
        if cf_ip:
            return cf_ip
    return peer or None


def _enforce_chat_rate_limit(request: Any) -> None:
    client_ip = _extract_chat_client_ip(request)
    if not client_ip:
        return
    now = time.time()
    cutoff = now - _CHAT_RATE_WINDOW_SEC
    with _CHAT_RATE_LOCK:
        history = [ts for ts in _CHAT_IP_HISTORY.get(client_ip, []) if ts > cutoff]
        if len(history) >= _CHAT_RATE_MAX_PER_WINDOW:
            _CHAT_IP_HISTORY[client_ip] = history
            _CHAT_IP_HISTORY.move_to_end(client_ip)
            raise HTTPException(status_code=429, detail="Chat rate limit exceeded. Please slow down.")
        history.append(now)
        _CHAT_IP_HISTORY[client_ip] = history
        _CHAT_IP_HISTORY.move_to_end(client_ip)
        while len(_CHAT_IP_HISTORY) > _CHAT_RATE_MAX_IPS:
            _CHAT_IP_HISTORY.popitem(last=False)


class ChatMessage(BaseModel):
    session_id: Optional[str] = Field(default=None, max_length=64)
    username: str = Field(default="trader", min_length=1, max_length=48)
    message: str = Field(..., min_length=1, max_length=500)


@router.get("/api/livestream/status")
def livestream_status(session_id: Optional[str] = None):
    """Get active livestream session status and recent chat."""
    from skills.memecoins.livestream import get_livestream_status
    return get_livestream_status(session_id)


@router.post("/api/livestream/chat")
def livestream_chat(msg: ChatMessage, request: Request = None):
    """Send a chat message to the active livestream and get AI response."""
    _enforce_chat_rate_limit(request)
    clean_user = msg.username.strip()
    clean_msg = msg.message.strip()
    if not clean_user or not clean_msg:
        raise HTTPException(status_code=400, detail="username and message cannot be blank")
    from skills.memecoins.livestream import process_chat_interaction
    result = process_chat_interaction(msg.session_id, clean_user, clean_msg)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("reason", "Chat failed"))
    return result


@router.post("/api/livestream/start")
def livestream_start(token_symbol: str = "CONWAY", title: str = "CONWAY-01 24/7 Autonomous AI Streamer",
                     _auth: None = Depends(require_operator)):  # audit M3
    """Start a new livestream session."""
    clean_sym = (token_symbol or "").strip()
    clean_title = (title or "").strip()
    if not clean_sym or len(clean_sym) > 24 or not clean_title or len(clean_title) > 120:
        raise HTTPException(status_code=400, detail="Invalid token_symbol or title")
    from skills.memecoins.livestream import start_livestream_session
    return start_livestream_session(token_symbol=clean_sym, title=clean_title)


@router.post("/api/livestream/pitch")
def livestream_pitch(session_id: Optional[str] = None, lang: str = "pt",
                     _auth: None = Depends(require_operator)):  # audit M3
    """Broadcast an autonomous commercial sales pitch to the livestream chat."""
    from skills.memecoins.livestream import broadcast_sales_pitch
    return broadcast_sales_pitch(session_id=session_id, lang=lang)


@router.get("/api/livestream/sessions")
def livestream_sessions():
    """List all livestream sessions."""
    from database import get_db
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT id, token_symbol, title, status, viewers_count, bonding_pct, created_at "
                "FROM livestream_sessions ORDER BY created_at DESC LIMIT 20"
            ).fetchall()
            return {
                "sessions": [
                    {
                        "id": r[0], "token_symbol": r[1], "title": r[2],
                        "status": r[3], "viewers_count": r[4],
                        "bonding_pct": r[5], "created_at": r[6],
                    }
                    for r in rows
                ]
            }
    except Exception:
        return {"sessions": []}
