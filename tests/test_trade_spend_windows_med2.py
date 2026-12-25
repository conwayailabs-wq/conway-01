"""MED-2 (audit 2026-10-13): the trade path only had the per-trade USD cap.
execute_trade_swap never looked at the hourly/daily USD windows, so N READY
BUY proposals, each under TRADING_MAX_PROPOSE_USDC, could drain the wallet one
by one. BUY spends now count in the windows and are refused (left READY) when
a window is full; transfers see trade spends too.
Hermetic: isolated DB, stubbed quote / gates / Jupiter, no network."""
import json
import time
import uuid

import pytest

from config import config
from tests.strict_quote import strict_quote

PX = 100.0


@pytest.fixture(autouse=True)
def _wired(monkeypatch, tmp_path):
    db = str(tmp_path / "med2.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db)
    import database

    database._DB_PATH = db
    database.init_db()
    from economic_core import trading_engine as te

    te._ensure_table()
    import economic_core.sol_price as sp
    import economic_core.trade_execution as tex
    import finance.jupiter_swap as jsw

    monkeypatch.setattr(sp, "get_sol_spend_quote", strict_quote(PX))
    monkeypatch.setattr("security.mainnet_gate.assert_mainnet_ready", lambda: None, raising=False)
    monkeypatch.setattr("security.multisig.require_multisig", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 2.0)
    monkeypatch.setattr(config, "PER_TX_LIMIT_USD", 5.0)
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 3.0)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 10.0)
    from agents_store import update_agent
    update_agent("conway-01", {"budget_per_tx_usd": None, "budget_hourly_usd": None,
                               "budget_daily_usd": None})
    calls = []

    def _fake_buy(amount_sol, mint, pubkey, signer):
        calls.append(amount_sol)
        return f"SIG_{len(calls)}"

    monkeypatch.setattr(jsw, "execute_jupiter_swap_generic", _fake_buy)
    monkeypatch.setattr(tex, "execute_jupiter_swap_generic", _fake_buy, raising=False)
    return tex, calls


class _Signer:
    def get_public_key(self):
        return "WALLET"


def _ready_buy(amount_usdc, agent_id="conway-01"):
    from database import get_db
    from solders.keypair import Keypair

    pid = f"m2_{uuid.uuid4().hex[:10]}"
    mint = str(Keypair().pubkey())
    with get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict, risk_score,"
            " price_usd, amount_usdc, status, metadata, created_at)"
            " VALUES (?, ?, ?, 'BUY_MEMECOIN', 'SAFE', 10, 0.001, ?, 'READY', '{}', ?)",
            (pid, agent_id, mint, amount_usdc, time.time()))
        conn.commit()
    return {"id": pid, "mint": mint, "amount_usdc": amount_usdc, "agent_id": agent_id,
            "price_usd": 0.001, "action": "BUY_MEMECOIN"}


def _status(pid):
    from database import get_db
    with get_db() as conn:
        return conn.execute("SELECT status FROM trade_proposals WHERE id = ?", (pid,)).fetchone()[0]


def test_sub_cap_buys_stop_at_the_hourly_window(_wired):
    tex, calls = _wired
    results = [tex.execute_trade_swap(_ready_buy(1.5), _Signer()) for _ in range(4)]
    assert [r["ok"] for r in results] == [True, True, False, False]  # 1.5 + 1.5 = $3 hourly
    assert len(calls) == 2
    assert "Hourly spending limit" in results[2]["reason"]


def test_window_block_leaves_proposal_ready(_wired):
    tex, _calls = _wired
    tex.execute_trade_swap(_ready_buy(2.0), _Signer())
    blocked = _ready_buy(2.0)
    out = tex.execute_trade_swap(blocked, _Signer())
    assert out["ok"] is False and out["reason"] != "replay_prevented"
    assert _status(blocked["id"]) == "READY"


def test_executed_buy_counts_in_transfer_windows(_wired):
    tex, _calls = _wired
    assert tex.execute_trade_swap(_ready_buy(2.0), _Signer())["ok"] is True
    from guardrails import guardrails
    assert guardrails.get_hourly_spent() == pytest.approx(2.0)
    assert guardrails.spend_cap_violation(1.5, "USDC_TRANSFER", "conway-01") \
        == "Hourly spending limit ($3.00) reached!"


def test_buys_by_another_agent_count_wallet_wide(_wired):
    tex, calls = _wired
    assert tex.execute_trade_swap(_ready_buy(2.0, "conway-01"), _Signer())["ok"] is True
    out = tex.execute_trade_swap(_ready_buy(2.0, "other-agent"), _Signer())
    assert out["ok"] is False and len(calls) == 1


def test_claim_records_the_valued_spend(_wired):
    tex, _calls = _wired
    p = _ready_buy(1.0)
    tex.execute_trade_swap(p, _Signer())
    from database import get_db
    with get_db() as conn:
        meta = json.loads(conn.execute("SELECT metadata FROM trade_proposals WHERE id = ?",
                                       (p["id"],)).fetchone()[0])
    assert meta["spend_usd_micros"] >= 1_000_000 and meta["claimed_at"] > 0


def test_autonomous_loop_keeps_window_blocked_buy_ready(_wired, monkeypatch):
    # Review 2026-10-13: execute_ready_proposals turned every ok=False into
    # FAILED, so a full window killed the buy instead of deferring it.
    import finance
    from economic_core import trading_engine as te

    class _Real:
        is_real_money = True
        key_manager = _Signer()

    monkeypatch.setattr(config, "TRADING_AUTO_EXECUTE", True)
    monkeypatch.setattr(finance, "get_finance_adapter", lambda: _Real())
    first, second = _ready_buy(2.0), _ready_buy(2.0)
    te.execute_ready_proposals()
    statuses = sorted([_status(first["id"]), _status(second["id"])])
    assert statuses == ["EXECUTED", "READY"]
