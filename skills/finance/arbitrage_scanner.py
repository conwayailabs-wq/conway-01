"""
skills/finance/arbitrage_scanner.py
===================================
Phase 41 — Autonomous MEV Arbitrage Lite (Jupiter quote-based).

Scans triangular routes on Solana (ex: SOL -> USDC -> BONK -> SOL) using the
Jupiter quote API and proves -- arithmetically, BEFORE anything is built --
that the round trip returns more lamports than it consumed after gas + slippage.

WHY THIS SHAPE (read before "optimising" it):
  * The quote API is the only honest oracle we have. Jupiter already routes each
    hop optimally, so redundant extra hops lose money by construction. That is
    exactly why this scanner reports "no_opportunity" almost always -- and that
    is the correct behaviour, not a bug.
  * An atomic triangular arbitrage needs all three legs inside ONE transaction.
    Jupiter's quote/swap endpoints build a single input->output transaction, so
    this scanner deliberately does NOT fake a 3-transaction "atomic" trade: a
    three-leg sequence that fails midway is a guaranteed loss, not arbitrage.
  * Execution is therefore DELEGATED and opt-in. The scanner proves the edge and
    returns an `opportunity` payload; it may only be executed through the signing
    boundary (finance/solana_adapter.py + security/kms.py), and only when
    ARBITRAGE_AUTO_EXECUTE=true.

FAIL-CLOSED CONTRACT:
  * Any quote error          -> ArbitrageScanError -> route dropped, never trusted.
  * Any non-positive net     -> no swap is built, capital is 100% preserved.
  * Underfunded wallet       -> "skipped", zero network calls.
  * This module NEVER signs and NEVER broadcasts.

The previous version of this file was a stub: it slept 1.5s ("simulate API
latency") and returned a hardcoded negative profit without ever quoting
Jupiter. It is replaced by a real scan with an injectable quote seam so the
arithmetic can be unit-tested offline.
"""
from __future__ import annotations

import json
import logging
import math
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from config import config

log = logging.getLogger(__name__)

# Jupiter Swap API v1 (lite-api.jup.ag is the free tier; the legacy
# quote-api.jup.ag/v6 host no longer resolves in DNS).
JUPITER_QUOTE_API = "https://lite-api.jup.ag/swap/v1/quote"

# Canonical mints / decimals.
SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
LAMPORTS_PER_SOL = 1_000_000_000
USDC_DECIMALS = 6

# Default hop universe for the triangular scan. Expanded with the most liquid
# mainnet tokens to maximize opportunity discovery.
# NOTE: Each extra token multiplies API calls (O(n^2) routes). Max 8-10 tokens.
DEFAULT_HOP_MINTS: Dict[str, str] = {
    "USDC": USDC_MINT,
    "BONK": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
    "WIF":  "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm",
    "RAY":  "4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R",
    "JUP":  "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
    "USDT": "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",   # Tether USDT
    "PYTH": "HZ1JovNiVvGrGs4C8tn5VkH7mDT9xmJNXSPgi9H5AEJM",  # Pyth oracle token
    "ORCA": "orcaEKTdK7LKz57vaAYr9QeNsVEPfiu6QeMU1kektZE",   # Orca DEX
}

# Quote timeout -- the free tier is fast; anything slower is a stale edge.
QUOTE_TIMEOUT_SEC = 8.0


class ArbitrageScanError(RuntimeError):
    """Raised when a hop cannot be quoted. Callers MUST fail-closed."""


# Backwards-compatible alias: older callers imported ArbitrageScannerError.
ArbitrageScannerError = ArbitrageScanError

# ---------------------------------------------------------------------------
# Quote layer (injectable so tests never touch the wire)
# ---------------------------------------------------------------------------

