"""
skills/finance/liquidity_farmer.py
====================================
Phase 42 — Passive Yield: Meteora DLMM Liquidity Farming Scanner.

Scans the Meteora DLMM pool list via their public Data API and identifies
the best liquidity provision opportunities for idle USDC/SOL capital.

PHILOSOPHY:
  The arbitrage scanner hunts active profits (MEV). This scanner hunts
  *passive* profits: lending the agent's idle capital to Solana DEX liquidity
  pools in exchange for a share of trading fees.

  Meteora's DLMM (Dynamic Liquidity Market Maker) pools are superior to
  standard AMMs because:
  1. Capital is concentrated near the current price -> higher fee yield.
  2. Fees are earned only in the active price range -> less impermanent loss
     on stable pairs.
  3. Positions are represented as on-chain NFTs (not LP tokens), so the
     agent fully controls when to exit.

STRATEGY:
  The scanner:
  1. Pulls the live Meteora pool list (including APR, TVL, fee rate).
  2. Filters for SAFE pools: stablecoin pairs (USDC-USDT, USDC-USDS etc.)
     or major-token pairs (SOL-USDC, SOL-USDT).
  3. Ranks by fee_apr descending, picks the top candidate.
  4. Returns a structured `LPOpportunity` for the executor to act on.

FAIL-CLOSED CONTRACT:
  * Any API error -> returns no_opportunity, capital 100% preserved.
  * This scanner never signs and never broadcasts anything itself: a deposit is
    DELEGATED to the finance adapter's execute_lp_deposit, which is currently
    FAIL-CLOSED (its TS sidecar is a mock — see finance/solana_adapter.py), so
    `executed` stays False until a signer-based flow exists.
  * A receipt only counts as a real execution when it carries a plausible
    on-chain signature; a mock/absent signature is REJECTED, so a fabricated
    deposit can never feed the survival/runway math.
  * Minimum pool TVL guard: pools below MIN_TVL_USD are ignored (illiquid).
  * Minimum APR guard: pools below MIN_APR_PCT are ignored (not worth risk).
"""
from __future__ import annotations

import json
import logging
import math
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from config import config

log = logging.getLogger(__name__)

# ── API ─────────────────────────────────────────────────────────────────────
METEORA_POOL_LIST_API = "https://dlmm.datapi.meteora.ag/pools"

# ── Safety guards ────────────────────────────────────────────────────────────
MIN_TVL_USD = 50_000        # Minimum pool TVL in USD. Below this = too thin.
MIN_APR_PCT = 3.0           # Minimum annualised fee APR (%). Below = not worth.
MAX_RESULTS = 5             # Return top N opportunities.

# ── Approved token sets ──────────────────────────────────────────────────────
# Only enter pools where BOTH tokens are in one of these approved sets.
STABLE_MINTS = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
    "USDSwr9ApdHk5bvJKMjzff41FfuX8bSxdKcR81vTwcA",  # USDS
}
MAJOR_MINTS = {
    "So11111111111111111111111111111111111111112",    # SOL (native)
    "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs",  # ETH (wormhole)
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
}
SAFE_PAIRS = [
    (STABLE_MINTS, STABLE_MINTS),  # stablecoin-stablecoin
    (MAJOR_MINTS, STABLE_MINTS),   # major-stable
    (STABLE_MINTS, MAJOR_MINTS),   # stable-major
]


@dataclass
class LPOpportunity:
    """A vetted liquidity provision opportunity."""
    pool_address: str
    pool_name: str
    token_x_mint: str
    token_y_mint: str
    fee_rate_bps: int
    fee_apr: float            # annualised (%)
    tvl_usd: float
    volume_24h_usd: float
    recommended_usdc: float   # how much USDC to deposit
    source: str = "meteora_dlmm"


class LiquidityFarmerError(Exception):
    pass


#: base58 alphabet (Bitcoin/Solana) — used to sanity-check a returned signature.
_B58_ALPHABET = frozenset(
    "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
)


def _is_plausible_signature(sig: str) -> bool:
    """True only for a plausible base58 on-chain signature (fail-closed).

    A Solana signature is 64 bytes -> 87-88 base58 characters. A placeholder
    ("mock_signature_12345"), a marker ("jito_bundle_..." is handled by its own
    path) or an empty value must never be read as "deposited".
    """
    if not sig or "mock" in sig.lower():
        return False
    if not 64 <= len(sig) <= 100:
        return False
    return all(c in _B58_ALPHABET for c in sig)


