import pytest
from security.network import assert_network_allowed, NetworkPolicyError, DEVNET_RPC_ALLOWLIST

def test_devnet_allowed_rpc():
    """Valida que endpoints devnet oficiais na allowlist são aceitos."""
    assert_network_allowed("solana-devnet", False, True, "https://api.devnet.solana.com", "solana_adapter")
    assert_network_allowed("solana-devnet", False, True, "http://127.0.0.1:8899", "solana_adapter")

def test_mainnet_blocked_by_name():
    """Valida bloqueio quando o nome da rede aponta para mainnet."""
    with pytest.raises(NetworkPolicyError, match="MAINNET BLOCKED"):
        assert_network_allowed("mainnet-beta", False, True, "https://api.devnet.solana.com", "solana_adapter")
    with pytest.raises(NetworkPolicyError, match="MAINNET BLOCKED"):
        assert_network_allowed("mainnet", False, True, "https://api.devnet.solana.com", "solana_adapter")

def test_mainnet_blocked_by_rpc():
    """Valida bloqueio quando a URL RPC é da Mainnet."""
    with pytest.raises(NetworkPolicyError, match="MAINNET BLOCKED|Mainnet RPC blocked"):
        assert_network_allowed("solana-devnet", False, True, "https://api.mainnet-beta.solana.com", "solana_adapter")

def test_unknown_rpc_blocked_in_adapter_mode():
    """Valida bloqueio quando o RPC não está na allowlist."""
    with pytest.raises(NetworkPolicyError, match="not allowed for Devnet"):
        assert_network_allowed("solana-devnet", False, True, "https://unknown-rpc.com", "solana_adapter")

def test_spoofed_devnet_url_blocked():
    """Valida bloqueio de URL manipulada contendo 'devnet' mas não autorizada."""
    spoofed_urls = [
        "https://devnet.attacker.com",
        "https://api.devnet.solana.com.evil.com",
        "https://my-fake-devnet.org",
        "https://api.devnet.solana.com:8080/fake"
    ]
    for url in spoofed_urls:
        with pytest.raises(NetworkPolicyError, match="not allowed for Devnet"):
            assert_network_allowed("solana-devnet", False, True, url, "solana_adapter")

def test_mock_ledger_ignores_rpc_whitelist():
    """MockLedger não precisa de RPC Devnet estrito em modo simulação."""
    assert_network_allowed("solana-devnet", True, False, "https://arbitrary-url.com", "mock_ledger")
