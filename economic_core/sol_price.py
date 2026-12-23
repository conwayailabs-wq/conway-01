"""
economic_core/sol_price.py — Phase PRICE-1: single source of truth for SOL/USD.

Why this module exists
----------------------
``config.SOL_USD_PRICE`` is a HARDCODED, aging default (150.00). Every money
computation in the system multiplies the agent's SOL holdings by it:

    agent_core/survival.py          liquidity / runway / survival tier
    economic_core/gas_refill.py     cost of topping up gas
    economy.py                      USDC <-> SOL ledger conversion
    agent_core/learning_anchor.py   gas cost accounting

Measured on 2026-09-14 the real market price was $101.95 while the configured
value was $150.00 — a +47% OVERSTATEMENT of the agent's own liquidity: it
believed it was richer than it was. A survival system that lies to itself
about its runway is a survival system that dies late.

Design (fail-closed, hermetic by default)
-----------------------------------------
* OFF by default (``SOL_PRICE_LIVE_ENABLED=false``): the configured value is
  returned untouched, so tests/CI stay deterministic and network-free — the
  existing monkeypatched assertions keep holding.
* ON: fetch the live price from the SAME oracle that already prices every
  other token in this codebase (``skills.memecoins.tools.fetch_token_price``
  on the wrapped-SOL mint). No new provider, no new API key, no new HTTP
  client — the codebase already trusts this source for JUP/USDT risk work.
* Degradation ladder: fresh cache -> live fetch -> stale cache -> configured
  value. Any exception (network, junk payload, non-positive price) falls back
  silently. NEVER raises: money code must not crash the autonomy loop.

Read-only: this module never signs, never broadcasts, never writes.
"""
from __future__ import annotations

import math
import time
from typing import Any, Dict, Optional

from config import config

# Wrapped SOL — canonical mint for pricing native SOL on Solana.
# Same constant already curated in economic_core/liquid_watchlist.py.
WSOL_MINT = "So11111111111111111111111111111111111111112"

# Sanity bounds: reject a junk feed (zero, negative, absurd) instead of
# letting it corrupt the ledger and the survival tier.
_MIN_USD = 0.01
_MAX_USD = 1_000_000.0

# Process-local cache: this is a price, not state — no DB round trip needed.
_cache: Dict[str, Any] = {"price": 0.0, "source": "", "fetched_at": 0.0}


def _configured_price() -> float:
    """The operator/hardcoded fallback. Never raises."""
    try:
        raw = getattr(config, "SOL_USD_PRICE", 0.0)
        if isinstance(raw, bool):
            return 0.0
        px = float(raw or 0.0)
        return px if math.isfinite(px) and px >= 0.0 else 0.0
    except Exception:  # noqa: BLE001 — a bad config must not crash money math
        return 0.0


def _live_enabled() -> bool:
    return bool(getattr(config, "SOL_PRICE_LIVE_ENABLED", False))


def _cache_ttl() -> float:
    try:
        return max(
            0.0,
            float(getattr(config, "SOL_PRICE_CACHE_TTL_SECONDS", 300.0) or 0.0),
        )
    except Exception:  # noqa: BLE001
        return 300.0


def _fetch_live() -> Optional[float]:
    """Ask the existing oracle for WSOL. Returns None on ANY failure."""
    try:
        from skills.memecoins.tools import fetch_token_price

        res = fetch_token_price(WSOL_MINT)
        raw_px = (res or {}).get("price_usd")
        if isinstance(raw_px, bool):
            return None
        px = float(raw_px or 0.0)
        if math.isfinite(px) and _MIN_USD <= px <= _MAX_USD:
            return px
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return None


def get_sol_usd_price(force_refresh: bool = False) -> Dict[str, Any]:
    """Resolve the SOL/USD price used for money math.

    Returns a dict (never raises)::

        {"price": float, "source": str, "fetched_at": float, "live": bool}

    ``source`` is one of ``config`` | ``live`` | ``cache`` | ``stale_cache``.
    """
    now = time.time()
    configured = _configured_price()

    # Fail-closed default: live pricing off -> operator value, untouched.
    if not _live_enabled():
        return {
            "price": configured,
            "source": "config",
            "fetched_at": now,
            "live": False,
        }

    cached_price = float(_cache.get("price") or 0.0)
    cached_at = float(_cache.get("fetched_at") or 0.0)
    if (
        not force_refresh
        and cached_price > 0.0
        and (now - cached_at) < _cache_ttl()
    ):
        return {
            "price": cached_price,
            "source": "cache",
            "fetched_at": cached_at,
            "live": True,
        }

    live_price = _fetch_live()
    if live_price is not None:
        _cache["price"] = live_price
        _cache["source"] = "live"
        _cache["fetched_at"] = now
        return {
            "price": live_price,
            "source": "live",
            "fetched_at": now,
            "live": True,
        }

    # A previously-observed REAL price still beats an aging hardcoded default.
    if cached_price > 0.0:
        return {
            "price": cached_price,
            "source": "stale_cache",
            "fetched_at": cached_at,
            "live": True,
        }

    return {
        "price": configured,
        "source": "config",
        "fetched_at": now,
        "live": False,
    }


