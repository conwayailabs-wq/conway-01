"""
tests/test_phase41_arbitrage_scanner.py
=======================================
Phase 41 — MEV Arbitrage Lite: arithmetic + fail-closed contract.

These tests are the "Automated Tests" row of the Phase 41 verification plan:
they prove the profit math is correct and that a losing route can NEVER build
a transaction. No network, no signing, no broadcast.
"""
from __future__ import annotations

import pytest

from config import config
from skills.finance import arbitrage_scanner as arb

SOL = arb.SOL_MINT
USDC = arb.USDC_MINT

GAS_ATOMIC = 500_000          # 0.0005 SOL
MIN_PROFIT_ATOMIC = 10_000    # 0.1% of a 0.01 SOL notional
START_ATOMIC = 10_000_000     # 0.01 SOL


class _FakeAdapter:
    """Stand-in for finance.solana_adapter.SolanaAdapter."""

    def __init__(self, sol_balance: float = 1.0, supports_exec: bool = True):
        self.sol_balance = sol_balance
        self.supports_exec = supports_exec
        self.executed: list = []

    def get_sol_balance(self) -> float:
        return self.sol_balance

    def execute_arbitrage_route(self, route, agent_id: str = ""):
        self.executed.append(route)
        return {"signature": "FAKE_SIG"}


def _rates(profit_bps: float = 600.0) -> dict:
    """Consistent triangle, except the last hop pays out `profit_bps` extra.

    Fair value: 1 SOL -> 100 USDC -> 100_000 BONK -> 1 SOL.
    Every other pair is deliberately unquotable so the scan only ever has one
    candidate route and the assertions stay deterministic.
    """
    return {
        (SOL, USDC): 100.0,
        (USDC, arb.DEFAULT_HOP_MINTS["BONK"]): 1000.0,
        (arb.DEFAULT_HOP_MINTS["BONK"], SOL): (1.0 / 100_000.0) * (1 + profit_bps / 10_000.0),
    }


def _quote_fn(rates: dict):
    def fn(src: str, dst: str, amount: int):
        rate = rates.get((src, dst))
        if rate is None:
            raise arb.ArbitrageScanError(f"no route {src[:6]}->{dst[:6]}")
        return {"outAmount": str(int(amount * rate)), "priceImpactPct": "0.002"}
    return fn


BONK = arb.DEFAULT_HOP_MINTS["BONK"]
PROFITABLE_ROUTE = [SOL, USDC, BONK, SOL]


# ═══════════════════════════════════════════════════════════════════════════
# GROUP 1 — pure arithmetic
# ═══════════════════════════════════════════════════════════════════════════

def test_quote_route_compounds_each_hop():
    """Each hop consumes the previous hop's outAmount, not the original."""
    final, hops = arb.quote_route(
        PROFITABLE_ROUTE, START_ATOMIC, quote_fn=_quote_fn(_rates())
    )
    assert len(hops) == 3
    assert hops[0]["in_amount"] == START_ATOMIC
    # hop 2 must consume hop 1's OUTPUT (1e9), proving compounding.
    assert hops[1]["in_amount"] == hops[0]["out_amount"]
    assert hops[2]["in_amount"] == hops[1]["out_amount"]
    assert final == hops[2]["out_amount"]


def test_evaluate_route_detects_profit_after_gas():
    """A 6% edge clears the 0.0005 SOL gas cost -> profitable."""
    verdict = arb.evaluate_route(
        PROFITABLE_ROUTE,
        START_ATOMIC,
        quote_fn=_quote_fn(_rates(600.0)),
        gas_atomic=GAS_ATOMIC,
        min_profit_atomic=MIN_PROFIT_ATOMIC,
    )
    assert verdict["profitable"] is True
    assert verdict["gross_profit_atomic"] == 600_000
    assert verdict["net_profit_atomic"] == 100_000
    assert verdict["net_profit_sol"] == pytest.approx(0.0001)


def test_evaluate_route_rejects_edge_smaller_than_gas():
    """A 1% edge (100_000) is eaten by gas (500_000) -> NOT profitable."""
    verdict = arb.evaluate_route(
        PROFITABLE_ROUTE,
        START_ATOMIC,
        quote_fn=_quote_fn(_rates(100.0)),
        gas_atomic=GAS_ATOMIC,
        min_profit_atomic=MIN_PROFIT_ATOMIC,
    )
    assert verdict["gross_profit_atomic"] == 100_000
    assert verdict["net_profit_atomic"] == -400_000
    assert verdict["profitable"] is False


