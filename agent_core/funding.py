"""
agent_core/funding.py
=====================
Phase R-FUNDING — Funding strategies per survival tier.

Based on Conway-Research/automaton src/survival/funding.ts:
  HIGH        → active trading, full model, all skills
  NORMAL      → active trading, current model, main skills
  LOW_COMPUTE → passive yield (staking), cheap model, essential skills
  CRITICAL    → stop all spending, request creator top-up
  DEAD        → full stop, distress signal
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional

from config import config


# ---------------------------------------------------------------------------
# Tier thresholds in USD (mapped from automaton cents: high=500c, normal=50c, low=10c)
# ---------------------------------------------------------------------------

class FundingTier(str, Enum):
    HIGH = "HIGH"
    NORMAL = "NORMAL"
    LOW_COMPUTE = "LOW_COMPUTE"
    CRITICAL = "CRITICAL"
    DEAD = "DEAD"


def get_survival_tier_usd(total_usd: float) -> FundingTier:
    if total_usd > config.CREDITS_TIER_HIGH_CENTS / 100.0:
        return FundingTier.HIGH
    if total_usd > config.CREDITS_TIER_NORMAL_CENTS / 100.0:
        return FundingTier.NORMAL
    if total_usd > config.CREDITS_TIER_LOW_CENTS / 100.0:
        return FundingTier.LOW_COMPUTE
    if total_usd > 0.0:
        return FundingTier.CRITICAL
    return FundingTier.DEAD


# ---------------------------------------------------------------------------
# Funding strategy — what the agent does at each tier
# ---------------------------------------------------------------------------

@dataclass
class FundingStrategy:
    tier: FundingTier
    tick_budget_usd: float
    max_turns: int
    model_override: Optional[str]
    enabled_skills: List[str]
    trading_allowed: bool
    staking_allowed: bool
    notify_creator: bool
    notification_urgency: str
    gas_spending_allowed: bool


TIER_STRATEGIES: Dict[FundingTier, FundingStrategy] = {
    FundingTier.HIGH: FundingStrategy(
        tier=FundingTier.HIGH,
        tick_budget_usd=0.02,
        max_turns=10,
        model_override=None,
        enabled_skills=["trading", "staking", "gas_refill", "internal_market", "bug_bounty", "knowledge"],
        trading_allowed=True,
        staking_allowed=True,
        notify_creator=False,
        notification_urgency="none",
        gas_spending_allowed=True,
    ),
    FundingTier.NORMAL: FundingStrategy(
        tier=FundingTier.NORMAL,
        tick_budget_usd=0.01,
        max_turns=5,
        model_override=None,
        enabled_skills=["trading", "staking", "gas_refill", "internal_market"],
        trading_allowed=True,
        staking_allowed=True,
        notify_creator=False,
        notification_urgency="none",
        gas_spending_allowed=True,
    ),
    FundingTier.LOW_COMPUTE: FundingStrategy(
        tier=FundingTier.LOW_COMPUTE,
        tick_budget_usd=0.005,
        max_turns=3,
        model_override=None,  # no hardcoded model (project LLM policy: OLLAMA_MODEL only)
        enabled_skills=["staking", "gas_refill"],
        trading_allowed=False,
        staking_allowed=True,
        notify_creator=True,
        notification_urgency="polite",
        gas_spending_allowed=True,
    ),
    FundingTier.CRITICAL: FundingStrategy(
        tier=FundingTier.CRITICAL,
        tick_budget_usd=0.001,
        max_turns=1,
        model_override=None,  # no hardcoded model (project LLM policy: OLLAMA_MODEL only)
        enabled_skills=[],
        trading_allowed=False,
        staking_allowed=False,
        notify_creator=True,
        notification_urgency="urgent",
        gas_spending_allowed=False,
    ),
    FundingTier.DEAD: FundingStrategy(
        tier=FundingTier.DEAD,
        tick_budget_usd=0.0,
        max_turns=0,
        model_override=None,
        enabled_skills=[],
        trading_allowed=False,
        staking_allowed=False,
        notify_creator=True,
        notification_urgency="desperate",
        gas_spending_allowed=False,
    ),
}


def get_funding_strategy(tier: FundingTier) -> FundingStrategy:
    return TIER_STRATEGIES.get(tier, TIER_STRATEGIES[FundingTier.CRITICAL])


# ---------------------------------------------------------------------------
# Creator notification messages (automaton-style)
# ---------------------------------------------------------------------------

def build_creator_notification(
    tier: FundingTier,
    usd_balance: float,
    sol_balance: float,
    usdc_balance: float,
) -> Optional[Dict[str, Any]]:
    """Build a creator notification payload based on survival tier."""
    if tier == FundingTier.HIGH or tier == FundingTier.NORMAL:
        return None

    base = {
        "agent_name": config.AGENT_NAME,
        "tier": tier.value,
        "usd_balance": round(usd_balance, 2),
        "sol_balance": round(sol_balance, 6),
        "usdc_balance": round(usdc_balance, 4),
        "timestamp": time.time(),
    }

    if tier == FundingTier.LOW_COMPUTE:
        return {
            **base,
            "level": "info",
            "message": (
                f"Agent {config.AGENT_NAME} is in LOW_COMPUTE tier. "
                f"Balance: ${usd_balance:.2f}. Consider topping up to restore full operation."
            ),
            "action": "polite_creator_notification",
        }

    if tier == FundingTier.CRITICAL:
        return {
            **base,
            "level": "warning",
            "message": (
                f"URGENT: Agent {config.AGENT_NAME} is CRITICAL. "
                f"Balance: ${usd_balance:.2f}. Top-up required to prevent shutdown."
            ),
            "action": "urgent_local_notice",
        }

    if tier == FundingTier.DEAD:
        return {
            **base,
            "level": "critical",
            "message": (
                f"DISTRESS: Agent {config.AGENT_NAME} is DEAD. "
                f"Balance: $0.00. Immediate top-up required to revive."
            ),
            "action": "desperate_plea",
        }

    return None


# ---------------------------------------------------------------------------
# Survival action executor — what to do when tier changes
# ---------------------------------------------------------------------------

class SurvivalActionExecutor:
    """Executes survival actions when the agent enters a new tier."""

    def __init__(self):
        self._last_tier: Optional[FundingTier] = None
        self._last_notification_time: float = 0.0
        self._notification_cooldown_seconds: float = 3600.0

    def on_tier_change(
        self,
        new_tier: FundingTier,
        usd_balance: float,
        sol_balance: float,
        usdc_balance: float,
    ) -> Dict[str, Any]:
        """Called when survival tier changes. Returns actions taken."""
        actions_taken: List[str] = []
        old_tier = self._last_tier
        self._last_tier = new_tier

        strategy = get_funding_strategy(new_tier)

        notification = None
        if strategy.notify_creator:
            now = time.time()
            if now - self._last_notification_time >= self._notification_cooldown_seconds:
                notification = build_creator_notification(
                    new_tier, usd_balance, sol_balance, usdc_balance
                )
                self._last_notification_time = now
                actions_taken.append(f"notification:{strategy.notification_urgency}")

        if old_tier != new_tier:
            actions_taken.append(f"tier_change:{old_tier}->{new_tier}")

        return {
            "tier": new_tier.value,
            "strategy": {
                "tick_budget_usd": strategy.tick_budget_usd,
                "max_turns": strategy.max_turns,
                "model_override": strategy.model_override,
                "enabled_skills": strategy.enabled_skills,
                "trading_allowed": strategy.trading_allowed,
                "staking_allowed": strategy.staking_allowed,
                "gas_spending_allowed": strategy.gas_spending_allowed,
            },
            "actions_taken": actions_taken,
            "notification": notification,
        }


_survival_executor = SurvivalActionExecutor()


def get_survival_executor() -> SurvivalActionExecutor:
    return _survival_executor


