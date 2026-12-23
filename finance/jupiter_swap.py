"""finance/jupiter_swap.py
Jupiter V6 API integration for autonomous gas refills.
Converts USDC to SOL on-chain.
"""

import json
import math
import urllib.request
import urllib.error
import urllib.parse
import base64
from typing import Any, Dict

from config import config

_MAX_JUPITER_RESP_BYTES = 2 * 1024 * 1024  # 2 MB cap


def _safe_positive_float(val: Any, err_msg: str) -> float:
    if isinstance(val, bool) or val is None:
        raise JupiterSwapError(err_msg)
    try:
        num = float(val)
    except (TypeError, ValueError) as exc:
        raise JupiterSwapError(err_msg) from exc
    if not math.isfinite(num) or num <= 0.0:
        raise JupiterSwapError(err_msg)
    return num


def _safe_positive_int(val: Any, err_msg: str) -> int:
    if isinstance(val, bool) or val is None:
        raise JupiterSwapError(err_msg)
    try:
        if isinstance(val, float) and not math.isfinite(val):
            raise JupiterSwapError(err_msg)
        num = int(val)
    except (TypeError, ValueError, OverflowError) as exc:
        raise JupiterSwapError(err_msg) from exc
    if num <= 0:
        raise JupiterSwapError(err_msg)
    return num


def _sign_swap(signer, unsigned_tx_bytes: bytes) -> bytes:
    """Block 2: every swap goes through the single signing boundary
    (lifecycle ledger, operation metadata, operator approvals, signer policy).
    The remote signer currently has NO Jupiter decoder, so it refuses swaps
    (fail-closed) until one exists and its program is allowlisted."""
    from finance.signing import sign_for_operation

    return sign_for_operation(signer, unsigned_tx_bytes, operation_type="swap")


def _tx_signature(signed_tx_bytes: bytes) -> str:
    from solders.transaction import VersionedTransaction

    return str(VersionedTransaction.from_bytes(signed_tx_bytes).signatures[0])

async def _submit_transaction(signed_tx_bytes: bytes, signer) -> str:
    from solana.rpc.async_api import AsyncClient
    from solana.rpc.commitment import Confirmed
    from solders.transaction import VersionedTransaction
    import logging
    
    rpc_url = config.SOLANA_RPC_URL
    client = AsyncClient(rpc_url, commitment=Confirmed)
    try:
        signed_tx = VersionedTransaction.from_bytes(signed_tx_bytes)
        
        use_jito = getattr(config, "USE_JITO_BUNDLES", False)
        if use_jito:
            from finance.jito_client import (
                JitoClient,
                JitoRejectedError,
                JitoUncertainError,
            )

            jito_url = getattr(config, "JITO_ENGINE_URL", "https://mainnet.block-engine.jito.wtf")
            jito = JitoClient(engine_url=jito_url)
            # Tip comes from ONE bounded knob (JITO_TIP_LAMPORTS); a per-swap tip
            # below Jito's dynamic minimum is dropped and the bundle never lands.
            tip_lamports = int(getattr(config, "JITO_TIP_LAMPORTS", 10000))
            from finance.signing import mark_broadcast, mark_unknown
            try:
                bundle_id = await jito.inject_tip_and_send(
                    client, signer, signed_tx, tip_lamports
                )
                mark_broadcast(signed_tx_bytes, _tx_signature(signed_tx_bytes), signer)
                return f"jito_bundle_{bundle_id}"
            except JitoRejectedError as exc:
                # PROVEN not accepted: the plain RPC broadcast cannot duplicate it.
                logging.warning(
                    "Jito bundle refused (%s) — falling back to standard broadcast", exc
                )
            except JitoUncertainError as exc:
                mark_unknown(signed_tx_bytes, f"jito uncertain: {exc}", signer)
                # The bundle may already be live. Re-broadcasting the SAME signed
                # transaction over RPC would risk a duplicate swap / double spend,
                # so we stop here: cooldown + the next cycle handle the retry.
                raise JupiterSwapError(
                    f"Jito bundle submission state unknown ({exc}); refusing to "
                    "re-broadcast to avoid a duplicate swap"
                ) from exc
            except Exception as exc:  # noqa: BLE001 - unexpected jito failure
                mark_unknown(signed_tx_bytes, f"jito failure: {exc}", signer)
                # Same rule for anything we cannot classify: never double-submit.
                raise JupiterSwapError(
                    f"Jito bundle path failed unexpectedly ({exc}); refusing to "
                    "re-broadcast to avoid a duplicate swap"
                ) from exc

        from finance.signing import mark_broadcast, mark_unknown
        try:
            resp = await client.send_transaction(signed_tx)
        except Exception as exc:  # signed and maybe sent: UNKNOWN, never retried
            mark_unknown(signed_tx_bytes, str(exc), signer)
            raise
        mark_broadcast(signed_tx_bytes, str(resp.value), signer)
        return str(resp.value)
    finally:
        await client.close()

