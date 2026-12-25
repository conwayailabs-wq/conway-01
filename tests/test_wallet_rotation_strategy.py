from config import config
from agent_core.income_learner import recommend_wallet_rotation
from agent_core.ops_briefing import build_ops_briefing
from economic_core.trading_engine import propose_trade


def test_wallet_rotation_prefers_sol_accumulation_then_usdc_payout():
    score = {
        "x402": {"revenue_usdc": 12.0, "orders": 3, "attempts": 2},
        "marketplace": {"revenue_usdc": 1.5, "orders": 1, "attempts": 1},
        "livestream": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
        "work_inbox": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
        "internal": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
    }
    plan = recommend_wallet_rotation(score)

    assert plan["action"] == "ACCUMULATE_SOL"
    assert plan["target_asset"] == "SOL"
    assert plan["payout_asset"] == "USDC"
    assert "creator" in plan["reason"].lower()
    assert "sol" in plan["reason"].lower()


def test_ops_briefing_mentions_sol_first_wallet_strategy():
    brief = build_ops_briefing("conway-01")
    assert "SOL" in brief.upper()
    assert "ACCUMULATE" in brief.upper() or "PAYOUT" in brief.upper()


def test_propose_trade_includes_sol_first_wallet_rotation(monkeypatch):
    monkeypatch.setattr(config, "SOL_FIRST_STRATEGY_ENABLED", True)
    monkeypatch.setattr(config, "PRIMARY_ACCUMULATION_ASSET", "SOL")
    monkeypatch.setattr(config, "PAYOUT_CONVERSION_ASSET", "USDC")
    monkeypatch.setattr(config, "TRADING_ENGINE_ENABLED", True)
    monkeypatch.setattr(config, "TRADING_SPECULATIVE_BUYS_ENABLED", False)
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 10.0)

    def fake_score_token(mint):
        return {
            "score_ok": True,
            "risk_score": 8,
            "verdict": "SAFE",
            "price_usd": 0.5,
            "source": "test",
            "recommendation": "BUY",
        }

    monkeypatch.setattr("economic_core.trading_engine.score_token", fake_score_token)
    monkeypatch.setattr("economic_core.trading_engine._is_valid_mint", lambda mint: True)
    monkeypatch.setattr("economic_core.trading_engine.mint_in_cooldown", lambda mint: {})
    monkeypatch.setattr("economic_core.trading_engine._proposal_policy_reason", lambda: "")
    monkeypatch.setattr("economic_core.trade_memory.should_skip_mint", lambda mint: {"skip": False})
    monkeypatch.setattr("economic_core.sol_price.get_sol_spend_price", lambda *a, **k: 100.0)
    monkeypatch.setattr(
        "agent_core.income_learner.collect_revenue_attribution",
        lambda: {"realized": {"total_usdc": 12.0}, "invoices": {"paid": 3}, "completed_work": {"gross_usdc": 12.0}, "channel_attempts": {}},
    )

    out = propose_trade("So11111111111111111111111111111111111111112", 0.01)
    assert out["proposed"] is True
    rotation = out["proposal"]["wallet_rotation"]
    assert rotation["action"] == "ACCUMULATE_SOL"
    assert rotation["target_asset"] == "SOL"
    assert rotation["payout_asset"] == "USDC"
