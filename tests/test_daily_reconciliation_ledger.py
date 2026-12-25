"""
tests/test_daily_reconciliation_ledger.py
=========================================
Automated unit & integration test suite for the Daily Financial Reconciliation Ledger
and the P2Pool variance accounting pipeline.
"""
from __future__ import annotations

import os
import sqlite3
import tempfile
import time
import pytest
from fastapi.testclient import TestClient

from finance.daily_reconciliation_ledger import (
    DailyReconciliationLedger,
    _get_day_bounds_utc,
    init_daily_ledger_schema
)
from miner_onboarding.models import (
    init_miner_db,
    STATE_QUITADA,
    STATE_PAGANDO,
)
from main import app


@pytest.fixture
def temp_db():
    fd, path = tempfile.mkstemp(suffix="_test_recon.db")
    os.close(fd)
    init_miner_db(path)
    init_daily_ledger_schema(path)
    yield path
    if os.path.exists(path):
        os.remove(path)


def test_day_bounds_utc():
    day_str, start_ts, end_ts = _get_day_bounds_utc("2026-11-09")
    assert day_str == "2026-11-09"
    assert end_ts - start_ts == pytest.approx(86400, rel=1e-4)

    with pytest.raises(ValueError):
        _get_day_bounds_utc("invalid-date")


def test_empty_day_reconciliation(temp_db):
    ledger = DailyReconciliationLedger(db_path=temp_db)
    res = ledger.compute_daily_reconciliation(target_date="2026-11-09", persist=True)

    assert res["day"] == "2026-11-09"
    assert res["mining_ledger"]["total_shares_accepted"] == 0
    assert res["mining_ledger"]["miner_credits_granted_usd"] == 0.0
    assert res["p2pool_variance"]["actual_p2pool_reward_xmr"] == 0.0
    assert res["p2pool_variance"]["variance_status"] == "BALANCED"
    assert res["machine_onboarding"]["quittances_achieved"] == 0
    assert res["x402_cognitive_sales"]["revenue_usd"] == 0.0
    assert "audit_seal" in res
    assert res["audit_seal"]["algorithm"] == "SHA-256"
    assert len(res["audit_seal"]["hash"]) == 64


def test_reconciliation_with_mining_shares_and_machines(temp_db):
    ledger = DailyReconciliationLedger(db_path=temp_db)
    day_str, start_ts, _ = _get_day_bounds_utc("2026-11-09")
    ts = start_ts + 3600  # 1 hour into the day

    conn = sqlite3.connect(temp_db)
    cur = conn.cursor()

    # 1. Insert 2 machines (1 quitted, 1 pagando)
    cur.execute("""
        INSERT INTO miner_machines (
            id, miner_id, monero_payout_wallet, solana_delivery_wallet,
            status, test_passed, accumulated_credit_usd, target_amount_usd,
            created_at, updated_at
        ) VALUES 
        ('m1', 'miner-001', '4111', 'sol1', ?, 1, 20.0, 20.0, ?, ?),
        ('m2', 'miner-002', '4222', 'sol2', ?, 1, 5.0, 20.0, ?, ?)
    """, (STATE_QUITADA, ts, ts, STATE_PAGANDO, ts, ts))

    # 2. Insert 3 stratum shares
    cur.execute("""
        INSERT INTO miner_shares_ledger (
            id, miner_id, job_id, nonce, difficulty, p2pool_diff,
            estimated_xmr, estimated_usd, xmr_price_usd, destination_wallet, timestamp
        ) VALUES 
        ('s1', 'miner-001', 'job1', 'n1', 1000.0, 100000.0, 0.0006, 0.12, 200.0, 'agent_treasury', ?),
        ('s2', 'miner-001', 'job1', 'n2', 2000.0, 100000.0, 0.0012, 0.24, 200.0, 'agent_treasury', ?),
        ('s3', 'miner-002', 'job2', 'n3', 1500.0, 100000.0, 0.0009, 0.18, 200.0, 'agent_treasury', ?)
    """, (ts, ts + 10, ts + 20))

    # 3. Insert work order
    cur.execute("""
        CREATE TABLE IF NOT EXISTS work_orders (
            id TEXT PRIMARY KEY,
            request TEXT,
            price_usd REAL,
            status TEXT,
            payment_signature TEXT UNIQUE,
            created_at REAL
        )
    """)
    cur.execute("""
        INSERT INTO work_orders (id, request, price_usd, status, payment_signature, created_at)
        VALUES ('wo1', 'audit req', 0.50, 'DELIVERED', 'sig_wo_1', ?)
    """, (ts + 30,))

    conn.commit()
    conn.close()

    res = ledger.compute_daily_reconciliation(target_date="2026-11-09", persist=True)

    assert res["mining_ledger"]["total_shares_accepted"] == 3
    assert res["mining_ledger"]["total_difficulty"] == 4500.0
    assert res["mining_ledger"]["miner_credits_granted_xmr"] == pytest.approx(0.0027, rel=1e-4)
    assert res["mining_ledger"]["miner_credits_granted_usd"] == pytest.approx(0.54, rel=1e-4)
    assert res["mining_ledger"]["active_unique_miners"] == 2
    assert res["machine_onboarding"]["machines_registered"] == 2
    assert res["machine_onboarding"]["quittances_achieved"] == 1
    assert res["x402_cognitive_sales"]["orders_count"] == 1
    assert res["x402_cognitive_sales"]["revenue_usd"] == 0.50
    assert res["financial_balance"]["gross_revenue_usd"] == pytest.approx(1.04, rel=1e-4)


