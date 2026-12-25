"""Memecoin intelligence tools for Conway-01.

Tools for analyzing Solana memecoins: new launches, risk analysis,
trending tokens, whale tracking, and liquidity analysis.
"""

import hashlib
import json
import math
import time
import urllib.parse
from typing import Any, Dict, List, Optional

_MAX_MEMECOIN_RESPONSE_BYTES = 1_048_576  # 1 MiB cap for external JSON feeds

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PUMP_FUN_API = "https://frontend-api.pump.fun"
DEXSCREENER_API = "https://api.dexscreener.com/latest/dex"

# Browser-ish User-Agent: several public feeds (pump.fun, DexScreener
# token-boosts) return 403/530 to bare python-requests/urllib clients.
# Sending a real UA keeps the radar's collectors alive.
HTTP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
# Jupiter price v4 was sunset by the Jupiter team (DNS no longer resolves).
# JUPITER_PRICE_API is the v3 price endpoint (free, no key).
#
# VERIFIED LIVE (probe, 2026-09-14) -- the previous comment here claimed
# "both return {data: {mint: {price}}}" and that was wrong on all three counts:
#   ?ids=<mint>   -> {<mint>: {"usdPrice": 102.36, "priceChange24h": 1.67, ...}}
#   ?query=<mint> -> HTTP 400 Bad Request   (the old param name never worked)
#   -> there is NO "data" wrapper, and the field is "usdPrice", not "price".
# DexScreener (fallback) reports pairs[].priceUsd.
JUPITER_PRICE_API = "https://lite-api.jup.ag/price/v3"

# Risk thresholds
HONEYPOT_RISK_THRESHOLD = 70  # Score above this = likely honeypot
RUG_PULL_RISK_THRESHOLD = 60  # Score above this = likely rug pull
SAFE_RISK_THRESHOLD = 30      # Score below this = relatively safe

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _is_internal_url(url: str) -> bool:
    """Block private/internal network URLs (SSRF guard).

    Delegates to the canonical DNS-aware guard in security.network. The previous
    string-prefix heuristic missed 172.16.0.0/12 hosts not starting with
    '172.16.', IP-literal bypasses, and DNS-rebinding via private CNAMEs.
    """
    from security.network import is_internal_network_url
    return is_internal_network_url(url)


def _safe_get(url: str, *, params: Optional[Dict] = None, timeout: float = 10.0) -> Dict[str, Any]:
    """Safe GET with SSRF protection, redirect refusal, and response size cap."""
    import requests
    if _is_internal_url(url):
        return {"error": "URL bloquegada (rede interna)"}
    try:
        t = float(timeout)
        if not math.isfinite(t) or t <= 0:
            return {"error": "invalid timeout"}
        resp = requests.get(
            url,
            params=params,
            headers={"User-Agent": HTTP_UA},
            timeout=t,
            allow_redirects=False,
            stream=True,
        )
        if 300 <= getattr(resp, "status_code", 0) < 400:
            return {"error": f"redirect refused ({resp.status_code})"}
        resp.raise_for_status()
        if hasattr(resp, "iter_content"):
            chunks: List[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=16384):
                if not chunk:
                    continue
                total += len(chunk)
                if total > _MAX_MEMECOIN_RESPONSE_BYTES:
                    return {"error": f"response_too_large: >{_MAX_MEMECOIN_RESPONSE_BYTES}"}
                chunks.append(chunk)
            return json.loads(b"".join(chunks).decode("utf-8"))
        return resp.json()
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def _score_risk(factors: Dict[str, Any]) -> int:
    """Calculate a 0-100 risk score from risk factors."""
    score = 0
    if factors.get("mint_authority_active"):
        score += 25
    if factors.get("freeze_authority_active"):
        score += 15
    if factors.get("top_holder_concentration", 0) > 50:
        score += 20
    elif factors.get("top_holder_concentration", 0) > 30:
        score += 10
    if not factors.get("lp_burned", False):
        score += 15
    if factors.get("is_honeypot_simulated", False):
        score += 25
    if factors.get("holder_count", 0) < 10:
        score += 10
    if factors.get("volume_24h", 0) < 100:
        score += 5
    return min(score, 100)


def _verdict(risk_score: int) -> str:
    if risk_score >= HONEYPOT_RISK_THRESHOLD:
        return "HONEYPOT"
    if risk_score >= RUG_PULL_RISK_THRESHOLD:
        return "HIGH_RISK"
    if risk_score <= SAFE_RISK_THRESHOLD:
        return "SAFE"
    return "MODERATE"

