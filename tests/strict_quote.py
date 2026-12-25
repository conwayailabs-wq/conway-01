"""Test helper: a strict SOL/USD spend quote, as economic_core.sol_price serves it.

Spend authorization values SOL through ``get_sol_spend_quote`` (price + source +
fetch time, validated by ``validate_spend_quote``); ``get_sol_spend_price`` is
only its float view. Tests that need "SOL is worth P" must therefore stub the
QUOTE, so the valuation path under test is the real one. A price <= 0 (or None)
means "no valid quote", exactly like an unreachable oracle.
"""
import time


def strict_quote(price):
    """Replacement for ``economic_core.sol_price.get_sol_spend_quote``."""
    def _quote(*_a, **_k):
        if price is None or price <= 0:
            return None
        return {"price": float(price), "source": "jupiter", "fetched_at": time.time()}
    return _quote
