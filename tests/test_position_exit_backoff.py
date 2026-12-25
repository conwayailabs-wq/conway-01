"""
tests/test_position_exit_backoff.py
===================================
Position exits (SURVIVAL-3) — anti-storm + spend-cap correctness.
Hermetic: temp DB, stubbed swap, no network, no chain.

Forensic 2026-09-19 (live data/conway_agent.db):
  * 27 SELL_TOKEN attempts in 24h on the SAME two mints (~one pair every 5-8
    min, forever): a FAILED/REJECTED exit was re-staged every cycle, each one
    burning a Jupiter quote and a broadcast attempt. stage_sell_proposal INSERTs
    directly into trade_proposals, so it bypassed every propose_trade gate;
  * 14 of those attempts died as "amount X exceeds cap Y": the BUY spend cap was
    applied to FULL-POSITION sells, so a position that grew past the cap could
    never be exited at all.

Contract under test:
  - dust positions below TRADING_MIN_SELL_SOL are not staged (they cannot pay
    for their own exit);
  - a recent SELL attempt (whatever its outcome) arms SELL_RETRY_BACKOFF_SECONDS;
  - the backoff window expiring re-arms staging;
  - the spend cap still blocks oversized BUYS but no longer blocks SELL exits.
"""
from __future__ import annotations

import tempfile
import time

import pytest

from config import config
from tests.strict_quote import strict_quote


