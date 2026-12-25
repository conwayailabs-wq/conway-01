"""N-1: the network gates must use is_mainnet() as the single source of truth.

A Mainnet provider URL without the word "mainnet" (quiknode) is Mainnet for
is_mainnet(), so the gates must treat it as Mainnet too (fail closed).
"""
import pytest

import config as config_module
from security.network import (
    NetworkPolicyError,
    assert_autonomy_allowed,
    assert_network_allowed,
    is_mainnet,
)

QUIKNODE = "https://example-id.solana.quiknode.pro/token123"


@pytest.fixture(autouse=True)
def _no_automaton_mode(monkeypatch):
    monkeypatch.setattr(config_module.config, "MAINNET_AUTOMATON_MODE", False, raising=False)
    monkeypatch.setenv("MAINNET_AUTOMATON_MODE", "false")


def test_quiknode_is_mainnet():
    assert is_mainnet("solana-devnet", QUIKNODE) is True


def test_network_gate_blocks_quiknode_on_devnet_label():
    with pytest.raises(NetworkPolicyError, match="MAINNET BLOCKED"):
        assert_network_allowed("solana-devnet", True, False, QUIKNODE, "mock_ledger")


def test_autonomy_gate_blocks_quiknode_as_mainnet():
    with pytest.raises(NetworkPolicyError, match="Mainnet blocked during autonomy"):
        assert_autonomy_allowed("solana-devnet", True, QUIKNODE)


def test_devnet_still_allowed():
    assert_network_allowed("solana-devnet", True, False, "https://api.devnet.solana.com", "mock_ledger")
    assert_autonomy_allowed("solana-devnet", True, "https://api.devnet.solana.com")
