"""
economic_core/liquid_watchlist.py — Phase SURVIVAL-2: verified liquid mints.

Only mints whose Jupiter Lite quote was verified LIVE are listed here.
Verified 2026-09-11 via direct quote sweep (USDC input, 0.25):

  OK:   WSOL, JUP, USDT
  DEAD: RAY, WIF, ORCA, BONK (TOKEN_NOT_TRADABLE on Lite)
  BAD:  JTO / mSOL / JitoSOL / WBTC / PYTH strings in repo were CORRUPT
        (wrong base58 size — fail _is_valid_mint; never touch them)

Fail-closed: a mint with no confirmed route is NEVER returned as a
candidate. An empty watchlist returns [] (honest standby, never a blind bet).
"""
from __future__ import annotations

import math
import time
from typing import Any, Dict, List

from economic_core.jupiter_preflight import validate_jupiter_route

# Curated HIGH-LIQUIDITY Solana mints with LIVE-verified Jupiter routes.
WATCHLIST_MINTS: List[Dict[str, str]] = [
    {"symbol": "WSOL", "mint": "So11111111111111111111111111111111111111112"},
    {"symbol": "JUP", "mint": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"},
    {"symbol": "USDT", "mint": "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"},
]

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

# Route verification cache: mint -> (ok_bool, expires_at)
_route_verified: Dict[str, tuple] = {}
VERIFY_TTL_SECONDS = 3600.0


def _is_verified(mint: str) -> bool:
    entry = _route_verified.get(mint)
    if not entry:
        return False
    ok, expires = entry
    if time.time() > expires:
        _route_verified.pop(mint, None)
        return False
    return bool(ok)


def verify_watchlist_routes(amount_usdc: float) -> Dict[str, Any]:
    """Live-verify Jupiter routes for every watchlist mint.

    Returns {"verified": [mints...], "unroutable": [(mint, reason)...]}.
    Results are cached for VERIFY_TTL_SECONDS. Never raises.
    """
    if isinstance(amount_usdc, bool):
        return {"verified": [], "unroutable": [(item["mint"], "invalid_amount") for item in WATCHLIST_MINTS]}
    try:
        amt_f = float(amount_usdc)
    except (TypeError, ValueError):
        return {"verified": [], "unroutable": [(item["mint"], "invalid_amount") for item in WATCHLIST_MINTS]}
    if not math.isfinite(amt_f) or amt_f <= 0:
        return {"verified": [], "unroutable": [(item["mint"], "invalid_amount") for item in WATCHLIST_MINTS]}

    verified: List[str] = []
    unroutable: List[tuple] = []
    for item in WATCHLIST_MINTS:
        mint = item["mint"]
        if _is_verified(mint):
            verified.append(mint)
            continue
        try:
            res = validate_jupiter_route(USDC_MINT, mint, amount_usdc)
        except Exception:
            res = {"ok": False, "reason": "verify_crashed"}
        if res.get("ok"):
            _route_verified[mint] = (True, time.time() + VERIFY_TTL_SECONDS)
            verified.append(mint)
        else:
            _route_verified[mint] = (False, time.time() + VERIFY_TTL_SECONDS)
            unroutable.append((mint, str(res.get("reason", "unknown"))))
    return {"verified": verified, "unroutable": unroutable}


def get_liquid_candidates(amount_usdc: float) -> List[str]:
    """Return verified-routable watchlist mints (fast path for the engine)."""
    try:
        return verify_watchlist_routes(amount_usdc).get("verified", [])
    except Exception:
        return []


__all__ = [
    "WATCHLIST_MINTS",
    "USDC_MINT",
    "verify_watchlist_routes",
    "get_liquid_candidates",
]