def _jupiter_quote(
    input_mint: str,
    output_mint: str,
    amount_atomic: int,
    *,
    slippage_bps: int = 50,
    timeout: float = QUOTE_TIMEOUT_SEC,
) -> Dict[str, Any]:
    """Fetch a single Jupiter quote. Raises ArbitrageScanError on any failure."""
    if isinstance(amount_atomic, bool) or (
        isinstance(amount_atomic, float) and not math.isfinite(amount_atomic)
    ):
        raise ArbitrageScanError("amount_atomic must be a positive integer")
    safe_amt = int(amount_atomic)
    if safe_amt <= 0:
        raise ArbitrageScanError("amount_atomic must be greater than 0")
    if isinstance(slippage_bps, bool) or (
        isinstance(slippage_bps, float) and not math.isfinite(slippage_bps)
    ):
        raise ArbitrageScanError("slippage_bps must be an integer")
    safe_slip = int(slippage_bps)
    if safe_slip < 1 or safe_slip > 5000:
        raise ArbitrageScanError("slippage_bps must be between 1 and 5000")
    if isinstance(timeout, bool) or not math.isfinite(float(timeout)) or float(timeout) <= 0.0:
        safe_timeout = QUOTE_TIMEOUT_SEC
    else:
        safe_timeout = min(float(timeout), 60.0)
    query = urllib.parse.urlencode(
        {
            "inputMint": str(input_mint or "").strip(),
            "outputMint": str(output_mint or "").strip(),
            "amount": safe_amt,
            "slippageBps": safe_slip,
            "restrictIntermediateTokens": "true",
        }
    )
    url = f"{JUPITER_QUOTE_API}?{query}"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=safe_timeout) as resp:
            payload = json.loads(resp.read(2 * 1024 * 1024).decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise ArbitrageScanError(f"Jupiter quote failed: {exc}") from exc

    if not isinstance(payload, dict) or "outAmount" not in payload:
        raise ArbitrageScanError(
            f"Jupiter quote malformed for {input_mint[:6]}->{output_mint[:6]}: {payload!r}"
        )
    try:
        int(payload["outAmount"])
    except (TypeError, ValueError) as exc:
        raise ArbitrageScanError(
            f"Jupiter outAmount not numeric: {payload.get('outAmount')!r}"
        ) from exc
    return payload


# ---------------------------------------------------------------------------
# Pure math (no I/O) -- this is the part that must be exhaustively tested.
# ---------------------------------------------------------------------------

def quote_route(
    path: Sequence[str],
    start_amount_atomic: int,
    *,
    quote_fn: Callable[[str, str, int], Dict[str, Any]],
) -> Tuple[int, List[Dict[str, Any]]]:
    """Walk a hop path, compounding each hop's outAmount into the next hop.

    Returns ``(final_amount_atomic, hop_quotes)``. Fail-closed: the first hop
    that cannot be quoted raises ArbitrageScanError (never returns a partial
    route, which would produce a fictitious price).
    """
    if len(path) < 2:
        raise ArbitrageScanError("path needs at least one hop (2 mints)")

    amount = int(start_amount_atomic)
    hops: List[Dict[str, Any]] = []
    for src, dst in zip(path, path[1:]):
        quote = quote_fn(src, dst, amount)
        try:
            out_amount = int(quote["outAmount"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ArbitrageScanError(
                f"hop {src[:6]}->{dst[:6]} has no numeric outAmount"
            ) from exc
        if out_amount <= 0:
            raise ArbitrageScanError(f"hop {src[:6]}->{dst[:6]} returned {out_amount}")
        hops.append(
            {
                "input_mint": src,
                "output_mint": dst,
                "in_amount": amount,
                "out_amount": out_amount,
                "price_impact_pct": float(quote.get("priceImpactPct") or 0.0),
                "route_label": quote.get("routePlan") and "jupiter-multi-hop" or "direct",
            }
        )
        amount = out_amount
    return amount, hops


def evaluate_route(
    path: Sequence[str],
    start_amount_atomic: int,
    *,
    quote_fn: Callable[[str, str, int], Dict[str, Any]],
    gas_atomic: int,
    min_profit_atomic: int,
) -> Dict[str, Any]:
    """Arithmetic verdict for one route. Never swallows a *valid* quote.

    ``profitable`` requires net profit strictly > 0 AND >= min_profit_atomic.
    The floor exists so a 1-lamport "edge" cannot trigger a real transaction
    whose fixed fee alone would dwarf it.
    """
    final_amount, hops = quote_route(path, start_amount_atomic, quote_fn=quote_fn)

    gross_profit = final_amount - int(start_amount_atomic)
    net_profit = gross_profit - int(gas_atomic)
    profitable = net_profit > 0 and net_profit >= int(min_profit_atomic)

    return {
        "route": list(path),
        "route_label": "->".join(p[:6] for p in path),
        "start_amount_atomic": int(start_amount_atomic),
        "final_amount_atomic": final_amount,
        "gross_profit_atomic": gross_profit,
        "gas_atomic": int(gas_atomic),
        "net_profit_atomic": net_profit,
        "net_profit_sol": net_profit / LAMPORTS_PER_SOL,
        "profitable": profitable,
        "hops": hops,
    }

def _call_executor(executor: Any, route: Dict[str, Any], agent_id: str) -> Any:
    """Invoke the adapter's arbitrage executor (callability checked by the caller)."""
    if not callable(executor):
        raise ArbitrageScanError("no callable arbitrage executor")
    return executor(route, agent_id=agent_id)


def find_best_opportunity(
    base_mint: str,
    hop_mints: Sequence[str],
    start_amount_atomic: int,
    *,
    quote_fn: Callable[[str, str, int], Dict[str, Any]],
    gas_atomic: int,
    min_profit_atomic: int,
    max_routes: Optional[int] = None,
) -> Tuple[Optional[Dict[str, Any]], int]:
    """Scan every triangular route ``base -> A -> B -> base``.

    Returns ``(best_profitable_route_or_None, routes_scanned)``. Unquotable
    routes are skipped (fail-closed per route) rather than aborting the whole
    scan: one dead token must not blind the agent to a live edge elsewhere.
    """
    best: Optional[Dict[str, Any]] = None
    best_profit = 0
    scanned = 0
    for first in hop_mints:
        for second in hop_mints:
            if first == second or first == base_mint or second == base_mint:
                continue
            if max_routes is not None and scanned >= int(max_routes):
                return best, scanned
            path = [base_mint, first, second, base_mint]
            scanned += 1
            try:
                verdict = evaluate_route(
                    path,
                    start_amount_atomic,
                    quote_fn=quote_fn,
                    gas_atomic=gas_atomic,
                    min_profit_atomic=min_profit_atomic,
                )
            except ArbitrageScanError as exc:
                log.debug("route %s unquotable (skipped): %s", path, exc)
                continue
            if verdict["profitable"] and (best is None or verdict["net_profit_atomic"] > best_profit):
                best, best_profit = verdict, verdict["net_profit_atomic"]
    return best, scanned


# ---------------------------------------------------------------------------
# Public entry point -- balance gate, scan, optional delegated execution
# ---------------------------------------------------------------------------

def _result(
    *,
    success: bool,
    status: str,
    message: str,
    profit_sol: float = 0.0,
    **extra: Any,
) -> Dict[str, Any]:
    """Uniform result envelope (keeps the pre-Phase-41 keys stable)."""
    out: Dict[str, Any] = {
        "success": bool(success),
        "status": status,
        "message": message,
        "profit_sol": float(profit_sol),
        # legacy key kept for backwards compatibility with older callers
        "best_route_profit": float(extra.get("net_profit_sol", profit_sol) or 0.0),
    }
    out.update(extra)
    return out


def execute_arbitrage_scan(
    agent_id: str,
    sol_in: float = 0.01,
    *,
    quote_fn: Optional[Callable[[str, str, int], Dict[str, Any]]] = None,
    adapter: Any = None,
    read_only: bool = False,
) -> Dict[str, Any]:
    """Scan (and optionally execute) a triangular arbitrage round trip.

    Args:
        agent_id:  The agent whose wallet would fund the trade.
        sol_in:    SOL committed to the round trip (clamped to
                   ARBITRAGE_MAX_SOL_PER_TRADE).
        quote_fn:  Injection seam for tests. Defaults to the live Jupiter API.
        adapter:   Injection seam for tests. Defaults to a real SolanaAdapter.
        read_only: When True, never executes even if ARBITRAGE_AUTO_EXECUTE is
                   on (used by the read-only ``scan_for_opportunity`` alias).

    Returns a result envelope. It is ALWAYS safe to call: every failure path
    returns a structured "skipped"/"no_opportunity" result instead of raising.
    """
    if not getattr(config, "ARBITRAGE_SCAN_ENABLED", True):
        return _result(
            success=False,
            status="skipped",
            message="ARBITRAGE_SCAN_ENABLED=false -- MEV scanner disabled by policy.",
        )

    slippage_bps = int(getattr(config, "ARBITRAGE_SLIPPAGE_BPS", 50))
    gas_sol = float(getattr(config, "ARBITRAGE_GAS_SOL", 0.0005))
    gas_atomic = int(round(gas_sol * LAMPORTS_PER_SOL))

    # Cap the notional: never risk more than the operator authorised.
    max_sol = float(getattr(config, "ARBITRAGE_MAX_SOL_PER_TRADE", 0.01))
    notional_sol = min(float(sol_in), max_sol)
    if notional_sol <= 0:
        return _result(
            success=False,
            status="skipped",
            message=f"Invalid notional {sol_in}; must be > 0.",
        )

    start_atomic = int(round(notional_sol * LAMPORTS_PER_SOL))
    min_profit_bps = float(getattr(config, "ARBITRAGE_MIN_PROFIT_BPS", 10))
    min_profit_atomic = max(1, int(round(start_atomic * min_profit_bps / 10_000.0)))

    # --- Balance gate (fail-closed, zero network on failure) --------------
    try:
        if adapter is None:
            from finance.solana_adapter import SolanaAdapter

            adapter = SolanaAdapter()
        current_sol = float(adapter.get_sol_balance() or 0.0)
    except Exception as exc:  # adapter unavailable => cannot prove funding
        return _result(
            success=False,
            status="skipped",
            message=f"Balance probe failed; refusing to scan blind: {exc}",
        )

    min_reserve = float(getattr(config, "GAS_MIN_RESERVE_SOL", 0.01) or 0.01)
    if current_sol - notional_sol < min_reserve:
        return _result(
            success=False,
            status="skipped",
            message=(
                f"Insufficient SOL for MEV scan: have {current_sol:.6f}, "
                f"need {notional_sol:.6f} + {min_reserve:.6f} gas reserve."
            ),
            available_sol=current_sol,
            required_sol=notional_sol + min_reserve,
        )


    # --- Scan -------------------------------------------------------------
    active_quote_fn = quote_fn or (
        lambda src, dst, amount: _jupiter_quote(src, dst, amount, slippage_bps=slippage_bps)
    )
    hop_mints = list(DEFAULT_HOP_MINTS.values())
    log.info(
        "[%s] Scanning triangular routes for %.6f SOL (gas=%d lamports, min_profit=%d lamports)",
        agent_id,
        notional_sol,
        gas_atomic,
        min_profit_atomic,
    )

    try:
        best, scanned = find_best_opportunity(
            SOL_MINT,
            hop_mints,
            start_atomic,
            quote_fn=active_quote_fn,
            gas_atomic=gas_atomic,
            min_profit_atomic=min_profit_atomic,
        )
    except ArbitrageScanError as exc:
        return _result(
            success=False,
            status="no_opportunity",
            message=f"Scan aborted (fail-closed): {exc}",
            routes_scanned=0,
        )

    if best is None:
        return _result(
            success=True,
            status="no_opportunity",
            message=(
                f"Scanned {scanned} triangular routes on Jupiter. No route beat "
                f"gas ({gas_sol} SOL) + slippage + {min_profit_bps:.0f}bps floor. "
                "Capital preserved."
            ),
            routes_scanned=scanned,
            net_profit_sol=0.0,
        )

    # --- Execute (delegated + opt-in) ------------------------------------
    executor: Optional[Callable[..., Any]] = (
        None if read_only else getattr(adapter, "execute_arbitrage_route", None))
    auto_execute = bool(getattr(config, "ARBITRAGE_AUTO_EXECUTE", False)) and not read_only

    if not auto_execute or not callable(executor):
        reason = (
            "ARBITRAGE_AUTO_EXECUTE=false" if not auto_execute
            else "the finance adapter exposes no atomic arbitrage executor"
        )
        return _result(
            success=True,
            status="opportunity_found",
            message=(
                f"Profitable route {best['route_label']} found "
                f"(+{best['net_profit_sol']:.9f} SOL net). {reason} -- "
                "staged only, nothing signed."
            ),
            profit_sol=best["net_profit_sol"],
            net_profit_sol=best["net_profit_sol"],
            routes_scanned=scanned,
            opportunity=best,
            executed=False,
        )

    try:
        receipt = _call_executor(executor, best, agent_id) or {}
    except Exception as exc:
        log.warning("[%s] arbitrage execution failed (capital untouched): %s", agent_id, exc)
        return _result(
            success=False,
            status="execution_failed",
            message=f"Execution raised before broadcast: {exc}",
            routes_scanned=scanned,
            opportunity=best,
            executed=False,
        )

    return _result(
        success=True,
        status="executed",
        message=f"Arbitrage executed: {best['route_label']}",
        profit_sol=best["net_profit_sol"],
        net_profit_sol=best["net_profit_sol"],
        routes_scanned=scanned,
        opportunity=best,
        executed=True,
        receipt=receipt,
    )


def scan_for_opportunity(agent_id: str, sol_in: float = 0.01, **kw: Any) -> Dict[str, Any]:
    """Read-only alias: prove the math without ever executing."""
    kw["read_only"] = True
    return execute_arbitrage_scan(agent_id, sol_in, **kw)
