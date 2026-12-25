"""Hermetic tests for the M2.5-B trading proposal human-approval queue routes.

No network: proposals are staged via `propose_trade` with `risk_override`, so
the real scoring path (price/risk APIs) is never exercised. The auth baseline
comes from conftest (REQUIRE_OPERATOR_AUTH=true, OPERATOR_TOKEN set).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from config import config
from economic_core.trading_engine import propose_trade
from main import app

client = TestClient(app)

AUTH = {"X-Operator-Token": "test-operator-token"}
MINT = "So11111111111111111111111111111111111111112"
_PX = 100.0  # stub strict SOL spend price (USD)


def _safe_score() -> dict:
    return {
        "score_ok": True,
        "verdict": "SAFE",
        "risk_score": 5,
        "price_usd": 1.0,
        "source": "test",
    }


@pytest.fixture(autouse=True)
def _policy_open(monkeypatch):
    """Machinery-only tests: open the production policy just here (the
    documented empty-reason path). The real policy stays closed in prod."""
    from economic_core import trading_engine as _te

    def _reason() -> str:
        if not getattr(_te.config, "TRADING_ENGINE_ENABLED", False):
            return "disabled"
        return ""

    monkeypatch.setattr(_te, "_proposal_policy_reason", _reason)
    yield


@pytest.fixture(autouse=True)
def _enable_engine(monkeypatch):
    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", True)
    # Hermetic wall: sizing is SOL-native; pin the code-default cap so the
    # operator's .secrets/.env never leaks into these tests.
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_SOL", 0.025)
    # Live .secrets/.env also pins the verdict allowlist and the balance-clamp
    # fraction; pin both here so these route tests never depend on operator env.
    monkeypatch.setattr(config, "TRADING_ALLOWED_VERDICTS", "SAFE,MODERATE")
    monkeypatch.setattr(config, "TRADING_BALANCE_CLAMP_FRACTION", 0.8)
    # T-1: stored amount is USD at the strict spend price; pin price + USD cap.
    monkeypatch.setattr("economic_core.sol_price.get_sol_spend_price", lambda *a, **k: _PX)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 10.0)
    yield


def _stage(amount: float = 0.01) -> str:
    res = propose_trade(MINT, amount, risk_override=_safe_score())
    assert res["proposed"] is True, res
    return res["proposal"]["id"]


# ---------------------------------------------------------------------------
# Read-only visibility (GET is intentionally unauthenticated, read-only)
# ---------------------------------------------------------------------------

def test_list_proposals_empty():
    resp = client.get("/api/trading/proposals")
    assert resp.status_code == 200
    assert resp.json() == {"proposals": [], "count": 0}


def test_staged_proposal_is_visible():
    pid = _stage(0.012)
    resp = client.get("/api/trading/proposals")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 1
    item = body["proposals"][0]
    assert item["id"] == pid
    assert item["status"] == "PENDING_APPROVAL"
    assert item["amount_usdc"] == pytest.approx(0.012 * _PX)  # USD (T-1)
    # No key material may ever leak through the queue.
    assert "private_key" not in item and "signing" not in str(item).lower()


def test_list_proposals_status_filter():
    _stage(0.01)
    resp = client.get("/api/trading/proposals", params={"status": "READY"})
    assert resp.status_code == 200
    assert resp.json() == {"proposals": [], "count": 0}


def test_list_proposals_invalid_status_filter_422():
    resp = client.get("/api/trading/proposals", params={"status": "WHATEVER"})
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Human approval / rejection lifecycle (operator-gated)
# ---------------------------------------------------------------------------

def test_approve_lifecycle_pending_to_ready_then_guarded():
    pid = _stage(0.01)

    denied = client.post(f"/api/trading/proposals/{pid}/approve")
    assert denied.status_code == 401  # no operator token -> fail closed

    approved = client.post(f"/api/trading/proposals/{pid}/approve", headers=AUTH)
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"
    assert approved.json()["proposal"]["status"] == "READY"

    # Idempotency guard: a second approve/reject on a processed item is a 400.
    again = client.post(f"/api/trading/proposals/{pid}/approve", headers=AUTH)
    assert again.status_code == 400

    # Status filter now sees it as READY.
    resp = client.get("/api/trading/proposals", params={"status": "READY"})
    assert resp.json()["count"] == 1
    assert resp.json()["proposals"][0]["id"] == pid


def test_reject_lifecycle():
    pid = _stage(0.01)
    denied = client.post(f"/api/trading/proposals/{pid}/reject")
    assert denied.status_code == 401

    rejected = client.post(f"/api/trading/proposals/{pid}/reject", headers=AUTH)
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "REJECTED"
    assert rejected.json()["proposal"]["status"] == "REJECTED"

    again = client.post(f"/api/trading/proposals/{pid}/reject", headers=AUTH)
    assert again.status_code == 400


def test_approve_or_reject_nonexistent_returns_400():
    assert client.post("/api/trading/proposals/trd_missing/approve", headers=AUTH).status_code == 400
    assert client.post("/api/trading/proposals/trd_missing/reject", headers=AUTH).status_code == 400


def test_wrong_token_rejected_401():
    pid = _stage(0.01)
    bad = client.post(
        f"/api/trading/proposals/{pid}/approve",
        headers={"X-Operator-Token": "wrong-token"},
    )
    assert bad.status_code == 401
    # The proposal must still be untouched.
    resp = client.get("/api/trading/proposals")
    assert resp.json()["proposals"][0]["status"] == "PENDING_APPROVAL"
