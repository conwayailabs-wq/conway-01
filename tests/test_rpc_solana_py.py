"""
tests/test_rpc_solana_py.py — Hermetic unit tests for chain.rpc.rpc_get_balance_solana_py.

The helper is ADDITIVE (no existing code path is touched) and read-only:
  - NEVER signs, NEVER broadcasts, NEVER touches key material.
  - HTTPS + non-mainnet RPC enforced (NetworkPolicyError, same as rpc_call).
  - Fail-open READ: transport errors come back as ok=False.

All tests here are hermetic — network is fully faked via _client_factory.
"""

from __future__ import annotations

import pytest

from chain.rpc import rpc_get_balance_solana_py
from security.network import NetworkPolicyError

DEVNET = "https://api.devnet.solana.com"
VALID_ADDR = "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"


class _FakeClient:
    """Fake solana-py AsyncClient with a scripted get_balance."""

    def __init__(self, rpc_url: str, timeout: float = 8.0):
        self.rpc_url = rpc_url
        self.timeout = timeout
        self.closed = False

    async def get_balance(self, pubkey):
        from solders.pubkey import Pubkey
        assert isinstance(pubkey, Pubkey)
        return {"result": {"value": 4_991_900_000}}

    async def close(self):
        self.closed = True


class _BrokenClient(_FakeClient):
    async def get_balance(self, pubkey):
        raise ConnectionError("simulated RPC outage")


def _factory(client_cls):
    """Return a factory that records the constructed client instance."""

    def _make(url: str, timeout: float):
        _make.instances.append(client_cls(url, timeout))
        return _make.instances[-1]

    _make.instances = []
    return _make


def test_mainnet_url_raises_network_policy():
    """Fail-closed: mainnet RPC is rejected exactly like rpc_call."""
    with pytest.raises(NetworkPolicyError):
        rpc_get_balance_solana_py(
            "https://api.mainnet-beta.solana.com",
            VALID_ADDR,
        )


def test_balance_returns_lamports_and_sol():
    """Happy path: typed AsyncClient balance is normalized to lamports + SOL."""
    factory = _factory(_FakeClient)
    out = rpc_get_balance_solana_py(DEVNET, VALID_ADDR, _client_factory=factory)

    assert out["ok"] is True
    assert out["lamports"] == 4_991_900_000
    assert out["sol"] == pytest.approx(4.9919, abs=1e-6)
    assert out["method"] == "get_balance"
    assert "error" not in out
    # Client was closed (no leaked connections)
    assert factory.instances[0].closed is True


def test_network_outage_fails_soft():
    """Transport error -> ok=False (fail-open READ, no exception)."""
    factory = _factory(_BrokenClient)
    out = rpc_get_balance_solana_py(DEVNET, VALID_ADDR, _client_factory=factory)

    assert out["ok"] is False
    assert "simulated RPC outage" in out["error"]


def test_invalid_address_fails_before_io():
    """Invalid pubkey fails fast without constructing a client."""
    factory = _factory(_FakeClient)
    out = rpc_get_balance_solana_py(
        DEVNET,
        "not-a-valid-pubkey",
        _client_factory=factory,
    )

    assert out["ok"] is False
    assert factory.instances == []