def test_evaluate_route_rejects_profit_below_floor():
    """Profitable gross, but below the min-profit floor -> rejected.

    Guards the clamp that stops a 1-lamport artefact from firing a real tx.
    """
    verdict = arb.evaluate_route(
        PROFITABLE_ROUTE,
        START_ATOMIC,
        quote_fn=_quote_fn(_rates(600.0)),
        gas_atomic=0,
        min_profit_atomic=700_000,
    )
    assert verdict["net_profit_atomic"] == 600_000 > 0
    assert verdict["profitable"] is False  # 600_000 < 700_000 floor


def test_quote_route_fails_closed_on_unquotable_hop():
    """A dead hop must raise, never return a partial (fictitious) price."""
    with pytest.raises(arb.ArbitrageScanError):
        arb.quote_route(PROFITABLE_ROUTE, START_ATOMIC, quote_fn=_quote_fn({}))


def test_quote_route_rejects_zero_and_negative_outputs():
    """outAmount <= 0 is an invalid quote, not a free trade."""
    for bad in ("0", "-5", "not-a-number", None):
        def fn(src, dst, amount, _bad=bad):
            return {"outAmount": _bad}
        with pytest.raises(arb.ArbitrageScanError):
            arb.quote_route(PROFITABLE_ROUTE, START_ATOMIC, quote_fn=fn)


def test_quote_route_rejects_single_mint_path():
    with pytest.raises(arb.ArbitrageScanError):
        arb.quote_route([SOL], START_ATOMIC, quote_fn=_quote_fn(_rates()))


# ═══════════════════════════════════════════════════════════════════════════
# GROUP 2 — route scan
# ═══════════════════════════════════════════════════════════════════════════

def test_find_best_opportunity_returns_the_profitable_route():
    best, scanned = arb.find_best_opportunity(
        SOL,
        [USDC, BONK],
        START_ATOMIC,
        quote_fn=_quote_fn(_rates(600.0)),
        gas_atomic=GAS_ATOMIC,
        min_profit_atomic=MIN_PROFIT_ATOMIC,
    )
    assert best is not None
    assert best["route"] == PROFITABLE_ROUTE
    assert best["net_profit_atomic"] == 100_000
    assert scanned >= 1


def test_find_best_opportunity_skips_dead_routes_without_aborting():
    """The whole scan must survive unquotable pairs (one dead token can't blind it)."""
    best, scanned = arb.find_best_opportunity(
        SOL,
        [USDC, BONK, arb.DEFAULT_HOP_MINTS["WIF"]],
        START_ATOMIC,
        quote_fn=_quote_fn(_rates(600.0)),
        gas_atomic=GAS_ATOMIC,
        min_profit_atomic=MIN_PROFIT_ATOMIC,
    )
    assert scanned > 1          # it really did attempt other routes
    assert best is not None     # and still found the good one


def test_find_best_opportunity_returns_none_when_market_is_efficient():
    """Fair-value triangle (no edge) -> capital must be preserved."""
    best, _ = arb.find_best_opportunity(
        SOL,
        [USDC, BONK],
        START_ATOMIC,
        quote_fn=_quote_fn(_rates(0.0)),
        gas_atomic=GAS_ATOMIC,
        min_profit_atomic=MIN_PROFIT_ATOMIC,
    )
    assert best is None

# ═══════════════════════════════════════════════════════════════════════════
# GROUP 3 — execute_arbitrage_scan envelope (fail-closed at every gate)
# ═══════════════════════════════════════════════════════════════════════════

def test_scan_disabled_by_policy(monkeypatch):
    monkeypatch.setattr(config, "ARBITRAGE_SCAN_ENABLED", False)
    out = arb.execute_arbitrage_scan("a", 0.01, adapter=_FakeAdapter(), quote_fn=_quote_fn(_rates()))
    assert out["status"] == "skipped"
    assert out["success"] is False


