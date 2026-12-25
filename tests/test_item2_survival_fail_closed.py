"""ITEM 2 verification: fail-closed survival state without on-chain RPC and never mock_ledger in production."""
from __future__ import annotations

from types import SimpleNamespace


def test_survival_endpoint_and_stats_fail_closed_in_production_without_rpc(monkeypatch):
    import main
    from agent_core import survival as survival_mod
    from api.routes_storefront_api import get_x402_survival

    monkeypatch.setattr(survival_mod.config, "MAINNET_AUTOMATON_MODE", True, raising=False)
    monkeypatch.setattr(survival_mod.config, "SURVIVAL_USE_REAL_BALANCE", False)
    monkeypatch.setattr(survival_mod, "get_finance_adapter", lambda: SimpleNamespace(is_real_money=False))
    monkeypatch.setattr(
        survival_mod,
        "agent_wallet",
        SimpleNamespace(
            get_balance_snapshot=lambda: {
                "SOL": {"value": None, "source": "unknown"},
                "USDC": {"value": None, "source": "unknown"},
            }
        ),
    )

    st = survival_mod.get_survival_state()
    assert st["tier"] == "UNKNOWN"
    assert st["emancipated"] is False
    assert st["liquidity_source"] == "unavailable"
    assert st["liquidity_source"] != "mock_ledger"

    ep = get_x402_survival()
    assert ep["tier"] == "UNKNOWN"
    assert ep["emancipated"] is False
    assert ep["liquidity_source"] == "unavailable"
    assert ep["status"] == "degraded"

    main._ROOT_SURVIVAL_CACHE["data"] = None
    main._ROOT_SURVIVAL_CACHE["ts"] = 0.0
    stats_surv = main._collect_survival_for_stats()
    assert stats_surv["tier"] == "UNKNOWN"
    assert stats_surv["emancipated"] is False
    assert stats_surv["liquidity_source"] == "unavailable"

