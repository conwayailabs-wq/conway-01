"""
economic_core/jupiter_preflight.py — Phase SURVIVAL-1: Jupiter route validation.

Before proposing ANY trade, validate that Jupiter has a real route for the
pair. This prevents wasting gas on 400 errors from tokens with no liquidity.

Fail-closed: if the route check fails, the trade is NOT proposed.
"""
from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from typing import Any, Dict, Optional

from config import config
from security.network import urlopen_no_redirect

_MAX_JUPITER_RESPONSE_BYTES = 262144  # 256 KB

# Jupiter Lite API v1 (free, no API key needed)
JUPITER_QUOTE_API = "https://lite-api.jup.ag/swap/v1/quote"

# Minimum liquidity threshold (USD) for a token to be tradeable
MIN_LIQUIDITY_USD = 500.0

# Cache of failed route checks (mint -> expiry), bounded LRU
_route_cache: OrderedDict[str, float] = OrderedDict()
_ROUTE_CACHE_MAX_ENTRIES = 2000
ROUTE_CACHE_TTL = 3600.0  # 1 hour


def _is_cached_bad_route(mint: str) -> bool:
    """Check if a mint recently failed route validation."""
    expiry = _route_cache.get(mint, 0.0)
    if expiry > time.time():
        _route_cache.move_to_end(mint)
        return True
    # Expired — remove
    if mint in _route_cache:
        del _route_cache[mint]
    return False


def _cache_bad_route(mint: str) -> None:
    """Mark a mint as having no valid route (pruning expired and capping size)."""
    now = time.time()
    expired = [k for k, exp in _route_cache.items() if exp <= now]
    for k in expired:
        _route_cache.pop(k, None)
    _route_cache[mint] = now + ROUTE_CACHE_TTL
    _route_cache.move_to_end(mint)
    cap = max(1, int(_ROUTE_CACHE_MAX_ENTRIES))
    while len(_route_cache) > cap:
        _route_cache.popitem(last=False)


def validate_jupiter_route(
    input_mint: str,
    output_mint: str,
    amount_usdc: float,
    slippage_bps: int = 50,
) -> Dict[str, Any]:
    """
    Validate that Jupiter has a real route for the pair.

    Returns:
        {"ok": True, "route": {...}, "expected_out": float}
        {"ok": False, "reason": str}

    Fail-closed: any error = no route.
    """
    if (
        not isinstance(input_mint, str)
        or not isinstance(output_mint, str)
        or not input_mint.strip()
        or not output_mint.strip()
    ):
        return {"ok": False, "reason": "missing_mint"}

    # Skip if we already know this route is bad
    if _is_cached_bad_route(output_mint):
        return {"ok": False, "reason": "cached_bad_route"}

    if isinstance(amount_usdc, bool):
        return {"ok": False, "reason": "invalid_amount"}
    try:
        amt_f = float(amount_usdc)
    except (TypeError, ValueError):
        return {"ok": False, "reason": "invalid_amount"}
    if not math.isfinite(amt_f) or amt_f <= 0:
        return {"ok": False, "reason": "invalid_amount"}

    # USDC has 6 decimals
    amount_atomic = int(round(amt_f * 1_000_000))
    if amount_atomic <= 0:
        return {"ok": False, "reason": "invalid_amount"}

    if isinstance(slippage_bps, bool):
        slippage_clamped = 50
    else:
        try:
            slippage_clamped = max(1, min(int(slippage_bps), 5000))
        except (TypeError, ValueError):
            slippage_clamped = 50

    q_in = urllib.parse.quote(str(input_mint).strip(), safe="")
    q_out = urllib.parse.quote(str(output_mint).strip(), safe="")
    url = (
        f"{JUPITER_QUOTE_API}?inputMint={q_in}&outputMint={q_out}"
        f"&amount={amount_atomic}&slippageBps={slippage_clamped}"
    )

    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urlopen_no_redirect(req, timeout=10.0) as resp:
            raw = resp.read(_MAX_JUPITER_RESPONSE_BYTES + 1)
        if len(raw) > _MAX_JUPITER_RESPONSE_BYTES:
            return {"ok": False, "reason": f"response_too_large: >{_MAX_JUPITER_RESPONSE_BYTES}"}
        data = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 400:
            # No route available — cache this failure
            _cache_bad_route(output_mint)
            return {"ok": False, "reason": "no_route_400"}
        return {"ok": False, "reason": f"http_{exc.code}"}
    except Exception as exc:
        return {"ok": False, "reason": f"network_error: {str(exc)[:100]}"}

    if not isinstance(data, dict):
        return {"ok": False, "reason": "invalid_response"}

    # Check for error response
    if "error" in data:
        _cache_bad_route(output_mint)
        return {"ok": False, "reason": f"jupiter_error: {data.get('error', 'unknown')}"}

    # Validate response has output amount
    out_amount = data.get("outAmount", 0)
    try:
        out_int = int(out_amount or 0)
    except (TypeError, ValueError):
        out_int = 0
    if out_int <= 0:
        _cache_bad_route(output_mint)
        return {"ok": False, "reason": "zero_output"}

    # Check price impact (avoid high-slippage trades)
    try:
        price_impact = float(data.get("priceImpactPct", 0.0))
    except (TypeError, ValueError):
        return {"ok": False, "reason": "invalid_price_impact"}
    if not math.isfinite(price_impact) or price_impact < 0.0:
        return {"ok": False, "reason": "invalid_price_impact"}
    if price_impact > 10.0:  # >10% price impact = too expensive
        return {"ok": False, "reason": f"high_price_impact: {price_impact:.1f}%"}

    # Calculate expected output in human units
    # Output is in the output token's decimals (usually 6 for memecoins)
    out_decimals = 6  # Default for most memecoins
    expected_out = int(out_amount) / (10 ** out_decimals)

    return {
        "ok": True,
        "route": data,
        "expected_out": expected_out,
        "price_impact_pct": price_impact,
        "in_amount_usdc": amount_usdc,
    }


def prefilter_candidate(
    mint: str,
    amount_usdc: float,
    usdc_mint: str = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
) -> Dict[str, Any]:
    """
    Full preflight check for a candidate token.

    Combines route validation with basic safety checks.
    Returns {"ok": True} only if the token is tradeable.
    """
    # Validate mint format
    if not mint or len(mint) < 32:
        return {"ok": False, "reason": "invalid_mint_format"}

    # Check route
    route_check = validate_jupiter_route(usdc_mint, mint, amount_usdc)
    if not route_check["ok"]:
        return route_check

    return {
        "ok": True,
        "expected_out": route_check["expected_out"],
        "price_impact_pct": route_check["price_impact_pct"],
    }


__all__ = [
    "validate_jupiter_route",
    "prefilter_candidate",
    "MIN_LIQUIDITY_USD",
]
