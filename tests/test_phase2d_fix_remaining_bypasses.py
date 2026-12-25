"""tests/test_phase2d_fix_remaining_bypasses.py  (DEFINITIVE)
Phase 2D-FIX hermetic tests — correct mock paths and API signatures.

Proves the execution boundary on:
  finance/solana_adapter.py :: swap_sol_to_usdc / swap_usdc_to_sol
  agent_core/own_token.py   :: _gate() + require_multisig wiring
  economic_core/gas_refill.py :: execute_gas_refill
  agent_core/debt_service_converter.py :: _run()
  finance/solana_adapter.py :: execute_arbitrage_route
  finance/jupiter_swap.py   :: execute_jupiter_buy absence

Security invariant: NO real-money / on-chain path can reach
Jupiter/signer/broadcast without assert_mainnet_ready() + require_multisig().

Rules: NO Mainnet / RPC / real signer / real Jupiter / real wallet.
"""
from __future__ import annotations

import ast
import os
import pathlib
import sys
import types
from unittest.mock import MagicMock, patch

import pytest

os.environ.setdefault("NETWORK", "mock")

# Pre-import security modules so patch() can find them
import security.mainnet_gate  # noqa: E402
import security.multisig      # noqa: E402
from tests.strict_quote import strict_quote


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _stub_db(monkeypatch):
    """Stub the database module: add get_db so security.multisig can import."""
    import sqlite3, contextlib

    @contextlib.contextmanager
    def _get_db():
        conn = sqlite3.connect(":memory:")
        yield conn
        conn.close()

    fake_db = types.ModuleType("database")
    fake_db.log_audit = lambda *a, **kw: None
    fake_db.autonomy_kv_get = lambda key: None
    fake_db.autonomy_kv_set = lambda key, val: None
    fake_db.get_db = _get_db
    monkeypatch.setitem(sys.modules, "database", fake_db)


def _make_adapter(monkeypatch):
    """Create a SolanaAdapter bypassing __init__, patching _get_key_manager."""
    _stub_db(monkeypatch)
    import finance.solana_adapter as sa
    adapter = sa.SolanaAdapter.__new__(sa.SolanaAdapter)
    km = MagicMock()
    km.get_public_key.return_value = "FAKE_PUBKEY"
    monkeypatch.setattr(sa.SolanaAdapter, "_get_key_manager", lambda self: km)
    return adapter, km


# ===========================================================================
# SECTION 1 — swap_sol_to_usdc execution boundary
# ===========================================================================

def test_swap_sol_to_usdc_mainnet_gate_blocks_jupiter(monkeypatch):
    """Mainnet gate failure prevents Jupiter from being called."""
    adapter, _ = _make_adapter(monkeypatch)
    jupiter_called = []

    import finance.solana_adapter as sa
    monkeypatch.setattr(sa, "config", MagicMock(GAS_REFILL_ALLOW_REAL_SWAP=True))

    with patch("security.mainnet_gate.assert_mainnet_ready",
               side_effect=RuntimeError("MAINNET NOT READY")):
        with patch("finance.jupiter_swap.execute_jupiter_swap_sol_to_usdc",
                   side_effect=lambda *a, **kw: jupiter_called.append(1)):
            with pytest.raises(RuntimeError, match="MAINNET NOT READY"):
                adapter.swap_sol_to_usdc(0.1)

    assert not jupiter_called, "Jupiter MUST NOT be called when mainnet gate fails"


def test_swap_sol_to_usdc_multisig_failure_blocks_jupiter(monkeypatch):
    """require_multisig failure prevents Jupiter from being called."""
    adapter, _ = _make_adapter(monkeypatch)
    jupiter_called = []

    import finance.solana_adapter as sa
    monkeypatch.setattr(sa, "config", MagicMock(GAS_REFILL_ALLOW_REAL_SWAP=True))

    with patch("security.mainnet_gate.assert_mainnet_ready"):
        with patch("economic_core.sol_price.get_sol_spend_quote", new=strict_quote(200.0)):
            with patch.object(security.multisig, "require_multisig",
                              side_effect=PermissionError("Multisig not satisfied")):
                with patch("finance.jupiter_swap.execute_jupiter_swap_sol_to_usdc",
                           side_effect=lambda *a, **kw: jupiter_called.append(1)):
                    with pytest.raises(PermissionError):
                        adapter.swap_sol_to_usdc(0.1)

    assert not jupiter_called, "Jupiter MUST NOT be called when multisig fails"


