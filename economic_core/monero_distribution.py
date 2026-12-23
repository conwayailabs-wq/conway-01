"""M2 Shared Economic Distribution Policy & Circuit Breakers (Monero Operator Revenue).

Pure policy evaluation module (never executes swaps, transfers, or burns).
All allocations are computed strictly from realized, unlocked operator revenue
after covering infrastructure costs, transaction fees, and minimum 30-day reserves.
Community P2Pool miner payouts are never deducted or redirected.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict


@dataclass(frozen=True)
class DistributionPolicy:
    infra_pct: float = 0.35
    agents_pct: float = 0.25
    community_pct: float = 0.20
    buyback_burn_pct: float = 0.20
    min_batch_usd: float = 25.0
    max_tx_cost_pct: float = 5.0


def evaluate_distribution(
    *,
    gross_unlocked_usdc: float,
    infra_cost_usdc: float,
    tx_cost_usdc: float,
    current_reserve_usdc: float,
    min_reserve_30d_usdc: float,
    policy: DistributionPolicy = DistributionPolicy(),
) -> Dict[str, Any]:
    """Compute realized net revenue and enforce loss-protection circuit breakers."""
    gross = max(0.0, float(gross_unlocked_usdc))
    infra_cost = max(0.0, float(infra_cost_usdc))
    tx_cost = max(0.0, float(tx_cost_usdc))
    reserve_shortfall = max(0.0, float(min_reserve_30d_usdc) - max(0.0, float(current_reserve_usdc)))

    tx_cost_pct = round((tx_cost / gross) * 100.0, 4) if gross > 0 else 0.0
    net_revenue = round(gross - infra_cost - tx_cost - reserve_shortfall, 6)

    if reserve_shortfall > 0.0 or net_revenue <= 0.0:
        return {
            "discretionary_halted": True,
            "halt_reason": "reserve_shortfall_or_non_positive_net_revenue",
            "gross_unlocked_usdc": round(gross, 6),
            "net_revenue_usdc": round(net_revenue, 6),
            "reserve_shortfall_usdc": round(reserve_shortfall, 6),
            "tx_cost_pct": tx_cost_pct,
            "infra_usdc": 0.0,
            "agents_usdc": 0.0,
            "community_usdc": 0.0,
            "buyback_burn_usdc": 0.0,
            "buyback_authorized": False,
            "retained_for_reserve_usdc": round(max(0.0, gross - tx_cost), 6),
            "community_p2pool_payouts_untouched": True,
        }

    infra_usd = round(net_revenue * policy.infra_pct, 6)
    agents_usd = round(net_revenue * policy.agents_pct, 6)
    community_usd = round(net_revenue * policy.community_pct, 6)
    buyback_usd = round(net_revenue * policy.buyback_burn_pct, 6)

    buyback_authorized = (
        buyback_usd >= policy.min_batch_usd
        and tx_cost_pct <= policy.max_tx_cost_pct
    )

    return {
        "discretionary_halted": False,
        "halt_reason": "",
        "gross_unlocked_usdc": round(gross, 6),
        "net_revenue_usdc": net_revenue,
        "reserve_shortfall_usdc": 0.0,
        "tx_cost_pct": tx_cost_pct,
        "infra_usdc": infra_usd,
        "agents_usdc": agents_usd,
        "community_usdc": community_usd,
        "buyback_burn_usdc": buyback_usd,
        "buyback_authorized": buyback_authorized,
        "buyback_hold_reason": "" if buyback_authorized else "below_min_batch_or_fee_cap_exceeded",
        "retained_for_reserve_usdc": 0.0,
        "community_p2pool_payouts_untouched": True,
    }

