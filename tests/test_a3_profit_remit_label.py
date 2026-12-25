"""Tests for A3: profit_remit logs accurate label/message while staying fail-closed."""
from __future__ import annotations

from unittest.mock import patch

from config import config
from database import get_db, init_db
from agent_core.profit_remit import check_and_stage


def _configure_remit_env(monkeypatch):
    monkeypatch.setattr(config, "PROFIT_AUTO_REMIT_ENABLED", True, raising=False)
    monkeypatch.setattr(config, "SOL_FIRST_STRATEGY_ENABLED", False, raising=False)
    monkeypatch.setattr(config, "PROFIT_REMIT_THRESHOLD_USDC", 1.0, raising=False)
    monkeypatch.setattr(config, "PROFIT_REMIT_COOLDOWN_SECONDS", 0.0, raising=False)
    monkeypatch.setattr(config, "CREATOR_PAYOUT_WALLET", "AbidYzgPzgxfb87xcvHiLerVf1YZCcf284CoAqpjAJce", raising=False)
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False, raising=False)


def test_reconciled_zero_check_stays_blocked_with_accurate_label(tmp_path, monkeypatch):
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "a3_rec.db"))
    init_db()
    _configure_remit_env(monkeypatch)

    with patch("agent_core.profit_remit.get_agent", return_value={"bucket_agent_profit": 50.0}), \
         patch("finance.reconciliation_state.is_real_money", return_value=True), \
         patch(
             "finance.reconciliation_state.check_profit_withdrawal",
             return_value=(False, "profit withdrawal blocked: amount must be finite and positive", {"status": "RECONCILED"}),
         ):
        res = check_and_stage("conway-01")

    assert res["staged"] is False
    assert "finite and positive" in res["reason"]

    with get_db() as conn:
        row = conn.execute(
            "SELECT log_type, message FROM audit_logs ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert row is not None
    assert row["log_type"] == "PROFIT_REMIT_BLOCKED_FAIL_CLOSED"
    assert "RECONCILED" in row["message"]
    assert "finite and positive" in row["message"]


def test_unreconciled_stays_blocked_with_unreconciled_label(tmp_path, monkeypatch):
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "a3_unrec.db"))
    init_db()
    _configure_remit_env(monkeypatch)

    with patch("agent_core.profit_remit.get_agent", return_value={"bucket_agent_profit": 50.0}), \
         patch("finance.reconciliation_state.is_real_money", return_value=True), \
         patch(
             "finance.reconciliation_state.check_profit_withdrawal",
             return_value=(False, "profit withdrawal blocked: accounting UNRECONCILED (stale)", {"status": "UNRECONCILED"}),
         ):
        res = check_and_stage("conway-01")

    assert res["staged"] is False
    with get_db() as conn:
        row = conn.execute(
            "SELECT log_type, message FROM audit_logs ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert row is not None
    assert row["log_type"] == "PROFIT_REMIT_BLOCKED_UNRECONCILED"
