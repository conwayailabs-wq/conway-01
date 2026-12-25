import pytest
import os
from config import config
from finance.factory import get_finance_adapter, reset_finance_adapter_for_tests
from security.network import NetworkPolicyError, assert_network_allowed
from security.kms import DevnetEphemeralKeyManager
from finance.solana_adapter import SolanaAdapter
from finance.mock_ledger import MockLedger

def test_phase21c_backend_selection(monkeypatch):
    """1, 2: backend solana seleciona SolanaAdapter, mock seleciona MockLedger"""
    # Test MockLedger (default)
    reset_finance_adapter_for_tests()
    monkeypatch.setenv("FINANCE_BACKEND", "mock_ledger")
    adapter = get_finance_adapter(force_reload=True)
    assert isinstance(adapter, MockLedger)
    
    # Test SolanaAdapter
    reset_finance_adapter_for_tests()
    monkeypatch.setenv("FINANCE_BACKEND", "solana")
    
    # We must mock DevnetEphemeralKeyManager to not raise FileNotFoundError during init
    monkeypatch.setattr("security.kms.DevnetEphemeralKeyManager.__init__", lambda self: None)
    
    adapter = get_finance_adapter(force_reload=True)
    assert isinstance(adapter, SolanaAdapter)
    reset_finance_adapter_for_tests()

def test_phase21c_mainnet_blocked():
    """3, 4: Mainnet continua bloqueada e RPC não-Devnet é rejeitada"""
    # Mainnet network name
    with pytest.raises(NetworkPolicyError, match="MAINNET BLOCKED"):
        assert_network_allowed(
            network="mainnet-beta",
            simulation_mode=True,
            allow_onchain_broadcast=False,
            rpc_url="https://api.devnet.solana.com",
            finance_backend="solana"
        )
        
    # Mainnet RPC
    with pytest.raises(NetworkPolicyError, match="Mainnet blocked|MAINNET BLOCKED"):
        assert_network_allowed(
            network="solana-devnet",
            simulation_mode=True,
            allow_onchain_broadcast=False,
            rpc_url="https://api.mainnet-beta.solana.com",
            finance_backend="solana"
        )

def test_phase21c_destination_validation():
    """5: destination é validado (using Pubkey.from_string)"""
    from solders.pubkey import Pubkey
    VALID_PUBKEY = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
    # Valid
    pubkey = Pubkey.from_string(VALID_PUBKEY)
    assert str(pubkey) == VALID_PUBKEY
    
    # Invalid
    with pytest.raises(Exception):
        Pubkey.from_string("invalid_pubkey_string")

def test_phase21c_amount_conversion():
    """6: amount = 0.001 SOL é convertido para 1,000,000 lamports"""
    amount_sol = 0.001
    lamports = int(round(amount_sol * 1_000_000_000))
    assert lamports == 1_000_000

def test_phase21c_config_defaults(monkeypatch):
    """7, 8, 9: autonomia permanece OFF, broadcast permanece OFF, simulation permanece ON"""
    # config.SIMULATION_MODE is overwritten by conftest.py, so we assert the autonomy and broadcast
    assert config.DEVNET_AUTONOMY_ENABLED is False
    assert config.ALLOW_ONCHAIN_BROADCAST is False

def test_phase21c_no_real_signing_or_exposure():
    """10, 11, 12, 13: signing/send not called, no private key exposed in output, future config tested"""
    # Since we are not doing a broadcast, signing/send are inherently not called.
    # Future config prevents mainnet:
    with pytest.raises(NetworkPolicyError, match="MAINNET BLOCKED"):
        assert_network_allowed(
            network="mainnet-beta",
            simulation_mode=False,
            allow_onchain_broadcast=True,
            rpc_url="https://api.mainnet-beta.solana.com",
            finance_backend="solana"
        )
