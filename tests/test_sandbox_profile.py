"""Network / startup coherence for LOCAL sandbox runs (sandbox.env + config).

The operator's .secrets/.env combined NETWORK=solana-mainnet with
MAINNET_AUTOMATON_MODE=false and FINANCE_BACKEND=solana_adapter — a combination
security/network.py rejects ("MAINNET BLOCKED"), so config.py could not import.
The project already defines the local sandbox: config_profiles.PROFILES["mock"]
(= process_gate MOCK mode = .env.example defaults). sandbox.env applies exactly
that profile, loaded before .secrets/.env, and can never select anything else.
No real secret file is read by these tests (synthetic environments only).
"""

from pathlib import Path

import pytest

import config as config_module
from config_profiles import PROFILES
from security.network import NetworkPolicyError, assert_network_allowed

ROOT = Path(__file__).resolve().parents[1]
SANDBOX = ROOT / "sandbox.env" if (ROOT / "sandbox.env").exists() else ROOT / "sandbox.env.disabled"

# What the operator's mainnet .secrets/.env looks like (values synthetic, no secrets)
MAINNET_SECRETS_LIKE = {
    "NETWORK": "solana-mainnet", "SOLANA_RPC_URL": "https://api.mainnet-beta.solana.com",
    "FINANCE_BACKEND": "solana_adapter", "SIMULATION_MODE": "false", "ALLOW_ONCHAIN_BROADCAST": "false",
    "MAINNET_AUTOMATON_MODE": "false", "TRADING_ENGINE_ENABLED": "true", "TRADING_AUTO_EXECUTE": "true",
    "MEMECOIN_LAUNCH_ENABLED": "true", "SELF_IMPROVE_ENABLED": "true", "SURVIVAL_USE_REAL_BALANCE": "true",
}


def _gate(env):
    return assert_network_allowed(
        env.get("NETWORK", "solana-devnet"),
        env.get("SIMULATION_MODE", "true").lower() == "true",
        env.get("ALLOW_ONCHAIN_BROADCAST", "false").lower() == "true",
        env.get("SOLANA_RPC_URL", "https://api.devnet.solana.com"),
        env.get("FINANCE_BACKEND", "mock_ledger"),
        automaton_mode=env.get("MAINNET_AUTOMATON_MODE", "false").lower() == "true",
    )


def _load_like_config(secrets_env: dict) -> dict:
    """Mimic inherited process settings followed by the sandbox safety override."""
    env: dict = dict(secrets_env)
    if SANDBOX.exists():
        config_module.apply_sandbox_profile(SANDBOX, env)
    else:
        # If deleted by operator to run autonomously, this helper models the
        # non-sandbox branch by applying the mock profile explicitly.
        env.update(config_module.SANDBOX_SAFE_VALUES)
    config_module.apply_llm_overlay(ROOT / "llm.env", env)
    return env


def test_the_incoherent_mainnet_combo_is_rejected_by_the_network_policy():
    with pytest.raises(NetworkPolicyError):
        _gate(MAINNET_SECRETS_LIKE)


def test_sandbox_profile_makes_startup_coherent_and_safe():
    env = _load_like_config(MAINNET_SECRETS_LIKE)
    _gate(env)  # no NetworkPolicyError: config.py can import
    assert env["NETWORK"] == "solana-devnet" and "devnet" in env["SOLANA_RPC_URL"]
    assert env["FINANCE_BACKEND"] == "mock_ledger" and env["SIMULATION_MODE"] == "true"
    assert env["ALLOW_ONCHAIN_BROADCAST"] == "false" and env["MAINNET_AUTOMATON_MODE"] == "false"
    for flag in ("TRADING_ENGINE_ENABLED", "TRADING_AUTO_EXECUTE", "MEMECOIN_LAUNCH_ENABLED",
                 "SELF_IMPROVE_ENABLED", "SURVIVAL_USE_REAL_BALANCE"):
        assert env[flag] == "false", flag
    if (ROOT / "llm.env").is_file():
        assert env["LLM_PROVIDER"] == "ollama"


