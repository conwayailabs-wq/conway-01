"""payment_service/price_oracle.py
Checked oracle price in integer micro-USD for SOL/USD pricing.
Fail-closed: returns positive integer micro-USD or raises ValueError if bad/unreachable.
"""
from __future__ import annotations

import math

from economic_core.sol_price import get_sol_usd_price

MICRO = 1_000_000


def checked_price_micro() -> int:
    """Returns the validated SOL price in micro-USD (e.g. $150.00 -> 150_000_000).
    Raises ValueError if price is not positive or comes from static config fallback.
    """
    data = get_sol_usd_price()
    if data.get("source") == "config":
        raise ValueError("SOL price oracle is using static config fallback; live oracle required")
    price_float = float(data.get("price", 0.0) or 0.0)
    if not math.isfinite(price_float) or price_float <= 0.0:
        raise ValueError("SOL price oracle returned non-positive or non-finite price")
    return int(round(price_float * MICRO))
