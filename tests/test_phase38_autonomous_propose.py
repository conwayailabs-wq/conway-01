"""Phase 38 — autonomous trade proposal cooldown + readiness (no real money).

run_propose_autonomous_safe:
  - disabled / auto_execute_off short-circuits;
  - cooldown honored via autonomy_kv (skips market scan when fresh);
  - happy path stages a proposal through the mocked market layer without
    touching chain/signer; proposal inherits the verdict allowlist contract.
"""
from __future__ import annotations

import time

import pytest

from config import config


def _enable(monkeypatch, auto: bool = True):
    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", True)
    monkeypatch.setattr(config, "TRADING_AUTO_EXECUTE", auto)
    monkeypatch.setattr(config, "TRADING_ALLOWED_VERDICTS", "SAFE,MODERATE")
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 0.25)
    monkeypatch.setattr(config, "TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS", 60.0)
    monkeypatch.setattr(
        "economic_core.economist.economist_verdict",
        lambda *a, **kw: {"verdict": "BALANCED"},
        raising=False,
    )


def _market_ok(monkeypatch):
    import economic_core.trading_engine as te
    from solders.keypair import Keypair

    # NOTE: Gate 0b filters trending mints through _is_valid_mint, so the
    # fixture must use REAL base58 pubkeys (fake "tokAUTO1" strings are
    # now correctly dropped at the source).
    _m1, _m2 = str(Keypair().pubkey()), str(Keypair().pubkey())
    trending = {
        "error": None,
        "tokens": [{"tokenAddress": _m1}, {"tokenAddress": _m2}],
    }
    monkeypatch.setattr(
        "skills.memecoins.tools.fetch_trending_tokens",
        lambda chain="solana", limit=5: trending,
        raising=False,
    )
    monkeypatch.setattr(
        te, "evaluate_candidates",
        lambda mints, top=1: {
            "disabled": False,
            "evaluated": 1,
            "scores": [{
                "mint": mints[0] if mints else _m1, "score_ok": True, "verdict": "SAFE",
                "risk_score": 10.0, "price_usd": 0.001, "source": "jupiter",
            }],
        },
    )
    monkeypatch.setattr(
        te, "score_token",
        lambda mint: {
            "mint": mint, "score_ok": True, "verdict": "SAFE",
            "risk_score": 10.0, "price_usd": 0.001, "source": "jupiter",
        },
    )
    monkeypatch.setattr(
        "economic_core.trading_engine._transition_proposal",
        lambda pid, status: {"id": pid, "status": status},
        raising=False,
    )


def test_trending_source_drops_corrupt_mints(monkeypatch):
    """Gate 0b regression: garbage strings from DexScreener never reach
    evaluate_candidates (filtered at the trending source)."""
    import economic_core.trading_engine as te

    _enable(monkeypatch)
    # Isolate source filtering from the earlier policy gate, offline only.
    monkeypatch.setattr(te, "_proposal_policy_reason", lambda: "")
    monkeypatch.setattr("skills.community.twitter_bot.scan_alpha_callers", lambda: [])
    seen = {}

    def _fake_eval(mints, top=1):
        seen["mints"] = list(mints)
        return {"disabled": False, "evaluated": 0, "scores": []}

    monkeypatch.setattr(te, "evaluate_candidates", _fake_eval)
    monkeypatch.setattr(
        "skills.memecoins.tools.fetch_trending_tokens",
        lambda chain="solana", limit=5: {
            "error": None,
            "tokens": [
                {"tokenAddress": "not-a-pubkey!!!"},  # garbage, unparseable
            ],
        },
        raising=False,
    )
    from economic_core.trading_engine import run_propose_trade_safe

    out = run_propose_trade_safe("conway-01")
    assert out["proposed"] is False
    # Empty source list hits the honest no-candidates path BEFORE
    # evaluate_candidates is ever called (nothing to evaluate).
    assert seen.get("mints", []) == []


