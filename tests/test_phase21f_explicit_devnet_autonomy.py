import pytest
from unittest.mock import patch, MagicMock

from config import config
from security.network import assert_devnet_autonomy_allowed, NetworkPolicyError
from guardrails import guardrails


def test_phase21f_autonomy_disabled():
    """Autonomy disabled -> blocked if trying to bypass."""
    with pytest.raises(NetworkPolicyError):
        assert_devnet_autonomy_allowed("solana-devnet", False, "https://api.devnet.solana.com")


def test_phase21f_autonomy_enabled_only_devnet():
    """Autonomy enabled -> allowed only on Devnet."""
    # Should not raise
    assert_devnet_autonomy_allowed("solana-devnet", True, "https://api.devnet.solana.com")


def test_phase21f_mainnet_always_blocked():
    """Mainnet always blocked even if autonomy is enabled."""
    # mainnet-beta network always blocked
    with pytest.raises(NetworkPolicyError):
        assert_devnet_autonomy_allowed("mainnet-beta", True, "https://api.mainnet-beta.solana.com")
    # mainnet RPC on devnet network also blocked
    with pytest.raises(NetworkPolicyError):
        assert_devnet_autonomy_allowed("solana-devnet", True, "https://api.mainnet-beta.solana.com")


@patch("guardrails.get_agent_state")
def test_phase21f_guardrails_killswitch(mock_get_state):
    """Kill switch blocks all transactions."""
    mock_get_state.return_value = {"is_killed": True}
    is_safe, msg = guardrails.validate_transaction_safety(
        0.001, "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
    )
    assert not is_safe
    assert "Kill Switch" in msg or "DEACTIVATED" in msg or "SECURITY BLOCK" in msg or "BLOCK" in msg


@patch("guardrails.get_agent_state")
def test_phase21f_guardrails_pertx_limit(mock_get_state):
    """Per-tx limit blocks oversized transactions."""
    mock_get_state.return_value = {"is_killed": False, "sol_balance": 10, "usdc_balance": 10}
    with patch("guardrails.SecurityGuardrails.get_hourly_spent", return_value=0), \
         patch("guardrails.SecurityGuardrails.get_daily_spent", return_value=0), \
         patch("guardrails.SecurityGuardrails.trigger_auto_pause"), \
         patch("guardrails.get_whitelisted_addresses",
               return_value=["737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"]), \
         patch.object(config, "SIMULATION_MODE", False), \
         patch.object(config, "PER_TX_LIMIT_USD", 0.0001):
        is_safe, msg = guardrails.validate_transaction_safety(
            0.001, "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
        )
        assert not is_safe
        assert "Limite" in msg or "limit" in msg or "exceeded" in msg


@patch("guardrails.get_whitelisted_addresses")
@patch("guardrails.get_agent_state")
def test_phase21f_destination_whitelist(mock_state, mock_whitelist):
    """Destination not in whitelist is blocked."""
    mock_state.return_value = {"is_killed": False, "sol_balance": 10, "usdc_balance": 10}
    mock_whitelist.return_value = ["allowed_addr_only"]
    with patch("guardrails.SecurityGuardrails.get_hourly_spent", return_value=0), \
         patch("guardrails.SecurityGuardrails.get_daily_spent", return_value=0), \
         patch("guardrails.log_audit"), \
         patch.object(config, "SIMULATION_MODE", False):
        is_safe, msg = guardrails.validate_transaction_safety(
            0.001, "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
        )
        assert not is_safe
        assert "whitelist" in msg.lower() or "not authorized" in msg.lower()


def test_phase21f_signing_and_broadcast_gate_mock():
    """Test broadcast gate blocks Mainnet via assert_network_allowed."""
    from security.network import assert_network_allowed
    with pytest.raises(NetworkPolicyError):
        assert_network_allowed(
            network="mainnet-beta",
            simulation_mode=False,
            allow_onchain_broadcast=True,
            rpc_url="https://api.mainnet-beta.solana.com",
            finance_backend="solana",
        )


def test_phase21f_private_key_not_exposed():
    """Private key material must never appear in network/broadcast module source."""
    import inspect
    from security import network as net_mod
    source = inspect.getsource(net_mod)
    for sensitive in ["private_key", "secret_key", "seed_phrase", "mnemonic"]:
        assert sensitive not in source.lower(), f"Sensitive term '{sensitive}' found in security.network"


def test_phase21f_replay_protection():
    """Idempotency: same key returns existing tx, no second broadcast."""
    from wallet import agent_wallet
    import time

    ikey = f"phase21f_replay_test_{int(time.time())}"

    # Stage once (will be PENDING_APPROVAL or READY depending on config)
    tx1 = agent_wallet.stage_sol_transfer(
        amount=0.001,
        recipient="AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg",  # whitelisted
        idempotency_key=ikey,
    )
    # Stage again with same key
    tx2 = agent_wallet.stage_sol_transfer(
        amount=0.001,
        recipient="AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg",
        idempotency_key=ikey,
    )
    # Must return the same tx, not create a new one
    assert tx1["id"] == tx2["id"], "Idempotency failed: second stage created a new tx"
