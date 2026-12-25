"""Tests for Phase 4 — Real Devnet Transaction Staging + Broadcast.

These tests are gated by config.NETWORK != 'solana-devnet' (skipped in CI).
They verify the security gates and module structure without requiring a real
keypair or RPC endpoint.
"""

import os
import sys

import pytest

# Skip entire module unless explicitly enabled
pytestmark = pytest.mark.skipif(
    os.environ.get("DEVNET_E2E") != "1",
    reason="Devnet E2E tests require DEVNET_E2E=1 + funded keypair",
)


def test_network_gate_blocks_non_devnet(monkeypatch):
    """Module must refuse to run when config.NETWORK != 'solana-devnet'."""
    from chain.devnet_tx import NetworkPolicyError, stage_sol_transfer

    monkeypatch.setattr(
        "chain.devnet_tx.config.NETWORK", "mainnet-beta", raising=False
    )
    with pytest.raises(NetworkPolicyError):
        stage_sol_transfer(
            recipient="AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg",
            amount_sol=0.001,
        )


def test_stage_sol_transfer_requires_keypair(monkeypatch, tmp_path):
    """Staging must fail-closed when SECURITY_KEYPAIR_PATH is missing."""
    from chain.devnet_tx import stage_sol_transfer

    monkeypatch.setattr(
        "chain.devnet_tx.config.NETWORK", "solana-devnet", raising=False
    )
    monkeypatch.delenv("SECURITY_KEYPAIR_PATH", raising=False)

    with pytest.raises(RuntimeError, match="keypair"):
        stage_sol_transfer(
            recipient="AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg",
            amount_sol=0.001,
        )


def test_stage_usdc_transfer_requires_keypair(monkeypatch):
    """USDC staging must also fail-closed without keypair."""
    from chain.devnet_tx import stage_usdc_transfer

    monkeypatch.setattr(
        "chain.devnet_tx.config.NETWORK", "solana-devnet", raising=False
    )
    monkeypatch.delenv("SECURITY_KEYPAIR_PATH", raising=False)

    with pytest.raises(RuntimeError, match="keypair"):
        stage_usdc_transfer(
            recipient="AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg",
            amount_usd=1.0,
        )


def test_stage_rejects_zero_amount():
    """Zero or negative amounts must raise ValueError."""
    from chain.devnet_tx import stage_sol_transfer, stage_usdc_transfer

    with pytest.raises(ValueError, match="positive"):
        stage_sol_transfer(
            recipient="AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg",
            amount_sol=0,
        )
    with pytest.raises(ValueError, match="positive"):
        stage_usdc_transfer(
            recipient="AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg",
            amount_usd=-1,
        )


def test_approve_and_broadcast_blocks_unauthorized(monkeypatch):
    """approve_and_broadcast must block when REQUIRE_HUMAN_APPROVAL=True."""
    from chain.devnet_tx import approve_and_broadcast

    monkeypatch.setattr(
        "chain.devnet_tx.config.NETWORK", "solana-devnet", raising=False
    )
    monkeypatch.setattr(
        "chain.devnet_tx.config.REQUIRE_HUMAN_APPROVAL", True, raising=False
    )

    with pytest.raises(PermissionError, match="Human approval required"):
        approve_and_broadcast("tx_fake", operator_authorized=False)