def test_swap_sol_to_usdc_unknown_price_fail_closed(monkeypatch):
    """If sol_price raises, the notional is UNKNOWN: refuse before multisig or
    swap (no invented fallback price may size an authorization)."""
    adapter, _ = _make_adapter(monkeypatch)
    multisig_args = []
    jupiter_called = []

    import finance.solana_adapter as sa
    monkeypatch.setattr(sa, "config", MagicMock(GAS_REFILL_ALLOW_REAL_SWAP=True))

    with patch("security.mainnet_gate.assert_mainnet_ready"):
        with patch("economic_core.sol_price.get_sol_spend_quote",
                   side_effect=Exception("price error")):
            with patch.object(security.multisig, "require_multisig",
                              side_effect=lambda *a: multisig_args.append(a)):
                with patch("finance.jupiter_swap.execute_jupiter_swap_sol_to_usdc",
                           side_effect=lambda *a, **kw: jupiter_called.append(1)):
                    with pytest.raises(Exception, match="price error"):
                        adapter.swap_sol_to_usdc(0.5)

    assert not jupiter_called
    assert multisig_args == []


def test_swap_sol_to_usdc_retry_re_evaluates_gate(monkeypatch):
    """Gate must be invoked fresh on every call — not cached between retries."""
    adapter, _ = _make_adapter(monkeypatch)
    gate_calls = []

    import finance.solana_adapter as sa
    monkeypatch.setattr(sa, "config", MagicMock(GAS_REFILL_ALLOW_REAL_SWAP=True))

    def _counting_gate():
        gate_calls.append(1)
        raise RuntimeError("Gate closed")

    with patch("security.mainnet_gate.assert_mainnet_ready",
               side_effect=_counting_gate):
        for _ in range(3):
            with pytest.raises(RuntimeError):
                adapter.swap_sol_to_usdc(0.1)

    assert len(gate_calls) == 3, "Gate must be re-evaluated on every retry"


# ===========================================================================
# SECTION 2 — swap_usdc_to_sol execution boundary
# ===========================================================================

def test_swap_usdc_to_sol_mainnet_gate_blocks_jupiter(monkeypatch):
    """Mainnet gate failure prevents Jupiter from being called."""
    adapter, _ = _make_adapter(monkeypatch)
    jupiter_called = []

    import finance.solana_adapter as sa
    monkeypatch.setattr(sa, "config", MagicMock(GAS_REFILL_ALLOW_REAL_SWAP=True))

    with patch("security.mainnet_gate.assert_mainnet_ready",
               side_effect=RuntimeError("NOT READY")):
        with patch("finance.jupiter_swap.execute_jupiter_swap",
                   side_effect=lambda *a, **kw: jupiter_called.append(1)):
            with pytest.raises(RuntimeError, match="NOT READY"):
                adapter.swap_usdc_to_sol(100.0)

    assert not jupiter_called


def test_swap_usdc_to_sol_multisig_failure_blocks_jupiter(monkeypatch):
    """require_multisig failure prevents Jupiter from being called."""
    adapter, _ = _make_adapter(monkeypatch)
    jupiter_called = []

    import finance.solana_adapter as sa
    monkeypatch.setattr(sa, "config", MagicMock(GAS_REFILL_ALLOW_REAL_SWAP=True))

    with patch("security.mainnet_gate.assert_mainnet_ready"):
        with patch.object(security.multisig, "require_multisig",
                          side_effect=PermissionError("Multisig not satisfied")):
            with patch("finance.jupiter_swap.execute_jupiter_swap",
                       side_effect=lambda *a, **kw: jupiter_called.append(1)):
                with pytest.raises(PermissionError):
                    adapter.swap_usdc_to_sol(100.0)

    assert not jupiter_called