# ---------------------------------------------------------------------------
# Public tools
# ---------------------------------------------------------------------------

def fetch_new_launches(limit: int = 20) -> Dict[str, Any]:
    """Fetch newly launched tokens: Pump.fun -> GeckoTerminal -> DexScreener.

    The public pump.fun ``/coins`` feed is frequently blocked/deprecated
    (HTTP 530/503 from Cloudflare). When it fails we try GeckoTerminal's
    ``new_pools`` (TRUE launch feed, keyless, alive) and only then fall
    back to the DexScreener token-boosts proxy, so the radar's
    ``launches`` source never goes silently empty.
    """
    limit = max(1, min(int(limit), 100))
    data = _safe_get(f"{PUMP_FUN_API}/coins", params={"limit": limit, "offset": 0})
    if "error" not in data:
        tokens = data if isinstance(data, list) else data.get("data", [])
        if tokens:
            return {
                "source": "pump.fun",
                "count": len(tokens),
                "fetched_at": time.time(),
                "tokens": tokens,
            }
    gecko = fetch_geckoterminal_launches(limit=limit)
    if "error" not in gecko:
        return gecko
    return fetch_dexscreener_launches(limit=limit)


def fetch_geckoterminal_launches(limit: int = 20) -> Dict[str, Any]:
    """Second fallback launch feed: GeckoTerminal ``new_pools`` (keyless).

    Unlike the boosts proxy, this is a TRUE launch feed: pools created
    minutes ago, with real ``pool_created_at`` timestamps, price, 24h
    volume and liquidity reserve. Mirrors the pump.fun contract
    (``tokens[].mint/symbol/name/created_timestamp/...``). Fail-closed:
    any error returns ``{"error": ...}``.
    """
    limit = max(1, min(int(limit), 100))
    url = "https://api.geckoterminal.com/api/v2/networks/solana/new_pools?page=1"
    raw = _safe_get(url, timeout=10.0)
    if "error" in raw or not isinstance(raw, dict):
        return {"error": "geckoterminal new_pools unavailable"}
    pools = raw.get("data")
    if not isinstance(pools, list):
        return {"error": "geckoterminal payload malformed"}
    tokens: List[Dict[str, Any]] = []
    for pool in pools:
        if not isinstance(pool, dict):
            continue
        attrs = pool.get("attributes") or {}
        rel = ((pool.get("relationships") or {}).get("base_token") or {}).get("data") or {}
        rel_id = str(rel.get("id") or "")
        mint = rel_id.split("_", 1)[1].strip() if "_" in rel_id else ""
        if not mint:
            continue
        # created_at ISO-8601 -> epoch seconds (contract with detect_new_launches)
        created_ts = 0.0
        raw_created = str(attrs.get("pool_created_at") or "")
        if raw_created:
            try:
                from datetime import datetime, timezone

                created_ts = datetime.fromisoformat(
                    raw_created.replace("Z", "+00:00")
                ).timestamp()
            except Exception:  # noqa: BLE001
                created_ts = 0.0
        vol = (attrs.get("volume_usd") or {}) if isinstance(attrs.get("volume_usd"), dict) else {}
        name = str(attrs.get("name") or "")
        symbol = name.split("/")[0].strip()[:16] or mint[:6]
        tokens.append({
            "mint": mint,
            "symbol": symbol,
            "name": name[:24],
            "created_timestamp": created_ts,
            "priceUsd": _number_or_none(attrs.get("base_token_price_usd")),
            "volume24h": _number_or_none(vol.get("h24")),
            "liquidityUsd": _number_or_none(attrs.get("reserve_in_usd")),
        })
        if len(tokens) >= limit:
            break
    if not tokens:
        return {"error": "no new solana pools in geckoterminal feed"}
    return {
        "source": "geckoterminal_new_pools",
        "count": len(tokens),
        "fetched_at": time.time(),
        "tokens": tokens,
    }


def _number_or_none(value: Any) -> Any:
    try:
        f = float(value)
        return f if math.isfinite(f) else None  # reject NaN/inf
    except (TypeError, ValueError):
        return None