def get_sol_usd_price_value(force_refresh: bool = False) -> float:
    """Float convenience wrapper for the terse money call sites."""
    return float(get_sol_usd_price(force_refresh=force_refresh).get("price") or 0.0)


def reset_cache() -> None:
    """Clear the process-local cache (tests / explicit refresh)."""
    _cache.update({"price": 0.0, "source": "", "fetched_at": 0.0})
    _spend_cache.update({"price": 0.0, "source": "", "fetched_at": 0.0})


# ── Spend-authorization quote (strict) ───────────────────────────────────────
#
# get_sol_usd_price() above is for survival/runway math: it degrades to a stale
# cache or the configured default and never fails. That is NOT acceptable when
# the price decides whether money may leave the wallet (spend caps, multisig
# threshold): a stale or invented price would misstate the value being spent.
# The quote below is the only one spend authorization may use. It accepts ONLY
# a fresh Jupiter answer (the aggregated price this codebase already trades
# through); the DexScreener fallback is refused because it reads pairs[0], an
# arbitrary and possibly thin pool. No valid quote -> None -> the spend blocks.

#: Oracle sources a spend may be valued with.
SPEND_PRICE_SOURCES = frozenset({"jupiter"})
_FUTURE_SKEW_SECONDS = 5.0
_spend_cache: Dict[str, Any] = {"price": 0.0, "source": "", "fetched_at": 0.0}


def spend_price_max_age() -> float:
    """Seconds a quote stays valid for spend authorization (default 60)."""
    try:
        return max(0.0, float(getattr(config, "SPEND_PRICE_MAX_AGE_SECONDS", 60.0)))
    except Exception:  # noqa: BLE001 - a bad config means "no valid quote"
        return 0.0


def validate_spend_quote(quote: Any, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """The quote, normalized, when it may value a spend; otherwise None."""
    now = time.time() if now is None else now
    if not isinstance(quote, dict):
        return None
    try:
        price = quote.get("price_usd", quote.get("price"))
        if isinstance(price, bool) or not isinstance(price, (int, float)):
            return None
        price = float(price)
        fetched_at = float(quote.get("fetched_at"))
    except (TypeError, ValueError):
        return None
    if quote.get("source") not in SPEND_PRICE_SOURCES:
        return None
    if not (_MIN_USD <= price <= _MAX_USD):  # also rejects NaN
        return None
    if fetched_at > now + _FUTURE_SKEW_SECONDS or now - fetched_at > spend_price_max_age():
        return None
    return {"price": price, "source": quote["source"], "fetched_at": fetched_at}


def get_sol_spend_quote(now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """A fresh, validated SOL/USD quote for spend authorization, or None.

    Never falls back to the configured price or to an expired cache. With
    live pricing disabled there is no valid quote at all (SOL spends block)."""
    now = time.time() if now is None else now
    if not _live_enabled():
        return None
    cached = validate_spend_quote(dict(_spend_cache), now)
    if cached is not None:
        return cached
    try:
        from skills.memecoins.tools import fetch_token_price

        res = fetch_token_price(WSOL_MINT)
    except Exception as _e:  # noqa: BLE001 - unreachable oracle == no quote
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        return None
    if not isinstance(res, dict) or res.get("mint") != WSOL_MINT:
        return None
    quote = validate_spend_quote(res, now)
    if quote is not None:
        _spend_cache.update(quote)
    return quote


def get_sol_spend_price(now: Optional[float] = None) -> float:
    """Float view of get_sol_spend_quote: 0.0 when no valid quote exists
    (callers already treat a non-positive price as "unknown, fail-closed")."""
    quote = get_sol_spend_quote(now)
    return float(quote["price"]) if quote else 0.0


# Alias: kept for backwards-compat with call sites that import get_sol_price
def get_sol_price(force_refresh: bool = False) -> float:
    """Alias for get_sol_usd_price_value — returns the SOL/USD price as float."""
    return get_sol_usd_price_value(force_refresh=force_refresh)


__all__ = [
    "WSOL_MINT",
    "SPEND_PRICE_SOURCES",
    "get_sol_price",
    "get_sol_spend_price",
    "get_sol_spend_quote",
    "validate_spend_quote",
    "get_sol_usd_price",
    "get_sol_usd_price_value",
    "reset_cache",
]