"""Phase SURVIVAL-3 — position monitor + sell leg (no real money).

SELL branch is validated with a stubbed swap: SELL_TOKEN proposals route
to execute_jupiter_sell (mocked) instead of the BUY path.
"""
import sqlite3
import tempfile
import os


def _isolated_db(monkeypatch):
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    monkeypatch.setenv("CONWAY_DB_PATH", tmp.name)
    import database

    database._DB_PATH = tmp.name
    database.init_db()
    return tmp.name


def test_check_position_no_basis_holds(monkeypatch):
    _isolated_db(monkeypatch)
    from economic_core.position_monitor import check_position

    out = check_position("So11111111111111111111111111111111111111112", "ghost")
    assert out["action"] == "HOLD"
    assert out["reason"] == "no_cost_basis"


def test_stage_sell_dedupe(monkeypatch):
    _isolated_db(monkeypatch)
    from economic_core.position_monitor import stage_sell_proposal
    from config import config

    monkeypatch.setattr(config, "TRADING_AUTO_EXECUTE", False)
    mint = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
    info = {"live_price": 0.30, "value_usdc": 0.25, "pnl_pct": 20.0,
            "reason": "pnl 20.0% >= +15.0%"}
    first = stage_sell_proposal(mint, info, "conway-01")
    assert first["proposed"] is True
    assert first["status"] == "PENDING_APPROVAL"
    second = stage_sell_proposal(mint, info, "conway-01")
    assert second["proposed"] is False
    assert second["reason"] == "sell_already_staged"


def test_execute_sell_routes_to_sell_fn(monkeypatch):
    _isolated_db(monkeypatch)
    from config import config
    import economic_core.trade_execution as tex
    import finance.jupiter_swap as jsw

    monkeypatch.setattr(config, "TRADING_AUTO_EXECUTE", True)
    # execute_trade_swap enforces the per-trade cap (amount > cap -> rejected)
    # and the USDC dust floor (amount < TRADING_MIN_SELL_USDC [0.50] -> rejected).
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 1.00)
    monkeypatch.setattr(
        "security.mainnet_gate.assert_mainnet_ready", lambda: None, raising=False,
    )
    monkeypatch.setattr(
        "security.multisig.require_multisig", lambda *a, **k: None, raising=False,
    )
    monkeypatch.setattr(
        "skills.memecoins.real_risk.fetch_mint_facts",
        lambda m: {"ok": True, "decimals": 6},
    )
    called = {}

    def _fake_sell(mint, tokens, decs, pubkey, signer):
        called["mint"] = mint
        called["tokens"] = tokens
        return "SELLTXID123"

    monkeypatch.setattr(jsw, "execute_jupiter_sell", _fake_sell)
    # make trade_execution see the patched fn
    import finance.jupiter_swap
    monkeypatch.setattr(
        "finance.jupiter_swap.execute_jupiter_sell", _fake_sell, raising=False,
    )

    class _Signer:
        def get_public_key(self):
            return "WALLET"

    proposal = {"id": "sel_test1", "mint": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
                "amount_usdc": 0.60, "price_usd": 0.60, "action": "SELL_TOKEN"}
    # Execution atomically claims READY -> SUBMITTED, so the row must exist.
    import time
    from database import get_db
    from economic_core.trading_engine import _ensure_table

    _ensure_table()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict, risk_score,"
            " price_usd, amount_usdc, status, metadata, created_at)"
            " VALUES (?, 'conway-01', ?, 'SELL_TOKEN', 'SAFE', 10, 0.60, 0.60, 'READY', '{}', ?)",
            (proposal["id"], proposal["mint"], time.time()),
        )
        conn.commit()
    out = tex.execute_trade_swap(proposal, _Signer())
    assert out["ok"] is True
    assert out["txid"] == "SELLTXID123"
    assert called["mint"].startswith("JUPy")
    # 0.60 USDC @ 0.60 = 1.0 token
    assert abs(called["tokens"] - 1.0) < 1e-9


def test_execute_sell_below_usdc_floor_rejected(monkeypatch):
    _isolated_db(monkeypatch)
    from config import config
    import economic_core.trade_execution as tex

    monkeypatch.setattr(config, "TRADING_AUTO_EXECUTE", True)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 1.00)
    monkeypatch.setattr(config, "TRADING_MIN_SELL_USDC", 0.50)

    class _Signer:
        def get_public_key(self):
            return "WALLET"

    proposal = {"id": "sel_test_dust", "mint": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
                "amount_usdc": 0.25, "price_usd": 0.25, "action": "SELL_TOKEN"}
    import time
    from database import get_db
    from economic_core.trading_engine import _ensure_table

    _ensure_table()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict, risk_score,"
            " price_usd, amount_usdc, status, metadata, created_at)"
            " VALUES (?, 'conway-01', ?, 'SELL_TOKEN', 'SAFE', 10, 0.25, 0.25, 'READY', '{}', ?)",
            (proposal["id"], proposal["mint"], time.time()),
        )
        conn.commit()

    out = tex.execute_trade_swap(proposal, _Signer())
    assert out["ok"] is False
    assert "below USDC dust floor" in out["reason"]
