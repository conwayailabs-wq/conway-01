"""Offline tests for SolanaAdapter.execute_arbitrage_route (Phase 41b).

These tests never touch the wire: quotes, execution and balance probing are
injected. They prove the fail-closed contract of the delegated arbitrage
executor: refuse / edge_gone / route_aborted paths never sign, and the happy
path broadcasts exactly one tx per hop.
"""

from __future__ import annotations

import time

import pytest

from config import config
from finance.solana_adapter import SolanaAdapter
from tests.strict_quote import strict_quote

SOL_MINT = "So11111111111111111111111111111111111111112"
A_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"  # BONK
B_MINT = "4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R"  # RAY

START = 5_000_000  # 0.005 SOL in lamports
GAS = 500_000  # 0.0005 SOL gas


def _opp(outs=(1_000_000, 2_000_000, 6_000_000)):
    """A triangular opportunity SOL -> BONK -> RAY -> SOL (atomic units)."""
    hops = [
        {"input_mint": SOL_MINT, "output_mint": A_MINT, "in_amount": START, "out_amount": outs[0]},
        {"input_mint": A_MINT, "output_mint": B_MINT, "in_amount": outs[0], "out_amount": outs[1]},
        {"input_mint": B_MINT, "output_mint": SOL_MINT, "in_amount": outs[1], "out_amount": outs[2]},
    ]
    return {
        "route": [SOL_MINT, A_MINT, B_MINT, SOL_MINT],
        "route_label": "So1111->DezXAZ->4k3Dyj->So1111",
        "start_amount_atomic": START,
        "final_amount_atomic": outs[2],
        "gas_atomic": GAS,
        "net_profit_atomic": outs[2] - START - GAS,
        "hops": hops,
    }


def _quote_fn(final_out):
    """Injection seam: fresh quotes that reproduce a profitable round trip."""
    def q(src, dst, amt):
        if src == SOL_MINT:
            return {"outAmount": 1_000_000}
        if src == A_MINT:
            return {"outAmount": 2_000_000}
        return {"outAmount": final_out}
    return q


class RecordingExecutor:
    """Injection seam: records broadcast calls, optionally fails on leg N."""

    def __init__(self, fail_on: int | None = None):
        self.calls = []
        self.fail_on = fail_on

    def __call__(self, quote_response):
        self.calls.append(quote_response)
        if self.fail_on is not None and len(self.calls) >= self.fail_on:
            raise RuntimeError("broadcast exploded mid-route")
        return f"sig{len(self.calls)}"


@pytest.fixture(autouse=True)
def _broadcast_enabled(monkeypatch):
    # conftest pins ALLOW_ONCHAIN_BROADCAST=false; the executor tests need the
    # gate OPEN (offline: swap_executor/quote_fn are injected, no real I/O).
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", True)


@pytest.fixture(autouse=True)
def _no_daily_cap(monkeypatch):
    monkeypatch.setattr(config, "ARBITRAGE_MAX_TRADES_PER_DAY", -1)


@pytest.fixture(autouse=True)
def _validated_sol_quote(monkeypatch):
    # H-1 (2026-10): the execution boundary values the notional with a fresh,
    # validated SOL quote (economic_core.sol_price.get_sol_spend_price), never
    # the configured fallback price. Offline, the tests supply one explicitly.
    import economic_core.sol_price as sp
    monkeypatch.setattr(sp, "get_sol_spend_quote", strict_quote(105.0))


@pytest.fixture
def adapter() -> SolanaAdapter:
    return SolanaAdapter()


def _probe():
    return 1.0  # 1 SOL — comfortably above notional + 0.01 reserve


# ---------------------------------------------------------------------------
# Refusals (nothing signed)
# ---------------------------------------------------------------------------

def test_broadcast_disabled_refuses_before_any_quote(adapter, monkeypatch):
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", False)
    rec = RecordingExecutor()
    res = adapter.execute_arbitrage_route(
        _opp(), quote_fn=_quote_fn(6_000_000), swap_executor=rec, balance_probe=_probe
    )
    assert res["ok"] is False and res["status"] == "refused"
    assert rec.calls == []


def test_notional_cap_refuses_without_quoting(adapter, monkeypatch):
    monkeypatch.setattr(config, "ARBITRAGE_MAX_SOL_PER_TRADE", 0.004)
    rec = RecordingExecutor()
    res = adapter.execute_arbitrage_route(
        _opp(), quote_fn=_quote_fn(6_000_000), swap_executor=rec, balance_probe=_probe
    )
    assert res["ok"] is False and res["status"] == "refused"
    assert "cap" in res["message"].lower()
    assert rec.calls == []


def test_daily_cap_zero_refuses(adapter, monkeypatch):
    monkeypatch.setattr(config, "ARBITRAGE_MAX_TRADES_PER_DAY", 0)
    rec = RecordingExecutor()
    res = adapter.execute_arbitrage_route(
        _opp(), quote_fn=_quote_fn(6_000_000), swap_executor=rec, balance_probe=_probe
    )
    assert res["ok"] is False and res["status"] == "refused"
    assert rec.calls == []


