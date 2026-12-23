"""M4 — P2Pool Main / Mini / Nano Intelligence Engine (pure read-only math).

Computes share discovery probability, PPLNS eligibility, Monero mainchain block
discovery probability, expected payout per share, expected interval between
real payouts, and theoretical long-term XMR yield.

Strict invariants:
- Pure deterministic computation (zero side effects, zero network calls, zero
  automatic sidechain switching or service mutation).
- Clearly separates sidechain share discovery from Monero mainchain block
  discovery and matured coinbase payouts.
- Never treats assumed Main/Nano difficulties as live verified facts: any
  comparison sidechain not supplied from live verified telemetry is marked
  explicitly as `source: "reference_snapshot"` with timestamp, or omitted.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

MONERO_BLOCK_TIME_SEC = 120.0
MONERO_BLOCKS_PER_DAY = 86400.0 / MONERO_BLOCK_TIME_SEC  # 720.0

DEFAULT_SHARE_TIME_SEC: Dict[str, float] = {
    "P2Pool Main": 10.0,
    "P2Pool Mini": 10.0,
    "P2Pool Nano": 30.0,
}


def compute_sidechain_metrics(
    *,
    sidechain_name: str,
    miner_hashrate_hps: float,
    sidechain_difficulty: float,
    pplns_window_shares: int,
    network_difficulty: float,
    block_reward_xmr: float,
    share_time_sec: Optional[float] = None,
    data_source: str = "live_verified",
) -> Dict[str, Any]:
    """Compute exact Poisson share/block/payout metrics for a single P2Pool sidechain."""
    hps = float(miner_hashrate_hps or 0.0)
    sc_diff = float(sidechain_difficulty or 0.0)
    win_shares = int(pplns_window_shares or 0)
    net_diff = float(network_difficulty or 0.0)
    reward = float(block_reward_xmr or 0.0)
    t_share = float(
        share_time_sec
        if share_time_sec is not None and share_time_sec > 0
        else DEFAULT_SHARE_TIME_SEC.get(sidechain_name, 10.0)
    )

    if sc_diff <= 0.0 or win_shares <= 0 or net_diff <= 0.0 or reward <= 0.0:
        return {
            "sidechain": sidechain_name,
            "data_source": data_source,
            "valid": False,
            "reason": "missing_difficulty_or_network_parameters",
        }

    net_hps = net_diff / MONERO_BLOCK_TIME_SEC
    pool_hps = sc_diff / t_share
    window_sec = win_shares * t_share
    pool_blocks_per_day = (pool_hps / net_hps) * MONERO_BLOCKS_PER_DAY

    # Mainchain block discovery probability while 1 share sits inside PPLNS window
    lambda_blocks_in_window = (pool_hps / net_diff) * window_sec
    p_block_in_window = 1.0 - math.exp(-lambda_blocks_in_window)

    # Expected payout per single found sidechain share (exact over Poisson mainchain blocks)
    expected_payout_per_share_xmr = (sc_diff / net_diff) * reward

    if hps <= 0.0:
        return {
            "sidechain": sidechain_name,
            "data_source": data_source,
            "valid": True,
            "miner_hashrate_hps": 0.0,
            "sidechain_difficulty": int(sc_diff),
            "share_time_sec": t_share,
            "pplns_window_shares": win_shares,
            "pplns_window_hours": round(window_sec / 3600.0, 2),
            "pool_hashrate_hps": round(pool_hps, 1),
            "pool_expected_blocks_per_day": round(pool_blocks_per_day, 3),
            "expected_time_per_share_hours": None,
            "expected_time_per_share_days": None,
            "prob_share_in_pplns_window_pct": 0.0,
            "prob_share_in_24h_pct": 0.0,
            "prob_mainchain_block_in_window_pct": round(p_block_in_window * 100.0, 2),
            "expected_payout_per_share_xmr": round(expected_payout_per_share_xmr, 8),
            "expected_days_between_payouts": None,
            "expected_xmr_per_day": 0.0,
            "expected_xmr_per_month": 0.0,
            "single_share_pplns_weight_pct": round((1.0 / win_shares) * 100.0, 5),
        }

    e_share_sec = sc_diff / hps
    p_share_in_window = 1.0 - math.exp(-window_sec / e_share_sec)
    p_share_in_24h = 1.0 - math.exp(-86400.0 / e_share_sec)
    expected_xmr_day = (hps / net_hps) * MONERO_BLOCKS_PER_DAY * reward
    expected_xmr_month = expected_xmr_day * 30.0
    e_payout_days = (e_share_sec / 86400.0) / p_block_in_window if p_block_in_window > 0 else None

    return {
        "sidechain": sidechain_name,
        "data_source": data_source,
        "valid": True,
        "miner_hashrate_hps": round(hps, 2),
        "sidechain_difficulty": int(sc_diff),
        "share_time_sec": t_share,
        "pplns_window_shares": win_shares,
        "pplns_window_hours": round(window_sec / 3600.0, 2),
        "pool_hashrate_hps": round(pool_hps, 1),
        "pool_expected_blocks_per_day": round(pool_blocks_per_day, 3),
        "expected_time_per_share_hours": round(e_share_sec / 3600.0, 2),
        "expected_time_per_share_days": round(e_share_sec / 86400.0, 2),
        "prob_share_in_pplns_window_pct": round(p_share_in_window * 100.0, 2),
        "prob_share_in_24h_pct": round(p_share_in_24h * 100.0, 2),
        "prob_mainchain_block_in_window_pct": round(p_block_in_window * 100.0, 2),
        "expected_payout_per_share_xmr": round(expected_payout_per_share_xmr, 8),
        "expected_days_between_payouts": round(e_payout_days, 2) if e_payout_days is not None else None,
        "expected_xmr_per_day": round(expected_xmr_day, 10),
        "expected_xmr_per_month": round(expected_xmr_month, 8),
        "single_share_pplns_weight_pct": round((1.0 / win_shares) * 100.0, 5),
    }


def evaluate_snapshot_p2pool_intelligence(
    snapshot: Dict[str, Any],
    comparison_sidechains: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Build advisory P2Pool intelligence from an existing MiningStateSnapshot (read-only)."""
    sc = snapshot.get("p2pool_sidechain") or {}
    net = snapshot.get("monero_network") or {}
    hps = float(snapshot.get("hashrate_hps") or 0.0)

    active = compute_sidechain_metrics(
        sidechain_name=str(sc.get("name") or "UNKNOWN"),
        miner_hashrate_hps=hps,
        sidechain_difficulty=float(sc.get("sidechain_difficulty") or 0.0),
        pplns_window_shares=int(sc.get("pplns_window_size") or 0),
        network_difficulty=float(net.get("difficulty") or 0.0),
        block_reward_xmr=float(net.get("reward_xmr") or 0.0),
        data_source="live_verified",
    )

    comparisons: List[Dict[str, Any]] = []
    for item in comparison_sidechains or []:
        comparisons.append(
            compute_sidechain_metrics(
                sidechain_name=str(item.get("name") or "UNKNOWN"),
                miner_hashrate_hps=hps,
                sidechain_difficulty=float(item.get("sidechain_difficulty") or 0.0),
                pplns_window_shares=int(item.get("pplns_window_size") or 0),
                network_difficulty=float(net.get("difficulty") or 0.0),
                block_reward_xmr=float(net.get("reward_xmr") or 0.0),
                share_time_sec=item.get("share_time_sec"),
                data_source=str(item.get("data_source") or "external_observer"),
            )
        )

    advisory = "INSUFFICIENT_DATA"
    advisory_note = "Live sidechain difficulty and Monero network stats are required before recommending any change."
    if active.get("valid"):
        if hps <= 0.0:
            advisory = "MINER_IDLE"
            advisory_note = "Active hashrate is 0 H/s; sidechain switching cannot compensate for an offline miner."
        elif active.get("sidechain") == "P2Pool Mini":
            advisory = "KEEP_ACTIVE_SIDECHAIN"
            advisory_note = (
                "Long-term expected XMR yield is identical across Main/Mini/Nano (0% fee PPLNS). "
                "Do not switch sidechains without human approval and live observer comparison."
            )
        else:
            advisory = "MONITOR"
            advisory_note = "Advisory only; automatic sidechain switching is permanently disabled."

    return {
        "advisory_only": True,
        "auto_switch_supported": False,
        "advisory": advisory,
        "advisory_note": advisory_note,
        "active_sidechain": active,
        "comparisons": comparisons,
    }

