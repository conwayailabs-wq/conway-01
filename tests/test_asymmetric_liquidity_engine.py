"""
tests/test_asymmetric_liquidity_engine.py
=========================================
Valida os cálculos de Alavancagem Assimétrica e Sobrevivência Exógena.
"""

import pytest
from economic_core.asymmetric_liquidity_engine import (
    AsymmetricLiquidityEngine, ExogenousReserveSnapshot
)


def test_exogenous_reserve_ignores_native_token():
    """Garante que a reserva só contabiliza moedas fortes (USDC, SOL, XMR)."""
    snapshot = ExogenousReserveSnapshot(
        usdc_balance=5.25,
        sol_balance=0.045,
        sol_price_usd=150.0,  # 0.045 * 150 = $6.75
        xmr_balance=0.05,
        xmr_price_usd=160.0   # 0.05 * 160 = $8.00
    )
    # 5.25 + 6.75 + 8.00 = 20.00 USD
    assert abs(snapshot.total_exogenous_reserve_usd - 20.0) < 1e-4


def test_defense_mode_triggered_when_reserve_below_target():
    """Quando o runway está abaixo de 90 dias ($45), prioriza reserva (70%)."""
    engine = AsymmetricLiquidityEngine(daily_operational_cost_usd=0.50, target_runway_days=90)
    # Reserva de $20 USD -> sigma = 20 / 45 = 0.444 (< 1.0)
    snapshot = ExogenousReserveSnapshot(5.25, 0.045, 150.0, 0.05, 160.0)
    sigma = engine.calculate_health_coefficient(snapshot)
    assert sigma < 1.0

    splits = engine.calculate_revenue_split(sigma)
    assert splits["mode"] == "DEFENSE"
    assert splits["to_exogenous_reserve"] == 0.70
    assert splits["to_token_burn"] == 0.20
    assert splits["to_owner_profit"] == 0.10


def test_balanced_flywheel_when_reserve_healthy():
    """Quando a reserva supera 90 dias, a queima do token sobe para 50%."""
    engine = AsymmetricLiquidityEngine(daily_operational_cost_usd=0.50, target_runway_days=90)
    # Reserva de $60 USD -> sigma = 60 / 45 = 1.33 (> 1.0)
    snapshot = ExogenousReserveSnapshot(60.0, 0.0, 150.0, 0.0, 160.0)
    sigma = engine.calculate_health_coefficient(snapshot)
    assert sigma >= 1.0

    splits = engine.calculate_revenue_split(sigma)
    assert splits["mode"] == "BALANCED_FLYWHEEL"
    assert splits["to_token_burn"] == 0.50


def test_asymmetric_burn_magnification_on_cheap_token():
    """
    Demonstra a alavanca matemática: quando o token está barato ($0.00002),
    um fluxo modesto de receita em moeda forte elimina um volume massivo de supply.
    """
    engine = AsymmetricLiquidityEngine(daily_operational_cost_usd=0.50, target_runway_days=90)
    snapshot = ExogenousReserveSnapshot(50.0, 0.1, 150.0, 0.0, 160.0)  # Reserva saudável ($65 USD)
    
    # Receita de $100 USD
    impact = engine.evaluate_burn_impact(
        revenue_usd=100.0,
        token_price_usd=0.000020,
        circulating_supply=964_000_000.0,  # Supply circulante
        reserve=snapshot
    )
    
    # 50% de $100 = $50 para queima
    assert impact["burn_budget_usd"] == 50.0
    # $50 / 0.000020 = 2.500.000 tokens queimados!
    assert impact["tokens_burned"] == 2_500_000.0
    # O piso de lastro intrínseco (backing floor) deve crescer
    assert impact["backing_floor_projected_usd"] > impact["backing_floor_current_usd"]
    assert impact["backing_floor_increase_pct"] > 0.0

