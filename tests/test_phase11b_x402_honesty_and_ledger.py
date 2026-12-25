"""Tests for Phase 11B (T4 + T5):
- T4: Lightning rail omitted from /api/x402/work accepts[] when LND_REST_URL is unset; honest description
- T5: DailyReconciliationLedger separates card top-up volume from issuance fee revenue + x402 work revenue
"""
from __future__ import annotations

import datetime
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_t4_lightning_hidden_when_lnd_unset_and_honest_description(monkeypatch):
    import api.routes_x402 as rx

    app = FastAPI()
    app.include_router(rx.router)
    c = TestClient(app)

    spec = c.get("/api/x402/work").json()
    assert "rug checks" not in spec["description"].lower()
    assert "conway-pod-v1" in spec["description"]

    monkeypatch.setattr(rx.config, "LIGHTNING_ADDRESS", "", raising=False)
    monkeypatch.setattr(rx.config, "LND_REST_URL", "", raising=False)
    assert rx._build_lightning_accept_item(0.05) is None

    monkeypatch.setattr(rx.config, "LIGHTNING_ADDRESS", "conway@example.com", raising=False)
    ln_item = rx._build_lightning_accept_item(0.05)
    assert ln_item is not None
    assert ln_item["scheme"] == "lightning"
    assert ln_item["asset"] == "SAT"


def test_t5_daily_ledger_separates_card_volume_from_fee_revenue(tmp_path):
    from finance.daily_reconciliation_ledger import DailyReconciliationLedger

    db_path = tmp_path / "ledger_t5.db"
    day_str = "2026-11-18"
    dt = datetime.datetime(2026, 11, 18, 12, 0, 0, tzinfo=datetime.timezone.utc)
    ts = dt.timestamp()

    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE work_orders (
                id TEXT PRIMARY KEY, request TEXT, price_usd REAL, status TEXT,
                payment_signature TEXT, result TEXT, created_at REAL, delivered_at REAL, order_key_hash TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE native_card_settlements (
                payment_signature TEXT PRIMARY KEY, order_id TEXT UNIQUE, card_id TEXT,
                agent_id TEXT, amount_usd REAL, total_usdc REAL, settled_at REAL
            )
            """
        )
        conn.execute(
            "INSERT INTO work_orders VALUES ('wo_1', 'analyze', 0.05, 'DELIVERED', 'sig1', 'ok', ?, ?, 'h1')",
            (ts, ts),
        )
        # Card load $10.00 + $0.50 issuance fee = $10.50 gross settlement
        conn.execute(
            "INSERT INTO native_card_settlements VALUES ('sig_c1', 'ord_1', 'aac_crd_1', 'agent-1', 10.0, 10.5, ?)",
            (ts,),
        )
        conn.commit()

    ledger = DailyReconciliationLedger(db_path=str(db_path))
    report = ledger.compute_daily_reconciliation(target_date=day_str, persist=False)

    assert report["x402_cognitive_sales"]["revenue_usd"] == 0.05
    assert report["cartorio_card_settlements"]["orders_count"] == 1
    assert report["cartorio_card_settlements"]["topup_volume_usd"] == 10.0
    assert report["cartorio_card_settlements"]["gross_settlement_usd"] == 10.5
    assert report["cartorio_card_settlements"]["issuance_fee_revenue_usd"] == 0.5
    # Gross revenue counts only work_orders (0.05 USDC) + issuance fee ($0.50) = $0.55, NOT the $10.00 card load!
    assert report["financial_balance"]["gross_revenue_usd"] == 0.55


def test_t6_t7_cartorio_lookup_visual_fields_and_treasury_summary(monkeypatch, tmp_path):
    import api.routes_storefront_api as mod
    import scripts.public_gateway as pg

    assert pg._allowed("GET", "/api/treasury/summary") is True

    db_path = tmp_path / "t6_t7.db"
    with sqlite3.connect(str(db_path)) as conn:
        mod._ensure_sovereign_passports_schema(conn)
        mod._ensure_native_card_settlements_schema(conn)
        conn.execute(
            """
            CREATE TABLE work_orders (
                id TEXT PRIMARY KEY, request TEXT, price_usd REAL, status TEXT,
                payment_signature TEXT, result TEXT, created_at REAL, delivered_at REAL, order_key_hash TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO work_orders VALUES ('wo_1', 'req', 0.05, 'DELIVERED', 'sig_w1', 'ok', 1000.0, 1001.0, 'h1')"
        )
        conn.execute(
            "INSERT INTO native_card_settlements VALUES ('sig_c1', 'ord_1', 'aac_crd_v1', 'agent-v1', 10.0, 10.5, 1000.0)"
        )
        conn.execute(
            """
            INSERT INTO sovereign_agent_passports (
                id, agent_id, solana_pubkey, card_id, card_masked_pan,
                pq_algorithm, pq_public_key_hex, attractor_params, poincare_coords,
                mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "aac_pass_v1", "agent-v1", "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE",
                "aac_crd_v1", "402019******8921", "ED25519-SHAKE256-FIPS204-ENVELOPE",
                "ab" * 32, '{"attractor":"Clifford"}', '{"radius":0.5}',
                "P<AI<AGENTV1", "ABCD<0AI", "ef" * 32, "ACTIVE", 1700000000.0, 2488800000.0,
            ),
        )
        conn.commit()

    monkeypatch.setattr(mod, "get_db", lambda: sqlite3.connect(str(db_path)))
    monkeypatch.setattr(mod.config, "TREASURY_OWNER_WALLET", "", raising=False)
    monkeypatch.setattr(mod.config, "MAINNET_SIGNER_PUBKEY", "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt", raising=False)

    app = FastAPI()
    app.include_router(mod.router)
    c = TestClient(app)

    lk = c.get("/api/cartorio/lookup/aac_pass_v1").json()
    assert lk["card_masked_pan"] == "402019******8921"
    assert lk["mrz_line1"] == "P<AI<AGENTV1"
    assert lk["attractor_params"] == '{"attractor":"Clifford"}'
    assert lk["poincare_coords"] == '{"radius":0.5}'
    assert lk["expires_at"]

    tsum = c.get("/api/treasury/summary").json()
    assert tsum["currency"] == "USDC"
    assert tsum["cartorio_treasury_wallet"] == "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"
    assert tsum["treasury_isolated"] is True
    assert tsum["active_passports"] == 1
    assert tsum["card_settlements"]["topup_volume_usd"] == 10.0
    assert tsum["card_settlements"]["issuance_fee_revenue_usd"] == 0.5
    assert tsum["x402_work"]["revenue_usd"] == 0.05
    assert tsum["totals"]["recognized_revenue_usd"] == 0.55
    assert tsum["totals"]["gross_settlement_volume_usd"] == 10.55

