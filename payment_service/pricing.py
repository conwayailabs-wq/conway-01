"""Single source of truth for what a client pays.

Everything is integer micro-USD. The storefront, passport quotes and the registry vault all read
from here, so a displayed price can never drift from the charged price.

Passport cost = refundable deposit (held as vault collateral) + non-refundable issuance fee.
SOL amounts are derived from a checked oracle price, rounded UP, and refused when the oracle is bad.
"""
from __future__ import annotations

import math
import os
from typing import Callable

MICRO = 1_000_000
BPS = 10_000

DEFAULT_DEPOSIT_MICRO = 25 * MICRO
DEPOSIT_BOUNDS_MICRO = (10 * MICRO, 100 * MICRO)
DEFAULT_FEE_MICRO = 5 * MICRO
SOL_MARGIN_BPS = 150
MAX_SOL_MARGIN_BPS = 500
LAMPORTS = 1_000_000_000


def _env_micro(name: str, default: int, bounds: tuple[int, int]) -> int:
    try:
        raw = int(round(float(os.environ[name]) * MICRO)) if name in os.environ else default
    except (ValueError, OverflowError):
        return default
    lo, hi = bounds
    return raw if lo <= raw <= hi else default


def passport_deposit_micro() -> int:
    return _env_micro("CONWAY_PASSPORT_DEPOSIT_USDC", DEFAULT_DEPOSIT_MICRO, DEPOSIT_BOUNDS_MICRO)


def passport_fee_micro() -> int:
    return _env_micro("CONWAY_PASSPORT_FEE_USDC", DEFAULT_FEE_MICRO, (MICRO, 50 * MICRO))


def passport_cost() -> dict:
    deposit, fee = passport_deposit_micro(), passport_fee_micro()
    return {
        "deposit_micro": deposit,
        "fee_micro": fee,
        "total_micro": deposit + fee,
        "deposit_refundable": True,
        "fee_refundable": False,
    }


def sol_margin_bps() -> int:
    try:
        return max(0, min(MAX_SOL_MARGIN_BPS, int(os.environ.get("CONWAY_SOL_QUOTE_MARGIN_BPS", SOL_MARGIN_BPS))))
    except ValueError:
        return SOL_MARGIN_BPS


def usd_micro_to_lamports(usd_micro: int, sol_price_micro: int, margin_bps: int | None = None) -> int:
    """Lamports for a USD amount. Rounds up and adds a safety margin so the client never underpays."""
    if isinstance(usd_micro, bool) or not isinstance(usd_micro, int) or usd_micro <= 0:
        raise ValueError("usd amount must be a positive integer micro-USD value")
    if isinstance(sol_price_micro, bool) or not isinstance(sol_price_micro, int) or sol_price_micro <= 0:
        raise ValueError("invalid SOL price")
    margin = sol_margin_bps() if margin_bps is None else max(0, min(MAX_SOL_MARGIN_BPS, margin_bps))
    num = usd_micro * LAMPORTS * (BPS + margin)
    den = sol_price_micro * BPS
    return -(-num // den)


def quote_sol_lamports(usd_micro: int, oracle: Callable[[], int] | None = None) -> int:
    """Fail closed: a bad or unreachable oracle raises, so SOL payment is simply unavailable."""
    if oracle is None:
        from payment_service.price_oracle import checked_price_micro as oracle  # noqa: N813
    return usd_micro_to_lamports(usd_micro, oracle())


def usd_to_micro(usd: float) -> int:
    from decimal import ROUND_HALF_UP, Decimal

    if isinstance(usd, bool) or not isinstance(usd, (int, float)):
        raise ValueError("usd must be finite and non-negative")
    f = float(usd)
    if not math.isfinite(f) or f < 0:
        raise ValueError("usd must be finite and non-negative")
    return int((Decimal(str(f)) * MICRO).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def service_catalog(tariffs: dict[str, float]) -> list[dict]:
    return [{"kind": k, "usd_micro": usd_to_micro(v)} for k, v in sorted(tariffs.items(), key=lambda kv: kv[1])]
