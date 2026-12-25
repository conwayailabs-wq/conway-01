"""Phase LEARN-1 — trade memory recall (no real money).

A mint with FAILED history is vetoed by memory (Gate 0d) even though it
is a VALID mint that passes the format gate.
"""
import sqlite3
import tempfile
import time


def _isolated_db(monkeypatch):
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    monkeypatch.setenv("CONWAY_DB_PATH", tmp.name)
    import database

    database._DB_PATH = tmp.name
    database.init_db()
    return tmp.name


MINT = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"


def _seed_failed(mint=MINT, n=1, status="FAILED"):
    import database

    database.init_db()
    with database.get_db() as conn:
        try:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS trade_proposals (
                    id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, mint TEXT NOT NULL,
                    action TEXT NOT NULL, verdict TEXT NOT NULL, risk_score REAL NOT NULL,
                    price_usd REAL NOT NULL, amount_usdc REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
                    metadata TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL)"""
            )
            conn.commit()
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        for i in range(n):
            conn.execute(
                "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict,"
                " risk_score, price_usd, amount_usdc, status, metadata, created_at)"
                " VALUES (?, 'conway-01', ?, 'BUY_MEMECOIN', 'MODERATE', 40.0,"
                " 0.001, 0.25, ?, '{}', ?)",
                (f"t{i}_{time.time_ns()}", mint, status, time.time()),
            )
        conn.commit()


def test_recall_empty_no_history(monkeypatch):
    _isolated_db(monkeypatch)
    from economic_core.trade_memory import recall_mint_history, should_skip_mint

    assert recall_mint_history(MINT)["trades"] == 0
    assert should_skip_mint(MINT) == {"skip": False, "reason": "no_history"}


def test_failed_history_vetoes(monkeypatch):
    _isolated_db(monkeypatch)
    from economic_core.trade_memory import should_skip_mint

    _seed_failed()
    out = should_skip_mint(MINT)
    assert out["skip"] is True
    assert "failed" in out["reason"]


def test_chronic_fails_vetoes(monkeypatch):
    _isolated_db(monkeypatch)
    from economic_core.trade_memory import should_skip_mint
    import database

    # 6 FAILED, flip the 3 most recent to EXECUTED => last=EXECUTED but
    # 3 FAILED remain => chronic_fails_3 path must veto.
    _seed_failed(n=6)
    with database.get_db() as conn:
        conn.execute(
            "UPDATE trade_proposals SET status='EXECUTED' "
            "WHERE id IN (SELECT id FROM trade_proposals "
            "ORDER BY created_at DESC LIMIT 3)"
        )
        conn.commit()
    out = should_skip_mint(MINT)
    assert out["skip"] is True, out
    assert "chronic" in out["reason"]


def test_propose_policy_blocks_before_memory(monkeypatch):
    _isolated_db(monkeypatch)
    from unittest.mock import Mock
    from config import config
    from economic_core import trade_memory, trading_engine

    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", True)
    _seed_failed()
    recall = Mock(side_effect=AssertionError("Policy must block before recall"))
    score = Mock(side_effect=AssertionError("No market queries allowed"))
    monkeypatch.setattr(trade_memory, "should_skip_mint", recall)
    monkeypatch.setattr(trading_engine, "score_token", score)

    out = trading_engine.propose_trade(MINT, 0.25, agent_id="conway-01")
    assert out == {"proposed": False,
                   "reason": "casino trades disabled (Arbitrage only)"}
    recall.assert_not_called()
    score.assert_not_called()


def test_propose_gate_0d_blocks_failed_mint(monkeypatch):
    _isolated_db(monkeypatch)
    from unittest.mock import Mock
    from config import config
    from economic_core import trading_engine

    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", True)
    _seed_failed()
    # Isolate the downstream memory gate, not a production authorization.
    # monkeypatch restores the real closed policy after this test.
    monkeypatch.setattr(trading_engine, "_proposal_policy_reason", lambda: "")
    score = Mock(side_effect=AssertionError("Memory veto must precede market queries"))
    monkeypatch.setattr(trading_engine, "score_token", score)
    out = trading_engine.propose_trade(MINT, 0.25, agent_id="conway-01")
    assert out == {"proposed": False, "reason": "memory:last_failed"}
    score.assert_not_called()


def test_evaluate_skips_memory_condemned(monkeypatch):
    _isolated_db(monkeypatch)
    from config import config
    from economic_core.trading_engine import evaluate_candidates

    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", True)
    _seed_failed()
    out = evaluate_candidates([MINT], top=3, include_watchlist=False)
    assert out["evaluated"] == 0
    assert out["pareto_stats"]["memory_skip"] == 1