def _fetch_pools(timeout: float = 15.0) -> List[Dict[str, Any]]:
    """Fetch raw pool list from Meteora Data API."""
    req = urllib.request.Request(
        METEORA_POOL_LIST_API,
        headers={"Accept": "application/json", "User-Agent": "Conway-Agent/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read(16 * 1024 * 1024).decode("utf-8"))
            # API returns {total, pages, current_page, page_size, data: [...]}
            if isinstance(data, list):
                return data
            return data.get("data", data.get("pools", []))
    except urllib.error.URLError as exc:
        raise LiquidityFarmerError(f"Meteora API unreachable: {exc}") from exc
    except Exception as exc:
        raise LiquidityFarmerError(f"Meteora API parse error: {exc}") from exc


def _is_safe_pair(token_x: str, token_y: str) -> bool:
    """Returns True if both tokens are in an approved pairing."""
    for set_x, set_y in SAFE_PAIRS:
        if token_x in set_x and token_y in set_y:
            return True
    return False


def _pool_apr(pool: Dict[str, Any]) -> float:
    """Extract annualised fee APR% from the Meteora pool object.

    UNITS (verified against the live Data API on 2026-09-19, 25 pools):
    `fee_tvl_ratio["24h"]`, the `apr` field and `fees["24h"]/tvl*100` are the
    SAME number, byte-for-byte — a DAILY fee/TVL ratio expressed in PERCENT
    (0.37043 => 0.37043% of TVL per day). It is NOT annualised and it is not a
    fraction. The API's own `apy` is the compounded annual figure and satisfies
    `apy = (1 + apr/100)**365 - 1` exactly (0.00597% daily -> 2.20% apy).

    Correct simple annualisation is therefore `ratio_24h * 365`
    (0.37043% daily -> 135.2% APR).

    Forensic 2026-09-19: this function multiplied by `* 365 * 100`, reporting
    13,520% APR for that same pool — a 100x overstatement that made the
    `min_apr` filter meaningless and inflated every LP notification the agent
    published. The fallback had the same defect (`apr * 100` = 37% instead of
    `apr * 365` = 135%).
    """
    # Best: compute from the 24h fee/TVL ratio (already in percent/day)
    fee_tvl = pool.get("fee_tvl_ratio", {})
    if isinstance(fee_tvl, dict):
        ratio_24h = fee_tvl.get("24h")
        if ratio_24h is not None and not isinstance(ratio_24h, bool):
            try:
                apr = float(ratio_24h) * 365
                if math.isfinite(apr) and apr >= 0.0:
                    return apr
            except (TypeError, ValueError):
                pass
    # Fallback: apr field — same units (percent/day, NOT a fraction)
    val = pool.get("apr")
    if val is not None and not isinstance(val, bool):
        try:
            apr = float(val) * 365
            if math.isfinite(apr) and apr >= 0.0:
                return apr
        except (TypeError, ValueError):
            pass
    return 0.0


def _pool_tvl(pool: Dict[str, Any]) -> float:
    """Extract TVL in USD."""
    val = pool.get("tvl")
    if val is not None:
        try:
            return float(val)
        except (TypeError, ValueError):
            pass
    return 0.0


def _pool_volume(pool: Dict[str, Any]) -> float:
    """Extract 24h volume in USD."""
    vol = pool.get("volume")
    if isinstance(vol, dict):
        try:
            return float(vol.get("24h", 0) or 0)
        except (TypeError, ValueError):
            pass
    if isinstance(vol, (int, float)):
        return float(vol)
    return 0.0


def scan_lp_opportunities(
    usdc_available: float = 0.0,
    min_tvl: float = MIN_TVL_USD,
    min_apr: float = MIN_APR_PCT,
    max_results: int = MAX_RESULTS,
    pool_fn=None,   # injection seam for tests
    adapter=None,
    agent_id: str = "conway-01"
) -> Dict[str, Any]:
    """
    Main entry point. Returns a structured result dict.

    Result shape:
      {
        "status": "opportunity" | "no_opportunity",
        "top_pool": LPOpportunity | None,
        "candidates": [LPOpportunity, ...],
        "usdc_available": float,
        "executed": bool,
        "reason": str,
      }

    `executed` is ALWAYS present (False on every fail-closed path) so callers
    never have to guess whether capital moved; a fetch failure is reported as
    `no_opportunity` with the error in `reason` — exactly what this module's
    FAIL-CLOSED contract promises ("Any API error -> returns no_opportunity,
    capital 100% preserved"). It used to return the undocumented status
    "error" without an `executed` key, which crashed the test contract and any
    caller doing `out["executed"]`.
    """
    def _no_opp(reason: str) -> Dict[str, Any]:
        log.info(f"[LP-FARM] No opportunity: {reason}")
        return {
            "status": "no_opportunity",
            "top_pool": None,
            "candidates": [],
            "usdc_available": usdc_available,
            "executed": False,
            "receipt": None,
            "reason": reason,
        }

    # 1. Fetch pools
    try:
        raw_pools = pool_fn() if pool_fn else _fetch_pools()
    except LiquidityFarmerError as exc:
        log.error(f"[LP-FARM] Fetch failed: {exc}")
        return _no_opp(f"Meteora pool list unavailable: {exc}")

    if not raw_pools:
        return _no_opp("Meteora returned empty pool list")

    log.info(f"[LP-FARM] Fetched {len(raw_pools)} pools from Meteora")

    # 2. Filter & score
    candidates: List[LPOpportunity] = []

    for pool in raw_pools:
        # Extract mints — Meteora nests tokens under token_x / token_y objects
        token_x_obj = pool.get("token_x") or {}
        token_y_obj = pool.get("token_y") or {}
        token_x = (
            token_x_obj.get("address")
            or pool.get("token_x_mint")
            or pool.get("tokenXMint")
            or ""
        )
        token_y = (
            token_y_obj.get("address")
            or pool.get("token_y_mint")
            or pool.get("tokenYMint")
            or ""
        )
        if not token_x or not token_y:
            continue

        if pool.get("is_blacklisted"):
            continue

        if not _is_safe_pair(token_x, token_y):
            continue

        tvl = _pool_tvl(pool)
        if tvl < min_tvl:
            continue

        apr = _pool_apr(pool)
        if apr < min_apr:
            continue

        fee_config = pool.get("pool_config") or {}
        fee_bps = int(round((fee_config.get("base_fee_pct") or 0) * 100))  # pct -> bps
        vol_24h = _pool_volume(pool)
        pool_name = pool.get("name") or f"{token_x_obj.get('symbol','?')}-{token_y_obj.get('symbol','?')}"

        # Recommend depositing max 50% of idle USDC, capped at $2
        recommended = min(usdc_available * 0.50, 2.0)

        candidates.append(LPOpportunity(
            pool_address=pool.get("address") or pool.get("pubkey") or pool.get("id") or "",
            pool_name=pool_name,
            token_x_mint=token_x,
            token_y_mint=token_y,
            fee_rate_bps=fee_bps,
            fee_apr=round(apr, 2),
            tvl_usd=round(tvl, 2),
            volume_24h_usd=round(vol_24h, 2),
            recommended_usdc=round(recommended, 4),
        ))

    if not candidates:
        return _no_opp(f"No safe pool passed TVL≥${min_tvl:,.0f} and APR≥{min_apr}% filters")

    # 3. Rank by APR descending
    candidates.sort(key=lambda p: p.fee_apr, reverse=True)
    top_pool = candidates[0]

    log.info(
        f"[LP-FARM] Best pool: {top_pool.pool_name} | "
        f"APR={top_pool.fee_apr}% | TVL=${top_pool.tvl_usd:,.0f} | "
        f"FeeRate={top_pool.fee_rate_bps}bps"
    )

    # 4. Optional Execution
    executed = False
    receipt = None
    if adapter and hasattr(adapter, "execute_lp_deposit"):
        amount_atomic = int(top_pool.recommended_usdc * (10**6))  # USDC has 6 decimals
        if amount_atomic > 0:
            try:
                receipt = adapter.execute_lp_deposit(
                    top_pool.pool_address, amount_atomic, agent_id=agent_id
                )
                sig = str((receipt or {}).get("signature") or "")
                if _is_plausible_signature(sig):
                    executed = True
                    log.info("[LP-FARM] Execution successful. Tx: %s", sig)
                else:
                    # Refuse the bootleg success: a receipt without a real
                    # signature means NOTHING hit the chain.
                    log.error(
                        "[LP-FARM] Adapter returned no real on-chain signature "
                        "(%r) — treating the deposit as NOT executed",
                        sig[:32],
                    )
            except Exception as e:
                log.error("[LP-FARM] Execution failed: %s", e)

    return {
        "status": "opportunity",
        "top_pool": top_pool,
        "candidates": candidates[:max_results],
        "usdc_available": usdc_available,
        "executed": executed,
        "receipt": receipt,
        "reason": (
            f"Best: {top_pool.pool_name} — {top_pool.fee_apr}% APR "
            f"(TVL ${top_pool.tvl_usd:,.0f})"
        ),
    }
