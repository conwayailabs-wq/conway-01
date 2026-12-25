"""Phase Automaton — Mainnet Full Autonomy tests.

Validates that MAINNET_AUTOMATON_MODE=true (the "Chave Mestra") unlocks
autonomous operation on the Solana Mainnet:
  - Gas refill (survival: USDC -> SOL) works on Mainnet with the flag.
  - Owner profit withdrawal (creator payment) is staged READY on Mainnet.
  - All other gates (MAINNET_EXPLICITLY_APPROVED, remote signer, caps) remain.
  - With the flag OFF, Mainnet is still fully blocked (no regression).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config  # noqa: E402
from security.network import (  # noqa: E402
    NetworkPolicyError,
    assert_autonomy_allowed,
    assert_devnet_autonomy_allowed,
    assert_network_allowed,
)


# --- 1. assert_autonomy_allowed ---


class TestAutonomyAllowedMainnet:
    """Network policy gate for Automaton Mode."""

    def test_mainnet_blocked_without_flag(self, monkeypatch):
        """By default Mainnet must always be blocked in the autonomy gate."""
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
        with pytest.raises(NetworkPolicyError, match="Mainnet blocked"):
            assert_autonomy_allowed(
                "mainnet-beta", True, "https://api.mainnet-beta.solana.com"
            )

    def test_mainnet_allowed_with_flag(self, monkeypatch):
        """With MAINNET_AUTOMATON_MODE=true the Mainnet RPC must pass."""
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
        # Should NOT raise
        assert_autonomy_allowed(
            "mainnet-beta", True, "https://api.mainnet-beta.solana.com"
        )

    def test_mainnet_unknown_rpc_blocked_even_with_flag(self, monkeypatch):
        """Unknown Mainnet RPCs are rejected even in Automaton Mode."""
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
        with pytest.raises(NetworkPolicyError, match="not authorized"):
            assert_autonomy_allowed(
                "mainnet-beta", True, "https://some-random-rpc.example.com"
            )

    def test_devnet_still_works_with_flag_off(self, monkeypatch):
        """Devnet autonomy must continue working regardless of the flag."""
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
        # Should NOT raise
        assert_autonomy_allowed(
            "solana-devnet", True, "https://api.devnet.solana.com"
        )

    def test_autonomy_disabled_always_blocked(self, monkeypatch):
        """autonomy_enabled=False must be rejected regardless of network or flag."""
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
        with pytest.raises(NetworkPolicyError, match="kill switch"):
            assert_autonomy_allowed("mainnet-beta", False, "https://api.mainnet-beta.solana.com")

    def test_backwards_compat_alias(self, monkeypatch):
        """assert_devnet_autonomy_allowed is still importable and delegates correctly."""
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
        with pytest.raises(NetworkPolicyError):
            assert_devnet_autonomy_allowed(
                "mainnet-beta", True, "https://api.mainnet-beta.solana.com"
            )


# --- 2. assert_network_allowed ---


class TestNetworkAllowedMainnet:
    """General network allow check for Automaton Mode."""

    def test_mainnet_blocked_without_flag(self, monkeypatch):
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
        with pytest.raises(NetworkPolicyError, match="MAINNET BLOCKED"):
            assert_network_allowed(
                "mainnet-beta", False, True,
                rpc_url="https://api.mainnet-beta.solana.com",
                finance_backend="solana_adapter",
            )

    def test_mainnet_allowed_with_flag(self, monkeypatch):
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
        # Should NOT raise
        assert_network_allowed(
            "mainnet-beta", False, False,
            rpc_url="https://api.mainnet-beta.solana.com",
            finance_backend="solana_adapter",
        )


# --- 3. mainnet_gate.py ---


class TestMainnetGateAutomatonMode:
    """mainnet_gate.evaluate_mainnet_readiness with MAINNET_AUTOMATON_MODE."""

    def _minimal_approved(self, monkeypatch):
        monkeypatch.setattr(config, "MAINNET_EXPLICITLY_APPROVED", True)
        monkeypatch.setattr(config, "FINANCE_BACKEND", "solana_adapter")
        monkeypatch.setattr(config, "SIMULATION_MODE", False)
        monkeypatch.setattr(config, "MAINNET_SIGNER_URL", "https://signer.example.com")
        monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", True)
        monkeypatch.setattr(config, "PER_TX_LIMIT_USD", 5.0)
        monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 3.0)
        monkeypatch.setattr(config, "DAILY_LIMIT_USD", 10.0)

    def test_autonomy_off_check_passes_in_automaton_mode(self, monkeypatch):
        from security.mainnet_gate import evaluate_mainnet_readiness
        self._minimal_approved(monkeypatch)
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
        monkeypatch.setattr(config, "AUTONOMY_ENABLED", True)
        monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", True)
        monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", False)
        monkeypatch.setattr(config, "NETWORK", "mainnet-beta")
        monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")

        report = evaluate_mainnet_readiness()
        checks = {c["id"]: c["ok"] for c in report["checks"]}
        assert checks["autonomy_off"] is True
        assert checks["human_approval"] is True

    def test_autonomy_still_blocked_without_flag(self, monkeypatch):
        from security.mainnet_gate import evaluate_mainnet_readiness
        self._minimal_approved(monkeypatch)
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
        monkeypatch.setattr(config, "AUTONOMY_ENABLED", True)
        monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", True)
        monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", True)
        monkeypatch.setattr(config, "NETWORK", "mainnet-beta")
        monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")

        report = evaluate_mainnet_readiness()
        checks = {c["id"]: c["ok"] for c in report["checks"]}
        assert checks["autonomy_off"] is False


# --- 4. Gas Refill gate ---


class TestGasRefillAutomatonMode:
    """economic_core.gas_refill._assert_autonomy_gate with MAINNET_AUTOMATON_MODE."""

    def test_gate_passes_in_automaton_mode(self, monkeypatch):
        from economic_core.gas_refill import _assert_autonomy_gate
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
        monkeypatch.setattr(config, "MAINNET_EXPLICITLY_APPROVED", True)
        _assert_autonomy_gate()

    def test_gate_requires_explicit_approval_in_automaton_mode(self, monkeypatch):
        from economic_core.gas_refill import _assert_autonomy_gate
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
        monkeypatch.setattr(config, "MAINNET_EXPLICITLY_APPROVED", False)
        with pytest.raises(RuntimeError, match="MAINNET_EXPLICITLY_APPROVED"):
            _assert_autonomy_gate()

    def test_gate_devnet_path_unchanged(self, monkeypatch):
        from economic_core.gas_refill import _assert_autonomy_gate
        monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
        monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", False)
        with pytest.raises(RuntimeError, match="autonomy disabled"):
            _assert_autonomy_gate()
