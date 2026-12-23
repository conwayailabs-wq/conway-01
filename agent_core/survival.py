"""
agent_core/survival.py
======================
Phase 13F — Survival Engine
Phase R-SURVIVAL — Automaton-style survival tied to the REAL devnet wallet.

Maps the purely financial snapshot from economic_core/runway.py to
cognitive SurvivalTiers used by the AgentCore.

When config.SURVIVAL_USE_REAL_BALANCE is enabled and the finance backend is
real money, cognitive survival is computed from the agent's REAL on-chain
liquidity (USDC + SOL priced at config.SOL_USD_PRICE) instead of the mock
ledger — the agent "earns its existence" from its wallet, like the TS
automaton. False-death guard: an unreadable wallet (RPC down) is treated as
UNKNOWN and falls back to the mock-ledger snapshot — a transport failure can
NEVER declare the agent DEAD.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional

from config import config
from economic_core.runway import generate_financial_snapshot, FinancialHealthState
from agent_core.context import SurvivalTier
from finance import get_finance_adapter
from wallet import agent_wallet


def _finite_non_neg(value: Any, default: float = 0.0) -> float:
    """Return a finite non-negative float, rejecting bool/NaN/inf/negative."""
    if isinstance(value, bool):
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num) or num < 0.0:
        return default
    return num


def _is_production_mode() -> bool:
    """Return True when running on Mainnet or with MAINNET_AUTOMATON_MODE enabled."""
    return bool(
        getattr(config, "IS_MAINNET", False)
        or getattr(config, "MAINNET_AUTOMATON_MODE", False)
    )


def _read_real_liquidity_usd(*, force_real: bool = False) -> Optional[Dict[str, Any]]:
    """Read REAL on-chain liquidity in USD (Automaton-style).

    Returns None when: real-balance checks are disabled outside production,
    the finance backend is the mock ledger, or any asset could not be read
    on-chain NOW (a persisted figure is not an observation -> UNKNOWN).
    Never raises: survival must never crash the autonomy loop.
    """
    if not force_real and not config.SURVIVAL_USE_REAL_BALANCE:
        return None
    try:
        if not get_finance_adapter().is_real_money:
            return None
        snap = agent_wallet.get_balance_snapshot()
    except Exception:  # noqa: BLE001 — survival gate must never crash the loop
        return None
    sol_e, usdc_e = snap.get("SOL") or {}, snap.get("USDC") or {}
    if sol_e.get("source") != "onchain" or usdc_e.get("source") != "onchain":
        # L-6: an unreadable asset is UNKNOWN. The persisted/cached figure is
        # history, not liquidity observed now (it used to be returned as if it
        # were on-chain when both reads failed).
        return None
    try:
        raw_sol = sol_e.get("value")
        raw_usdc = usdc_e.get("value")
        if isinstance(raw_sol, bool) or isinstance(raw_usdc, bool):
            return None
        sol = float(raw_sol)
        usdc = float(raw_usdc)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(sol) and math.isfinite(usdc)):
        return None
    sol = max(0.0, sol)
    usdc = max(0.0, usdc)
    # Phase PRICE-1 — price SOL through the single-source oracle: returns the
    # configured value while SOL_PRICE_LIVE_ENABLED=false, and the live
    # Jupiter/DexScreener price when enabled. Fail-closed: any resolver problem
    # falls back to the configured value, so this function still never raises.
    try:
        from economic_core.sol_price import get_sol_usd_price

        _px = get_sol_usd_price()
        price = _finite_non_neg(_px.get("price"), -1.0)
        if price < 0.0:
            price = _finite_non_neg(config.SOL_USD_PRICE, 0.0)
            price_source = "config"
        else:
            price_source = _px.get("source")
    except Exception:  # noqa: BLE001 — survival gate must never crash the loop
        price = _finite_non_neg(config.SOL_USD_PRICE, 0.0)
        price_source = "config"
    total_usd = usdc + sol * price
    if not math.isfinite(total_usd):
        return None
    return {
        "usd": total_usd,
        "sol": sol,
        "usdc": usdc,
        "sol_usd_price": price,
        "sol_usd_source": price_source,
    }


def get_survival_state() -> Dict[str, Any]:
    """
    Reads the financial snapshot and computes the cognitive survival state.
    Strictly read-only for economic data. Fails closed (UNKNOWN / emancipated=False)
    whenever on-chain RPC is required or in production and cannot be verified.
    """
    prod_mode = _is_production_mode()
    try:
        is_real_money = bool(get_finance_adapter().is_real_money)
    except Exception:  # noqa: BLE001
        is_real_money = False

    require_onchain = prod_mode or (bool(getattr(config, "SURVIVAL_USE_REAL_BALANCE", False)) and is_real_money)
    real = _read_real_liquidity_usd(force_real=True) if prod_mode else _read_real_liquidity_usd()

    if require_onchain and real is None:
        return {
            "tier": SurvivalTier.UNKNOWN.value,
            "runway": 0.0,
            "available_liquidity": 0.0,
            "daily_burn": 0.0,
            "reason": "On-chain RPC balance unavailable (fail-closed: mock_ledger blocked)",
            "liquidity_source": "unavailable",
            "real_liquidity": None,
            "mock_liquidity_usd": 0.0,
            "emancipated": False,
        }

    # 1. Gather economic reality (Phase 6D interface)
    snap = generate_financial_snapshot()

    # 2. Extract total available liquidity in USD.
    #    Mock-ledger accounting (SQLite) is allowed ONLY outside production
    #    when on-chain balance tracking is disabled.
    mock_total_usd = 0.0
    if not prod_mode:
        for liq in snap.liquidity:
            if liq.asset == "USDC_BASE_UNITS":
                mock_total_usd += _finite_non_neg(liq.available_amount, 0.0) / 1_000_000.0

    if real is not None:
        total_available_usd = _finite_non_neg(real.get("usd"), 0.0)
        liquidity_source = "onchain"
    else:
        total_available_usd = _finite_non_neg(mock_total_usd, 0.0)
        liquidity_source = "mock_ledger"

    # 3. Determine Survival Tier
    tier = SurvivalTier.NORMAL
    reason = "Runway is healthy"

    burn_30d = _finite_non_neg(getattr(snap, "measured_burn_30d", 0.0), 0.0)
    reported_runway = snap.runway_days_measured

    if not math.isfinite(total_available_usd) or total_available_usd <= 0:
        tier = SurvivalTier.DEAD
        reason = "Zero or negative available liquidity"
    elif real is not None:
        # Phase R-SURVIVAL: when the REAL on-chain wallet is readable, use the
        # burn-based runway calculation if we have measured burn data.
        if burn_30d > 0:
            daily_burn = burn_30d / 30.0
            runway_days = total_available_usd / daily_burn
            reported_runway = round(runway_days, 2)
            if runway_days < 7.0:
                tier = SurvivalTier.CRITICAL
                reason = f"Runway is critical ({runway_days:.1f} days)"
            elif runway_days < 30.0:
                tier = SurvivalTier.LOW_COMPUTE
                reason = f"Runway is warning ({runway_days:.1f} days)"
            else:
                tier = SurvivalTier.NORMAL
                reason = f"Runway is healthy ({runway_days:.1f} days)"
        else:
            # No burn history: honour the snapshot's health classification.
            if snap.financial_health == FinancialHealthState.CRITICAL:
                tier = SurvivalTier.CRITICAL
                reason = f"Runway is critical ({snap.runway_days_measured} days)"
            elif snap.financial_health == FinancialHealthState.WARNING:
                tier = SurvivalTier.LOW_COMPUTE
                reason = f"Runway is warning ({snap.runway_days_measured} days)"
            else:
                tier = SurvivalTier.NORMAL
                reason = "Runway is healthy (no burn history)"
    elif snap.financial_health == FinancialHealthState.CRITICAL:
        tier = SurvivalTier.CRITICAL
        reason = f"Runway is critical ({snap.runway_days_measured} days)"
    elif snap.financial_health == FinancialHealthState.WARNING:
        tier = SurvivalTier.LOW_COMPUTE
        reason = f"Runway is warning ({snap.runway_days_measured} days)"
    else:
        tier = SurvivalTier.NORMAL
        reason = f"Runway is healthy ({snap.runway_days_measured} days)"

    # Handle insufficient data gracefully without failing the agent immediately,
    # but be cautious.
    if snap.runway_status in ("INSUFFICIENT_DATA", "NO_MEASURED_BURN"):
        if total_available_usd > 0 and tier == SurvivalTier.DEAD:
            tier = SurvivalTier.NORMAL
            reason = "Insufficient historical burn, assuming NORMAL due to positive liquidity"

    # Burn per day calculation
    daily_burn = burn_30d / 30.0 if burn_30d > 0 else 0.0
    emancipated = bool(
        tier == SurvivalTier.NORMAL
        and liquidity_source == "onchain"
        and total_available_usd > 0
    )

    return {
        "tier": tier.value,
        "runway": reported_runway,
        "available_liquidity": total_available_usd,
        "daily_burn": daily_burn,
        "reason": reason,
        # Phase R-SURVIVAL observability fields
        "liquidity_source": liquidity_source,
        "real_liquidity": real,
        "mock_liquidity_usd": mock_total_usd,
        "emancipated": emancipated,
    }