def test_scan_skipped_when_wallet_cannot_fund_trade_plus_reserve(monkeypatch):
    """0.012 SOL wallet cannot commit 0.01 SOL while keeping a 0.01 reserve."""
    monkeypatch.setattr(config, "ARBITRAGE_SCAN_ENABLED", True)
    monkeypatch.setattr(config, "ARBITRAGE_MAX_SOL_PER_TRADE", 0.01)
    monkeypatch.setattr(config, "GAS_MIN_RESERVE_SOL", 0.01)
    adapter = _FakeAdapter(sol_balance=0.012)
    out = arb.execute_arbitrage_scan("a", 0.01, adapter=adapter, quote_fn=_quote_fn(_rates(600.0)))
    assert out["status"] == "skipped"
    assert out["available_sol"] == pytest.approx(0.012)
    assert out["required_sol"] == pytest.approx(0.02)
    assert adapter.executed == []          # never reached the network


def test_scan_fails_closed_when_balance_probe_raises(monkeypatch):
    class _Broken(_FakeAdapter):
        def get_sol_balance(self):
            raise RuntimeError("RPC down")

    monkeypatch.setattr(config, "ARBITRAGE_SCAN_ENABLED", True)
    out = arb.execute_arbitrage_scan("a", 0.01, adapter=_Broken(), quote_fn=_quote_fn(_rates(600.0)))
    assert out["status"] == "skipped"
    assert "refusing to scan blind" in out["message"]


def test_scan_preserves_capital_when_no_route_beats_gas(monkeypatch):
    monkeypatch.setattr(config, "ARBITRAGE_SCAN_ENABLED", True)
    monkeypatch.setattr(config, "ARBITRAGE_GAS_SOL", 0.0005)
    monkeypatch.setattr(config, "ARBITRAGE_MIN_PROFIT_BPS", 10)
    monkeypatch.setattr(config, "ARBITRAGE_AUTO_EXECUTE", False)
    adapter = _FakeAdapter(sol_balance=1.0)
    out = arb.execute_arbitrage_scan("a", 0.01, adapter=adapter, quote_fn=_quote_fn(_rates(100.0)))
    assert out["status"] == "no_opportunity"
    assert out["profit_sol"] == 0.0
    assert adapter.executed == []


def test_scan_stages_opportunity_without_signing_when_auto_execute_is_off(monkeypatch):
    """The decisive safety test: a real edge with AUTO_EXECUTE=false must
    return opportunity_found and NOT touch the executor."""
    monkeypatch.setattr(config, "ARBITRAGE_SCAN_ENABLED", True)
    monkeypatch.setattr(config, "ARBITRAGE_GAS_SOL", 0.0)
    monkeypatch.setattr(config, "ARBITRAGE_MIN_PROFIT_BPS", 10)
    monkeypatch.setattr(config, "ARBITRAGE_AUTO_EXECUTE", False)
    adapter = _FakeAdapter(sol_balance=1.0)
    out = arb.execute_arbitrage_scan("a", 0.01, adapter=adapter, quote_fn=_quote_fn(_rates(600.0)))
    assert out["status"] == "opportunity_found"
    assert out["executed"] is False
    assert out["profit_sol"] > 0
    assert adapter.executed == []


def test_scan_executes_only_when_explicitly_enabled(monkeypatch):
    monkeypatch.setattr(config, "ARBITRAGE_SCAN_ENABLED", True)
    monkeypatch.setattr(config, "ARBITRAGE_GAS_SOL", 0.0)
    monkeypatch.setattr(config, "ARBITRAGE_MIN_PROFIT_BPS", 10)
    monkeypatch.setattr(config, "ARBITRAGE_AUTO_EXECUTE", True)
    adapter = _FakeAdapter(sol_balance=1.0)
    out = arb.execute_arbitrage_scan("a", 0.01, adapter=adapter, quote_fn=_quote_fn(_rates(600.0)))
    assert out["status"] == "executed"
    assert out["executed"] is True
    assert len(adapter.executed) == 1


