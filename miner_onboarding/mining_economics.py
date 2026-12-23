"""M6 — Honest Monero Mining Economic Intelligence & Reconciliation Telemetry.

Strictly separates:
  - confirmed_onchain: verified unlocked XMR payouts from watch-only ledger
  - estimated_theoretical: Poisson-expected XMR yield from current hashrate
  - energy_model: explicit power & tariff inputs (marks power_measured=False unless metered)

Never fabricates profitability or mixes estimated rewards into confirmed payouts.
"""
from __future__ import annotations

import os
from typing import Any, Dict, Optional


def compute_mining_economics(
    snapshot: Dict[str, Any],
    *,
    xmr_usdc_price: Optional[float] = None,
    power_watts: Optional[float] = None,
    power_measured: bool = False,
    tariff_usdc_per_kwh: Optional[float] = None,
) -> Dict[str, Any]:
    """Build honest economic telemetry from a MiningStateSnapshot."""
    payouts = snapshot.get("verified_operator_payouts") or {}
    recon = snapshot.get("reconciliation") or {}
    intel = (snapshot.get("p2pool_intelligence") or {}).get("active_sidechain") or {}
    hps = float(snapshot.get("hashrate_hps") or 0.0)

    verified_xmr = float(payouts.get("verified_xmr") or 0.0)
    pending_xmr = float(payouts.get("pending_maturity_xmr") or 0.0)
    est_xmr_day = float(intel.get("expected_xmr_per_day") or 0.0)
    est_xmr_month = float(intel.get("expected_xmr_per_month") or 0.0)

    watts = float(
        power_watts
        if power_watts is not None
        else float(os.getenv("CONWAY_MINING_POWER_WATTS", "15.0") or 15.0)
    )
    tariff = float(
        tariff_usdc_per_kwh
        if tariff_usdc_per_kwh is not None
        else float(os.getenv("CONWAY_ELECTRICITY_USDC_KWH", "0.15") or 0.15)
    )
    price = xmr_usdc_price
    if price is None:
        env_p = (os.getenv("CONWAY_XMR_PRICE_USDC") or os.getenv("CONWAY_XMR_PRICE_USD") or "").strip()
        if env_p:
            try:
                val = float(env_p)
                if val > 0:
                    price = val
            except ValueError:
                price = None

    kwh_day = round((watts / 1000.0) * 24.0, 4) if watts > 0 else 0.0
    kwh_month = round(kwh_day * 30.0, 3)
    elec_cost_day = round(kwh_day * tariff, 4) if tariff >= 0 else 0.0
    elec_cost_month = round(kwh_month * tariff, 4) if tariff >= 0 else 0.0
    hashes_per_watt = round(hps / watts, 2) if (watts > 0 and hps > 0) else 0.0

    est_rev_month_usdc: Optional[float] = None
    net_month_usdc: Optional[float] = None
    verdict = "INSUFFICIENT_PRICE_DATA"
    if price is not None and price > 0:
        est_rev_month_usdc = round(est_xmr_month * price, 4)
        net_month_usdc = round(est_rev_month_usdc - elec_cost_month, 4)
        if net_month_usdc < 0:
            verdict = "NEGATIVE_SUBSIDIZED_INFRASTRUCTURE"
        elif net_month_usdc == 0:
            verdict = "BREAK_EVEN"
        else:
            verdict = "POSITIVE_ESTIMATED_ONLY"

    return {
        "confirmed_onchain": {
            "verified_unlocked_xmr": verified_xmr,
            "pending_maturity_xmr": pending_xmr,
            "community_payouts_excluded": bool(payouts.get("community_payouts_excluded", True)),
            "verification_source": payouts.get("verification_source", "unavailable"),
            "last_reconciled_height": recon.get("last_reconciled_height"),
            "reconciliation_lag_blocks": recon.get("lag_blocks"),
            "reconciliation_stale": bool(recon.get("stale", False)),
        },
        "estimated_theoretical": {
            "classification": "ESTIMATED_NOT_CONFIRMED_REVENUE",
            "xmr_per_day": round(est_xmr_day, 10),
            "xmr_per_month": round(est_xmr_month, 8),
            "xmr_usdc_price_reference": price,
            "estimated_gross_usdc_month": est_rev_month_usdc,
        },
        "energy_model": {
            "power_watts": watts,
            "power_measured": bool(power_measured),
            "kwh_per_day": kwh_day,
            "kwh_per_month": kwh_month,
            "tariff_usdc_per_kwh": tariff,
            "electricity_cost_usdc_day": elec_cost_day,
            "electricity_cost_usdc_month": elec_cost_month,
        },
        "efficiency": {
            "hashrate_hps": round(hps, 2),
            "hashes_per_watt": hashes_per_watt,
            "net_estimated_usdc_month": net_month_usdc,
            "profitability_verdict": verdict,
        },
    }
