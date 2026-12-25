"""Automaton-mode owner withdrawal must honour the autonomous remit opt-in + cap.

Audit 2026-10-14: with MAINNET_AUTOMATON_MODE=true, stage_usdc_transfer stages
READY and economy.stage_owner_withdrawal executed it immediately, ignoring
PROFIT_REMIT_AUTONOMOUS (default off) and PROFIT_REMIT_AUTONOMOUS_MAX_USD.
Prod paid 9 "profit" withdrawals (19.78 USDC) that way with zero real revenue.
Now: auto-execute only when opted in AND amount + autonomous remits in the last
24h fit the cap; otherwise the row goes back to PENDING_APPROVAL (human gate).
Isolated temp DB, wallet calls faked: no signing, no network.
"""
from __future__ import annotations

import time
from unittest import mock

import pytest

CREATOR = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    import database
    import economy
    from config import config
    from wallet import agent_wallet

    db = tmp_path / "remit_cap.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    database.init_db()

    monkeypatch.setattr("finance.get_finance_adapter", lambda: mock.Mock(is_real_money=False))
    monkeypatch.setattr(config, "CREATOR_PAYOUT_WALLET", CREATOR, raising=False)
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True, raising=False)
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", False, raising=False)
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 2.0, raising=False)
    monkeypatch.setattr(economy, "get_agent", lambda aid: {"bucket_agent_profit": 50.0})
    monkeypatch.setattr(agent_wallet, "get_public_address", lambda aid=None: "")

    def _stage(recipient, amount, task_step_id="", agent_id=None):
        tx_id = f"tx_{time.time_ns()}"
        with database.get_db() as conn:
            conn.execute("INSERT INTO transactions (id, tx_type, amount, recipient, status, timestamp, agent_id,"
                         " approved_by_human) VALUES (?, 'USDC_TRANSFER', ?, ?, 'READY', ?, ?, 0)",
                         (tx_id, amount, recipient, time.time(), agent_id))
            conn.commit()
        return {"id": tx_id, "status": "READY", "amount": amount}

    executed = []

    def _execute(tx_id, source=None):
        executed.append(tx_id)
        with database.get_db() as conn:
            conn.execute("UPDATE transactions SET status = 'COMPLETED' WHERE id = ?", (tx_id,))
            conn.commit()
        return {"id": tx_id, "status": "COMPLETED"}

    monkeypatch.setattr(agent_wallet, "stage_usdc_transfer", _stage)
    monkeypatch.setattr(agent_wallet, "execute_approved_transaction", _execute)
    return economy, config, executed


def _status(tx_id):
    from database import get_db

    with get_db() as conn:
        return conn.execute("SELECT status FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


def test_without_opt_in_automaton_mode_does_not_execute(env):
    economy, _, executed = env
    tx = economy.stage_owner_withdrawal(1.0, agent_id="conway-01")
    assert executed == []
    assert tx["status"] == "PENDING_APPROVAL" == _status(tx["id"])


def test_opt_in_within_cap_executes(env, monkeypatch):
    economy, config, executed = env
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True, raising=False)
    tx = economy.stage_owner_withdrawal(1.5, agent_id="conway-01")
    assert executed == [tx["id"]]
    assert tx["status"] == "COMPLETED"


def test_opt_in_above_cap_waits_for_human(env, monkeypatch):
    economy, config, executed = env
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True, raising=False)
    tx = economy.stage_owner_withdrawal(2.5, agent_id="conway-01")
    assert executed == []
    assert _status(tx["id"]) == "PENDING_APPROVAL"


def test_daily_cap_counts_previous_autonomous_remits(env, monkeypatch):
    economy, config, executed = env
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True, raising=False)
    first = economy.stage_owner_withdrawal(1.5, agent_id="conway-01")
    second = economy.stage_owner_withdrawal(1.0, agent_id="conway-01")   # 1.5 + 1.0 > 2.0
    assert executed == [first["id"]]
    assert _status(second["id"]) == "PENDING_APPROVAL"


def test_zero_cap_never_executes(env, monkeypatch):
    economy, config, executed = env
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True, raising=False)
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 0.0, raising=False)
    tx = economy.stage_owner_withdrawal(0.5, agent_id="conway-01")
    assert executed == []
    assert _status(tx["id"]) == "PENDING_APPROVAL"
