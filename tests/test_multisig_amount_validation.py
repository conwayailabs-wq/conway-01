"""Units and fail-closed rules of the multisig threshold.

The threshold is in USD; the only accepted carrier of a spend's USD value is a
``finance.spend_valuation.SpendValue`` (asset + native base units + USD micros
from a fresh strict quote). A bare number is refused: it cannot say whether it is
SOL, lamports, USDC or USD (the original bug compared SOL with the USD threshold).
Invalid amounts (NaN, inf, negative, zero, bool, malformed) never become a
SpendValue, and without a valid quote a SOL spend cannot be valued => blocked.
"""
from __future__ import annotations

import base64
import time

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from config import config
from finance.spend_valuation import (ValuationError, value_lamports, value_sol, value_spend,
                                     value_usdc)
from security.multisig import is_multisig_enabled, multisig_required_for, require_multisig

PX = 100.0  # USD per SOL in these tests


def _quote(price=PX, age=0.0, source="jupiter"):
    return {"price": price, "source": source, "fetched_at": time.time() - age}


def _pub():
    return base64.b64encode(Ed25519PrivateKey.generate().public_key().public_bytes_raw()).decode()


@pytest.fixture(autouse=True)
def _multisig_2_of_2_at_200_usd(monkeypatch):
    monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", f"{_pub()},{_pub()}")
    monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", "2")
    monkeypatch.setattr(config, "MT_MULTISIG_THRESHOLD_USD", "200")


def test_environment_is_enabled():
    assert is_multisig_enabled() is True


# ── threshold: just below / at / above, in USDC and in SOL ─────────────────

@pytest.mark.parametrize("usdc, required", [
    ("199.999999", False), ("200", True), ("200.000001", True), ("10000", True), ("0.000001", False),
])
def test_usdc_threshold_edges(usdc, required):
    assert multisig_required_for(value_usdc(usdc)) is required


@pytest.mark.parametrize("sol, required", [
    ("1.99999999", False),    # $199.999999 -> 199_999_999 micros, below
    ("1.999999999", True),    # $199.9999999 rounds UP to 200_000_000 micros: never understated
    ("2", True),              # exactly $200
    ("2.000000001", True),
])
def test_sol_threshold_edges_use_the_usd_value(sol, required):
    assert multisig_required_for(value_sol(sol, quote=_quote())) is required


def test_lamports_and_sol_are_the_same_spend():
    a = value_lamports(2_000_000_000, quote=_quote())
    b = value_sol("2", quote=_quote())
    assert a.base_units == b.base_units and a.usd_micros == b.usd_micros == 200_000_000
    assert multisig_required_for(a) is True


# ── unit confusion: SOL is never compared as if it were USD ─────────────────

def test_three_sol_is_three_hundred_dollars_not_three():
    value = value_sol(3, quote=_quote())
    assert value.asset == "SOL" and value.usd == pytest.approx(300.0)
    assert multisig_required_for(value) is True  # a raw 3.0 "USD" would have passed below $200


@pytest.mark.parametrize("bare", [3.0, 200, 50.0, 2_000_000_000, 1e8, "200"])
def test_a_bare_number_is_refused(bare):
    with pytest.raises(TypeError, match="SpendValue"):
        multisig_required_for(bare)
    with pytest.raises(PermissionError, match="SpendValue"):
        require_multisig("tx_units", bare)


def test_usd_value_rounds_the_spend_up():
    # 1 lamport at $100/SOL = 0.0000001 USD -> 1 micro-dollar (never 0)
    assert value_lamports(1, quote=_quote()).usd_micros == 1


# ── invalid amounts never become a SpendValue ───────────────────────────────

@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), -1.0, -0.0001, 0, 0.0,
                                 True, None, "abc", "1e400"])
def test_invalid_usdc_amounts_are_refused(bad):
    with pytest.raises(ValuationError):
        value_usdc(bad)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -2, 0])
def test_invalid_sol_amounts_are_refused(bad):
    with pytest.raises(ValuationError):
        value_sol(bad, quote=_quote())


def test_lamports_must_be_an_integer():
    for bad in (1.5, "100", True, None):
        with pytest.raises(ValuationError):
            value_lamports(bad, quote=_quote())


def test_more_precision_than_the_asset_has_is_refused():
    with pytest.raises(ValuationError):
        value_usdc("1.0000001")          # 7 decimals, USDC has 6
    with pytest.raises(ValuationError):
        value_sol("1.0000000001", quote=_quote())  # 10 decimals, SOL has 9


# ── conversion errors / price unavailable ───────────────────────────────────

@pytest.mark.parametrize("quote", [
    None,                                   # oracle unreachable
    _quote(price=0.0),                      # zero price
    _quote(price=float("nan")),
    _quote(age=3600),                       # stale
    _quote(source="config"),                # not an accepted spend source
    {"price": "100", "source": "jupiter", "fetched_at": time.time()},  # price not a number
])
def test_sol_without_a_valid_quote_cannot_be_valued(quote):
    with pytest.raises(ValuationError):
        value_sol(1, quote=quote, quote_provider=lambda: None)


def test_wrong_usdc_mint_is_refused():
    with pytest.raises(ValuationError):
        value_spend("USDC_TRANSFER", 5, token="USDC", mint="So11111111111111111111111111111111111111112")


def test_missing_valuation_blocks_when_multisig_is_on():
    with pytest.raises(PermissionError, match="no USD valuation"):
        require_multisig("tx_none", None)


def test_missing_valuation_is_a_no_op_when_multisig_is_off(monkeypatch):
    monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", "")
    assert is_multisig_enabled() is False
    require_multisig("tx_none", None)  # devnet/simulation: nothing to check
    assert multisig_required_for(value_usdc(10_000)) is False


def test_above_threshold_without_approvals_is_refused():
    with pytest.raises(PermissionError, match="Multisig not satisfied"):
        require_multisig("tx_big", value_usdc(500))