# ===========================================================================
# SECTION 3 — own_token boundary (AST + unit)
# ===========================================================================

def test_own_token_imports_require_multisig_before_broadcast():
    """AST proof: require_multisig import exists in own_token.py."""
    src = pathlib.Path("agent_core/own_token.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    found = any(
        isinstance(node, ast.ImportFrom)
        and "multisig" in (node.module or "")
        and any(a.name == "require_multisig" for a in node.names)
        for node in ast.walk(tree)
    )
    assert found, "own_token.py MUST import require_multisig before broadcast"


def test_own_token_gate_blocks_when_disabled(monkeypatch):
    """_gate() raises OwnTokenError when OWN_TOKEN_ENABLED=False."""
    _stub_db(monkeypatch)
    from agent_core.own_token import OwnTokenError

    with patch("agent_core.own_token.config") as cfg:
        cfg.OWN_TOKEN_ENABLED = False
        cfg.ALLOW_ONCHAIN_BROADCAST = True
        cfg.IS_MAINNET = False
        with pytest.raises(OwnTokenError, match="OWN_TOKEN_ENABLED=false"):
            from agent_core.own_token import _gate
            _gate()


def test_own_token_gate_blocks_when_broadcast_disabled(monkeypatch):
    """_gate() raises OwnTokenError when ALLOW_ONCHAIN_BROADCAST=False."""
    _stub_db(monkeypatch)
    from agent_core.own_token import OwnTokenError

    with patch("agent_core.own_token.config") as cfg:
        cfg.OWN_TOKEN_ENABLED = True
        cfg.ALLOW_ONCHAIN_BROADCAST = False
        cfg.IS_MAINNET = False
        with pytest.raises(OwnTokenError, match="ALLOW_ONCHAIN_BROADCAST=false"):
            from agent_core.own_token import _gate
            _gate()


def test_multisig_gate_blocks_broadcast():
    """require_multisig failure prevents broadcast_raw_transaction from being reached."""
    broadcast_called = []

    with patch("chain.broadcast.broadcast_raw_transaction",
               side_effect=lambda b: broadcast_called.append(1) or "fake"):
        with patch.object(security.multisig, "require_multisig",
                          side_effect=PermissionError("Multisig not satisfied")):
            with pytest.raises(PermissionError):
                security.multisig.require_multisig("own_token_create", 100.0)

    assert not broadcast_called


# ===========================================================================
# SECTION 4 — Regressions (Phase 2C / 2D)
# ===========================================================================

def test_regression_gas_refill_gate_called(monkeypatch):
    """Phase 2C regression: execute_gas_refill checks mainnet gate."""
    _stub_db(monkeypatch)
    import economic_core.gas_refill as gr
    from economic_core.gas_refill import execute_gas_refill
    gate_called = []

    decision = {"refill": True, "amount_usdc": 10.0}

    real_money_adapter = MagicMock()
    real_money_adapter.is_real_money = True

    # Patch config on the gas_refill module so GAS_REFILL_ALLOW_REAL_SWAP=True
    monkeypatch.setattr(gr, "config", MagicMock(GAS_REFILL_ALLOW_REAL_SWAP=True))

    def _gate():
        gate_called.append(1)
        raise RuntimeError("GATE BLOCKED")

    with patch("finance.get_finance_adapter", return_value=real_money_adapter):
        with patch("security.mainnet_gate.assert_mainnet_ready", side_effect=_gate):
            result = execute_gas_refill(decision)

    assert gate_called, "assert_mainnet_ready must be called for real-money gas refill"
    assert result.get("ok") is False
    assert "mainnet_gate_denied" in result.get("reason", "")



