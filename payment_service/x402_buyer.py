"""Fail-closed x402 Outbound Buyer (M2M Procurement with Budget & Delivery Proof).

Allows CONWAY-01 to evaluate and purchase helpful external x402 services
(data, intelligence, compute) using calculated USDC budget while enforcing:
  1. Hard per-purchase cap (default <= 0.25 USDC) and USDC/SOL reserves.
  2. Strict Solana Mainnet USDC quote parsing (rejects devnet/untrusted assets).
  3. SSRF guard (HTTPS public endpoints only).
  4. Fail-closed live-spend gate (X402_BUYER_ALLOW_LIVE defaults to false).
  5. Source-recomputable SHA-256 delivery receipt on every completed purchase.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional

from security.network import is_internal_network_url, urlopen_no_redirect

USDC_MAINNET_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
DEFAULT_MAX_PER_BUY_USD = 0.25
DEFAULT_RESERVE_USDC = 0.10
DEFAULT_RESERVE_SOL = 0.01
MAX_X402_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB hard cap


class ResponseTooLargeError(ValueError):
    """Raised when an x402 response exceeds MAX_X402_RESPONSE_BYTES."""


def _is_public_https_url(url: str) -> bool:
    """Validate public HTTPS URLs using DNS-aware SSRF protection (fail-closed)."""
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
    except Exception:
        return False
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    return not is_internal_network_url(str(url).strip())


def _read_bounded(resp: Any, max_bytes: int = MAX_X402_RESPONSE_BYTES) -> bytes:
    """Read an HTTP response body without unbounded memory allocation."""
    headers = getattr(resp, "headers", None)
    if headers is not None:
        raw_cl = headers.get("Content-Length") if hasattr(headers, "get") else None
        if raw_cl is not None:
            try:
                if int(raw_cl) > max_bytes:
                    raise ResponseTooLargeError(f"Content-Length {raw_cl} exceeds {max_bytes} bytes")
            except ValueError as exc:
                if isinstance(exc, ResponseTooLargeError):
                    raise

    chunks: list[bytes] = []
    total = 0
    while True:
        try:
            chunk = resp.read(65536)
        except TypeError:
            # Backward-compat for zero-arg test mocks: read once and enforce cap.
            chunk = resp.read()
            if len(chunk) > max_bytes:
                raise ResponseTooLargeError(f"Response exceeds {max_bytes} bytes")
            return chunk
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ResponseTooLargeError(f"Streaming response exceeds {max_bytes} bytes")
        chunks.append(chunk)
    return b"".join(chunks)


def evaluate_x402_purchase_budget(
    price_usd: float,
    usdc_balance: float,
    sol_balance: float,
    *,
    max_per_buy_usd: float = DEFAULT_MAX_PER_BUY_USD,
    reserve_usdc: float = DEFAULT_RESERVE_USDC,
    reserve_sol: float = DEFAULT_RESERVE_SOL,
) -> Dict[str, Any]:
    """Check whether an outbound x402 purchase fits safely within reserves and caps."""
    for val in (price_usd, usdc_balance, sol_balance, max_per_buy_usd, reserve_usdc, reserve_sol):
        if isinstance(val, bool):
            return {"allowed": False, "reason": "non_finite_amount"}
        try:
            f = float(val)
        except (TypeError, ValueError):
            return {"allowed": False, "reason": "non_finite_amount"}
        if not math.isfinite(f):
            return {"allowed": False, "reason": "non_finite_amount"}
    if reserve_usdc < 0 or reserve_sol < 0 or max_per_buy_usd <= 0:
        return {"allowed": False, "reason": "invalid_budget_bounds"}

    if price_usd <= 0:
        return {"allowed": False, "reason": "non_positive_price"}
    if price_usd > max_per_buy_usd:
        return {
            "allowed": False,
            "reason": f"exceeds_per_buy_cap ({price_usd:.6f} > {max_per_buy_usd:.6f})",
        }
    if sol_balance < reserve_sol:
        return {
            "allowed": False,
            "reason": f"below_sol_reserve ({sol_balance:.6f} < {reserve_sol:.6f})",
        }
    spendable_usdc = max(0.0, usdc_balance - reserve_usdc)
    if spendable_usdc < price_usd:
        return {
            "allowed": False,
            "reason": f"insufficient_spendable_usdc ({spendable_usdc:.6f} < {price_usd:.6f})",
        }
    return {
        "allowed": True,
        "reason": "within_budget_and_reserves",
        "spendable_usdc": round(spendable_usdc, 6),
        "remaining_usdc_after": round(usdc_balance - price_usd, 6),
    }


def parse_402_payment_required(
    headers: Dict[str, str],
    body_bytes: bytes,
) -> Optional[Dict[str, Any]]:
    """Extract a Solana Mainnet USDC quote from an HTTP 402 response."""
    doc: Optional[Dict[str, Any]] = None
    lower_headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    pr_header = lower_headers.get("payment-required", "").strip()
    if pr_header:
        try:
            doc = json.loads(base64.b64decode(pr_header, validate=True).decode("utf-8"))
        except Exception:
            doc = None
    if doc is None and body_bytes:
        try:
            doc = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            doc = None
    if not isinstance(doc, dict):
        return None

    accepts = doc.get("accepts")
    if not isinstance(accepts, list):
        return None

    for opt in accepts:
        if not isinstance(opt, dict):
            continue
        net = str(opt.get("network") or "").lower()
        if "devnet" in net or "testnet" in net or "etw" in net:
            continue
        if "solana" not in net and "5eykt" not in net:
            continue
        asset = str(opt.get("asset") or "").strip()
        if asset and asset != USDC_MAINNET_MINT:
            continue
        pay_to = str(opt.get("payTo") or opt.get("payToAddress") or "").strip()
        raw_amt = opt.get("maxAmountRequired") or opt.get("amount")
        try:
            raw_int = int(raw_amt)
        except (TypeError, ValueError):
            continue
        if not pay_to or raw_int <= 0:
            continue
        return {
            "network": opt.get("network"),
            "scheme": opt.get("scheme") or "exact",
            "asset": USDC_MAINNET_MINT,
            "pay_to": pay_to,
            "amount_raw": raw_int,
            "price_usd": round(raw_int / 1_000_000, 6),
        }
    return None


def execute_x402_purchase(
    endpoint_url: str,
    request_payload: Dict[str, Any],
    *,
    usdc_balance: float,
    sol_balance: float,
    max_per_buy_usd: float = DEFAULT_MAX_PER_BUY_USD,
    payment_callback: Optional[Callable[[Dict[str, Any]], str]] = None,
    allow_live: Optional[bool] = None,
) -> Dict[str, Any]:
    """Probe an external x402 endpoint, verify budget, optionally pay, and hash delivery."""
    if not _is_public_https_url(endpoint_url):
        return {"ok": False, "status": "BLOCKED", "reason": "non_https_or_private_host"}

    if allow_live is None:
        allow_live = os.getenv("X402_BUYER_ALLOW_LIVE", "false").lower() == "true"

    data_bytes = json.dumps(request_payload).encode("utf-8")
    req = urllib.request.Request(
        endpoint_url,
        data=data_bytes,
        headers={"Content-Type": "application/json", "User-Agent": "conway-x402-buyer/1.0"},
        method="POST",
    )

    try:
        with urlopen_no_redirect(req, timeout=15) as resp:
            raw = _read_bounded(resp)
            return {
                "ok": True,
                "status": "FREE_DELIVERED",
                "price_usd": 0.0,
                "delivery_sha256": hashlib.sha256(raw).hexdigest(),
                "body": raw.decode("utf-8", "replace"),
            }
    except ResponseTooLargeError:
        return {"ok": False, "status": "RESPONSE_TOO_LARGE", "max_bytes": MAX_X402_RESPONSE_BYTES}
    except urllib.error.HTTPError as err:
        if err.code != 402:
            return {"ok": False, "status": "HTTP_ERROR", "http_status": err.code}
        try:
            err_body = _read_bounded(err, max_bytes=65536)
        except ResponseTooLargeError:
            return {"ok": False, "status": "INVALID_402_QUOTE"}
        quote = parse_402_payment_required(dict(err.headers.items()), err_body)
        if not quote:
            return {"ok": False, "status": "INVALID_402_QUOTE"}

    budget = evaluate_x402_purchase_budget(
        quote["price_usd"],
        usdc_balance,
        sol_balance,
        max_per_buy_usd=max_per_buy_usd,
    )
    if not budget["allowed"]:
        return {"ok": False, "status": "BUDGET_REJECTED", "quote": quote, "budget": budget}

    if not allow_live or payment_callback is None:
        return {"ok": True, "status": "QUOTED_DRY_RUN", "quote": quote, "budget": budget}

    payment_header = payment_callback(quote)
    paid_req = urllib.request.Request(
        endpoint_url,
        data=data_bytes,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "conway-x402-buyer/1.0",
            "PAYMENT-SIGNATURE": str(payment_header),
        },
        method="POST",
    )
    try:
        with urlopen_no_redirect(paid_req, timeout=20) as paid_resp:
            raw_paid = _read_bounded(paid_resp)
            delivery_sha256 = hashlib.sha256(raw_paid).hexdigest()
            return {
                "ok": True,
                "status": "PAID_DELIVERED",
                "http_status": paid_resp.status,
                "quote": quote,
                "budget": budget,
                "delivery_sha256": delivery_sha256,
                "body": raw_paid.decode("utf-8", "replace"),
            }
    except ResponseTooLargeError:
        return {"ok": False, "status": "RESPONSE_TOO_LARGE", "max_bytes": MAX_X402_RESPONSE_BYTES}
