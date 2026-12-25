"""Tests for multi-rail x402 checkout (USDC, SOL, Lightning) on native card/passport issuance."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes_storefront_api import router


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_native_card_order_returns_410_disabled(monkeypatch):
    c = _client()
    for currency in ("USDC", "SOL", "LIGHTNING"):
        r = c.post("/api/x402/cards/native/order", json={"amount_usd": 10.0, "agent_id": "conway-01", "currency": currency})
        assert r.status_code == 410
        assert r.json()["status"] == "DISABLED"


def test_native_card_settle_returns_410_disabled(monkeypatch, tmp_path):
    c = _client()
    for sig, cur in (("usdc-sig-1", "USDC"), ("sol-sig-1", "SOL"), ("ln-preimage-1", "LIGHTNING")):
        r = c.post("/api/x402/cards/native/settle", json={
            "order_id": f"ord_{cur.lower()}_1",
            "payment_signature": sig,
            "amount_usd": 10.0,
            "currency": cur,
        })
        assert r.status_code == 410
        assert r.json()["status"] == "DISABLED"

