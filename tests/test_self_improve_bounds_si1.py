"""SI-1: LLM tunables may only tighten risk vs the operator baseline."""
import pytest

from config import config
from economic_core import self_improve as si


@pytest.fixture()
def baseline(monkeypatch):
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 0.25)
    monkeypatch.setattr(config, "STOP_LOSS_PCT", -15.0)
    monkeypatch.setattr(si, "_OPERATOR_BASELINE", {
        "TRADING_MAX_PROPOSE_USDC": 0.25,
        "STOP_LOSS_PCT": -15.0,
        "TRADING_MINT_COOLDOWN_SECONDS": 3600.0,
    }, raising=False)


def test_raise_above_operator_cap_rejected(baseline):
    accepted, rejected = si.validate_tunables(
        {"TRADING_MAX_PROPOSE_USDC": 2.0, "STOP_LOSS_PCT": -50})
    assert accepted == {}
    assert len(rejected) == 2


def test_tighter_values_accepted(baseline):
    accepted, rejected = si.validate_tunables(
        {"TRADING_MAX_PROPOSE_USDC": 0.10, "STOP_LOSS_PCT": -10.0})
    assert accepted == {"TRADING_MAX_PROPOSE_USDC": 0.10, "STOP_LOSS_PCT": -10.0}
    assert rejected == []


def test_two_rounds_cannot_ratchet_above_baseline(baseline):
    acc1, _ = si.validate_tunables({"TRADING_MAX_PROPOSE_USDC": 0.20})
    assert acc1 == {"TRADING_MAX_PROPOSE_USDC": 0.20}
    # Live config drifted upward (e.g. earlier round / mutation): the
    # snapshot, not the live value, is the ceiling.
    config.TRADING_MAX_PROPOSE_USDC = 1.0
    acc2, rej2 = si.validate_tunables({"TRADING_MAX_PROPOSE_USDC": 0.9})
    assert acc2 == {} and rej2


def test_shorter_cooldown_rejected(baseline):
    accepted, _ = si.validate_tunables({"TRADING_MINT_COOLDOWN_SECONDS": 600})
    assert accepted == {}


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_rejected(baseline, bad):
    for key in ("TRADING_MAX_PROPOSE_USDC", "STOP_LOSS_PCT", "TAKE_PROFIT_PCT"):
        accepted, rejected = si.validate_tunables({key: bad})
        assert accepted == {} and rejected


def test_missing_baseline_fails_closed(baseline, monkeypatch):
    monkeypatch.setattr(si, "_OPERATOR_BASELINE", {})
    accepted, _ = si.validate_tunables({"TRADING_MAX_PROPOSE_USDC": 0.10})
    assert accepted == {}
