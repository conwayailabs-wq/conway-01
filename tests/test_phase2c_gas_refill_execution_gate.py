"""Phase 2C — GAS_REFILL execution authority gate tests.

Verifies that execute_gas_refill cannot reach execute_jupiter_swap without
passing assert_mainnet_ready() and require_multisig() at execution time.

Rules:
  - NO real Mainnet RPC.
  - NO real signer.
  - NO real Jupiter swap.
  - execute_jupiter_swap is instrumented to detect any call.

Tests:
  1.  Mock adapter → no real swap, no gate called.
  2.  Simulation mode (real adapter) → gate denies, no swap.
  3.  Real adapter, missing MAINNET_EXPLICITLY_APPROVED → gate denies.
  4.  Real adapter, missing MAINNET_SIGNER_URL → gate denies.
  5.  Real adapter, ALLOW_ONCHAIN_BROADCAST=false → gate denies.
  6.  Real adapter, multisig required but not satisfied → multisig denies.
  7.  Real adapter, all gates pass → reaches Jupiter boundary (swap function
      called but immediately raises JupiterSwapError — no real swap).
  8.  Jupiter is NOT called when mainnet gate fails.
  9.  Jupiter is NOT called when multisig gate fails.
  10. Cooldown reset does not bypass the gate (gate checked regardless).
  11. MAINNET_AUTOMATON_MODE does NOT remove execution-time gate.
"""
import hashlib
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config  # noqa: E402
from economic_core.gas_refill import execute_gas_refill  # noqa: E402

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_BASE_DECISION = {
    "refill": True,
    "reason": "gas_below_floor",
    "amount_usdc": 1.0,
    "sol_balance": 0.001,
    "gas_floor": 0.01,
    "target_sol": 0.05,
}


def _patch_real_adapter(monkeypatch):
    """Make get_finance_adapter() return a fake real-money adapter."""

    class _FakeKeyManager:
        def get_public_key(self):
            return "FakePublicKey11111111111111111111111111111111"

    class _FakeRealAdapter:
        is_real_money = True
        kind = type("K", (), {"value": "solana_adapter"})()
        key_manager = _FakeKeyManager()

        def get_usdc_balance(self):
            return 100.0

    import finance as _fin
    monkeypatch.setattr(_fin, "get_finance_adapter", lambda: _FakeRealAdapter())


def _patch_mock_adapter(monkeypatch):
    """Make get_finance_adapter() return a fake mock adapter."""

    class _FakeMockAdapter:
        is_real_money = False
        kind = type("K", (), {"value": "mock_ledger"})()

    import finance as _fin
    monkeypatch.setattr(_fin, "get_finance_adapter", lambda: _FakeMockAdapter())


def _patch_apply_gas_refill(monkeypatch):
    """Stub economy.apply_gas_refill so we don't need a real DB."""
    import economy as _econ
    monkeypatch.setattr(
        _econ,
        "apply_gas_refill",
        lambda amount, agent_id=None: {"ok": True, "amount": amount},
    )


def _patch_log_audit(monkeypatch):
    """Stub database.log_audit so tests don't need a DB."""
    import database as _db
    monkeypatch.setattr(_db, "log_audit", lambda *a, **kw: None)


# ---------------------------------------------------------------------------
# 1. Mock adapter → no real swap path entered
# ---------------------------------------------------------------------------

def test_mock_adapter_no_real_swap(monkeypatch):
    """Mock ledger: execute_gas_refill skips the is_real_money block entirely."""
    jupiter_called = []

    _patch_mock_adapter(monkeypatch)
    _patch_apply_gas_refill(monkeypatch)
    _patch_log_audit(monkeypatch)

    import finance.jupiter_swap as _jup
    monkeypatch.setattr(_jup, "execute_jupiter_swap", lambda *a, **kw: jupiter_called.append(1) or "mock_txid")

    result = execute_gas_refill(_BASE_DECISION, agent_id="test-agent")
    assert result["ok"] is True
    assert jupiter_called == [], "Jupiter must NOT be called on mock adapter"


# ---------------------------------------------------------------------------
# 2. Simulation mode → real adapter but mainnet gate should block
# ---------------------------------------------------------------------------

def test_simulation_mode_blocks_execution(monkeypatch):
    """SIMULATION_MODE=true causes assert_mainnet_ready to block."""
    jupiter_called = []

    _patch_real_adapter(monkeypatch)
    _patch_log_audit(monkeypatch)
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)
    monkeypatch.setattr(config, "SIMULATION_MODE", True)
    monkeypatch.setattr(config, "NETWORK", "mainnet-beta")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")

    import finance.jupiter_swap as _jup
    monkeypatch.setattr(_jup, "execute_jupiter_swap", lambda *a, **kw: jupiter_called.append(1) or "txid")

    result = execute_gas_refill(_BASE_DECISION, agent_id="test-agent")
    assert result["ok"] is False
    assert "mainnet_gate_denied" in result["reason"] or "real_swap_blocked_by_config" in result["reason"]
    assert jupiter_called == [], "Jupiter must NOT be called when gate fails"