def test_read_only_alias_never_executes_even_when_enabled(monkeypatch):
    monkeypatch.setattr(config, "ARBITRAGE_SCAN_ENABLED", True)
    monkeypatch.setattr(config, "ARBITRAGE_GAS_SOL", 0.0)
    monkeypatch.setattr(config, "ARBITRAGE_MIN_PROFIT_BPS", 10)
    monkeypatch.setattr(config, "ARBITRAGE_AUTO_EXECUTE", True)
    adapter = _FakeAdapter(sol_balance=1.0)
    out = arb.scan_for_opportunity("a", 0.01, adapter=adapter, quote_fn=_quote_fn(_rates(600.0)))
    assert out["status"] == "opportunity_found"
    assert adapter.executed == []


def test_notional_is_clamped_to_configured_max(monkeypatch):
    """A caller asking for 5 SOL must not be able to risk 5 SOL."""
    monkeypatch.setattr(config, "ARBITRAGE_SCAN_ENABLED", True)
    monkeypatch.setattr(config, "ARBITRAGE_MAX_SOL_PER_TRADE", 0.01)
    monkeypatch.setattr(config, "GAS_MIN_RESERVE_SOL", 0.0)
    monkeypatch.setattr(config, "ARBITRAGE_GAS_SOL", 0.0)
    monkeypatch.setattr(config, "ARBITRAGE_MIN_PROFIT_BPS", 10)
    monkeypatch.setattr(config, "ARBITRAGE_AUTO_EXECUTE", False)
    seen = {}

    def spy(src, dst, amount):
        seen["amount"] = amount
        return _quote_fn(_rates(600.0))(src, dst, amount)

    arb.execute_arbitrage_scan("a", 5.0, adapter=_FakeAdapter(1.0), quote_fn=spy)
    assert seen["amount"] == 10_000_000   # clamped to 0.01 SOL, not 5 SOL


# ═══════════════════════════════════════════════════════════════════════════
# GROUP 4 — the scanner itself must stay outside the signing boundary
# ═══════════════════════════════════════════════════════════════════════════

def _code_only(path: str) -> str:
    """Strip comments/strings so guard-docstrings don't false-positive.

    Same technique as tests/test_phase14_production_cognitive_ops.py.
    """
    import io
    import tokenize

    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except tokenize.TokenError:
        return source

    chars = list(source)
    lines = source.splitlines(keepends=True)
    for tok_type, _s, start, end, _l in tokens:
        if tok_type in (tokenize.COMMENT, tokenize.STRING):
            off_start = sum(len(x) for x in lines[: start[0] - 1]) + start[1]
            off_end = sum(len(x) for x in lines[: end[0] - 1]) + end[1]
            for i in range(off_start, min(off_end, len(chars))):
                chars[i] = " "
    return "".join(chars)


def test_scanner_module_has_no_signing_or_broadcast_capability():
    """The arbitrage scanner proves the edge; it must never sign or broadcast.

    Signing lives exclusively in finance/solana_adapter.py + security/kms.py.
    """
    code = _code_only("skills/finance/arbitrage_scanner.py")
    for banned in (
        "sendTransaction",
        "sendRawTransaction",
        "sign_transaction",
        "Keypair",
        "solders",
        "subprocess",
    ):
        assert banned not in code, f"SECURITY: arbitrage_scanner must not contain {banned!r}"


def test_scanner_module_imports_nothing_from_the_signing_layer():
    code = _code_only("skills/finance/arbitrage_scanner.py")
    assert "from finance.solana_adapter import SolanaAdapter" in code  # read-only balance probe
    assert "security.kms" not in code
    assert "import wallet" not in code


def test_execution_exception_does_not_raise(monkeypatch):
    class _Exploding(_FakeAdapter):
        def execute_arbitrage_route(self, route, agent_id=""):
            raise RuntimeError("simulated RPC failure")

    monkeypatch.setattr(config, "ARBITRAGE_SCAN_ENABLED", True)
    monkeypatch.setattr(config, "ARBITRAGE_GAS_SOL", 0.0)
    monkeypatch.setattr(config, "ARBITRAGE_MIN_PROFIT_BPS", 10)
    monkeypatch.setattr(config, "ARBITRAGE_AUTO_EXECUTE", True)
    out = arb.execute_arbitrage_scan("a", 0.01, adapter=_Exploding(1.0), quote_fn=_quote_fn(_rates(600.0)))
    assert out["status"] == "execution_failed"
    assert out["executed"] is False