"""RPC helper guards fail closed before any outbound network call."""

import pytest

from config import config
from payment_service import devnet_probe, reconciliation


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/rpc",
        "https://evilsolana.com",
        "http://127.0.0.1:8080",
        "https://api.mainnet-beta.solana.com",
        "",
    ],
)
def test_devnet_probe_refuses_non_allowlisted_endpoint_before_rpc(monkeypatch, url):
    monkeypatch.setenv("DEVNET_PAYMENT_SIGNATURE", "synthetic-signature")
    monkeypatch.setattr(
        devnet_probe,
        "_rpc_get_transaction",
        lambda *_args, **_kwargs: pytest.fail("RPC must not be called for a rejected endpoint"),
    )

    result = devnet_probe.probe(url)

    assert result.live_devnet_available is False
    assert "BLOCKED_RPC_POLICY" in result.blocked_reason
    assert result.rpc_called is False


def test_devnet_probe_internal_rpc_helper_rejects_arbitrary_host(monkeypatch):
    monkeypatch.setattr(
        devnet_probe,
        "urlopen_no_redirect",
        lambda *_args, **_kwargs: pytest.fail("RPC must not be called for a rejected endpoint"),
    )

    with pytest.raises(devnet_probe.MainnetRejected):
        devnet_probe._rpc_get_transaction("synthetic-signature", "https://evil.example/rpc")


def test_devnet_probe_accepts_allowlisted_devnet_endpoint_without_faking_success(monkeypatch):
    monkeypatch.setenv("DEVNET_PAYMENT_SIGNATURE", "synthetic-signature")
    monkeypatch.setattr(devnet_probe, "_rpc_get_transaction", lambda *_args: None)

    result = devnet_probe.probe("https://api.devnet.solana.com")

    assert result.live_devnet_available is False
    assert result.rpc_called is True
    assert result.blocked_reason


def test_treasury_ata_rpc_helper_refuses_arbitrary_host_before_network(monkeypatch):
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://evil.example/rpc")
    monkeypatch.setattr(reconciliation, "SOLANA_RPC_URL", "https://evil.example/rpc")
    monkeypatch.setattr(
        reconciliation,
        "urlopen_no_redirect",
        lambda *_args, **_kwargs: pytest.fail("unallowlisted RPC must not be contacted"),
    )

    # Different values force the helper down the RPC verification path.
    result = reconciliation._is_ata_of_treasury(
        "SyntheticTokenAccount1111111111111111111111111111111",
        "SyntheticTreasuryOwner111111111111111111111111111",
    )

    assert result is False