@pytest.fixture
def isolated_db(monkeypatch):
    """Own temp DB + deterministic exit knobs (never the operator's .env)."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    monkeypatch.setenv("CONWAY_DB_PATH", tmp.name)
    import database

    # NOTE: `database._DB_PATH` does not exist (get_db_file() resolves the env
    # var, then the data/ default — there is no module-level override). Patching
    # it with monkeypatch.setattr(..., raising=True) therefore ERRORED whenever
    # this file ran alone, and only "worked" in a full-suite run because other
    # modules assign that stale attribute as a side effect
    # (test_family / test_trading_engine / test_skill_evolution do
    # `database._DB_PATH = db`). The env var below is the supported override, so
    # the phantom patch is gone: this file is now order-independent.
    database.init_db()

    monkeypatch.setattr(config, "TRADING_AUTO_EXECUTE", False)
    monkeypatch.setattr(config, "TRADING_MIN_SELL_SOL", 0.05)
    monkeypatch.setattr(config, "SELL_RETRY_BACKOFF_SECONDS", 3600.0)
    return tmp.name


MINT = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
OTHER_MINT = "So11111111111111111111111111111111111111112"


def _sell_row_count(mint: str, agent_id: str = "conway-01") -> int:
    from database import get_db

    with get_db() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM trade_proposals WHERE agent_id = ? AND mint = ? "
            "AND action = 'SELL_TOKEN'",
            (agent_id, mint),
        ).fetchone()[0]


def _info(value: float, pnl: float = 20.0) -> dict:
    return {"live_price": 0.30, "value_usdc": value, "pnl_pct": pnl,
            "reason": f"pnl {pnl}% >= +8.0%"}


# ── dust floor ──────────────────────────────────────────────────────────────


def test_dust_position_is_not_staged(isolated_db):
    from economic_core.position_monitor import stage_sell_proposal

    out = stage_sell_proposal(MINT, _info(0.0034), "conway-01")

    assert out["proposed"] is False
    assert out["reason"] == "below_dust_floor"
    assert _sell_row_count(MINT) == 0


def test_position_above_the_floor_is_staged(isolated_db):
    from economic_core.position_monitor import stage_sell_proposal

    out = stage_sell_proposal(MINT, _info(0.50), "conway-01")

    assert out["proposed"] is True
    assert out["status"] == "PENDING_APPROVAL"
    assert _sell_row_count(MINT) == 1


def test_dust_floor_can_be_disabled_by_the_operator(isolated_db, monkeypatch):
    from economic_core.position_monitor import stage_sell_proposal

    monkeypatch.setattr(config, "TRADING_MIN_SELL_SOL", 0.0)
    out = stage_sell_proposal(MINT, _info(0.0034), "conway-01")

    assert out["proposed"] is True


# ── retry backoff ────────────────────────────────────────────────────────────


def test_recent_failed_sell_arms_the_backoff(isolated_db):
    from database import get_db
    from economic_core.position_monitor import stage_sell_proposal

    first = stage_sell_proposal(MINT, _info(0.50), "conway-01")
    assert first["proposed"] is True
    # The swap failed / a human rejected it: exactly the live storm pattern.
    with get_db() as conn:
        conn.execute("UPDATE trade_proposals SET status = 'REJECTED' WHERE id = ?",
                     (first["proposal_id"],))
        conn.commit()

    again = stage_sell_proposal(MINT, _info(0.5123), "conway-01")

    assert again["proposed"] is False
    assert again["reason"] == "sell_retry_backoff"
    assert again["last_status"] == "REJECTED"
    assert again["retry_in_seconds"] > 0
    assert _sell_row_count(MINT) == 1, "no extra proposal may be inserted"


def test_backoff_does_not_leak_across_mints(isolated_db):
    from database import get_db
    from economic_core.position_monitor import stage_sell_proposal

    first = stage_sell_proposal(MINT, _info(0.50), "conway-01")
    with get_db() as conn:
        conn.execute("UPDATE trade_proposals SET status = 'FAILED' WHERE id = ?",
                     (first["proposal_id"],))
        conn.commit()

    other = stage_sell_proposal(OTHER_MINT, _info(0.50), "conway-01")

    assert other["proposed"] is True, "a different mint must not be throttled"
    assert _sell_row_count(OTHER_MINT) == 1


def test_backoff_expiry_allows_a_new_attempt(isolated_db):
    from database import get_db
    from economic_core.position_monitor import stage_sell_proposal

    first = stage_sell_proposal(MINT, _info(0.50), "conway-01")
    # Age the previous attempt beyond the window (instead of sleeping an hour).
    with get_db() as conn:
        conn.execute(
            "UPDATE trade_proposals SET status = 'FAILED', created_at = ? WHERE id = ?",
            (time.time() - 7200.0, first["proposal_id"]),
        )
        conn.commit()

    again = stage_sell_proposal(MINT, _info(0.5123), "conway-01")

    assert again["proposed"] is True
    assert _sell_row_count(MINT) == 2


def test_existing_ready_sell_still_wins_over_the_backoff(isolated_db):
    """The original dedupe semantics are preserved (READY/PENDING)."""
    from economic_core.position_monitor import stage_sell_proposal

    assert stage_sell_proposal(MINT, _info(0.50), "conway-01")["proposed"] is True
    second = stage_sell_proposal(MINT, _info(0.50), "conway-01")

    assert second["proposed"] is False
    assert second["reason"] == "sell_already_staged"


def test_zero_value_is_still_refused(isolated_db):
    from economic_core.position_monitor import stage_sell_proposal

    out = stage_sell_proposal(MINT, _info(0.0), "conway-01")

    assert out["proposed"] is False
    assert out["reason"] == "zero_value"


# ── spend cap: buys capped, exits not (regression) ─────────────────────────


@pytest.fixture
def wired_execution(monkeypatch, isolated_db):
    """trade_execution with gates mocked and both swap legs stubbed."""
    import economic_core.trade_execution as tex
    import finance.jupiter_swap as jsw
    import economic_core.sol_price as sol_price

    monkeypatch.setattr(sol_price, "get_sol_price", lambda *a, **k: 100.0)
    # T-1: the BUY leg converts USD -> SOL with the strict spend price only.
    monkeypatch.setattr(sol_price, "get_sol_spend_quote", strict_quote(100.0))

    monkeypatch.setattr("security.mainnet_gate.assert_mainnet_ready", lambda: None,
                        raising=False)
    monkeypatch.setattr("security.multisig.require_multisig", lambda *a, **k: None,
                        raising=False)
    monkeypatch.setattr("skills.memecoins.real_risk.fetch_mint_facts",
                        lambda m: {"ok": True, "decimals": 6}, raising=False)
    calls = {"sell": [], "buy": []}

    def _fake_sell(mint, tokens, decimals, pubkey, signer):
        calls["sell"].append((mint, tokens))
        return "SELL_SIG_123"

    def _fake_buy(amount_usdc, mint, pubkey, signer):
        calls["buy"].append((amount_usdc, mint))
        return "BUY_SIG_123"

    monkeypatch.setattr(jsw, "execute_jupiter_sell", _fake_sell)
    monkeypatch.setattr(jsw, "execute_jupiter_swap_generic", _fake_buy)
    return tex, calls


class _Signer:
    def get_public_key(self):
        return "WALLET"


def _stage_ready(proposal: dict) -> dict:
    """Execution only runs a proposal it can atomically claim READY -> SUBMITTED
    (Block 1 idempotency), so the row must really exist in trade_proposals."""
    from database import get_db
    from economic_core.trading_engine import _ensure_table

    _ensure_table()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict, risk_score,"
            " price_usd, amount_usdc, status, metadata, created_at)"
            " VALUES (?, 'conway-01', ?, ?, 'SAFE', 10, ?, ?, 'READY', '{}', ?)",
            (proposal["id"], proposal["mint"], proposal["action"], proposal["price_usd"],
             proposal["amount_usdc"], time.time()),
        )
        conn.commit()
    return proposal


def test_sell_larger_than_the_buy_cap_can_still_exit(wired_execution, monkeypatch):
    """Regression: the BUY cap must not trap a grown position forever."""
    tex, calls = wired_execution
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 0.20)
    proposal = _stage_ready({"id": "sel_big", "mint": MINT, "amount_usdc": 0.8883,
                             "price_usd": 0.0024788, "action": "SELL_TOKEN"})

    out = tex.execute_trade_swap(proposal, _Signer())

    assert out["ok"] is True
    assert out["txid"] == "SELL_SIG_123"
    assert calls["sell"], "the sell leg must actually run"
    assert calls["buy"] == [], "a sell must never route to the buy leg"


def test_buy_over_the_cap_is_still_blocked(wired_execution, monkeypatch):
    """The spend cap keeps protecting BUYS (unchanged)."""
    tex, calls = wired_execution
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 0.20)
    proposal = {"id": "buy_big", "mint": MINT, "amount_usdc": 0.50,
                "price_usd": 0.25, "action": "BUY_MEMECOIN"}

    out = tex.execute_trade_swap(proposal, _Signer())

    assert out["ok"] is False
    assert "exceeds cap" in out["reason"]
    assert calls["buy"] == []
    assert calls["sell"] == []


def test_buy_within_the_cap_still_executes(wired_execution, monkeypatch):
    tex, calls = wired_execution
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 0.20)
    proposal = _stage_ready({"id": "buy_ok", "mint": MINT, "amount_usdc": 0.10,
                             "price_usd": 0.25, "action": "BUY_MEMECOIN"})

    out = tex.execute_trade_swap(proposal, _Signer())

    assert out["ok"] is True
    # Execution converts the staged amount with the SOL price (stubbed 100.0).
    assert calls["buy"] == [(pytest.approx(0.001), MINT)]
