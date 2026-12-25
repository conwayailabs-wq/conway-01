"""Tests for $CONWAY mint resolution in auto_buyback (network-aware, fail-closed)."""
import importlib
import sys
import unittest.mock as mock

import pytest


@pytest.fixture()
def buyback(monkeypatch):
    """Import agent_core.auto_buyback with an isolated fake DB."""
    monkeypatch.setenv("CONWAY_DB_PATH", ":memory:")
    for mod in ("agent_core.auto_buyback",):
        sys.modules.pop(mod, None)
    import agent_core.auto_buyback as bb

    importlib.reload(bb)
    return bb


class _FakeRow:
    def __init__(self, val):
        self._v = val

    def __getitem__(self, k):
        return self._v


class _FakeConn:
    def __init__(self, rows):
        self._rows = rows

    def execute(self, *_a, **_k):
        return self

    def fetchone(self):
        return self._rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _set_config(monkeypatch, buyback, **kw):
    for k, v in kw.items():
        monkeypatch.setattr(buyback.config, k, v, raising=False)


def test_explicit_config_mint_wins(buyback, monkeypatch):
    _set_config(monkeypatch, buyback, OWN_TOKEN_MINT="MINT_CONFIG", NETWORK="solana-mainnet")
    monkeypatch.setattr(buyback, "autonomy_kv_get", lambda k: "MINT_KV")
    assert buyback._get_conway_mint() == "MINT_CONFIG"


def test_kv_mint_used_when_no_config(buyback, monkeypatch):
    _set_config(monkeypatch, buyback, OWN_TOKEN_MINT="", NETWORK="solana-mainnet")
    monkeypatch.setattr(buyback, "autonomy_kv_get", lambda k: "MINT_KV")
    assert buyback._get_conway_mint() == "MINT_KV"


def test_mainnet_never_trusts_devnet_launch_table(buyback, monkeypatch):
    """REGRESSION: on mainnet the legacy devnet launch row must be ignored."""
    _set_config(monkeypatch, buyback, OWN_TOKEN_MINT="", NETWORK="solana-mainnet")
    monkeypatch.setattr(buyback, "autonomy_kv_get", lambda k: None)
    monkeypatch.setattr(buyback, "get_db", lambda: _FakeConn(_FakeRow("DEVNET_MINT")))
    assert buyback._get_conway_mint() is None


def test_devnet_launch_table_still_works_on_devnet(buyback, monkeypatch):
    _set_config(monkeypatch, buyback, OWN_TOKEN_MINT="", NETWORK="solana-devnet")
    monkeypatch.setattr(buyback, "autonomy_kv_get", lambda k: None)
    monkeypatch.setattr(buyback, "get_db", lambda: _FakeConn(_FakeRow("DEVNET_MINT")))
    assert buyback._get_conway_mint() == "DEVNET_MINT"


def test_no_resolution_is_fail_closed_never_usdc(buyback, monkeypatch):
    """REGRESSION: old code fell back to a DEVNET USDC mint — buying USDC
    with USDC is not a buyback. Now unresolved mint = None = no trade."""
    _set_config(monkeypatch, buyback, OWN_TOKEN_MINT="", NETWORK="solana-mainnet")
    monkeypatch.setattr(buyback, "autonomy_kv_get", lambda k: None)
    monkeypatch.setattr(buyback, "get_db", lambda: _FakeConn(None))
    resolved = buyback._get_conway_mint()
    assert resolved is None
    assert resolved != buyback.config.DEVNET_USDC_MINT


def test_check_and_buyback_aborts_when_mint_unresolved(buyback, monkeypatch):
    """Fail-closed end-to-end: profit + balance OK but no mint -> no swap call."""
    _set_config(
        monkeypatch, buyback,
        OWN_TOKEN_MINT="", NETWORK="solana-mainnet",
        AUTO_BUYBACK_ENABLED=True, AUTO_BUYBACK_THRESHOLD_USDC=1.0,
        AUTO_BUYBACK_FRACTION=0.3, AUTO_BUYBACK_COOLDOWN_SECONDS=3600,
    )
    monkeypatch.setattr(buyback, "_cooldown_ok", lambda: True)
    monkeypatch.setattr(buyback, "economist_pnl", lambda days=7: {"pnl_usdc": 10.0})
    finance = mock.MagicMock()
    finance.get_usdc_balance.return_value = 50.0
    monkeypatch.setattr(
        "finance.get_finance_adapter", lambda: finance, raising=False
    )
    monkeypatch.setattr(buyback, "_get_conway_mint", lambda: None)
    swap = mock.MagicMock()
    monkeypatch.setattr(
        "finance.jupiter_swap.execute_jupiter_buy", swap, raising=False
    )
    out = buyback.run_auto_buyback_safe("a1")
    assert out["executed"] is False
    assert out["reason"] == "$CONWAY mint not found"
    swap.assert_not_called()
