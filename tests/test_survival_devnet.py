"""
tests/test_survival_devnet.py
=============================
Phase R-SURVIVAL — Automaton-style survival tied to the REAL devnet wallet.

Verifies that:
  1. Default (flag OFF) behavior is unchanged — mock-ledger liquidity only.
  2. Flag ON + real backend -> survival tier uses REAL on-chain liquidity.
  3. Flag ON + unreadable wallet (RPC down / both-zero fallback) -> false-death
     guard: falls back to the mock snapshot, NEVER DEAD from transport failure.
  4. Flag ON + real backend + genuinely empty wallet -> DEAD.
  5. Flag ON + mock backend -> real-balance path is ignored (source mock_ledger).
All tests are hermetic: no network, no real RPC.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from agent_core import survival as survival_mod
from agent_core.context import SurvivalTier
from economic_core.runway import FinancialHealthState


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fake_snapshot(liquidity_usd: float = 16.7832, health=FinancialHealthState.UNKNOWN, runway_status="INSUFFICIENT_DATA"):
    """Fake runway snapshot: liquidity given in USDC base units (1e6)."""
    return SimpleNamespace(
        liquidity=[SimpleNamespace(asset="USDC_BASE_UNITS", available_amount=liquidity_usd * 1_000_000.0)],
        financial_health=health,
        runway_days_measured=0.0,
        runway_status=runway_status,
        measured_burn_30d=0.0,
    )


def _wallet(sol, usdc, readable=True):
    """Wallet stub with the L-6 per-asset snapshot (readable=False: RPC failed)."""
    src = "onchain" if readable else "unknown"
    snap = {"SOL": {"value": sol if readable else None, "source": src, "persisted": sol},
            "USDC": {"value": usdc if readable else None, "source": src, "persisted": usdc}}
    return SimpleNamespace(get_balances=lambda: (sol, usdc), get_balance_snapshot=lambda: snap)


class _FakeAdapter:
    def __init__(self, is_real: bool):
        self.is_real_money = is_real


@pytest.fixture()
def hermetic(monkeypatch):
    """Isolate survival from DB, finance backend and config flag."""
    monkeypatch.setattr(survival_mod, "generate_financial_snapshot", lambda: _fake_snapshot())
    monkeypatch.setattr(survival_mod, "get_finance_adapter", lambda: _FakeAdapter(is_real=True))
    wallet_stub = _wallet(4.9919, 20.979)
    monkeypatch.setattr(survival_mod, "agent_wallet", wallet_stub)
    monkeypatch.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", False)
    monkeypatch.setattr(survival_mod.config, "SOL_USD_PRICE", 150.0)
    return monkeypatch


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
def test_flag_off_keeps_mock_ledger_behavior(hermetic):
    """Non-production default OFF: uses mock_ledger liquidity, never emancipated."""
    hermetic.setattr(survival_mod.config, "MAINNET_AUTOMATON_MODE", False, raising=False)
    hermetic.setattr(type(survival_mod.config), "IS_MAINNET", property(lambda self: False), raising=False)
    state = survival_mod.get_survival_state()
    assert state["tier"] == SurvivalTier.NORMAL.value
    assert state["liquidity_source"] == "mock_ledger"
    assert state["emancipated"] is False
    assert state["available_liquidity"] == pytest.approx(16.7832)
    assert state["real_liquidity"] is None


def test_flag_on_uses_real_onchain_liquidity(hermetic):
    """Automaton mode: REAL wallet (USDC + SOL priced) is authoritative."""
    hermetic.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", True)
    state = survival_mod.get_survival_state()
    expected_usd = 20.979 + 4.9919 * 150.0
    assert state["liquidity_source"] == "onchain"
    assert state["available_liquidity"] == pytest.approx(expected_usd)
    assert state["tier"] == SurvivalTier.NORMAL.value
    assert state["emancipated"] is True
    assert state["real_liquidity"]["sol"] == pytest.approx(4.9919)
    assert state["real_liquidity"]["usdc"] == pytest.approx(20.979)


def test_unreadable_wallet_fails_closed_unknown(hermetic):
    """Fail-closed: RPC down must return UNKNOWN and emancipated=False (never mock_ledger or DEAD)."""
    hermetic.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", True)
    hermetic.setattr(survival_mod, "agent_wallet", _wallet(0.0, 0.0, readable=False))
    state = survival_mod.get_survival_state()
    assert state["tier"] == SurvivalTier.UNKNOWN.value
    assert state["emancipated"] is False
    assert state["liquidity_source"] == "unavailable"
    assert state["real_liquidity"] is None


def test_wallet_read_exception_fails_closed_unknown(hermetic):
    """Survival gate must never crash and must fail closed to UNKNOWN on wallet exceptions."""
    hermetic.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", True)

    def _boom():
        raise ConnectionError("simulated RPC outage")

    hermetic.setattr(survival_mod, "agent_wallet", SimpleNamespace(get_balances=_boom, get_balance_snapshot=_boom))
    state = survival_mod.get_survival_state()
    assert state["tier"] == SurvivalTier.UNKNOWN.value
    assert state["emancipated"] is False
    assert state["liquidity_source"] == "unavailable"


def test_genuinely_empty_real_wallet_is_dead(hermetic):
    """Readable wallet with zero funds + zero mock liquidity -> DEAD and not emancipated."""
    hermetic.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", True)
    hermetic.setattr(survival_mod, "agent_wallet", _wallet(0.0, 0.0))
    hermetic.setattr(survival_mod, "generate_financial_snapshot", lambda: _fake_snapshot(liquidity_usd=0.0))
    state = survival_mod.get_survival_state()
    assert state["tier"] == SurvivalTier.DEAD.value
    assert state["emancipated"] is False


def test_real_balance_unreadable_with_positive_mock_fails_closed(hermetic):
    """Unreadable on-chain wallet must fail closed UNKNOWN even if mock ledger has balance."""
    hermetic.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", True)
    hermetic.setattr(survival_mod, "agent_wallet", _wallet(0.0, 0.0, readable=False))
    state = survival_mod.get_survival_state()
    assert state["tier"] == SurvivalTier.UNKNOWN.value
    assert state["emancipated"] is False
    assert state["liquidity_source"] == "unavailable"


def test_mock_backend_ignores_real_balance_flag_outside_production(hermetic):
    """Outside production, mock ledger backend is permitted for offline tests, with emancipated=False."""
    hermetic.setattr(survival_mod.config, "MAINNET_AUTOMATON_MODE", False, raising=False)
    hermetic.setattr(type(survival_mod.config), "IS_MAINNET", property(lambda self: False), raising=False)
    hermetic.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", True)
    hermetic.setattr(survival_mod, "get_finance_adapter", lambda: _FakeAdapter(is_real=False))
    state = survival_mod.get_survival_state()
    assert state["liquidity_source"] == "mock_ledger"
    assert state["emancipated"] is False
    assert state["real_liquidity"] is None


def test_production_never_uses_mock_ledger(hermetic):
    """In production (MAINNET_AUTOMATON_MODE or IS_MAINNET), mock_ledger is strictly forbidden."""
    hermetic.setattr(survival_mod.config, "MAINNET_AUTOMATON_MODE", True, raising=False)
    hermetic.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", False)
    hermetic.setattr(survival_mod, "get_finance_adapter", lambda: _FakeAdapter(is_real=False))
    state = survival_mod.get_survival_state()
    assert state["tier"] == SurvivalTier.UNKNOWN.value
    assert state["emancipated"] is False
    assert state["liquidity_source"] == "unavailable"

    # Even with real adapter enabled, RPC failure in production must fail closed to UNKNOWN
    hermetic.setattr(survival_mod, "get_finance_adapter", lambda: _FakeAdapter(is_real=True))
    hermetic.setattr(survival_mod, "agent_wallet", _wallet(0.0, 0.0, readable=False))
    state2 = survival_mod.get_survival_state()
    assert state2["tier"] == SurvivalTier.UNKNOWN.value
    assert state2["emancipated"] is False
    assert state2["liquidity_source"] == "unavailable"


def test_critical_runway_health_maps_to_critical_with_real_liquidity(hermetic):
    """Real liquidity feeds the existing health mapping (CRITICAL)."""
    hermetic.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", True)
    hermetic.setattr(
        survival_mod,
        "generate_financial_snapshot",
        lambda: _fake_snapshot(health=FinancialHealthState.CRITICAL, runway_status="MEASURED"),
    )
    state = survival_mod.get_survival_state()
    assert state["tier"] == SurvivalTier.CRITICAL.value
    assert state["liquidity_source"] == "onchain"
    assert state["emancipated"] is False


def test_a_cached_balance_is_never_real_liquidity(hermetic):
    """L-6: RPC down with stale persisted value fails closed to UNKNOWN."""
    hermetic.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", True)
    hermetic.setattr(survival_mod, "agent_wallet", _wallet(4.0, 500.0, readable=False))
    state = survival_mod.get_survival_state()
    assert state["tier"] == SurvivalTier.UNKNOWN.value
    assert state["emancipated"] is False
    assert state["liquidity_source"] == "unavailable"
    assert state["real_liquidity"] is None


def test_one_unreadable_asset_makes_real_liquidity_unknown(hermetic):
    hermetic.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", True)
    w = _wallet(4.0, 20.0)
    snap = w.get_balance_snapshot()
    snap["SOL"] = {"value": None, "source": "unknown", "persisted": 4.0}
    hermetic.setattr(survival_mod, "agent_wallet", SimpleNamespace(get_balance_snapshot=lambda: snap))
    state = survival_mod.get_survival_state()
    assert state["real_liquidity"] is None
    assert state["tier"] == SurvivalTier.UNKNOWN.value
    assert state["emancipated"] is False
