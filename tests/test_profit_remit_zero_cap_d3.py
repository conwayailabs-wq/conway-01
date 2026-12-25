"""D3 (audit 2026-10-13): run_profit_remittance_safe read the autonomous cap
as `PROFIT_REMIT_AUTONOMOUS_MAX_USD or 250.0`, so an operator who set the cap
to 0 to stop remittances got $250 instead (fraction had the same `or 0.50`).
0 must mean 0. Hermetic: stubbed adapter, reconciliation and stager; temp DB
from tests/conftest.py; no network, no signing."""
from unittest import mock

import pytest

import economy
from config import config

CREATOR = "AbidYzgPzgxfb87xcvHiLerVf1YZCcf284CoAqpjAJce"


@pytest.fixture()
def staged(monkeypatch):
    adapter = mock.Mock(is_real_money=True)
    adapter.get_usdc_balance.return_value = 1000.0
    monkeypatch.setattr(economy, "get_finance_adapter", lambda: adapter)
    for k, v in {"PROFIT_REMIT_AUTONOMOUS": True, "CREATOR_PAYOUT_WALLET": CREATOR,
                 "PROFIT_REMIT_THRESHOLD_USDC": 1.0, "PROFIT_REMIT_FRACTION": 0.5,
                 "PROFIT_REMIT_AUTONOMOUS_MAX_USD": 10.0, "PROFIT_REMIT_COOLDOWN_SECONDS": 1,
                 "MAINNET_AUTOMATON_MODE": False}.items():
        monkeypatch.setattr(config, k, v, raising=False)
    monkeypatch.setattr("finance.reconciliation_state.check_profit_withdrawal",
                        lambda _a: (True, "ok", {"status": "RECONCILED", "distributable_profit_usdc": 500.0}))
    monkeypatch.setattr(economy, "get_agent", lambda _aid: {"bucket_agent_profit": 500.0})
    monkeypatch.setattr("economic_core.economist.economist_pnl", lambda days=7: {"pnl_usdc": 50.0})
    calls = []
    monkeypatch.setattr("agent_core.profit_remit.stage_profit_remit",
                        lambda **k: calls.append(k) or {"id": "tx_d3", "status": "PENDING_APPROVAL"})
    return calls


@pytest.mark.parametrize("key", ["PROFIT_REMIT_AUTONOMOUS_MAX_USD", "PROFIT_REMIT_FRACTION"])
def test_zero_means_no_remittance(staged, monkeypatch, key):
    monkeypatch.setattr(config, key, 0.0, raising=False)
    res = economy.run_profit_remittance_safe("conway-01")
    assert res["ok"] is False
    assert staged == []


def test_positive_cap_still_caps(staged):
    economy.run_profit_remittance_safe("conway-01")
    assert staged and staged[0]["amount"] == 10.0