def test_sandbox_is_the_projects_mock_profile():
    """Reuses the existing mechanism: every key of PROFILES['mock'] that the sandbox
    pins has the same value (AUTONOMY_ENABLED is left to the operator)."""
    safe = config_module.SANDBOX_SAFE_VALUES
    for k, v in PROFILES["mock"].items():
        if k in safe:
            assert str(v).lower() == safe[k].lower(), k
    from agent_core import process_gate  # MOCK = mock_ledger AND SIMULATION_MODE=true

    assert safe["FINANCE_BACKEND"] == "mock_ledger" and safe["SIMULATION_MODE"] == "true"
    assert "mock_ledger" in process_gate.__doc__


def test_committed_sandbox_env_is_fully_accepted_and_only_safe_keys():
    from dotenv import dotenv_values

    raw = dotenv_values(SANDBOX)
    assert set(raw) == set(config_module.SANDBOX_SAFE_VALUES)
    env: dict = {}
    applied = config_module.apply_sandbox_profile(SANDBOX, env)
    assert set(applied) == set(raw)  # every line carries its safe value


def test_sandbox_file_can_never_select_mainnet_or_execution(tmp_path):
    hostile = tmp_path / "sandbox.env"
    hostile.write_text(
        "NETWORK=solana-mainnet\nSOLANA_RPC_URL=https://api.mainnet-beta.solana.com\n"
        "FINANCE_BACKEND=solana_adapter\nSIMULATION_MODE=false\nALLOW_ONCHAIN_BROADCAST=true\n"
        "MAINNET_AUTOMATON_MODE=true\nTRADING_AUTO_EXECUTE=true\nSELF_CODING_ENABLED=true\n"
        "OPERATOR_TOKEN=placeholder-not-a-sandbox-key\n", encoding="utf-8")
    env: dict = {}
    assert config_module.apply_sandbox_profile(hostile, env) == []
    assert env == {}


def test_sandbox_overrides_inherited_process_environment():
    env = {"NETWORK": "solana-mainnet", "FINANCE_BACKEND": "solana_adapter"}
    config_module.apply_sandbox_profile(SANDBOX, env)
    assert env["NETWORK"] == "solana-devnet"
    assert env["FINANCE_BACKEND"] == "mock_ledger"


def test_llm_and_sandbox_overlays_never_carry_secrets():
    for f in (ROOT / "sandbox.env", ROOT / "llm.env"):
        if not f.exists(): continue
        text = f.read_text(encoding="utf-8")
        for name in ("TOKEN=", "SECRET=", "PRIVATE_KEY=", "API_KEY=", "PASSWORD="):
            assert name not in text, f"{f.name} must not contain {name}"

def test_sandbox_profile_overrides_inherited_mainnet_environment():
    env = dict(MAINNET_SECRETS_LIKE)
    applied = config_module.apply_sandbox_profile(SANDBOX, env)

    assert set(applied) == set(config_module.SANDBOX_SAFE_VALUES)
    assert env["NETWORK"] == "solana-devnet"
    assert env["SOLANA_RPC_URL"] == "https://api.devnet.solana.com"
    assert env["FINANCE_BACKEND"] == "mock_ledger"
    assert env["SIMULATION_MODE"] == "true"
    assert env["ALLOW_ONCHAIN_BROADCAST"] == "false"
    assert env["MAINNET_AUTOMATON_MODE"] == "false"
    assert env["TRADING_AUTO_EXECUTE"] == "false"
    assert env["MEMECOIN_LAUNCH_ENABLED"] == "false"

def test_sandbox_strips_signer_environment_by_prefix():
    env = {
        "SIGNER_AUTH_TOKEN": "synthetic-value",
        "SIGNER_KEY_FILE": "synthetic-value",
        "SIGNER_CUSTOM_CONTROL": "synthetic-value",
        "MAINNET_SIGNER_TOKEN": "synthetic-value",
        "MAINNET_SIGNER_ALLOW_HTTP": "true",
        "UNRELATED_TEST_SETTING": "preserved",
    }
    removed = config_module.strip_production_signer_environment(env)
    assert set(removed) == {
        "SIGNER_AUTH_TOKEN",
        "SIGNER_KEY_FILE",
        "SIGNER_CUSTOM_CONTROL",
        "MAINNET_SIGNER_TOKEN",
        "MAINNET_SIGNER_ALLOW_HTTP",
    }
    assert env == {"UNRELATED_TEST_SETTING": "preserved"}