# Jupiter Swap API v1
JUPITER_QUOTE_API = "https://api.jup.ag/swap/v1/quote"
JUPITER_SWAP_API = "https://api.jup.ag/swap/v1/swap"


class JupiterSwapError(RuntimeError):
    pass

class JupiterNoRouteError(JupiterSwapError):
    pass

def _quote_error_kind(err_msg: str) -> str:
    """Classify a Jupiter quote/swap error message (fail-closed)."""
    msg = str(err_msg or "")
    no_route_markers = (
        "No routes found",
        "NO_ROUTES_FOUND",
        "not tradable",
        "NOT_TRADABLE",
        "TOKEN_NOT_TRADABLE",
        "No valid Jupiter route found",
    )
    if any(m in msg for m in no_route_markers):
        return "no_route"
    return "transient"

def execute_jupiter_swap(amount_usdc: float, wallet_pubkey: str, signer) -> str:
    """Executes a swap from USDC to SOL using Jupiter V6 API.
    
    Args:
        amount_usdc: The amount of USDC to swap (in decimal format).
        wallet_pubkey: The public key of the wallet executing the swap.
        signer: An object implementing sign_transaction(bytes) -> bytes.
        
    Returns:
        The transaction signature (txid).
    """
    amount_usdc_val = _safe_positive_float(amount_usdc, "Amount must be greater than 0")
    amount_base_units = int(round(amount_usdc_val * 1_000_000))
    if amount_base_units <= 0:
        raise JupiterSwapError("Amount must be greater than 0")

    # Mainnet USDC and SOL mints
    usdc_mint = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    sol_mint = "So11111111111111111111111111111111111111112"

    # 1. Get Quote
    quote_url = f"{JUPITER_QUOTE_API}?inputMint={usdc_mint}&outputMint={sol_mint}&amount={amount_base_units}&slippageBps=50"
    
    try:
        req = urllib.request.Request(quote_url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            quote_resp = json.loads(resp.read(_MAX_JUPITER_RESP_BYTES).decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8")
        if "No routes found" in err_msg or "NO_ROUTES_FOUND" in err_msg:
            raise JupiterNoRouteError(f"Jupiter quote error: {err_msg}") from e
        raise JupiterSwapError(f"Failed to get Jupiter quote (HTTP {e.code}): {err_msg}") from e
    except Exception as e:
        raise JupiterSwapError(f"Failed to get Jupiter quote: {e}") from e

    if "error" in quote_resp:
        raise JupiterSwapError(f"Jupiter quote error: {quote_resp['error']}")

    # 2. Get Swap Transaction
    swap_payload = {
        "quoteResponse": quote_resp,
        "userPublicKey": wallet_pubkey,
        "wrapAndUnwrapSol": True,
    }
    
    try:
        req = urllib.request.Request(
            JUPITER_SWAP_API,
            data=json.dumps(swap_payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            swap_resp = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        raise JupiterSwapError(f"Failed to get Jupiter swap transaction: {e}") from e

    if "error" in swap_resp:
        raise JupiterSwapError(f"Jupiter swap error: {swap_resp['error']}")

    swap_tx_b64 = swap_resp.get("swapTransaction")
    if not swap_tx_b64:
        raise JupiterSwapError("Jupiter swap response missing 'swapTransaction'")

    try:
        unsigned_tx_bytes = base64.b64decode(swap_tx_b64)
    except Exception as e:
        raise JupiterSwapError("Failed to decode Jupiter transaction") from e

    # 3. Sign Transaction
    try:
        signed_tx_bytes = _sign_swap(signer, unsigned_tx_bytes)
    except Exception as e:
        raise JupiterSwapError(f"Failed to sign swap transaction: {e}") from e

    # 4. Broadcast Transaction
    import asyncio
    try:
        return asyncio.run(_submit_transaction(signed_tx_bytes, signer))
    except Exception as e:
        raise JupiterSwapError(f"Failed to broadcast swap transaction: {e}") from e


def execute_jupiter_swap_sol_to_usdc(
    amount_sol: float, wallet_pubkey: str, signer
) -> str:
    """Executes a swap from SOL to USDC using Jupiter V6 API.

    Args:
        amount_sol: The amount of SOL to swap (in decimal format, e.g. 0.01).
        wallet_pubkey: The public key of the wallet executing the swap.
        signer: An object implementing sign_transaction(bytes) -> bytes.

    Returns:
        The transaction signature (txid).
    """
    amount_lamports = int(round(amount_sol * 1_000_000_000))
    if amount_lamports <= 0:
        raise JupiterSwapError("Amount must be greater than 0")

    # Mainnet SOL and USDC mints (SOL is input, USDC is output)
    sol_mint = "So11111111111111111111111111111111111111112"
    usdc_mint = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

    # 1. Get Quote
    quote_url = f"{JUPITER_QUOTE_API}?inputMint={sol_mint}&outputMint={usdc_mint}&amount={amount_lamports}&slippageBps=50"

    try:
        req = urllib.request.Request(quote_url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            quote_resp = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8")
        if "No routes found" in err_msg or "NO_ROUTES_FOUND" in err_msg:
            raise JupiterNoRouteError(f"Jupiter quote error: {err_msg}") from e
        raise JupiterSwapError(f"Failed to get Jupiter quote (HTTP {e.code}): {err_msg}") from e
    except Exception as e:
        raise JupiterSwapError(f"Failed to get Jupiter quote: {e}") from e

    if "error" in quote_resp:
        raise JupiterSwapError(f"Jupiter quote error: {quote_resp['error']}")

    # 2. Get Swap Transaction
    swap_payload = {
        "quoteResponse": quote_resp,
        "userPublicKey": wallet_pubkey,
        "wrapAndUnwrapSol": True,
    }

    try:
        req = urllib.request.Request(
            JUPITER_SWAP_API,
            data=json.dumps(swap_payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            swap_resp = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        raise JupiterSwapError(f"Failed to get Jupiter swap transaction: {e}") from e

    if "error" in swap_resp:
        raise JupiterSwapError(f"Jupiter swap error: {swap_resp['error']}")

    swap_tx_b64 = swap_resp.get("swapTransaction")
    if not swap_tx_b64:
        raise JupiterSwapError("Jupiter swap response missing 'swapTransaction'")

    try:
        unsigned_tx_bytes = base64.b64decode(swap_tx_b64)
    except Exception as e:
        raise JupiterSwapError("Failed to decode Jupiter transaction") from e

    # 3. Sign Transaction (via remote signer — key never leaves signer)
    try:
        signed_tx_bytes = _sign_swap(signer, unsigned_tx_bytes)
    except Exception as e:
        raise JupiterSwapError(f"Failed to sign swap transaction: {e}") from e

    # 4. Broadcast Transaction
    import asyncio
    try:
        return asyncio.run(_submit_transaction(signed_tx_bytes, signer))
    except Exception as e:
        raise JupiterSwapError(f"Failed to broadcast swap transaction: {e}") from e


def execute_jupiter_swap_generic(
    amount_sol: float, output_mint: str, wallet_pubkey: str, signer
) -> str:
    """Generic Jupiter V6 swap: SOL -> output_mint (any SPL token).

    Reuses the same quote -> swap -> sign -> broadcast flow as
    execute_jupiter_swap.
    """
    amount_sol_val = _safe_positive_float(amount_sol, "Amount must be greater than 0")
    amount_base_units = int(round(amount_sol_val * 1_000_000_000))
    if amount_base_units <= 0:
        raise JupiterSwapError("Amount must be greater than 0")
    if not output_mint or not isinstance(output_mint, str) or any(c.isspace() for c in output_mint):
        raise JupiterSwapError("output_mint is required")

    wsol_mint = "So11111111111111111111111111111111111111112"

    query = urllib.parse.urlencode(
        {
            "inputMint": wsol_mint,
            "outputMint": output_mint.strip(),
            "amount": amount_base_units,
            "slippageBps": 50,
        }
    )
    quote_url = f"{JUPITER_QUOTE_API}?{query}"

    try:
        req = urllib.request.Request(quote_url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            quote_resp = json.loads(resp.read(_MAX_JUPITER_RESP_BYTES).decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8")
        if "No routes found" in err_msg or "NO_ROUTES_FOUND" in err_msg:
            raise JupiterNoRouteError(f"Jupiter quote error: {err_msg}") from e
        raise JupiterSwapError(f"Failed to get Jupiter quote (HTTP {e.code}): {err_msg}") from e
    except Exception as e:
        raise JupiterSwapError(f"Failed to get Jupiter quote: {e}") from e

    if "error" in quote_resp:
        raise JupiterSwapError(f"Jupiter quote error: {quote_resp['error']}")

    swap_payload = {
        "quoteResponse": quote_resp,
        "userPublicKey": wallet_pubkey,
        "wrapAndUnwrapSol": True,
    }

    try:
        req = urllib.request.Request(
            JUPITER_SWAP_API,
            data=json.dumps(swap_payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            swap_resp = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        raise JupiterSwapError(f"Failed to get Jupiter swap transaction: {e}") from e

    if "error" in swap_resp:
        raise JupiterSwapError(f"Jupiter swap error: {swap_resp['error']}")

    swap_tx_b64 = swap_resp.get("swapTransaction")
    if not swap_tx_b64:
        raise JupiterSwapError("Jupiter swap response missing 'swapTransaction'")

    try:
        unsigned_tx_bytes = base64.b64decode(swap_tx_b64)
    except Exception as e:
        raise JupiterSwapError("Failed to decode Jupiter transaction") from e

    try:
        signed_tx_bytes = _sign_swap(signer, unsigned_tx_bytes)
    except Exception as e:
        raise JupiterSwapError(f"Failed to sign swap transaction: {e}") from e

    import asyncio
    try:
        return asyncio.run(_submit_transaction(signed_tx_bytes, signer))
    except Exception as e:
        raise JupiterSwapError(f"Failed to broadcast swap transaction: {e}") from e



def execute_jupiter_sell(
    input_mint: str, amount_tokens: float, input_decimals: int,
    wallet_pubkey: str, signer,
) -> str:
    """Generic Jupiter sell: SPL token -> SOL (SURVIVAL-3 exit leg).

    Mirrors execute_jupiter_swap_generic but inverts the direction:
    input = token mint (token base units via input_decimals), output = SOL.
    Same quote -> swap -> sign -> broadcast flow, same fail-closed errors.
    """
    if not input_mint or not isinstance(input_mint, str):
        raise JupiterSwapError("input_mint is required")
    try:
        decimals = int(input_decimals)
    except (TypeError, ValueError):
        raise JupiterSwapError("input_decimals is required")
    amount_base = int(round(float(amount_tokens) * (10 ** decimals)))
    if amount_base <= 0:
        raise JupiterSwapError("Amount must be greater than 0")

    wsol_mint = "So11111111111111111111111111111111111111112"
    usdc_mint = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

    # Try SOL route first; if Jupiter has no route, fall back to USDC.
    # Error 0x1788 (6024) = Jupiter "SlippageToleranceExceeded" or route issue.
    for output_mint in (wsol_mint, usdc_mint):
        quote_url = (
            f"{JUPITER_QUOTE_API}?inputMint={input_mint}"
            f"&outputMint={output_mint}&amount={amount_base}&slippageBps=100"
        )
        try:
            req = urllib.request.Request(quote_url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                quote_resp = json.loads(resp.read().decode("utf-8"))
            if "error" not in quote_resp:
                break  # Found a valid route
        except urllib.error.HTTPError as e:
            err_msg = e.read().decode("utf-8")
            if output_mint == usdc_mint:
                if _quote_error_kind(err_msg) == "no_route":
                    raise JupiterNoRouteError(f"Jupiter quote error (both routes failed): {err_msg}") from e
                raise JupiterSwapError(f"Jupiter quote error (both routes failed, transient): {err_msg}") from e
            # SOL route failed — try USDC next
            continue
        except Exception as e:
            if output_mint == usdc_mint:
                raise JupiterSwapError(f"Failed to get Jupiter quote: {e}") from e
            continue
    else:
        raise JupiterNoRouteError("No valid Jupiter route found for token (tried SOL and USDC outputs)")

    swap_payload = {
        "quoteResponse": quote_resp,
        "userPublicKey": wallet_pubkey,
        "wrapAndUnwrapSol": True,
    }

    try:
        req = urllib.request.Request(
            JUPITER_SWAP_API,
            data=json.dumps(swap_payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            swap_resp = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        raise JupiterSwapError(f"Failed to get Jupiter swap transaction: {e}") from e

    if "error" in swap_resp:
        raise JupiterSwapError(f"Jupiter swap error: {swap_resp['error']}")

    swap_tx_b64 = swap_resp.get("swapTransaction")
    if not swap_tx_b64:
        raise JupiterSwapError("Jupiter swap response missing 'swapTransaction'")

    try:
        unsigned_tx_bytes = base64.b64decode(swap_tx_b64)
    except Exception as e:
        raise JupiterSwapError("Failed to decode Jupiter transaction") from e

    try:
        signed_tx_bytes = _sign_swap(signer, unsigned_tx_bytes)
    except Exception as e:
        raise JupiterSwapError(f"Failed to sign swap transaction: {e}") from e

    rpc_url = config.SOLANA_RPC_URL
    import asyncio

    async def _broadcast_sell():
        from solana.rpc.async_api import AsyncClient
        from solana.rpc.commitment import Confirmed
        from solders.transaction import VersionedTransaction

        client = AsyncClient(rpc_url, commitment=Confirmed)
        try:
            from finance.signing import mark_broadcast, mark_unknown
            signed_tx = VersionedTransaction.from_bytes(signed_tx_bytes)
            try:
                resp = await client.send_transaction(signed_tx)
            except Exception as exc:  # signed and maybe sent: UNKNOWN, never retried
                mark_unknown(signed_tx_bytes, str(exc), signer)
                raise
            mark_broadcast(signed_tx_bytes, str(resp.value), signer)
            return str(resp.value)
        finally:
            await client.close()

    try:
        return asyncio.run(_broadcast_sell())
    except Exception as e:
        raise JupiterSwapError(f"Failed to broadcast swap transaction: {e}") from e


# ---------------------------------------------------------------------------
# Phase 41 — Arbitrage route executor primitives (delegated execution)
# ---------------------------------------------------------------------------

def get_jupiter_quote(
    input_mint: str,
    output_mint: str,
    amount_atomic: int,
    *,
    slippage_bps: int = 50,
) -> Dict[str, Any]:
    """Fetch a single Jupiter quote for an ATOMIC-unit amount.

    Unlike the module's USDC helpers, this works for ANY input mint using
    raw atomic units (lamports / token base units), which is what the
    arbitrage scanner's hop ledger carries. No decimal guessing.

    Raises JupiterSwapError on any failure (fail-closed).
    """
    safe_amount = _safe_positive_int(amount_atomic, "amount_atomic must be greater than 0")
    if isinstance(slippage_bps, bool) or (
        isinstance(slippage_bps, float) and not math.isfinite(slippage_bps)
    ):
        raise JupiterSwapError("slippage_bps must be an integer")
    safe_slippage = int(slippage_bps)
    if safe_slippage < 1 or safe_slippage > 5000:
        raise JupiterSwapError("slippage_bps must be between 1 and 5000")
    if not input_mint or not output_mint or not isinstance(input_mint, str) or not isinstance(output_mint, str):
        raise JupiterSwapError("input_mint and output_mint are required")

    query = urllib.parse.urlencode(
        {
            "inputMint": input_mint.strip(),
            "outputMint": output_mint.strip(),
            "amount": safe_amount,
            "slippageBps": safe_slippage,
            "restrictIntermediateTokens": "true",
        }
    )
    try:
        req = urllib.request.Request(
            f"{JUPITER_QUOTE_API}?{query}", headers={"Accept": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            payload = json.loads(resp.read(_MAX_JUPITER_RESP_BYTES).decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8")
        if "No routes found" in err_msg or "NO_ROUTES_FOUND" in err_msg:
            raise JupiterNoRouteError(f"Jupiter quote error: {err_msg}") from e
        raise JupiterSwapError(f"Failed to get Jupiter quote (HTTP {e.code}): {err_msg}") from e
    except Exception as e:
        raise JupiterSwapError(f"Failed to get Jupiter quote: {e}") from e

    if "error" in payload:
        raise JupiterSwapError(f"Jupiter quote error: {payload['error']}")
    if not payload.get("outAmount"):
        raise JupiterSwapError(f"Jupiter quote missing outAmount: {payload!r}")
    return payload


def execute_jupiter_route_hop(
    quote_response: Dict[str, Any],
    wallet_pubkey: str,
    signer,
) -> str:
    """Sign + broadcast ONE Jupiter hop from a pre-fetched quote.

    The quoteResponse is passed through to the Jupiter /swap endpoint
    verbatim — same quote that proved the edge, so the executed trade
    matches the scanned arithmetic. Returns the transaction signature.

    NOTE: atomic. One hop = one transaction. The scanner's claim that a
    mid-route failure is a guaranteed loss is why the failure-first policy
    in execute_arbitrage_route aborts immediately on any hop error.
    """
    swap_payload = {
        "quoteResponse": quote_response,
        "userPublicKey": wallet_pubkey,
        "wrapAndUnwrapSol": True,
    }
    try:
        req = urllib.request.Request(
            JUPITER_SWAP_API,
            data=json.dumps(swap_payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            swap_resp = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        raise JupiterSwapError(f"Failed to get Jupiter swap transaction: {e}") from e

    if "error" in swap_resp:
        raise JupiterSwapError(f"Jupiter swap error: {swap_resp['error']}")

    swap_tx_b64 = swap_resp.get("swapTransaction")
    if not swap_tx_b64:
        raise JupiterSwapError("Jupiter swap response missing 'swapTransaction'")

    try:
        unsigned_tx_bytes = base64.b64decode(swap_tx_b64)
    except Exception as e:
        raise JupiterSwapError("Failed to decode Jupiter transaction") from e

    try:
        signed_tx_bytes = _sign_swap(signer, unsigned_tx_bytes)
    except Exception as e:
        raise JupiterSwapError(f"Failed to sign swap transaction: {e}") from e

    import asyncio
    try:
        return asyncio.run(_submit_transaction(signed_tx_bytes, signer))
    except Exception as e:
        raise JupiterSwapError(f"Failed to broadcast swap transaction: {e}") from e