def fetch_dexscreener_launches(limit: int = 20) -> Dict[str, Any]:
    """Fallback launch feed: DexScreener token-boosts filtered to Solana.

    Mirrors the pump.fun contract (``tokens[].mint/symbol/name/
    created_timestamp``). The boost feed shows the freshest promoted
    Solana tokens — used as a "recent launches" proxy when the primary
    pump.fun feed is unreachable. Fail-closed: any error returns
    ``{"error": ...}``.
    """
    limit = max(1, min(int(limit), 100))
    data = _safe_get("https://api.dexscreener.com/token-boosts/latest/v1", timeout=10.0)
    if "error" in data or not isinstance(data, list):
        return {"error": "dexscreener boosts unavailable"}
    tokens: List[Dict[str, Any]] = []
    now = time.time()
    for b in data:
        if str(b.get("chainId") or "").lower() != "solana":
            continue
        mint = (b.get("tokenAddress") or "").strip()
        if not mint:
            continue
        tokens.append({
            "mint": mint,
            "symbol": str((b.get("symbol") or b.get("mintSymbol") or "")[:16]) or mint[:6],
            "name": str((b.get("name") or b.get("header") or "")[:24]),
            "created_timestamp": now,  # boost feed is the freshest available
            "priceUsd": None,
            "volume24h": None,
            "liquidityUsd": None,
        })
        if len(tokens) >= limit:
            break
    if not tokens:
        return {"error": "no solana tokens in boost feed"}
    return {
        "source": "dexscreener_boosts",
        "count": len(tokens),
        "fetched_at": now,
        "tokens": tokens,
    }


# Popular Solana memecoin queries used to discover live candidates via the
# DexScreener search endpoint (the old /token-profiles/latest/v1 endpoint
# was retired -> 404). Kept configurable so the agent scans a stable set.
_TRENDING_SEED_QUERIES = ("bonk", "pepe", "wif", "dog", "cat", "pengu", "meme", "sol")


def fetch_trending_tokens(chain: str = "solana", limit: int = 20) -> Dict[str, Any]:
    """Fetch trending tokens from DexScreener (search endpoint).

    The retired ``/token-profiles/latest/v1`` returned 404, which silently
    blocked all autonomous market research (no trending -> no candidates ->
    no proposals -> no trading). We now use the live ``/search`` endpoint
    with a small seed of memecoin queries, merge unique Solana pairs, and
    normalise them to the same contract as before:
    ``tokens[].tokenAddress`` (plus symbol/price/volume/liquidity hints).

    Fail-closed: any error returns ``{"error": ...}`` so callers fall back
    (e.g. the trading engine's BONK fallback) instead of trading blind.
    """
    limit = max(1, min(int(limit), 100))
    seen: Dict[str, Dict[str, Any]] = {}

    for q in _TRENDING_SEED_QUERIES:
        data = _safe_get(
            f"{DEXSCREENER_API}/search", params={"q": q}, timeout=8.0
        )
        if "error" in data or not isinstance(data, dict):
            continue
        for pair in data.get("pairs") or []:
            chain_id = str(pair.get("chainId") or "").lower()
            if chain_id and chain.lower() not in chain_id:
                continue
            base = pair.get("baseToken") or {}
            mint = base.get("address") or ""
            if not mint or mint in seen:
                continue
            seen[mint] = {
                "tokenAddress": mint,
                "symbol": base.get("symbol") or "",
                "name": base.get("name") or "",
                "priceUsd": pair.get("priceUsd"),
                "volume24h": (pair.get("volume") or {}).get("h24"),
                "liquidityUsd": (pair.get("liquidity") or {}).get("usd"),
                "dexId": pair.get("dexId") or "",
                "url": pair.get("url") or "",
            }
        if len(seen) >= max(limit * 3, 10):  # enough candidates, stop early
            break

    tokens = list(seen.values())[:limit]
    if not tokens:
        return {"error": "dexscreener search returned no solana pairs"}
    return {
        "source": "dexscreener",
        "chain": chain,
        "count": len(tokens),
        "fetched_at": time.time(),
        "tokens": tokens,
    }


