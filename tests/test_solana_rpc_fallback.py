"""Unit and security-invariant tests for read-only Solana RPC fallback."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import chain.rpc as chain_rpc
from config import config
from finance.solana_adapter import SolanaAdapter
from security.network import NetworkPolicyError


def _enable_mainnet_readonly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    monkeypatch.setenv("MAINNET_AUTOMATON_MODE", "true")


def test_primary_succeeds_skips_fallback_and_redacts_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_mainnet_readonly(monkeypatch)
    fake_tok = "test_key_00"
    primary = f"https://mainnet.helius-rpc.com/?api-key={fake_tok}"  # gitleaks:allow
    fallback = "https://api.mainnet-beta.solana.com"
    calls: list[str] = []

    def fake_rpc_call(rpc_url: str, method: str, params=None, timeout: float = 8.0):
        calls.append(rpc_url)
        return {"ok": True, "result": {"value": 1_250_000_000}, "method": method}

    monkeypatch.setattr(chain_rpc, "rpc_call", fake_rpc_call)

    res = chain_rpc.rpc_call_with_fallback([primary, fallback], "getBalance", ["Pubkey1"])
    assert res["ok"] is True
    assert res["attempts"] == 1
    assert res["rpc_url"] == "https://mainnet.helius-rpc.com"
    assert fake_tok not in str(res)
    assert calls == [primary]


def test_primary_429_or_timeout_fails_over_to_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_mainnet_readonly(monkeypatch)
    primary = "https://mainnet.helius-rpc.com/?api-key=test_key_00"  # gitleaks:allow
    fallback = "https://api.mainnet-beta.solana.com"
    calls: list[str] = []

    def fake_rpc_call(rpc_url: str, method: str, params=None, timeout: float = 8.0):
        calls.append(rpc_url)
        if rpc_url == primary:
            return {"ok": False, "error": "HTTP 429", "method": method}
        return {"ok": True, "result": {"value": 500_000_000}, "method": method}

    monkeypatch.setattr(chain_rpc, "rpc_call", fake_rpc_call)

    res = chain_rpc.rpc_call_with_fallback([primary, fallback], "getBalance", ["Pubkey1"])
    assert res["ok"] is True
    assert res["attempts"] == 2
    assert res["rpc_url"] == "https://api.mainnet-beta.solana.com"
    assert calls == [primary, fallback]


def test_all_rpcs_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_mainnet_readonly(monkeypatch)
    primary = "https://mainnet.helius-rpc.com/?api-key=test_key_00"  # gitleaks:allow
    fallback = "https://api.mainnet-beta.solana.com"

    def fake_rpc_call(rpc_url: str, method: str, params=None, timeout: float = 8.0):
        err = "timed out" if rpc_url == primary else "HTTP 503"
        return {"ok": False, "error": err, "method": method}

    monkeypatch.setattr(chain_rpc, "rpc_call", fake_rpc_call)

    res = chain_rpc.rpc_call_with_fallback([primary, fallback], "getBalance", ["Pubkey1"])
    assert res["ok"] is False
    assert res["attempts"] == 2
    assert res["error"] == "HTTP 503"


@pytest.mark.parametrize(
    "bad_fallback",
    [
        "https://evil-rpc.example.com",
        "http://api.mainnet-beta.solana.com",
    ],
)
def test_disallowed_fallback_url_raises_network_policy_error_before_call(
    bad_fallback: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_mainnet_readonly(monkeypatch)
    calls: list[str] = []

    def fake_rpc_call(rpc_url: str, method: str, params=None, timeout: float = 8.0):
        calls.append(rpc_url)
        return {"ok": True, "result": {"value": 1}, "method": method}

    monkeypatch.setattr(chain_rpc, "rpc_call", fake_rpc_call)

    with pytest.raises(NetworkPolicyError):
        chain_rpc.rpc_call_with_fallback(
            ["https://api.mainnet-beta.solana.com", bad_fallback],
            "getBalance",
            ["Pubkey1"],
        )
    assert calls == []


def test_solana_adapter_balance_getters_use_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_mainnet_readonly(monkeypatch)
    primary = "https://api.mainnet-beta.solana.com"
    fallback = "https://mainnet.helius-rpc.com/?api-key=test_key_00"  # gitleaks:allow

    monkeypatch.setattr(config, "NETWORK", "solana-mainnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", primary)
    monkeypatch.setattr(config, "SOLANA_RPC_FALLBACK_URLS", (fallback,))

    adapter = SolanaAdapter.__new__(SolanaAdapter)
    adapter._network = "solana-mainnet"
    adapter._key_manager = SimpleNamespace(
        get_public_key=lambda: "11111111111111111111111111111111"
    )
    monkeypatch.setattr(
        adapter,
        "_get_usdc_mint",
        lambda: "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    )

    def fake_failover(rpc_url: str, method: str, params=None, timeout: float = 8.0):
        if rpc_url == primary:
            return {"ok": False, "error": "timed out", "method": method}
        if method == "getBalance":
            return {"ok": True, "result": {"value": 250_000_000}, "method": method}
        if method == "getTokenAccountsByOwner":
            return {
                "ok": True,
                "result": {
                    "value": [
                        {
                            "account": {
                                "data": {
                                    "parsed": {
                                        "info": {"tokenAmount": {"uiAmount": 1.32}}
                                    }
                                }
                            }
                        }
                    ]
                },
                "method": method,
            }
        raise AssertionError(f"Unexpected method: {method}")

    monkeypatch.setattr(chain_rpc, "rpc_call", fake_failover)

    assert adapter.get_sol_balance() == pytest.approx(0.25)
    assert adapter.get_usdc_balance() == pytest.approx(1.32)

    # When every RPC fails, both getters must raise RuntimeError (fail-closed -> UNKNOWN)
    monkeypatch.setattr(
        chain_rpc,
        "rpc_call",
        lambda rpc_url, method, params=None, timeout=8.0: {
            "ok": False,
            "error": "all_down",
            "method": method,
        },
    )
    with pytest.raises(RuntimeError, match="RPC getBalance failed"):
        adapter.get_sol_balance()
    with pytest.raises(RuntimeError, match="RPC getTokenAccountsByOwner failed"):
        adapter.get_usdc_balance()


def test_get_configured_rpc_urls_dedups_and_strips() -> None:
    urls = chain_rpc.get_configured_rpc_urls(
        "  https://api.mainnet-beta.solana.com ",
        " https://mainnet.helius-rpc.com/?api-key=abc , https://api.mainnet-beta.solana.com , , https://solana-mainnet.g.alchemy.com/v2/xyz ",
    )
    assert urls == [
        "https://api.mainnet-beta.solana.com",
        "https://mainnet.helius-rpc.com/?api-key=abc",
        "https://solana-mainnet.g.alchemy.com/v2/xyz",
    ]

    urls_from_tuple = chain_rpc.get_configured_rpc_urls(
        "https://api.devnet.solana.com",
        ("https://api.devnet.solana.com", "http://127.0.0.1:8899", ""),
    )
    assert urls_from_tuple == [
        "https://api.devnet.solana.com",
        "http://127.0.0.1:8899",
    ]

