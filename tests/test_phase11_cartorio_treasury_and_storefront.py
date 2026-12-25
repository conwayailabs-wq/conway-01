"""Tests for Phase 11 (T1 + T2 + T3):
- T1: Isolated Cartório / Card Treasury wallet (7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE)
- T2: Real sovereign_agent_passports + AAC-402 card issuance on /cards/native/settle & 402 on /cards/issue
- T3: Elimination of all 5 static storefront mocks (ledger, knowledge, peers, pump/radar, sales)
"""
from __future__ import annotations

import sqlite3
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes_storefront_api import _DEFAULT_CARTORIO_TREASURY, router


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_t1_cartorio_treasury_isolated_from_hot_wallet(monkeypatch):
    import api.routes_storefront_api as mod

    monkeypatch.setattr(mod.config, "TREASURY_OWNER_WALLET", "", raising=False)
    assert mod._cartorio_treasury_wallet() == _DEFAULT_CARTORIO_TREASURY
    assert mod._cartorio_treasury_wallet() == "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"
    assert mod._cartorio_treasury_wallet() != "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"


def test_t2_card_endpoints_disabled_410(monkeypatch, tmp_path):
    c = _client()
    assert c.post("/api/x402/cards/issue", json={"agent_name": "free-bot", "wallet": "1111"}).status_code == 410
    assert c.post("/api/x402/cards/native/order", json={"amount_usd": 10.0, "agent_id": "agent-t1"}).status_code == 410
    assert c.post("/api/x402/cards/native/settle", json={"order_id": "ord_t2_001", "payment_signature": "sig"}).status_code == 410


def test_t3_no_static_mocks_on_storefront(monkeypatch, tmp_path):
    import api.routes_storefront_api as mod

    db_path = tmp_path / "empty_t3.db"
    sqlite3.connect(str(db_path)).close()

    monkeypatch.setattr(mod, "get_db", lambda: sqlite3.connect(str(db_path)))
    c = _client()

    # Empty DB -> ledger, knowledge, peers must return 0 real rows, never static mocks
    ledger = c.get("/api/cartorio/ledger").json()
    assert ledger["source"] == "live_db"
    assert ledger["total_records"] == 0
    assert ledger["records"] == []

    knowledge = c.get("/api/x402/knowledge").json()
    assert knowledge["source"] == "live_db"
    assert knowledge["total_semantic_blocks"] == 0
    assert knowledge["recent_blocks"] == []

    peers = c.get("/api/x402/peers").json()
    assert peers["source"] == "live_db"
    assert peers["total_peers"] == 0
    assert peers["peers"] == []

    radar = c.get("/api/pump/radar").json()
    assert radar["status"] == "disabled"
    assert radar["tokens"] == []

    # Staged sales endpoints must return 410 Gone
    assert c.post("/api/x402/sales", json={"product": "test"}).status_code == 410
    assert c.get("/api/x402/sales/sale_123").status_code == 410
    assert c.post("/api/x402/sales/sale_123/cancel").status_code == 410

    # Populate real rows and verify live reflection
    with sqlite3.connect(str(db_path)) as conn:
        mod._ensure_sovereign_passports_schema(conn)
        conn.execute(
            """
            INSERT INTO sovereign_agent_passports (
                id, agent_id, solana_pubkey, card_id, card_masked_pan,
                pq_algorithm, pq_public_key_hex, attractor_params, poincare_coords,
                mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "aac_pass_live1", "real-agent-1", "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE",
                "aac_crd_live1", "402019******9999", "ED25519-SHAKE256-FIPS204-ENVELOPE",
                "ab" * 32, "{}", "{}", "P<AI<REALAGENT1", "1234", "cd" * 32, "ACTIVE",
                time.time(), time.time() + 1000,
            ),
        )
        conn.execute(
            "CREATE TABLE lessons (name TEXT, summary TEXT, provenance TEXT, times_reviewed INTEGER, created_at REAL)"
        )
        conn.execute(
            "INSERT INTO lessons VALUES ('real_lesson', 'Verified summary', 'unit_test', 1, ?)",
            (time.time(),),
        )
        conn.commit()

    assert c.get("/api/cartorio/ledger").json()["total_records"] == 1
    assert c.get("/api/x402/peers").json()["peers"][0]["name"] == "real-agent-1"
    assert c.get("/api/x402/knowledge").json()["total_semantic_blocks"] == 1
