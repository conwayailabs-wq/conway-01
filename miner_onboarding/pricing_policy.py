"""
miner_onboarding/pricing_policy.py
==================================
Configurable parameters and economic valuation formulas for machine onboarding,
test battery fees, passport + card targets, and variance limits.
"""
from __future__ import annotations

import math
import os

# Pricing configuration (USDC / USD values)
DEFAULT_TEST_FEE_USD = float(os.getenv("CONWAY_MINER_TEST_FEE_USD", "0.10"))
DEFAULT_PASSPORT_PRICE_USD = float(os.getenv("CONWAY_PASSPORT_PRICE_USD", "10.00"))
DEFAULT_CARD_PRICE_USD = float(os.getenv("CONWAY_CARD_PRICE_USD", "10.00"))
DEFAULT_TARGET_QUOTA_USD = DEFAULT_PASSPORT_PRICE_USD + DEFAULT_CARD_PRICE_USD  # $20.00 total

# Hardware and Anti-Fraud Guardrails
MINIMUM_HASHRATE_HPS = float(os.getenv("CONWAY_MINER_MIN_HASHRATE", "300.0"))  # Min 300 H/s (rejects slow spoofers)
MINIMUM_SHARE_DIFFICULTY = float(os.getenv("CONWAY_MINER_MIN_SHARE_DIFFICULTY", "100.0"))  # Min post-benchmark Stratum share difficulty
MAX_MACHINES_PER_SOLANA_WALLET = int(os.getenv("CONWAY_MAX_MACHINES_PER_WALLET", "5"))
MAX_RECONNECTION_DRIFT_SECONDS = 3600 * 24 * 7  # 7 days credit persistence

# Monero Network Reference Constants & Oracle Sanity Bounds (Fail-Closed)
DEFAULT_XMR_PRICE_USD = float(os.getenv("CONWAY_XMR_PRICE_USD", "160.00"))
MIN_SANE_XMR_PRICE_USD = float(os.getenv("CONWAY_MIN_SANE_XMR_USD", "10.00"))
MAX_SANE_XMR_PRICE_USD = float(os.getenv("CONWAY_MAX_SANE_XMR_USD", "10000.00"))
DEFAULT_MONERO_BLOCK_REWARD_XMR = 0.6  # Current Monero tail emission reward (~0.6 XMR per block)
DEFAULT_P2POOL_MINI_DIFFICULTY = 30_000_000.0  # Reference P2Pool Mini sidechain difficulty


def is_sane_xmr_price(xmr_price_usd: object) -> bool:
    """Fail-closed oracle sanity check: XMR price must be finite and within [MIN_SANE_XMR_PRICE_USD, MAX_SANE_XMR_PRICE_USD]."""
    if not isinstance(xmr_price_usd, (int, float)) or isinstance(xmr_price_usd, bool):
        return False
    val = float(xmr_price_usd)
    if not math.isfinite(val):
        return False
    return MIN_SANE_XMR_PRICE_USD <= val <= MAX_SANE_XMR_PRICE_USD


def calculate_share_credit(
    share_difficulty: float,
    p2pool_diff: float = DEFAULT_P2POOL_MINI_DIFFICULTY,
    block_reward_xmr: float = DEFAULT_MONERO_BLOCK_REWARD_XMR,
    xmr_price_usd: float = DEFAULT_XMR_PRICE_USD
) -> tuple[float, float]:
    """
    Computes expected value of a valid accepted share:
    Formula:
      Expected XMR = (Share Difficulty / P2Pool Difficulty) * Block Reward
      Expected USD = Expected XMR * XMR_PRICE_USD
    """
    if not math.isfinite(share_difficulty) or share_difficulty <= 0:
        raise ValueError("Invalid share difficulty: must be finite and > 0")
    if not math.isfinite(p2pool_diff) or p2pool_diff <= 0:
        p2pool_diff = DEFAULT_P2POOL_MINI_DIFFICULTY
    if not math.isfinite(block_reward_xmr) or block_reward_xmr <= 0:
        block_reward_xmr = DEFAULT_MONERO_BLOCK_REWARD_XMR
    if not math.isfinite(xmr_price_usd) or xmr_price_usd <= 0:
        xmr_price_usd = DEFAULT_XMR_PRICE_USD
    expected_xmr = (share_difficulty / p2pool_diff) * block_reward_xmr
    expected_usd = expected_xmr * xmr_price_usd
    return expected_xmr, expected_usd