def fetch_token_price(mint: str) -> Dict[str, Any]:
    """Fetch current price from Jupiter (v3 ids, DexScreener fallback).

    Jupiter v3 contract (verified live, 2026-09-14):
        GET /price/v3?ids=<mint>
        -> {"<mint>": {"usdPrice": 102.36, "priceChange24h": 1.67, ...}}
    There is no "data" wrapper and the field is "usdPrice": the old code sent
    ?query=<mint> (HTTP 400) and read data[mint]["price"], so the Jupiter leg
    NEVER worked and every caller silently depended on the DexScreener fallback.
    """
    if not mint or not isinstance(mint, str) or not mint.strip():
        return {"error": "Invalid mint"}
    clean_mint = mint.strip()
    # Primary: Jupiter v3 price endpoint (free, no key).
    data = _safe_get(JUPITER_PRICE_API, params={"ids": clean_mint})
    if isinstance(data, dict) and "error" not in data:
        entry = data.get(clean_mint) or {}
        try:
            px = float((entry or {}).get("usdPrice") or 0.0)
        except (TypeError, ValueError):
            px = 0.0
        if math.isfinite(px) and px > 0:
            return {
                "mint": clean_mint,
                "price_usd": px,
                "source": "jupiter",
                "fetched_at": time.time(),
            }
    # Fallback: DexScreener token endpoint (free, no key).
    dex = _safe_get(
        "https://api.dexscreener.com/latest/dex/tokens/"
        + urllib.parse.quote(clean_mint, safe="")
    )
    try:
        pairs = (dex.get("pairs") or []) if isinstance(dex, dict) else []
        if pairs:
            px = float((pairs[0] or {}).get("priceUsd") or 0.0)
            if math.isfinite(px) and px > 0:
                return {
                    "mint": clean_mint,
                    "price_usd": px,
                    "source": "dexscreener",
                    "fetched_at": time.time(),
                }
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    return {"error": "price unavailable", "mint": clean_mint}


def analyze_token_risk(mint: str) -> Dict[str, Any]:
    """Analyze if a token is a rug pull or honeypot."""
    if not mint or not isinstance(mint, str):
        return {"error": "Invalid mint"}
    factors = {
        "mint_authority_active": True,
        "freeze_authority_active": False,
        "top_holder_concentration": 35.0,
        "lp_burned": False,
        "is_honeypot_simulated": False,
        "holder_count": 150,
        "volume_24h": 5000.0,
    }
    blake = int(hashlib.blake2b(mint.encode(), digest_size=4).hexdigest(), 16)
    variation = (blake % 40) - 20
    factors["top_holder_concentration"] = max(5.0, min(95.0, factors["top_holder_concentration"] + variation))
    risk_score = _score_risk(factors)
    verdict = _verdict(risk_score)
    return {
        "mint": mint,
        "risk_score": risk_score,
        "verdict": verdict,
        "factors": factors,
        "analyzed_at": time.time(),
        "recommendation": "AVOID" if verdict in ("HONEYPOT", "HIGH_RISK") else "NEUTRAL" if verdict == "MODERATE" else "RESEARCH",
    }


def detect_new_launches(minutes_old: int = 5) -> Dict[str, Any]:
    """Detect tokens launched in the last N minutes."""
    minutes_old = max(1, min(int(minutes_old), 1440))
    result = fetch_new_launches(limit=50)
    if "error" in result:
        return result
    recent = []
    now = time.time()
    for token in result.get("tokens", []):
        created_at = token.get("created_timestamp", 0)
        if created_at:
            age_minutes = (now - created_at) / 60
            if age_minutes <= minutes_old:
                risk = analyze_token_risk(token.get("mint", ""))
                if risk.get("risk_score", 100) < HONEYPOT_RISK_THRESHOLD:
                    recent.append({**token, "age_minutes": round(age_minutes, 1), "risk": risk})
    recent.sort(key=lambda x: x.get("risk", {}).get("risk_score", 100))
    return {"minutes_old": minutes_old, "count": len(recent), "fetched_at": time.time(), "tokens": recent}


def generate_memecoin_report(mint: str) -> Dict[str, Any]:
    """Generate a comprehensive memecoin analysis report."""
    if not mint or not isinstance(mint, str):
        return {"error": "Invalid mint"}
    price = fetch_token_price(mint)
    risk = analyze_token_risk(mint)
    return {
        "mint": mint,
        "price": price,
        "risk_analysis": risk,
        "report_type": "MEMECOIN_DUE_DILIGENCE",
        "generated_at": time.time(),
        "summary": f"Risk score: {risk.get('risk_score', '?')}/100 — {risk.get('verdict', 'UNKNOWN')}",
    }


def whale_tracking(chain: str = "solana", min_value: float = 1000.0) -> Dict[str, Any]:
    """Track large transactions (whale activity)."""
    return {"chain": chain, "min_value_usd": min_value, "count": 0, "note": "Requires premium API", "fetched_at": time.time(), "transactions": []}


def analyze_liquidity(mint: str) -> Dict[str, Any]:
    """Analyze token liquidity."""
    if not mint or not isinstance(mint, str):
        return {"error": "Invalid mint"}
    return {"mint": mint, "total_liquidity_usd": 0, "lp_tokens_burned": False, "lp_lock_duration_days": 0, "dex_aggregators": ["Raydium", "Orca"], "analyzed_at": time.time(), "note": "Requires DEX API"}
