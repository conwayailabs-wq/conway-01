"""Unit tests for M6 Honest Monero Mining Economic Intelligence."""
from __future__ import annotations

import pytest

from miner_onboarding.mining_economics import compute_mining_economics


def test_01_strict_separation_confirmed_vs_estimated_and_honest_negative_verdict():
    snap = {
        "hashrate_hps": 108.0,
        "verified_operator_payouts": {
            "verified_xmr": 0.00027054206,
            "pending_maturity_xmr": 0.0,
            "community_payouts_excluded": True,
            "verification_source": "xmr_watchonly_ledger",
        },
        "reconciliation": {
            "last_reconciled_height": 3825182,
            "lag_blocks": 2852,
            "stale": True,
        },
        "p2pool_intelligence": {
            "active_sidechain": {
                "expected_xmr_per_day": 0.00000792,
                "expected_xmr_per_month": 0.0002376,
            }
        },
    }
    eco = compute_mining_economics(
        snap,
        xmr_usdc_price=250.0,
        power_watts=15.0,
        power_measured=False,
        tariff_usdc_per_kwh=0.15,
    )
    assert eco["confirmed_onchain"]["verified_unlocked_xmr"] == pytest.approx(0.00027054206)
    assert eco["confirmed_onchain"]["reconciliation_lag_blocks"] == 2852
    assert eco["confirmed_onchain"]["reconciliation_stale"] is True
    assert eco["estimated_theoretical"]["classification"] == "ESTIMATED_NOT_CONFIRMED_REVENUE"
    assert eco["energy_model"]["power_measured"] is False
    assert eco["energy_model"]["electricity_cost_usdc_month"] == pytest.approx(1.62, abs=0.01)
    assert eco["efficiency"]["hashes_per_watt"] == pytest.approx(7.2, abs=0.05)
    assert eco["efficiency"]["net_estimated_usdc_month"] < 0
    assert eco["efficiency"]["profitability_verdict"] == "NEGATIVE_SUBSIDIZED_INFRASTRUCTURE"


def test_02_missing_price_never_fabricates_profitability(monkeypatch):
    monkeypatch.delenv("CONWAY_XMR_PRICE_USDC", raising=False)
    monkeypatch.delenv("CONWAY_XMR_PRICE_USD", raising=False)
    eco = compute_mining_economics({"hashrate_hps": 100.0})
    assert eco["estimated_theoretical"]["estimated_gross_usdc_month"] is None
    assert eco["efficiency"]["net_estimated_usdc_month"] is None
    assert eco["efficiency"]["profitability_verdict"] == "INSUFFICIENT_PRICE_DATA"