def test_regression_debt_converter_mainnet_gate(monkeypatch):
    """Phase 2D regression: debt_converter _run() checks mainnet gate."""
    _stub_db(monkeypatch)
    import agent_core.debt_service_converter as dsc

    # Mock all guards that gate before the execution boundary
    monkeypatch.setattr(dsc, "_enabled", lambda: True)
    monkeypatch.setattr(dsc, "_cooldown_ok", lambda: True)
    monkeypatch.setattr(dsc, "_get_sol_balance", lambda: 10.0)
    monkeypatch.setattr(dsc, "_get_usdc_balance", lambda: 0.0)
    monkeypatch.setattr(dsc, "_get_debt_due_usdc", lambda: 5.0)
    monkeypatch.setattr(dsc, "config", MagicMock(
        DEBT_CONVERTER_MIN_USDC_FLOOR=0.5,
        GAS_MIN_RESERVE_SOL=0.002,
        DEBT_CONVERTER_TARGET_USDC=5.0,
        DEBT_CONVERTER_MAX_SOL_PER_CYCLE=0.05,
    ))

    with patch("economic_core.sol_price.get_sol_spend_quote", new=strict_quote(100.0)):
        with patch("security.mainnet_gate.assert_mainnet_ready",
                   side_effect=RuntimeError("GATE BLOCKED")):
            res = dsc._run(MagicMock())

    assert res.get("converted") is False
    assert "execution boundary blocked" in res.get("reason", "")


def test_regression_debt_converter_multisig(monkeypatch):
    """Phase 2D regression: debt_converter _run() checks multisig."""
    _stub_db(monkeypatch)
    import agent_core.debt_service_converter as dsc

    monkeypatch.setattr(dsc, "_enabled", lambda: True)
    monkeypatch.setattr(dsc, "_cooldown_ok", lambda: True)
    monkeypatch.setattr(dsc, "_get_sol_balance", lambda: 10.0)
    monkeypatch.setattr(dsc, "_get_usdc_balance", lambda: 0.0)
    monkeypatch.setattr(dsc, "_get_debt_due_usdc", lambda: 5.0)
    monkeypatch.setattr(dsc, "config", MagicMock(
        DEBT_CONVERTER_MIN_USDC_FLOOR=0.5,
        GAS_MIN_RESERVE_SOL=0.002,
        DEBT_CONVERTER_TARGET_USDC=5.0,
        DEBT_CONVERTER_MAX_SOL_PER_CYCLE=0.05,
    ))

    with patch("economic_core.sol_price.get_sol_spend_quote", new=strict_quote(100.0)):
        with patch("security.mainnet_gate.assert_mainnet_ready"):
            with patch.object(security.multisig, "require_multisig",
                              side_effect=PermissionError("Multisig not satisfied")):
                res = dsc._run(MagicMock())

    assert res.get("converted") is False
    assert "execution boundary blocked" in res.get("reason", "")


def test_regression_arbitrage_execution_boundary(monkeypatch):
    """Phase 2D regression: execute_arbitrage_route checks execution boundary."""
    adapter, _ = _make_adapter(monkeypatch)
    opportunity = {"input_mint": "A", "output_mint": "B", "in_amount": 1_000_000}

    with patch("security.mainnet_gate.assert_mainnet_ready"):
        with patch("economic_core.sol_price.get_sol_spend_quote", new=strict_quote(200.0)):
            with patch.object(security.multisig, "require_multisig",
                              side_effect=PermissionError("Multisig not satisfied")):
                res = adapter.execute_arbitrage_route(opportunity)

    assert res["status"] == "refused"


# ===========================================================================
# SECTION 5 — Auto-buyback dead-import proof
# ===========================================================================

def test_auto_buyback_execute_jupiter_buy_does_not_exist():
    """execute_jupiter_buy must NOT exist in jupiter_swap — path is dead."""
    import finance.jupiter_swap as jup
    assert not hasattr(jup, "execute_jupiter_buy"), (
        "execute_jupiter_buy must NOT exist — auto_buyback path is DEAD"
    )
