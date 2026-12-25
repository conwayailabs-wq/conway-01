"""docs/MAINNET_LIVE.env.example must satisfy the config-only Mainnet checks.

The go-live template lacked MAINNET_SIGNER_EXPLICIT_LOOPBACK (loopback signer),
MAINNET_CONTROLLED_MAX_DAILY_USD (spend_caps_valid) and an explicit
REQUIRE_HUMAN_APPROVAL, and enabled FUND_CHILD. Parses the file only.
"""
import os

from dotenv import dotenv_values

TEMPLATE = os.path.join(os.path.dirname(__file__), "..", "docs", "MAINNET_LIVE.env.example")


def _env():
    return {k: (v or "").strip() for k, v in dotenv_values(TEMPLATE).items()}


def test_template_has_keys_required_by_config_only_checks():
    env = _env()
    for key in ("NETWORK", "SOLANA_RPC_URL", "MAINNET_EXPLICITLY_APPROVED", "FINANCE_BACKEND",
                "SIMULATION_MODE", "ALLOW_ONCHAIN_BROADCAST", "MAINNET_SIGNER_URL",
                "MAINNET_SIGNER_TOKEN", "MT_OPERATOR_PUBKEYS", "MT_MULTISIG_REQUIRED",
                "PER_TX_LIMIT_USD", "HOURLY_LIMIT_USD", "DAILY_LIMIT_USD",
                "MAINNET_CONTROLLED_MAX_DAILY_USD", "GAS_MIN_RESERVE_SOL",
                "REQUIRE_HUMAN_APPROVAL", "REQUIRE_OPERATOR_AUTH", "OPERATOR_TOKEN"):
        assert env.get(key), key
    assert env["MAINNET_EXPLICITLY_APPROVED"] == "true"
    assert env["SIMULATION_MODE"] == "false"
    assert env["ALLOW_ONCHAIN_BROADCAST"] == "true"
    assert env["FINANCE_BACKEND"] == "solana_adapter"
    assert int(env["MT_MULTISIG_REQUIRED"]) >= 2


def test_loopback_signer_is_explicit():
    env = _env()
    if env["MAINNET_SIGNER_URL"].startswith("http://"):
        assert env.get("MAINNET_SIGNER_ALLOW_HTTP") == "true"
        assert env.get("MAINNET_SIGNER_EXPLICIT_LOOPBACK") == "true"


def test_human_approval_matches_mode():
    env = _env()
    automaton = env.get("MAINNET_AUTOMATON_MODE") == "true"
    assert env["REQUIRE_HUMAN_APPROVAL"] == ("false" if automaton else "true")


def test_spend_caps_are_ordered_and_conservative():
    env = _env()
    per_tx, hourly, daily, ceiling = (float(env[k]) for k in (
        "PER_TX_LIMIT_USD", "HOURLY_LIMIT_USD", "DAILY_LIMIT_USD", "MAINNET_CONTROLLED_MAX_DAILY_USD"))
    assert 0 < per_tx <= hourly <= daily <= ceiling
    assert float(env["MONTHLY_LIMIT_USD"]) >= daily


def test_money_flags_stay_off():
    env = _env()
    assert env["REQUIRE_OPERATOR_AUTH"] == "true"
    assert env.get("SELF_CODING_ENABLED", "false") != "true"
    assert env.get("PROFIT_REMIT_AUTONOMOUS", "false") != "true"
    assert env.get("FUND_CHILD", "false") != "true"
    assert "FUND_CHILD" not in env.get("AUTONOMOUS_TX_TYPES", "")
    for key in ("AUTO_BUYBACK_ENABLED", "MEMECOIN_LAUNCH_ALLOW_ONCHAIN", "SELF_IMPROVE_ENABLED"):
        assert env.get(key, "false") != "true", key


def test_revenue_and_knowledge_are_on():
    """2026-10-14: the agent must earn and keep learning. Paid x402 work is
    fulfilled by a bigger local model; knowledge sources are read-only."""
    env = _env()
    assert env["WORK_FULFILLMENT_ENABLED"] == "true"
    assert env["WORK_FULFILLMENT_MODEL"] == "qwen3:8b"
    for key in ("INCOME_LEARNER_ENABLED", "SELF_KNOWLEDGE_ENABLED",
                "SOLANA_SIGHT_ENABLED", "SOLANA_RADAR_ENABLED"):
        assert env[key] == "true", key
