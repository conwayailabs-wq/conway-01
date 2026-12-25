"""Route-level tests for uncovered API modules (batch 3):
- api/routes_dashboard.py
- api/routes_memecoins.py
"""

import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api import routes_dashboard, routes_memecoins
from models import MemecoinTrendingRequest


def test_routes_dashboard_balance_history_and_radar_fail_closed(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "database",
        SimpleNamespace(get_balance_history=lambda aid, limit=50: [{"sol": 0.5, "usdc": 10.0}]),
    )
    res = routes_dashboard.balance_history(limit=10)
    assert res["ok"] is True
    assert res["count"] == 1

    def broken_hist(*args, **kwargs):
        raise RuntimeError("db error")

    monkeypatch.setitem(sys.modules, "database", SimpleNamespace(get_balance_history=broken_hist))
    fail = routes_dashboard.balance_history(limit=10)
    assert fail["ok"] is False
    assert fail["count"] == 0

    monkeypatch.setitem(
        sys.modules,
        "economic_core.solana_radar",
        SimpleNamespace(radar_summary=lambda: {"active": True}),
    )
    radar = routes_dashboard.radar_summary()
    assert radar["ok"] is True
    assert radar["radar"]["active"] is True


def test_routes_memecoins_read_only_and_validation(monkeypatch):
    monkeypatch.setattr(routes_memecoins, "fetch_trending_tokens", lambda chain, limit: [{"symbol": "BONK"}])
    monkeypatch.setattr(routes_memecoins, "fetch_token_price", lambda mint: {"mint": mint, "price": 0.01})
    monkeypatch.setattr(routes_memecoins, "analyze_token_risk", lambda mint: {"mint": mint, "risk": "LOW"})
    monkeypatch.setattr(routes_memecoins, "detect_new_launches", lambda minutes_old: [])
    monkeypatch.setattr(routes_memecoins, "fetch_new_launches", lambda limit: [{"mint": "M1"}])

    assert routes_memecoins.trending(MemecoinTrendingRequest())[0]["symbol"] == "BONK"
    assert routes_memecoins.price("So11111111111111111111111111111111111111112")["price"] == 0.01

    with pytest.raises(HTTPException) as exc:
        routes_memecoins.analyze("short")
    assert exc.value.status_code == 400

    assert routes_memecoins.analyze("So11111111111111111111111111111111111111112")["risk"] == "LOW"
    assert routes_memecoins.snipe(minutes_old=5) == []
    assert routes_memecoins.launches(limit=5)[0]["mint"] == "M1"


def test_routes_livestream_status_chat_sessions_and_auth(monkeypatch):
    import sqlite3
    from contextlib import contextmanager
    from api import routes_livestream
    from security.auth import require_operator as auth_require_operator

    monkeypatch.setitem(
        sys.modules,
        "skills.memecoins.livestream",
        SimpleNamespace(
            get_livestream_status=lambda sid=None: {"active": True, "session_id": sid or "s1"},
            process_chat_interaction=lambda sid, user, msg: {"ok": False, "reason": "muted"}
            if msg == "bad"
            else {"ok": True, "reply": f"hi {user}"},
            start_livestream_session=lambda token_symbol="CONWAY", title="": {"started": True, "token": token_symbol},
            broadcast_sales_pitch=lambda session_id=None, lang="pt": {"ok": True, "lang": lang},
        ),
    )

    assert routes_livestream.livestream_status()["active"] is True
    assert routes_livestream.livestream_chat(routes_livestream.ChatMessage(message="hello"))["reply"] == "hi trader"

    with pytest.raises(HTTPException) as exc:
        routes_livestream.livestream_chat(routes_livestream.ChatMessage(message="bad"))
    assert exc.value.status_code == 400

    assert routes_livestream.livestream_start(_auth=None)["started"] is True
    assert routes_livestream.livestream_pitch(lang="pt", _auth=None)["lang"] == "pt"

    # Auth wiring check
    start_deps = [
        d.call
        for r in routes_livestream.router.routes
        if getattr(r, "path", None) == "/api/livestream/start"
        for d in r.dependant.dependencies
    ]
    assert auth_require_operator in start_deps

    # Empty/missing table fallback
    @contextmanager
    def broken_db():
        raise sqlite3.OperationalError("no such table")
        yield

    monkeypatch.setitem(sys.modules, "database", SimpleNamespace(get_db=broken_db))
    assert routes_livestream.livestream_sessions() == {"sessions": []}


def test_routes_trading_proposals_approve_reject(monkeypatch):
    from api import routes_trading
    from security.auth import require_operator as auth_require_operator

    monkeypatch.setattr(routes_trading, "list_proposals", lambda status=None: [{"id": "p1", "status": status or "READY"}])
    monkeypatch.setattr(
        routes_trading,
        "approve_proposal",
        lambda pid: (_ for _ in ()).throw(ValueError("not found")) if pid == "bad" else {"id": pid, "status": "READY"},
    )
    monkeypatch.setattr(routes_trading, "reject_proposal", lambda pid: {"id": pid, "status": "REJECTED"})

    listed = routes_trading.proposals(status="PENDING_APPROVAL")
    assert listed["count"] == 1

    with pytest.raises(HTTPException) as exc:
        routes_trading.approve("bad", _auth=None)
    assert exc.value.status_code == 400

    assert routes_trading.approve("p1", _auth=None)["status"] == "APPROVED"
    assert routes_trading.reject("p1", _auth=None)["status"] == "REJECTED"

    approve_deps = [
        d.call
        for r in routes_trading.router.routes
        if getattr(r, "path", None) == "/api/trading/proposals/{proposal_id}/approve"
        for d in r.dependant.dependencies
    ]
    assert auth_require_operator in approve_deps