def test_record_p2pool_block_reward_and_variance(temp_db):
    ledger = DailyReconciliationLedger(db_path=temp_db)
    day_str, start_ts, _ = _get_day_bounds_utc("2026-11-09")
    ts = start_ts + 5000

    # Insert shares totaling 0.5 XMR expected
    conn = sqlite3.connect(temp_db)
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO miner_shares_ledger (
            id, miner_id, job_id, nonce, difficulty, p2pool_diff,
            estimated_xmr, estimated_usd, xmr_price_usd, destination_wallet, timestamp
        ) VALUES ('s1', 'miner-001', 'j1', 'n1', 1000.0, 100000.0, 0.50, 100.0, 200.0, 'agent_treasury', ?)
    """, (ts,))
    conn.commit()
    conn.close()

    # Record actual P2Pool won block of 0.6 XMR
    rec = ledger.record_p2pool_block_reward(reward_xmr=0.60, block_height=2770800, timestamp=ts + 10)
    assert rec["reward_xmr"] == 0.60
    assert rec["expected_credits_xmr"] == 0.50
    assert rec["variance_delta_xmr"] == pytest.approx(0.10, rel=1e-4)
    assert rec["status"] == "SURPLUS"

    # Now compute daily reconciliation
    res = ledger.compute_daily_reconciliation(target_date="2026-11-09", persist=True)
    assert res["p2pool_variance"]["actual_p2pool_reward_xmr"] == 0.60
    assert res["p2pool_variance"]["variance_delta_xmr"] == pytest.approx(0.10, rel=1e-4)
    assert res["p2pool_variance"]["variance_status"] == "SURPLUS"


def test_daily_reconciliation_persistence_and_retrieval(temp_db):
    ledger = DailyReconciliationLedger(db_path=temp_db)
    res = ledger.compute_daily_reconciliation(target_date="2026-11-09", persist=True)
    hash_val = res["audit_seal"]["hash"]

    # Retrieve from DB
    persisted = ledger.get_persisted_day("2026-11-09")
    assert persisted is not None
    assert persisted["day"] == "2026-11-09"
    assert persisted["audit_seal"]["hash"] == hash_val


def test_api_reconciliation_endpoint():
    client = TestClient(app)
    resp = client.get("/api/miner/reconciliation/daily")
    assert resp.status_code == 200
    data = resp.json()
    assert "day" in data
    assert "mining_ledger" in data
    assert "p2pool_variance" in data
    assert "audit_seal" in data
    assert data["audit_seal"]["algorithm"] == "SHA-256"


def test_api_reconciliation_invalid_date():
    client = TestClient(app)
    resp = client.get("/api/miner/reconciliation/daily?date=invalid-date-format")
    assert resp.status_code == 400
    assert "Data inválida" in resp.json()["detail"]

