"""Reconciliation runs are bound to the wallet they describe (2026-10-14).

After the operator migrated the treasury (AwYd... -> 2FhK...), the latest
onchain_reconciliation_runs rows still describe the OLD wallet. A fresh
RECONCILED run of another wallet must not open the profit gate, and its
balance must not satisfy the controlled-mainnet reserve check.
Isolated temp DB only: no network, no signing.
"""
from __future__ import annotations

import json
import time

import pytest

from finance import reconciliation_state as rs

OLD = "AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc"
NEW = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    import database

    db = tmp_path / "binding.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    database.init_db()
    yield db


def _record_run(wallet, status="RECONCILED", lamports=50_000_000):
    from database import get_db

    with get_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS onchain_reconciliation_runs (run_id TEXT PRIMARY KEY, created_at REAL NOT NULL,"
                     " wallet TEXT NOT NULL, rpc TEXT NOT NULL, summary_json TEXT NOT NULL)")
        conn.execute("INSERT INTO onchain_reconciliation_runs VALUES (?,?,?,?,?)",
                     (f"run_{time.time_ns()}", time.time(), wallet, "test",
                      json.dumps({"reconciliation_status": status, "reconciliation_reason": "test",
                                  "distributable_profit_usdc": 1.0,
                                  "balance": {"onchain_now_lamports": lamports}})))
        conn.commit()


def _primary(pubkey):
    from security.wallet_registry import register_wallet

    register_wallet(agent_id="conway-01", label="self-owned", public_key=pubkey, make_primary=True)


def test_run_of_another_wallet_is_unreconciled(fresh_db):
    _primary(NEW)
    _record_run(OLD)
    st = rs.current_state()
    assert st["status"] == rs.UNRECONCILED
    assert "wallet" in st["reason"]
    ok, _, _ = rs.check_profit_withdrawal(0.5)
    assert not ok


def test_run_of_the_primary_wallet_still_counts(fresh_db):
    _primary(NEW)
    _record_run(NEW)
    assert rs.current_state()["status"] == rs.RECONCILED
    ok, _, _ = rs.check_profit_withdrawal(0.5)
    assert ok


def test_reserve_check_ignores_another_wallets_balance(fresh_db, monkeypatch):
    from config import config
    from security import mainnet_readiness as mr

    monkeypatch.setattr(config, "GAS_MIN_RESERVE_SOL", 0.01, raising=False)
    _primary(NEW)
    _record_run(OLD, lamports=50_000_000)
    checks = {c["id"]: c for c in mr.evaluate_controlled_mainnet(signer_health=lambda: {})["checks"]}
    assert not checks["reserve_min_valid"]["ok"]
    assert not checks["reconciliation_fresh_reconciled"]["ok"]

    _record_run(NEW, lamports=50_000_000)
    checks = {c["id"]: c for c in mr.evaluate_controlled_mainnet(signer_health=lambda: {})["checks"]}
    assert checks["reserve_min_valid"]["ok"]
    assert checks["reconciliation_fresh_reconciled"]["ok"]