# ---------------------------------------------------------------------------
# 3. Missing MAINNET_EXPLICITLY_APPROVED → gate denies
# ---------------------------------------------------------------------------

def test_missing_explicitly_approved_blocks(monkeypatch):
    jupiter_called = []

    _patch_real_adapter(monkeypatch)
    _patch_log_audit(monkeypatch)
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(config, "NETWORK", "mainnet-beta")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    monkeypatch.setattr(config, "MAINNET_EXPLICITLY_APPROVED", False)   # ← missing

    import finance.jupiter_swap as _jup
    monkeypatch.setattr(_jup, "execute_jupiter_swap", lambda *a, **kw: jupiter_called.append(1) or "txid")

    result = execute_gas_refill(_BASE_DECISION, agent_id="test-agent")
    assert result["ok"] is False
    assert "mainnet_gate_denied" in result["reason"]
    assert jupiter_called == []


# ---------------------------------------------------------------------------
# 4. Missing MAINNET_SIGNER_URL → gate denies
# ---------------------------------------------------------------------------

def test_missing_signer_url_blocks(monkeypatch):
    jupiter_called = []

    _patch_real_adapter(monkeypatch)
    _patch_log_audit(monkeypatch)
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(config, "NETWORK", "mainnet-beta")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    monkeypatch.setattr(config, "MAINNET_EXPLICITLY_APPROVED", True)
    monkeypatch.setattr(config, "MAINNET_SIGNER_URL", "")   # ← missing

    import finance.jupiter_swap as _jup
    monkeypatch.setattr(_jup, "execute_jupiter_swap", lambda *a, **kw: jupiter_called.append(1) or "txid")

    result = execute_gas_refill(_BASE_DECISION, agent_id="test-agent")
    assert result["ok"] is False
    assert "mainnet_gate_denied" in result["reason"]
    assert jupiter_called == []


# ---------------------------------------------------------------------------
# 5. ALLOW_ONCHAIN_BROADCAST=false → gate denies
# ---------------------------------------------------------------------------

def test_missing_broadcast_flag_blocks(monkeypatch):
    jupiter_called = []

    _patch_real_adapter(monkeypatch)
    _patch_log_audit(monkeypatch)
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(config, "NETWORK", "mainnet-beta")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    monkeypatch.setattr(config, "MAINNET_EXPLICITLY_APPROVED", True)
    monkeypatch.setattr(config, "MAINNET_SIGNER_URL", "https://signer.example.com")
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", False)   # ← missing

    import finance.jupiter_swap as _jup
    monkeypatch.setattr(_jup, "execute_jupiter_swap", lambda *a, **kw: jupiter_called.append(1) or "txid")

    result = execute_gas_refill(_BASE_DECISION, agent_id="test-agent")
    assert result["ok"] is False
    assert "mainnet_gate_denied" in result["reason"]
    assert jupiter_called == []


# ---------------------------------------------------------------------------
# 6. Multisig required but not satisfied → multisig gate denies
# ---------------------------------------------------------------------------

def test_multisig_not_satisfied_blocks(monkeypatch):
    jupiter_called = []

    _patch_real_adapter(monkeypatch)
    _patch_log_audit(monkeypatch)
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(config, "NETWORK", "mainnet-beta")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    monkeypatch.setattr(config, "MAINNET_EXPLICITLY_APPROVED", True)

    # Make assert_mainnet_ready() pass by stubbing it
    import security.mainnet_gate as _mg
    monkeypatch.setattr(_mg, "assert_mainnet_ready", lambda: {"ready": True, "blocking": []})

    # Make require_multisig raise PermissionError (threshold not met)
    import security.multisig as _ms
    monkeypatch.setattr(
        _ms,
        "require_multisig",
        lambda tx_id, amount: (_ for _ in ()).throw(
            PermissionError("Multisig not satisfied: need 2 approvals, have 0")
        ),
    )

    import finance.jupiter_swap as _jup
    monkeypatch.setattr(_jup, "execute_jupiter_swap", lambda *a, **kw: jupiter_called.append(1) or "txid")

    result = execute_gas_refill(_BASE_DECISION, agent_id="test-agent")
    assert result["ok"] is False
    assert "multisig_denied" in result["reason"]
    assert jupiter_called == []


# ---------------------------------------------------------------------------
# 7. All gates pass → Jupiter boundary reached (swap raises, no real swap)
# ---------------------------------------------------------------------------