def test_daily_cap_counts_prior_executions(adapter, monkeypatch):
    from database import get_db

    monkeypatch.setattr(config, "ARBITRAGE_MAX_TRADES_PER_DAY", 1)
    with get_db() as conn:
        conn.execute(
            "INSERT INTO audit_logs (log_type, level, message, details_json, timestamp,"
            " previous_hash, log_hash) VALUES (?,?,?,?,?,?,?)",
            ("ARBITRAGE_EXECUTED", "INFO", "earlier trade", "{}", time.time(), "g", "h"),
        )
        conn.commit()
    rec = RecordingExecutor()
    res = adapter.execute_arbitrage_route(
        _opp(), quote_fn=_quote_fn(6_000_000), swap_executor=rec, balance_probe=_probe
    )
    assert res["ok"] is False and res["status"] == "refused"
    assert res.get("trades_today") == 1
    assert rec.calls == []


def test_gas_reserve_refuses(adapter):
    rec = RecordingExecutor()
    res = adapter.execute_arbitrage_route(
        _opp(), quote_fn=_quote_fn(6_000_000), swap_executor=rec, balance_probe=lambda: 0.011
    )
    assert res["ok"] is False and res["status"] == "refused"
    assert rec.calls == []


def test_malformed_opportunity_refuses(adapter):
    rec = RecordingExecutor()
    res = adapter.execute_arbitrage_route(
        {"hops": [], "start_amount_atomic": 0},
        quote_fn=_quote_fn(6_000_000), swap_executor=rec, balance_probe=_probe,
    )
    assert res["ok"] is False and res["status"] == "refused"
    assert rec.calls == []


# ---------------------------------------------------------------------------
# Edge re-proof (nothing signed)
# ---------------------------------------------------------------------------

def test_edge_gone_aborts_with_capital_untouched(adapter):
    # Fresh route nets -100_000 lamports: the scanned edge evaporated.
    rec = RecordingExecutor()
    res = adapter.execute_arbitrage_route(
        _opp(outs=(1_000_000, 2_000_000, 5_400_000)),
        quote_fn=_quote_fn(5_400_000), swap_executor=rec, balance_probe=_probe,
    )
    assert res["ok"] is False and res["status"] == "edge_gone"
    assert res.get("fresh_net_atomic") == -100_000
    assert rec.calls == []


def test_quote_error_fails_closed_before_signing(adapter):
    def bad_quote(src, dst, amt):
        raise RuntimeError("Jupiter is down")

    rec = RecordingExecutor()
    res = adapter.execute_arbitrage_route(
        _opp(), quote_fn=bad_quote, swap_executor=rec, balance_probe=_probe
    )
    assert res["ok"] is False and res["status"] == "edge_gone"
    assert rec.calls == []


def test_below_min_profit_floor_aborts(adapter, monkeypatch):
    monkeypatch.setattr(config, "ARBITRAGE_MIN_PROFIT_BPS", 15)
    # Fresh net +6_000 lamports on 5_000_000 start = +1.2bps < 15bps floor
    # (floor = 7_500 lamports).
    rec = RecordingExecutor()
    res = adapter.execute_arbitrage_route(
        _opp(outs=(1_000_000, 2_000_000, 5_506_000)),
        quote_fn=_quote_fn(5_506_000), swap_executor=rec, balance_probe=_probe,
    )
    assert res["ok"] is False and res["status"] == "edge_gone"
    assert rec.calls == []


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

def test_happy_path_broadcasts_one_tx_per_leg(adapter):
    rec = RecordingExecutor()
    res = adapter.execute_arbitrage_route(
        _opp(), quote_fn=_quote_fn(6_000_000), swap_executor=rec, balance_probe=_probe
    )
    assert res["ok"] is True and res["status"] == "executed"
    assert res["txids"] == ["sig1", "sig2", "sig3"]
    assert res["estimated_net_profit_sol"] == pytest.approx(0.0005)
    # Each executed quote must be the fresh re-proof quote (same edge).
    assert [int(q["outAmount"]) for q in rec.calls] == [1_000_000, 2_000_000, 6_000_000]


def test_mid_route_failure_reports_stranded_position(adapter):
    # Leg 2 (index 1: BONK->RAY) explodes AFTER leg 1 was broadcast.
    rec = RecordingExecutor(fail_on=2)
    res = adapter.execute_arbitrage_route(
        _opp(), quote_fn=_quote_fn(6_000_000), swap_executor=rec, balance_probe=_probe
    )
    assert res["ok"] is False and res["status"] == "route_aborted"
    assert res["txids"] == ["sig1"]
    assert res["entry_txid"] == "sig1"
    assert res["stranded_position"] == {"mint": B_MINT, "amount_atomic": 2_000_000}
    assert len(rec.calls) == 2  # entry went out, exit leg failed


def test_no_validated_sol_quote_refuses_before_signing(adapter, monkeypatch):
    """H-1: without a fresh SOL quote the notional cannot be authorized."""
    import economic_core.sol_price as sp
    monkeypatch.setattr(sp, "get_sol_spend_quote", strict_quote(0.0))
    rec = RecordingExecutor()
    res = adapter.execute_arbitrage_route(
        _opp(), quote_fn=_quote_fn(5_400_000), swap_executor=rec, balance_probe=_probe,
    )
    assert res["ok"] is False and res["status"] == "refused"
    # refused BEFORE anything is signed: no valid quote => the spend cannot be valued
    assert "cannot be valued" in res["message"] and rec.calls == []
