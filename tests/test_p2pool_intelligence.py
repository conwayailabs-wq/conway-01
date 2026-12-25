"""Unit tests for M4 P2Pool Main / Mini / Nano Intelligence Engine."""
from __future__ import annotations

import pytest

from miner_onboarding.p2pool_intelligence import (
    compute_sidechain_metrics,
    evaluate_snapshot_p2pool_intelligence,
)


def test_01_mini_metrics_match_independently_verified_math():
    # Independently verified 2026-12-14 values from mini.p2pool.observer
    res = compute_sidechain_metrics(
        sidechain_name="P2Pool Mini",
        miner_hashrate_hps=108.0,
        sidechain_difficulty=312_056_669,
        pplns_window_shares=2160,
        network_difficulty=736_080_128_850,
        block_reward_xmr=0.624408,
    )
    assert res["valid"] is True
    assert res["pplns_window_hours"] == 6.0
    assert res["expected_time_per_share_days"] == pytest.approx(33.44, abs=0.05)
    assert res["prob_share_in_pplns_window_pct"] == pytest.approx(0.74, abs=0.02)
    assert res["prob_mainchain_block_in_window_pct"] == pytest.approx(59.98, abs=0.1)
    assert res["expected_payout_per_share_xmr"] == pytest.approx(0.0002647, abs=0.000002)
    assert res["expected_days_between_payouts"] == pytest.approx(55.76, abs=0.1)


def test_02_nano_uses_30s_share_time_and_18h_window():
    # Independently verified 2026-12-14 values from nano.p2pool.observer
    res = compute_sidechain_metrics(
        sidechain_name="P2Pool Nano",
        miner_hashrate_hps=108.0,
        sidechain_difficulty=144_328_462,
        pplns_window_shares=2160,
        network_difficulty=736_080_128_850,
        block_reward_xmr=0.624408,
    )
    assert res["valid"] is True
    assert res["share_time_sec"] == 30.0
    assert res["pplns_window_hours"] == 18.0
    assert res["expected_time_per_share_days"] == pytest.approx(15.47, abs=0.05)
    assert res["prob_mainchain_block_in_window_pct"] == pytest.approx(34.53, abs=0.1)
    assert res["expected_days_between_payouts"] == pytest.approx(44.80, abs=0.1)


def test_03_long_term_expected_yield_identical_across_main_mini_nano():
    common = dict(miner_hashrate_hps=500.0, network_difficulty=736_080_128_850, block_reward_xmr=0.624408)
    m_main = compute_sidechain_metrics(sidechain_name="P2Pool Main", sidechain_difficulty=4_399_576_840, pplns_window_shares=333, **common)
    m_mini = compute_sidechain_metrics(sidechain_name="P2Pool Mini", sidechain_difficulty=312_056_669, pplns_window_shares=2160, **common)
    m_nano = compute_sidechain_metrics(sidechain_name="P2Pool Nano", sidechain_difficulty=144_328_462, pplns_window_shares=2160, **common)
    assert m_main["expected_xmr_per_month"] == pytest.approx(m_mini["expected_xmr_per_month"], abs=1e-9)
    assert m_mini["expected_xmr_per_month"] == pytest.approx(m_nano["expected_xmr_per_month"], abs=1e-9)


def test_04_edge_cases_zero_hashrate_and_missing_difficulty():
    z = compute_sidechain_metrics(
        sidechain_name="P2Pool Mini",
        miner_hashrate_hps=0.0,
        sidechain_difficulty=312_056_669,
        pplns_window_shares=2160,
        network_difficulty=736_080_128_850,
        block_reward_xmr=0.624408,
    )
    assert z["valid"] is True
    assert z["expected_time_per_share_days"] is None
    assert z["expected_xmr_per_day"] == 0.0

    bad = compute_sidechain_metrics(
        sidechain_name="UNKNOWN",
        miner_hashrate_hps=100.0,
        sidechain_difficulty=0.0,
        pplns_window_shares=0,
        network_difficulty=0.0,
        block_reward_xmr=0.0,
    )
    assert bad["valid"] is False


def test_05_evaluate_snapshot_is_strictly_advisory_never_auto_switches():
    snap = {
        "hashrate_hps": 108.0,
        "p2pool_sidechain": {"name": "P2Pool Mini", "sidechain_difficulty": 312_056_669, "pplns_window_size": 2160},
        "monero_network": {"height": 3828034, "difficulty": 736_080_128_850, "reward_xmr": 0.624408},
    }
    intel = evaluate_snapshot_p2pool_intelligence(snap)
    assert intel["advisory_only"] is True
    assert intel["auto_switch_supported"] is False
    assert intel["advisory"] == "KEEP_ACTIVE_SIDECHAIN"
    assert intel["active_sidechain"]["valid"] is True

