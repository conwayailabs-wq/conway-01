"""Regression: RPC endpoint validation uses exact hosts / delimited subdomains.

Before this fix `is_allowed_mainnet_rpc` accepted any https host that merely
ENDED WITH "solana.com", "helius-rpc.com", ... ("https://evilsolana.com"
passed), accepted credentials embedded in the URL and returned True for an
empty URL; the read-only guard let ANY non-"mainnet" URL through.
"""
import pytest

from config import config
from security.network import (NetworkPolicyError, assert_network_allowed, assert_readonly_rpc_allowed,
                              assert_autonomy_allowed, is_allowed_devnet_rpc, is_allowed_mainnet_rpc, is_mainnet)

LEGIT_MAINNET = [
    "https://api.mainnet-beta.solana.com",
    "https://api.mainnet-beta.solana.com/",
    "https://mainnet.helius-rpc.com/?api-key=redacted",
    "https://example.solana-mainnet.quiknode.pro/redacted/",
    "https://solana-mainnet.g.alchemy.com/v2/redacted",
    "https://acme.mainnet.rpcpool.com/redacted",
]
MALICIOUS = [
    "https://evilsolana.com",
    "https://api.mainnet-beta.solana.com.evil.io",
    "https://evilhelius-rpc.com",
    "https://mainnet.helius-rpc.com.attacker.net",
    "https://notquiknode.pro",
    "https://user:pass@mainnet.helius-rpc.com",  # secret-scan: allow (synthetic credential, regression input)
    "https://mainnet.helius-rpc.com@evil.io",
    "http://api.mainnet-beta.solana.com",
    "https://api.mainnet-beta.solana.com:8443",
    "ftp://api.mainnet-beta.solana.com",
    "https://api.mainnet-beta.solana.com\n.evil.io",
    "https://api.mainnet-beta.solana.com./",
    "https://x.solana.com",              # only the exact Foundation host is allowlisted
    "https://",
    "not a url",
    "",
]


@pytest.mark.parametrize("url", LEGIT_MAINNET)
def test_legit_mainnet_endpoints_are_allowed(url):
    assert is_allowed_mainnet_rpc(url) and is_mainnet("", url)


@pytest.mark.parametrize("url", MALICIOUS)
def test_malicious_or_malformed_endpoints_are_refused(url):
    assert not is_allowed_mainnet_rpc(url)


def test_devnet_allowlist_is_exact():
    assert is_allowed_devnet_rpc("https://api.devnet.solana.com")
    assert is_allowed_devnet_rpc("http://127.0.0.1:8899")
    for url in ("https://api.devnet.solana.com.evil.io", "https://evil.io/api.devnet.solana.com",
                "http://127.0.0.1:8900", "https://u:p@api.devnet.solana.com"):  # secret-scan: allow (synthetic credential, regression input)
        assert not is_allowed_devnet_rpc(url)


def test_readonly_guard_refuses_arbitrary_non_mainnet_hosts(monkeypatch):
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
    assert_readonly_rpc_allowed("https://api.devnet.solana.com")
    for url in ("https://evil.example/rpc", "https://evilsolana.com"):
        with pytest.raises(NetworkPolicyError):
            assert_readonly_rpc_allowed(url)


def test_mainnet_provider_without_the_word_mainnet_is_still_gated(monkeypatch):
    url = "https://abc.quiknode.pro/redacted/"
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
    assert is_mainnet("solana-devnet", url)
    with pytest.raises(NetworkPolicyError):
        assert_readonly_rpc_allowed(url)
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    assert_readonly_rpc_allowed(url)


@pytest.mark.parametrize("url", ["https://evilsolana.com/mainnet", "https://mainnet.evil.io",
                                 "https://user:pw@mainnet.helius-rpc.com"])  # secret-scan: allow (synthetic credential, regression input)
def test_network_gates_refuse_lookalike_mainnet_endpoints_in_automaton_mode(monkeypatch, url):
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    with pytest.raises(NetworkPolicyError):
        assert_readonly_rpc_allowed(url)
    with pytest.raises(NetworkPolicyError):
        assert_network_allowed("solana-mainnet", False, False, rpc_url=url, automaton_mode=True)

def test_mainnet_automaton_requires_a_concrete_allowlisted_rpc(monkeypatch):
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    with pytest.raises(NetworkPolicyError):
        assert_network_allowed(
            "solana-mainnet", False, False, rpc_url="",
            finance_backend="solana_adapter", automaton_mode=True,
        )
    with pytest.raises(NetworkPolicyError):
        assert_autonomy_allowed("solana-mainnet", True, rpc_url="")

