"""
economic_core/asymmetric_liquidity_engine.py
============================================
Motor de Alavancagem Assimétrica e Reserva Exógena para o Conway-01.

Tese Econômica Fundamental:
1. O token $Conway-Sol possui valor nominal de mercado inicial baixo (~$0.00002 USD).
2. SOL, Monero (XMR) e USDC são MOEDAS FORTES (Hard Assets) com liquidez global independente.
3. A Reserva de Sobrevivência do agente é 100% EXÓGENA (USDC + SOL + XMR). Peso de $Conway-Sol = 0.
4. Assimetria Positiva: Cada $1.00 USD gerado em moeda forte adquire e queima centenas de milhares
   de tokens enquanto o preço estiver baixo, gerando choque deflacionário de oferta.
5. À medida que o supply diminui e a reserva em moeda forte cresce, o Backing Floor (lastro por token)
   aumenta matematicamente.
"""

from __future__ import annotations
from dataclasses import dataclass, asdict
import math
from typing import Dict, Any


def _finite_non_neg(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num) or num < 0.0:
        return default
    return num


@dataclass
class ExogenousReserveSnapshot:
    usdc_balance: float
    sol_balance: float
    sol_price_usd: float
    xmr_balance: float
    xmr_price_usd: float
    
    @property
    def total_exogenous_reserve_usd(self) -> float:
        """Valor total da reserva em moedas fortes (dólar, sol e monero)."""
        return (
            self.usdc_balance +
            (self.sol_balance * self.sol_price_usd) +
            (self.xmr_balance * self.xmr_price_usd)
        )


@dataclass
class AsymmetricBurnMetrics:
    token_price_usd: float
    circulating_supply: float
    revenue_usd: float
    burn_allocation_pct: float
    
    @property
    def burn_budget_usd(self) -> float:
        return self.revenue_usd * self.burn_allocation_pct
        
    @property
    def tokens_burned(self) -> float:
        """Quantidade de tokens eliminados pela receita em moeda forte."""
        if self.token_price_usd <= 0:
            return 0.0
        return self.burn_budget_usd / self.token_price_usd
        
    @property
    def supply_deflation_pct(self) -> float:
        """Percentual do supply circulante devorado por essa queima."""
        if self.circulating_supply <= 0:
            return 0.0
        return (self.tokens_burned / self.circulating_supply) * 100.0


class AsymmetricLiquidityEngine:
    def __init__(
        self,
        daily_operational_cost_usd: float = 0.50,
        target_runway_days: int = 90
    ):
        self.daily_cost = daily_operational_cost_usd
        self.target_runway_days = target_runway_days
        self.target_reserve_usd = self.daily_cost * self.target_runway_days  # Ex: $45.00 USD
        
    def calculate_health_coefficient(self, reserve: ExogenousReserveSnapshot) -> float:
        """
        Calcula o Coeficiente de Saúde de Sobrevivência (sigma).
        sigma < 1.0 -> Modo Defesa (prioriza recompor moeda forte).
        sigma >= 1.0 -> Modo Expansão (queima agressiva do token barato).
        """
        if not math.isfinite(self.target_reserve_usd) or self.target_reserve_usd <= 0:
            return 1.0
        total_res = _finite_non_neg(reserve.total_exogenous_reserve_usd, 0.0)
        return total_res / self.target_reserve_usd

    def calculate_revenue_split(self, sigma: float) -> Dict[str, float]:
        """
        Retorna as frações percentuais de destino da receita líquida em moeda forte:
        - to_exogenous_reserve: alocado em USDC/SOL para cobrir despesas fixas.
        - to_token_burn: compra e queima de $Conway-Sol na Solana Mainnet.
        - to_owner_profit: remessa de lucro para a Cold Vault do criador.
        """
        if isinstance(sigma, bool) or not math.isfinite(float(sigma)) or sigma < 1.0:
            # Modo Defesa: Foco em garantir 90 dias de vida em moeda forte (fail-closed)
            return {
                "mode": "DEFENSE",
                "to_exogenous_reserve": 0.70,
                "to_token_burn": 0.20,
                "to_owner_profit": 0.10,
            }
        elif sigma < 2.0:
            # Modo Equilibrado: Reserva completa, foco em pressão compradora do token
            return {
                "mode": "BALANCED_FLYWHEEL",
                "to_exogenous_reserve": 0.20,
                "to_token_burn": 0.50,
                "to_owner_profit": 0.30,
            }
        else:
            # Modo Abundância (>180 dias de reserva): Queima máxima e proventos altos
            return {
                "mode": "MAX_ACCELERATION",
                "to_exogenous_reserve": 0.10,
                "to_token_burn": 0.50,
                "to_owner_profit": 0.40,
            }

    def compute_backing_floor(
        self,
        reserve: ExogenousReserveSnapshot,
        circulating_supply: float
    ) -> float:
        """
        Calcula o 'Piso de Lastro Intrínseco' (Backing Floor por token em USD).
        Garante que cada token tem lastro proporcional em moeda forte.
        """
        supply = _finite_non_neg(circulating_supply, 0.0)
        if supply <= 0:
            return 0.0
        return _finite_non_neg(reserve.total_exogenous_reserve_usd, 0.0) / supply

    def evaluate_burn_impact(
        self,
        revenue_usd: float,
        token_price_usd: float,
        circulating_supply: float,
        reserve: ExogenousReserveSnapshot
    ) -> Dict[str, Any]:
        """
        Simula o impacto completo de um ciclo de receita em moeda forte.
        """
        rev = _finite_non_neg(revenue_usd, 0.0)
        px = _finite_non_neg(token_price_usd, 0.0)
        supply = _finite_non_neg(circulating_supply, 0.0)
        res_usd = _finite_non_neg(reserve.total_exogenous_reserve_usd, 0.0)

        sigma = self.calculate_health_coefficient(reserve)
        splits = self.calculate_revenue_split(sigma)
        
        burn_budget = rev * splits["to_token_burn"]
        tokens_burned = burn_budget / px if px > 0 else 0.0
        new_supply = max(0.0, supply - tokens_burned)
        
        current_floor = self.compute_backing_floor(reserve, supply)
        
        # Nova reserva após adicionar a fração de receita
        new_reserve_usd = res_usd + (rev * splits["to_exogenous_reserve"])
        new_floor = new_reserve_usd / new_supply if new_supply > 0 else 0.0
        
        runway_days_now = res_usd / self.daily_cost if self.daily_cost > 0 else 0.0
        runway_days_after = new_reserve_usd / self.daily_cost if self.daily_cost > 0 else 0.0
        
        return {
            "health_sigma": round(sigma, 4),
            "operating_mode": splits["mode"],
            "splits": splits,
            "revenue_usd": rev,
            "burn_budget_usd": round(burn_budget, 4),
            "tokens_burned": round(tokens_burned, 2),
            "supply_reduction_pct": round((tokens_burned / supply) * 100, 4) if supply > 0 else 0.0,
            "runway_days_current": round(runway_days_now, 1),
            "runway_days_projected": round(runway_days_after, 1),
            "backing_floor_current_usd": current_floor,
            "backing_floor_projected_usd": new_floor,
            "backing_floor_increase_pct": round(((new_floor - current_floor) / current_floor) * 100, 4) if current_floor > 0 else 0.0
        }

