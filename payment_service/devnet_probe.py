"""
payment_service/devnet_probe.py — Phase 7C Read-Only Devnet Transaction Probe.

PURPOSE:
  Allow the LIVE_DEVNET end-to-end test to check whether an externally-funded
  devnet transaction is available in the environment without faking success.

SECURITY INVARIANTS (strictly enforced):
  - NEVER calls sendTransaction, sendRawTransaction, or request_airdrop.
  - NEVER loads, generates, or accesses a private key or Keypair.
  - NEVER signs anything.
  - NEVER touches mainnet.
  - ONLY reads from: environment variables + read-only RPC getTransaction.
  - If the environment is not configured, probe() returns live_devnet_available=False.
    The caller MUST report BLOCKED_EXTERNAL_DEPENDENCY — never fake success.

USAGE:
  Set these environment variables to enable LIVE_DEVNET tests:
    DEVNET_PAYMENT_SIGNATURE   — base58 Solana transaction signature
    DEVNET_PAYMENT_AMOUNT_USDC — exact USDC amount paid (e.g. "25.00")
    TREASURY_OWNER_WALLET      — devnet treasury public key
    SOLANA_RPC_URL             — must NOT contain "mainnet"

  Without these, probe() returns ProbeResult with live_devnet_available=False.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.request
import urllib.error
from dataclasses import dataclass
from typing import Any, Dict, Optional
from security.network import is_allowed_devnet_rpc, urlopen_no_redirect  # L-7: RPC never follows redirects

logger = logging.getLogger(__name__)

# ── Constants ────────────────────────────────────────────────────────────────

DEVNET_USDC_MINT: str = os.getenv(
    "DEVNET_USDC_MINT", "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
)
SOLANA_RPC_URL: str = os.getenv("SOLANA_RPC_URL", "https://api.devnet.solana.com")


# ── Exceptions ───────────────────────────────────────────────────────────────

class ExternalDependencyMissing(Exception):
    """
    Raised when a LIVE_DEVNET test cannot proceed because the required
    external environment variables are absent.  The test MUST NOT fake success.
    It should record LIVE_E2E_STATUS=BLOCKED_EXTERNAL_DEPENDENCY.
    """
    pass


class MainnetRejected(RuntimeError):
    """Raised when a mainnet RPC URL is detected.  Hard fail-closed."""
    pass


# ── Result dataclass ─────────────────────────────────────────────────────────

@dataclass
class ProbeResult:
    """
    Describes the result of probing for a live devnet payment.

    live_devnet_available : True only when all env vars are set AND the
                            transaction is finalized on devnet.
    blocked_reason        : Human-readable reason when not available.
    """
    live_devnet_available: bool = False
    blocked_reason: str = ""
    signature: Optional[str] = None
    amount_usdc: Optional[float] = None
    amount_base_units: Optional[int] = None
    tx_slot: Optional[int] = None
    tx_finalized: bool = False
    mint_found: Optional[str] = None
    recipient_found: Optional[str] = None
    rpc_called: bool = False
    rpc_error: Optional[str] = None


# ── Network safety guard ─────────────────────────────────────────────────────

def _assert_devnet(rpc_url: str) -> None:
    """Fail closed unless the endpoint exactly matches the central Devnet allowlist."""
    if not is_allowed_devnet_rpc(rpc_url):
        raise MainnetRejected(
            "BLOCKED_RPC_POLICY: devnet_probe refused an RPC endpoint outside "
            "the exact Devnet/local-validator allowlist."
        )


# ── RPC helper ───────────────────────────────────────────────────────────────

def _rpc_get_transaction(
    signature: str,
    rpc_url: str,
    timeout: int = 12,
) -> Optional[Dict[str, Any]]:
    """
    Read-only: fetch a finalized transaction from the Solana devnet RPC.
    Returns the parsed result dict, or None if not found.
    Raises RuntimeError on network failure.
    """
    _assert_devnet(rpc_url)

    payload = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getTransaction",
        "params": [
            signature,
            {
                "encoding": "jsonParsed",
                "commitment": "finalized",
                "maxSupportedTransactionVersion": 0,
            },
        ],
    }).encode("utf-8")

    req = urllib.request.Request(
        rpc_url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        max_bytes = 4 * 1024 * 1024
        with urlopen_no_redirect(req, timeout=timeout) as resp:
            try:
                raw = resp.read(max_bytes + 1)
            except TypeError:
                raw = resp.read()
        if len(raw) > max_bytes:
            raise RuntimeError("RPC_FAILURE: response exceeded 4 MB safety cap")
        data = json.loads(raw.decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"RPC_FAILURE: {exc}") from exc

    if not isinstance(data, dict):
        raise RuntimeError("RPC_FAILURE: response is not a JSON object")
    if "error" in data:
        raise RuntimeError(f"RPC error: {data['error']}")

    return data.get("result")  # None if tx not found


# ── SPL token transfer extractor ─────────────────────────────────────────────

def _extract_transfer(tx_result: Dict[str, Any]) -> tuple:
    """
    Extract (amount_bu, mint, recipient) from a jsonParsed transaction.
    Returns (None, None, None) if no SPL token transfer found.
    Pure read — no DB writes, no signing.
    """
    if not tx_result:
        return None, None, None
    try:
        message = (tx_result.get("transaction") or {}).get("message") or {}
        instructions = message.get("instructions") or []
        meta = tx_result.get("meta") or {}
        inner = []
        for ii in (meta.get("innerInstructions") or []):
            inner.extend(ii.get("instructions") or [])

        for ix in list(instructions) + inner:
            parsed = ix.get("parsed")
            if not isinstance(parsed, dict):
                continue
            ix_type = parsed.get("type")
            if ix_type not in ("transferChecked", "transfer"):
                continue
            info = parsed.get("info") or {}
            mint = info.get("mint")
            dest = info.get("destination")
            token_amount = info.get("tokenAmount") or {}
            raw = token_amount.get("amount")
            if raw is None:
                continue
            try:
                amount_bu = int(raw)
            except (TypeError, ValueError):
                continue
            if mint and amount_bu > 0:
                return amount_bu, mint, dest
    except Exception as exc:
        logger.warning("devnet_probe: transfer extraction failed: %s", exc)
    return None, None, None


# ── Public API ────────────────────────────────────────────────────────────────

def probe(rpc_url: Optional[str] = None) -> ProbeResult:
    """
    Probe for a live devnet payment configured via environment variables.

    Returns ProbeResult.  NEVER fakes success.

    If DEVNET_PAYMENT_SIGNATURE is absent or tx not found:
      → live_devnet_available=False with descriptive blocked_reason.
    """
    effective_rpc = SOLANA_RPC_URL if rpc_url is None else rpc_url

    # Validate the endpoint before reading external-dependency configuration or
    # attempting I/O. A Devnet-only helper must not become an SSRF proxy for an
    # arbitrary host that simply lacks the word "mainnet".
    try:
        _assert_devnet(effective_rpc)
    except MainnetRejected as exc:
        return ProbeResult(
            live_devnet_available=False,
            blocked_reason=str(exc),
            rpc_called=False,
        )

    # 2. Read required env vars.
    signature = os.getenv("DEVNET_PAYMENT_SIGNATURE", "").strip()
    amount_usdc_str = os.getenv("DEVNET_PAYMENT_AMOUNT_USDC", "").strip()

    if not signature:
        return ProbeResult(
            live_devnet_available=False,
            blocked_reason=(
                "BLOCKED_EXTERNAL_DEPENDENCY: DEVNET_PAYMENT_SIGNATURE not set. "
                "Provide a finalized devnet tx signature to enable the live test."
            ),
        )

    # 3. Parse amount (optional — used for assertion only, never to fabricate data).
    amount_usdc: Optional[float] = None
    amount_base_units: Optional[int] = None
    if amount_usdc_str:
        try:
            amount_usdc = float(amount_usdc_str)
            amount_base_units = int(round(amount_usdc * 1_000_000))
        except ValueError:
            return ProbeResult(
                live_devnet_available=False,
                blocked_reason=(
                    f"BLOCKED_EXTERNAL_DEPENDENCY: DEVNET_PAYMENT_AMOUNT_USDC "
                    f"'{amount_usdc_str}' is not a valid float."
                ),
                signature=signature,
            )

    # 4. Call devnet RPC to verify the transaction exists and is finalized.
    try:
        tx = _rpc_get_transaction(signature, effective_rpc)
    except MainnetRejected as exc:
        return ProbeResult(
            live_devnet_available=False,
            blocked_reason=str(exc),
            signature=signature,
            rpc_called=True,
        )
    except RuntimeError as exc:
        return ProbeResult(
            live_devnet_available=False,
            blocked_reason=f"BLOCKED_RPC_FAILURE: {exc}",
            signature=signature,
            amount_usdc=amount_usdc,
            amount_base_units=amount_base_units,
            rpc_called=True,
            rpc_error=str(exc),
        )

    if tx is None:
        return ProbeResult(
            live_devnet_available=False,
            blocked_reason=(
                f"BLOCKED_EXTERNAL_DEPENDENCY: transaction {signature!r} not found on devnet. "
                "Ensure the signature is correct and the tx is finalized."
            ),
            signature=signature,
            amount_usdc=amount_usdc,
            amount_base_units=amount_base_units,
            rpc_called=True,
        )

    # 5. Check transaction success.
    meta = tx.get("meta") or {}
    tx_err = meta.get("err")
    if tx_err is not None:
        return ProbeResult(
            live_devnet_available=False,
            blocked_reason=(
                f"BLOCKED_EXTERNAL_DEPENDENCY: transaction {signature!r} "
                f"failed on-chain: {tx_err}"
            ),
            signature=signature,
            amount_usdc=amount_usdc,
            amount_base_units=amount_base_units,
            rpc_called=True,
        )

    tx_slot = tx.get("slot")
    tx_finalized = tx_slot is not None

    if not tx_finalized:
        return ProbeResult(
            live_devnet_available=False,
            blocked_reason=(
                f"BLOCKED_EXTERNAL_DEPENDENCY: transaction {signature!r} "
                "not yet finalized."
            ),
            signature=signature,
            amount_usdc=amount_usdc,
            amount_base_units=amount_base_units,
            tx_slot=tx_slot,
            tx_finalized=False,
            rpc_called=True,
        )

    # 6. Extract transfer details (informational; not used to fabricate amounts).
    found_bu, mint_found, recipient_found = _extract_transfer(tx)

    return ProbeResult(
        live_devnet_available=True,
        blocked_reason="",
        signature=signature,
        amount_usdc=amount_usdc,
        amount_base_units=amount_base_units,
        tx_slot=tx_slot,
        tx_finalized=True,
        mint_found=mint_found,
        recipient_found=recipient_found,
        rpc_called=True,
    )
