"""Phase 38 — per-MINT execution cooldown regression.

Tests that a mint which fails execution is cooldown-blacklisted for future
proposals so the engine stops churning dead tokens every cycle.
"""
from __future__ import annotations

import time

import pytest

from config import config


@pytest.fixture(autouse=True)
def _policy_open(monkeypatch):
    """Cooldown tests exercise the per-mint cooldown machinery, not the
    speculative-buy prohibition. Open the policy just here (empty reason =
    documented path that lets the normal gates run); production stays closed.
    Preserve the legitimate "disabled" return when engine is off (not needed
    here since _enable() turns engine on, but convention-consistent)."""
    from economic_core import trading_engine as _te

    def _reason() -> str:
        if not getattr(_te.config, "TRADING_ENGINE_ENABLED", False):
            return "disabled"
        return ""

    monkeypatch.setattr(_te, "_proposal_policy_reason", _reason)
    yield


def _enable(monkeypatch):
    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", True)
    monkeypatch.setattr(config, "TRADING_AUTO_EXECUTE", True)
    monkeypatch.setattr(config, "TRADING_ALLOWED_VERDICTS", "SAFE,MODERATE")
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_SOL", 0.025)
    monkeypatch.setattr(config, "TRADING_MIN_PROPOSE_SOL", 0.005)
    monkeypatch.setattr(config, "TRADING_MINT_COOLDOWN_SECONDS", 60.0)


def _valid_mint():
    from solders.keypair import Keypair

    return str(Keypair().pubkey())


def test_record_failure_starts_cooldown(monkeypatch, tmp_path):
    """record_mint_failure -> mint_in_cooldown blocks propose_trade."""
    from economic_core.trading_engine import (
        _ensure_table,
        mint_in_cooldown,
        propose_trade,
        record_mint_failure,
    )

    _enable(monkeypatch)
    _ensure_table()
    mint = _valid_mint()

    # Before failure: no cooldown.
    assert mint_in_cooldown(mint) == {}

    # Simulate a real execution failure on this mint.
    record_mint_failure(mint, "jupiter swap failed: no route")

    info = mint_in_cooldown(mint)
    assert info["mint"] == mint
    assert info["remaining_seconds"] > 0

    # propose_trade must reject the cooled-down mint (Gate 0c).
    out = propose_trade(mint, 0.02)
    assert out["proposed"] is False
    assert out["reason"] == "mint in cooldown"


def test_cooldown_does_not_block_other_mints(monkeypatch):
    """Coolding one mint does not block a different healthy mint."""
    from economic_core.trading_engine import (
        _ensure_table,
        mint_in_cooldown,
        record_mint_failure,
    )

    _enable(monkeypatch)
    _ensure_table()
    bad_mint = _valid_mint()
    good_mint = _valid_mint()

    record_mint_failure(bad_mint, "http 400")
    assert mint_in_cooldown(bad_mint) != {}
    assert mint_in_cooldown(good_mint) == {}  # not blocked


def test_cooldown_expires(monkeypatch):
    """An expired cooldown entry is purged and no longer blocks."""
    from economic_core.trading_engine import (
        _ensure_table,
        mint_in_cooldown,
        record_mint_failure,
    )

    _enable(monkeypatch)
    # Use a 0.0-second cooldown (TRADING_MINT_COOLDOWN_SECONDS=0 is ignored,
    # so set a tiny positive value and backdate the row directly).
    monkeypatch.setattr(config, "TRADING_MINT_COOLDOWN_SECONDS", 60.0)
    _ensure_table()
    mint = _valid_mint()
    record_mint_failure(mint, "http 400")
    assert mint_in_cooldown(mint) != {}  # fresh failure => blocked

    # Backdate the cooldown so it is expired.
    with _get_db() as conn:
        conn.execute(
            "UPDATE trade_mint_cooldowns SET expires_at = ? WHERE mint = ?",
            (time.time() - 1, mint),
        )
        conn.commit()

    # Now the expired entry should return empty dict (purged lazily).
    assert mint_in_cooldown(mint) == {}


def test_autonomous_proposal_skips_cool_mint(monkeypatch):
    """run_propose_trade_safe filters cooled mints from trending set."""
    import economic_core.trading_engine as te

    _enable(monkeypatch)
    # T-1: stored amount is USD at the strict spend price; pin price + USD cap.
    monkeypatch.setattr("economic_core.sol_price.get_sol_spend_price", lambda *a, **k: 100.0)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 10.0)
    te._ensure_table()
    cooled_mint = _valid_mint()
    te.record_mint_failure(cooled_mint, "http 400")

    # Trending returns: [cool_mint, healthy_mint]; healthy is SAFE.
    healthy_mint = _valid_mint()
    trending = {
        "error": None,
        "tokens": [
            {"tokenAddress": cooled_mint},  # should be filtered out
            {"tokenAddress": healthy_mint},
        ],
    }
    monkeypatch.setattr(
        "skills.memecoins.tools.fetch_trending_tokens",
        lambda chain="solana", limit=5: trending,
        raising=False,
    )
    monkeypatch.setattr(
        te, "evaluate_candidates",
        lambda mints, top=1: {
            "disabled": False, "evaluated": 1,
            "scores": [{"mint": healthy_mint if mints else healthy_mint,
                        "score_ok": True, "verdict": "SAFE",
                        "risk_score": 10.0, "price_usd": 0.001}],
        },
    )
    monkeypatch.setattr(
        te, "score_token",
        lambda mint: {"mint": mint, "score_ok": True, "verdict": "SAFE",
                      "risk_score": 10.0, "price_usd": 0.001},
    )
    out = te.run_propose_trade_safe("conway-01")
    assert out["proposed"] is True
    assert out["proposal"]["mint"] != cooled_mint  # cooled mint not selected


def _get_db():
    from database import get_db

    return get_db()