def test_all_gates_pass_reaches_jupiter_boundary(monkeypatch):
    """With all authority gates satisfied the path reaches execute_jupiter_swap.
    We stub it to raise JupiterSwapError to confirm it was called without
    executing a real swap.
    """
    from finance.jupiter_swap import JupiterSwapError
    jupiter_called = []

    _patch_real_adapter(monkeypatch)
    _patch_log_audit(monkeypatch)
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)

    # Stub mainnet gate and multisig to pass
    import security.mainnet_gate as _mg
    import security.multisig as _ms
    monkeypatch.setattr(_mg, "assert_mainnet_ready", lambda: {"ready": True, "blocking": []})
    monkeypatch.setattr(_ms, "require_multisig", lambda tx_id, amount: None)

    import finance.jupiter_swap as _jup

    def _stub_swap(amount, pubkey, signer):
        jupiter_called.append(amount)
        raise JupiterSwapError("stubbed: no real swap in tests")

    monkeypatch.setattr(_jup, "execute_jupiter_swap", _stub_swap)

    result = execute_gas_refill(_BASE_DECISION, agent_id="test-agent")
    # Swap was attempted (= authority gates passed)
    assert len(jupiter_called) == 1, "Jupiter must have been called once"
    assert jupiter_called[0] == 1.0
    # But the swap itself failed (stubbed), so result is not ok
    assert result["ok"] is False
    assert "swap_failed" in result["reason"]


# ---------------------------------------------------------------------------
# 8. Jupiter NOT called when mainnet gate fails
# ---------------------------------------------------------------------------

def test_jupiter_not_called_on_gate_failure(monkeypatch):
    jupiter_called = []

    _patch_real_adapter(monkeypatch)
    _patch_log_audit(monkeypatch)
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)

    import security.mainnet_gate as _mg
    monkeypatch.setattr(
        _mg,
        "assert_mainnet_ready",
        lambda: (_ for _ in ()).throw(RuntimeError("MAINNET GATE BLOCKED — missing: explicit_approval")),
    )

    import finance.jupiter_swap as _jup
    monkeypatch.setattr(_jup, "execute_jupiter_swap", lambda *a, **kw: jupiter_called.append(1) or "txid")

    result = execute_gas_refill(_BASE_DECISION)
    assert result["ok"] is False
    assert jupiter_called == []


# ---------------------------------------------------------------------------
# 9. Jupiter NOT called when multisig gate fails
# ---------------------------------------------------------------------------

def test_jupiter_not_called_on_multisig_failure(monkeypatch):
    jupiter_called = []

    _patch_real_adapter(monkeypatch)
    _patch_log_audit(monkeypatch)
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)

    import security.mainnet_gate as _mg
    import security.multisig as _ms
    monkeypatch.setattr(_mg, "assert_mainnet_ready", lambda: {"ready": True})
    monkeypatch.setattr(
        _ms,
        "require_multisig",
        lambda tx_id, amount: (_ for _ in ()).throw(PermissionError("Multisig not satisfied")),
    )

    import finance.jupiter_swap as _jup
    monkeypatch.setattr(_jup, "execute_jupiter_swap", lambda *a, **kw: jupiter_called.append(1) or "txid")

    result = execute_gas_refill(_BASE_DECISION)
    assert result["ok"] is False
    assert jupiter_called == []


# ---------------------------------------------------------------------------
# 10. Retry (second call) does not bypass the gate
# ---------------------------------------------------------------------------

def test_retry_cannot_bypass_gate(monkeypatch):
    """Even when called twice in sequence, gate is re-evaluated each time."""
    jupiter_called = []

    _patch_real_adapter(monkeypatch)
    _patch_log_audit(monkeypatch)
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)

    call_count = {"n": 0}

    def _gate():
        call_count["n"] += 1
        raise RuntimeError("gate always fails")

    import security.mainnet_gate as _mg
    monkeypatch.setattr(_mg, "assert_mainnet_ready", _gate)

    import finance.jupiter_swap as _jup
    monkeypatch.setattr(_jup, "execute_jupiter_swap", lambda *a, **kw: jupiter_called.append(1) or "txid")

    r1 = execute_gas_refill(_BASE_DECISION)
    r2 = execute_gas_refill(_BASE_DECISION)

    assert r1["ok"] is False
    assert r2["ok"] is False
    assert call_count["n"] == 2, "Gate must be checked on every call"
    assert jupiter_called == []


# ---------------------------------------------------------------------------
# 11. MAINNET_AUTOMATON_MODE does NOT remove execution-time gate
# ---------------------------------------------------------------------------

def test_automaton_mode_does_not_bypass_execution_gate(monkeypatch):
    """MAINNET_AUTOMATON_MODE relaxes eligibility checks but must NOT remove
    the execution-time assert_mainnet_ready() call added by Phase 2C.
    """
    jupiter_called = []

    _patch_real_adapter(monkeypatch)
    _patch_log_audit(monkeypatch)
    monkeypatch.setattr(config, "GAS_REFILL_ALLOW_REAL_SWAP", True)
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)

    # Gate fails despite AUTOMATON_MODE being true
    import security.mainnet_gate as _mg
    monkeypatch.setattr(
        _mg,
        "assert_mainnet_ready",
        lambda: (_ for _ in ()).throw(RuntimeError("MAINNET GATE BLOCKED — missing: multisig")),
    )

    import finance.jupiter_swap as _jup
    monkeypatch.setattr(_jup, "execute_jupiter_swap", lambda *a, **kw: jupiter_called.append(1) or "txid")

    result = execute_gas_refill(_BASE_DECISION)
    assert result["ok"] is False
    assert "mainnet_gate_denied" in result["reason"]
    assert jupiter_called == [], "AUTOMATON_MODE must not remove execution gate"