def test_propose_trade_rejects_invalid_mint_format(monkeypatch):
    """Isolate Gate 0: an invalid mint must be rejected before scoring."""
    from unittest.mock import Mock
    from economic_core import trading_engine as te

    _enable(monkeypatch)
    # Test-only isolation of the downstream gate; production stays closed.
    monkeypatch.setattr(te, "_proposal_policy_reason", lambda: "")
    score = Mock(side_effect=AssertionError("Invalid mint must not reach scoring"))
    monkeypatch.setattr(te, "score_token", score)
    out = te.propose_trade("not-a-pubkey!!!", 0.25, agent_id="conway-01")
    assert out["proposed"] is False
    assert out["reason"] == "invalid mint format"
    score.assert_not_called()


def test_autonomous_propose_disabled(monkeypatch):
    from economic_core.trading_engine import run_propose_autonomous_safe

    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", False)
    out = run_propose_autonomous_safe("conway-01")
    assert out["proposed"] is False
    assert out["reason"] == "disabled"


def test_autonomous_propose_auto_execute_off(monkeypatch):
    from economic_core.trading_engine import run_propose_autonomous_safe

    _enable(monkeypatch, auto=False)
    out = run_propose_autonomous_safe("conway-01")
    assert out["proposed"] is False
    assert out["reason"] == "auto_execute_off"


def test_autonomous_propose_cooldown(monkeypatch):
    from database import autonomy_kv_set
    from economic_core.trading_engine import run_propose_autonomous_safe

    _enable(monkeypatch)
    _market_ok(monkeypatch)
    autonomy_kv_set("trading_auto_propose_last_at", str(time.time()))
    out = run_propose_autonomous_safe("conway-01")
    assert out["proposed"] is False
    assert out["reason"] == "cooldown"


def test_autonomous_propose_stages_ready(monkeypatch):
    """Exercise staging downstream of policy with an entirely mocked market."""
    from database import autonomy_kv_set
    from economic_core.trading_engine import run_propose_autonomous_safe

    _enable(monkeypatch)
    _market_ok(monkeypatch)
    monkeypatch.setattr("economic_core.trading_engine._proposal_policy_reason", lambda: "")
    monkeypatch.setattr("skills.community.twitter_bot.scan_alpha_callers", lambda: [])
    # T-1: amount_usdc is USD at the strict spend price; the $0.25 cap clamps the
    # SOL size (0.0025 SOL @ $100), so pin a floor below it.
    monkeypatch.setattr("economic_core.sol_price.get_sol_spend_price", lambda *a, **k: 100.0)
    monkeypatch.setattr(config, "TRADING_MIN_PROPOSE_SOL", 0.001)
    autonomy_kv_set("trading_auto_propose_last_at", "0")
    out = run_propose_autonomous_safe("conway-01")
    assert out["proposed"] is True
    assert out["proposal"]["status"] == "READY"
    assert out["proposal"]["verdict"] == "SAFE"
    assert out["proposal"]["amount_usdc"] <= 0.25
    assert out["proposal"]["amount_sol"] <= 0.25 / 100.0

    # second call immediately after: cooldown now armed
    out2 = run_propose_autonomous_safe("conway-01")
    assert out2["proposed"] is False
    assert out2["reason"] == "cooldown"


@pytest.mark.parametrize("entrypoint", ["propose_trade", "run_propose_trade_safe", "run_propose_autonomous_safe"])
def test_real_policy_blocks_before_market(monkeypatch, entrypoint):
    """Execution flags must not authorize speculative buys or market scans."""
    from unittest.mock import Mock
    from database import autonomy_kv_set
    from economic_core import trading_engine as te

    _enable(monkeypatch)
    autonomy_kv_set("trading_auto_propose_last_at", "0")
    market = Mock(side_effect=AssertionError("Closed policy must not scan"))
    score = Mock(side_effect=AssertionError("Closed policy must not score"))
    monkeypatch.setattr("skills.memecoins.tools.fetch_trending_tokens", market)
    monkeypatch.setattr(te, "score_token", score)
    if entrypoint == "propose_trade":
        out = te.propose_trade("So11111111111111111111111111111111111111112", 0.25)
    else:
        out = getattr(te, entrypoint)("conway-01")
    assert out["proposed"] is False
    assert out["reason"] == "casino trades disabled (Arbitrage only)"
    market.assert_not_called()
    score.assert_not_called()
