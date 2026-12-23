"""
payment_service/reconciliation.py — Read-only Solana payment reconciliation.

SECURITY INVARIANTS (enforced in this module):
  - NEVER calls send_transaction
  - NEVER calls sign_transaction
  - NEVER calls request_airdrop
  - NEVER calls send_raw_transaction
  - NEVER accesses private keys
  - NEVER imports from security.kms
  - ONLY uses get_transaction / get_signature_statuses (READ-ONLY RPC)
  - Only writes to local SQLite (bookkeeping/reconciliation)
  - The RPC policy is delegated to security.network.assert_readonly_rpc_allowed:
    devnet/localnet always, Mainnet ONLY in Automaton Mode + official endpoint.
  - The USDC mint / network label follow the CONFIGURED network (config.USDC_MINT)
"""

from __future__ import annotations

import os
import time
import uuid
import logging
from typing import Any, Dict, Optional, Tuple

from payment_service.models import (
    InvoiceStatus,
    PaymentErrorCode,
    PaymentStatus,
    ReconciliationResult,
    ReconciliationStatus,
)
# Read-only RPC policy (single source of truth). Imported at module level on
# purpose: security.network has NO module-level dependency on config, so there is
# no circular-import risk, and the audit wants exactly ONE RPC policy.
from security.network import NetworkPolicyError, assert_readonly_rpc_allowed
from security.network import urlopen_no_redirect  # L-7: RPC never follows redirects

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants pulled from environment (read-only configuration)
# ---------------------------------------------------------------------------

# Official USDC Mints.
#   DEVNET_USDC_MINT  — devnet USDC (Circle's devnet mint, matches solana_adapter.py)
#   MAINNET_USDC_MINT — the real Mainnet USDC mint (audit fix 2026-09-14)
# The mint that is ACTUALLY used on every path is resolved by
# _effective_usdc_mint() below: before this fix, Mainnet deployments derived the
# treasury ATA and the invoice expected_mint from the DEVNET mint, so no real
# payment could ever reconcile (WRONG_MINT on every transfer).
DEVNET_USDC_MINT: str = os.getenv(
    "DEVNET_USDC_MINT", "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
)
MAINNET_USDC_MINT: str = os.getenv(
    "MAINNET_USDC_MINT", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
)


def _network_is_mainnet() -> bool:
    """Delegates to security.network.is_mainnet — the single source of truth.

    Local import: config.py imports security.network while it initializes, so a
    module-level import here would risk a circular import. Falls back to the
    module's own env constants if config is unavailable.
    """
    try:
        from config import config

        return bool(config.IS_MAINNET)
    except Exception:  # noqa: BLE001 - config unavailable: derive from the env
        return "mainnet" in os.getenv("NETWORK", "").lower() or "mainnet" in SOLANA_RPC_URL.lower()


def _effective_usdc_mint() -> str:
    """The USDC mint that exists on the CONFIGURED network.

    Delegates to ``config.USDC_MINT`` (which itself resolves through
    ``security.network.is_mainnet``) so the whole codebase has exactly ONE mint
    resolution path; the local constants remain only as a config-less fallback.
    """
    try:
        from config import config

        return config.USDC_MINT
    except Exception:  # noqa: BLE001 - config unavailable: use the env constants
        return MAINNET_USDC_MINT if _network_is_mainnet() else DEVNET_USDC_MINT


def _network_label() -> str:
    """Invoice/DB network label: 'solana-mainnet' or 'solana-devnet'."""
    try:
        from config import config

        return config.PAYMENT_NETWORK
    except Exception:  # noqa: BLE001 - config unavailable: derive from the env
        return "solana-mainnet" if _network_is_mainnet() else "solana-devnet"

# Treasury Owner Wallet — operator must configure this explicitly via .env
# No hardcoded fallback. If not set, treasury identity is UNCONFIGURED.
TREASURY_OWNER_WALLET: str = os.getenv("TREASURY_OWNER_WALLET", "")

# Solana RPC (devnet only)
SOLANA_RPC_URL: str = os.getenv(
    "SOLANA_RPC_URL", "https://api.devnet.solana.com"
)

# USDC has 6 decimal places
USDC_DECIMALS: int = 6
USDC_FACTOR: int = 10 ** USDC_DECIMALS  # 1_000_000 base units = 1 USDC


def _derive_treasury_usdc_ata(
    owner_wallet: str = "",
    mint: str = "",
) -> Optional[str]:
    """
    Derive the USDC Associated Token Account (ATA) for the Treasury owner wallet.
    Pure local computation — no RPC calls, no key loading, no state mutation.
    Returns None if owner_wallet or mint is empty/invalid.
    """
    owner = owner_wallet or TREASURY_OWNER_WALLET
    usdc_mint = mint or _effective_usdc_mint()
    if not owner or not usdc_mint:
        return None
    try:
        from solders.pubkey import Pubkey
        from spl.token.instructions import get_associated_token_address
        owner_pk = Pubkey.from_string(owner)
        mint_pk = Pubkey.from_string(usdc_mint)
        ata = get_associated_token_address(owner_pk, mint_pk)
        return str(ata)
    except Exception as exc:
        logger.warning("ATA derivation failed: %s", exc)
        return None


def get_treasury_usdc_address() -> Optional[str]:
    """
    Return the authoritative USDC payment destination for this Conway instance.
    Derived from (owner, network-aware mint): TREASURY_OWNER_WALLET + the USDC
    mint of the CONFIGURED network (devnet mint on devnet, Mainnet USDC on
    Mainnet). Returns None if treasury is not configured (fail-closed).
    """
    return _derive_treasury_usdc_ata()


# TREASURY_USDC_ADDRESS kept as a backwards-compat alias resolved at import time.
# Will be None if TREASURY_OWNER_WALLET is not set in the environment.
TREASURY_USDC_ADDRESS: Optional[str] = get_treasury_usdc_address()
_IMPORT_TREASURY_USDC_ADDRESS: Optional[str] = TREASURY_USDC_ADDRESS


def _resolve_treasury_usdc_address() -> Optional[str]:
    """Resolve treasury USDC ATA dynamically while respecting explicit overrides."""
    if TREASURY_USDC_ADDRESS != _IMPORT_TREASURY_USDC_ADDRESS:
        return TREASURY_USDC_ADDRESS
    return get_treasury_usdc_address() or TREASURY_USDC_ADDRESS


# ---------------------------------------------------------------------------
# Network safety guard
# ---------------------------------------------------------------------------

class ReconciliationError(RuntimeError):
    """Raised when reconciliation cannot proceed safely."""
    pass


def _assert_devnet_rpc(rpc_url: str) -> None:
    """Fail-closed read-only RPC guard (devnet OR Mainnet in Automaton Mode).

    Reconciliation is READ-ONLY (getTransaction/getSignatureStatuses only), so
    it is allowed to observe a Mainnet payment when — and only when — the
    deployment is in Automaton Mode and the endpoint is the official allowlisted
    one. A bare devnet deployment still cannot reach Mainnet, and an arbitrary
    Mainnet-looking endpoint is always rejected.

    Audit fix 2026-09-14: this used to reject ANY url containing "mainnet",
    which made the live Mainnet deployment unable to reconcile a single payment
    (every webhook/poll returned MAINNET_REJECTED). Devnet behavior is
    unchanged: security.network.assert_readonly_rpc_allowed is a no-op for
    devnet/localnet URLs.
    """
    try:
        assert_readonly_rpc_allowed(rpc_url)
    except NetworkPolicyError as exc:
        raise ReconciliationError(
            f"MAINNET BLOQUEADA: RPC URL '{rpc_url}' rejected by reconciliation "
            f"service. Only devnet (or the official Mainnet endpoint in Automaton "
            f"Mode) is permitted. [{exc}]"
        ) from exc


# ---------------------------------------------------------------------------
# RPC READ-ONLY helpers
# ---------------------------------------------------------------------------

def _rpc_get_transaction(signature: str, rpc_url: str) -> Optional[Dict[str, Any]]:
    """
    Fetch a transaction from Solana via JSON-RPC getTransaction.
    READ-ONLY — does not sign or send anything.

    Returns parsed transaction dict or None if not found.
    Raises ReconciliationError on network errors or mainnet attempts.
    """
    _assert_devnet_rpc(rpc_url)

    import json
    import urllib.request
    import urllib.error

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
        with urlopen_no_redirect(req, timeout=10) as resp:
            try:
                raw = resp.read(max_bytes + 1)
            except TypeError:
                raw = resp.read()
        if len(raw) > max_bytes:
            raise ReconciliationError("RPC response exceeded 4 MB safety cap")
        data = json.loads(raw.decode("utf-8"))
    except ReconciliationError:
        raise
    except urllib.error.URLError as exc:
        raise ReconciliationError(f"RPC_FAILURE: {exc}") from exc
    except Exception as exc:
        raise ReconciliationError(f"RPC_FAILURE: {exc}") from exc

    if not isinstance(data, dict):
        raise ReconciliationError("RPC response is not a JSON object")
    if "error" in data:
        raise ReconciliationError(f"RPC error: {data['error']}")

    return data.get("result")  # None if tx not found


def _rpc_get_signature_statuses(
    signatures: list[str], rpc_url: str
) -> list[Optional[Dict[str, Any]]]:
    """
    Fetch signature statuses from Solana RPC.
    READ-ONLY.
    """
    _assert_devnet_rpc(rpc_url)

    import json
    import urllib.request
    import urllib.error

    payload = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getSignatureStatuses",
        "params": [signatures, {"searchTransactionHistory": True}],
    }).encode("utf-8")

    req = urllib.request.Request(
        rpc_url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        max_bytes = 4 * 1024 * 1024
        with urlopen_no_redirect(req, timeout=10) as resp:
            try:
                raw = resp.read(max_bytes + 1)
            except TypeError:
                raw = resp.read()
        if len(raw) > max_bytes:
            raise ReconciliationError("RPC response exceeded 4 MB safety cap")
        data = json.loads(raw.decode("utf-8"))
    except ReconciliationError:
        raise
    except urllib.error.URLError as exc:
        raise ReconciliationError(f"RPC_FAILURE: {exc}") from exc
    except Exception as exc:
        raise ReconciliationError(f"RPC_FAILURE: {exc}") from exc

    if not isinstance(data, dict):
        raise ReconciliationError("RPC response is not a JSON object")
    if "error" in data:
        raise ReconciliationError(f"RPC error: {data['error']}")

    return data.get("result", {}).get("value", [None] * len(signatures))


# ---------------------------------------------------------------------------
# SPL Token transfer extraction
# ---------------------------------------------------------------------------

def _extract_usdc_transfer(
    tx_result: Dict[str, Any],
    expected_recipient: str,
    expected_mint: str,
) -> Tuple[Optional[int], Optional[str], Optional[str], Optional[str]]:
    """
    Parse a jsonParsed transaction result to extract SPL Token transfer details.

    C1/C2/C3 Fix — two-pass approach:
      Pass 1: Find the "best" SPL token transfer for error reporting context
              (any transfer, regardless of mint or recipient).
      Pass 2: Sum only transfers that match expected_mint AND expected_recipient.

    Returns (amount_base_units, mint, sender, recipient) where:
      - amount_base_units is the SUM of valid transfers (to expected recipient)
        OR the amount of the first transfer found (for error reporting)
      - mint, sender, recipient reflect the first matched transfer found

    If no SPL token transfers are found at all: returns (None, None, None, None).
    If wrong mint transfers found: returns (0, wrong_mint, sender, recipient).
    If correct mint but wrong recipient: returns (0, correct_mint, sender, wrong_recipient).
    """
    if tx_result is None:
        return None, None, None, None

    try:
        meta = tx_result.get("meta") or {}
        transaction = tx_result.get("transaction") or {}
        message = transaction.get("message") or {}
        instructions = message.get("instructions") or []

        # Also check inner instructions
        all_instructions = list(instructions)
        for inner in (meta.get("innerInstructions") or []):
            all_instructions.extend(inner.get("instructions") or [])

        # -----------------------------------------------------------------------
        # Pass 1: Collect ALL SPL token transfers for error-reporting context
        # -----------------------------------------------------------------------
        all_transfers = []
        for ix in all_instructions:
            parsed = ix.get("parsed")
            if not parsed or not isinstance(parsed, dict):
                continue
            ix_type = parsed.get("type")
            info = parsed.get("info") or {}

            if ix_type in ("transferChecked", "transfer"):
                mint_in_ix = info.get("mint") or info.get("tokenMint")
                dest = info.get("destination")
                authority = info.get("authority") or info.get("multisigAuthority")

                token_amount = info.get("tokenAmount") or {}
                raw_amount = (
                    token_amount.get("amount")
                    if isinstance(token_amount, dict)
                    else None
                )
                if raw_amount is None:
                    # jsonParsed SPL Token "transfer" exposes raw amount, while
                    # "transferChecked" exposes tokenAmount.amount and mint.
                    # If the mint is absent, infer it from transaction balance
                    # deltas below rather than guessing an asset from the amount.
                    raw_amount = info.get("amount")
                try:
                    amount_bu = int(raw_amount) if raw_amount is not None else 0
                except (TypeError, ValueError):
                    amount_bu = 0

                # A classic Transfer instruction may not expose its mint. Do not
                # classify it as WRONG_MINT; the postTokenBalances fallback can
                # prove the actual mint and destination.
                if amount_bu <= 0 or not mint_in_ix:
                    continue

                all_transfers.append({
                    "mint": mint_in_ix,
                    "dest": dest,
                    "authority": authority,
                    "amount_bu": amount_bu,
                })

        # -----------------------------------------------------------------------
        # Pass 2: Sum only transfers going to expected_recipient with expected_mint
        # -----------------------------------------------------------------------
        total_amount_bu = 0
        found_mint = None
        found_dest = None
        found_auth = None

        for t in all_transfers:
            mint_in_ix = t["mint"]
            dest = t["dest"]
            amount_bu = t["amount_bu"]
            authority = t["authority"]

            if mint_in_ix == expected_mint and amount_bu > 0:
                # C1/C2/C3: Only count transfers that go to the expected recipient
                if dest == expected_recipient or _is_ata_of_treasury(dest, expected_recipient):
                    total_amount_bu += amount_bu
                    found_mint = mint_in_ix
                    found_dest = dest
                    found_auth = authority

        if total_amount_bu > 0:
            return total_amount_bu, found_mint, found_auth, found_dest

        # -----------------------------------------------------------------------
        # Fallback: balance deltas also cover legacy SPL Token "transfer"
        # instructions whose parsed instruction does not name the mint.
        # -----------------------------------------------------------------------
        pre = {b.get("accountIndex"): b for b in (meta.get("preTokenBalances") or [])}
        post = {b.get("accountIndex"): b for b in (meta.get("postTokenBalances") or [])}
        fallback_error = None
        for idx, post_bal in post.items():
            mint_addr = post_bal.get("mint")
            owner = post_bal.get("owner")
            if not mint_addr:
                continue
            pre_bal = pre.get(idx, {})
            pre_amount = int((pre_bal.get("uiTokenAmount") or {}).get("amount") or 0)
            post_amount = int((post_bal.get("uiTokenAmount") or {}).get("amount") or 0)
            delta = post_amount - pre_amount

            if delta > 0:
                account_keys = message.get("accountKeys") or []
                recipient_addr = None
                if idx < len(account_keys):
                    ak = account_keys[idx]
                    if isinstance(ak, dict):
                        recipient_addr = ak.get("pubkey")
                    else:
                        recipient_addr = str(ak)

                candidate_dest = recipient_addr or owner
                if (
                    mint_addr == expected_mint
                    and (
                        candidate_dest == expected_recipient
                        or _is_ata_of_treasury(candidate_dest, expected_recipient)
                    )
                ):
                    return delta, mint_addr, None, candidate_dest
                if fallback_error is None:
                    fallback_error = (0, mint_addr, None, candidate_dest)

        if fallback_error is not None:
            return fallback_error
        # Keep instruction-derived error context as the final fallback, but only
        # after checking whether actual balance deltas prove a treasury deposit.
        if all_transfers:
            first = all_transfers[0]
            return 0, first["mint"], first["authority"], first["dest"]

        return None, None, None, None

    except Exception as exc:
        logger.warning("Failed to extract USDC transfer from tx: %s", exc)
        return None, None, None, None


def _extract_spl_memo(tx_result: Dict[str, Any]) -> Optional[str]:
    """
    Extract the first SPL Memo string from a parsed transaction result.
    READ-ONLY — does not touch the blockchain or the database.

    Returns the memo text (typically an invoice_id), or None if no memo found.
    Scans both top-level instructions and inner instructions.
    """
    if tx_result is None:
        return None
    try:
        transaction = tx_result.get("transaction") or {}
        message = transaction.get("message") or {}
        instructions = message.get("instructions") or []
        meta = tx_result.get("meta") or {}

        all_instructions: list = list(instructions)
        for inner in (meta.get("innerInstructions") or []):
            all_instructions.extend(inner.get("instructions") or [])

        for ix in all_instructions:
            program = ix.get("program") or ""
            program_id = ix.get("programId") or ""
            # SPL Memo v1 and v2 program IDs
            is_memo = (
                program == "spl-memo"
                or program_id in (
                    "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",  # Memo v2
                    "Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo",   # Memo v1
                )
            )
            if is_memo:
                # Memo parsed data is a string or in "parsed" key
                parsed = ix.get("parsed")
                if isinstance(parsed, str) and parsed:
                    return parsed.strip()
                if isinstance(parsed, dict):
                    info = parsed.get("info") or parsed.get("memo") or ""
                    if info:
                        return str(info).strip()
                # Raw data field (base64-encoded text in legacy format)
                raw = ix.get("data")
                if raw and isinstance(raw, str):
                    try:
                        import base64
                        decoded = base64.b64decode(raw + "==").decode("utf-8", errors="ignore").strip()
                        if decoded:
                            return decoded
                    except Exception as _e:
                        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    except Exception as exc:
        logger.warning("Failed to extract SPL Memo from tx: %s", exc)
    return None


def _normalize_invoice_memo(memo: Optional[str]) -> Optional[str]:
    """Normalize the documented invoice:<id> memo and legacy bare IDs."""
    if not isinstance(memo, str):
        return None
    value = memo.strip()
    if value.lower().startswith("invoice:"):
        value = value.split(":", 1)[1].strip()
    return value or None


def _record_observed_unallocated_transfer(
    signature: str,
    tx_result: Dict[str, Any],
    observed_memo: Optional[str],
    error_code: PaymentErrorCode,
    reason: str,
    *,
    db_conn=None,
) -> ReconciliationResult:
    """Persist a finalized, treasury-directed USDC transfer without a usable invoice.

    This path is for observer mode when the memo is absent, names no invoice, or
    points at an invoice that cannot accept this payment. It never upgrades the
    payment to realized revenue: a deterministic per-signature placeholder keeps
    the foreign key intact while the transfer remains UNALLOCATED and blocks
    controlled-Mainnet readiness.
    """
    meta = tx_result.get("meta") or {}
    slot = tx_result.get("slot")
    if meta.get("err") is not None:
        return ReconciliationResult(
            invoice_id="UNALLOCATED", invoice_status="UNKNOWN",
            reconciliation_status=ReconciliationStatus.ERROR,
            payment_status=PaymentStatus.INVALID, payment_signature=signature,
            amount_expected_base_units=None, amount_received_base_units=None,
            shortfall_base_units=None, excess_base_units=None,
            error_code=PaymentErrorCode.TX_FAILED,
            error_message="Failed on-chain transaction cannot be classified as an incoming payment.",
            network_validated=True, finalized=slot is not None,
        )
    if slot is None:
        return ReconciliationResult(
            invoice_id="UNALLOCATED", invoice_status="UNKNOWN",
            reconciliation_status=ReconciliationStatus.ERROR,
            payment_status=PaymentStatus.DETECTED, payment_signature=signature,
            amount_expected_base_units=None, amount_received_base_units=None,
            shortfall_base_units=None, excess_base_units=None,
            error_code=PaymentErrorCode.NOT_FINALIZED,
            error_message="Transaction is not finalized; unallocated accounting was not changed.",
            network_validated=True, finalized=False,
        )

    try:
        expected_address = get_treasury_usdc_address()
        expected_mint = _effective_usdc_mint()
    except Exception as exc:  # noqa: BLE001 - configuration failure is a hard stop
        expected_address, expected_mint = None, None
        logger.warning("Could not resolve treasury payment identity (%s).", type(exc).__name__)
    if not expected_address or not expected_mint:
        return ReconciliationResult(
            invoice_id="UNALLOCATED", invoice_status="UNKNOWN",
            reconciliation_status=ReconciliationStatus.ERROR,
            payment_status=PaymentStatus.INVALID, payment_signature=signature,
            amount_expected_base_units=None, amount_received_base_units=None,
            shortfall_base_units=None, excess_base_units=None,
            error_code=PaymentErrorCode.ACCOUNTING_LEDGER_UNAVAILABLE,
            error_message="Treasury USDC destination or mint is not configured; transfer was not classified.",
            network_validated=True, finalized=True,
        )

    amount_bu, mint_found, sender, recipient_found = _extract_usdc_transfer(
        tx_result, expected_address, expected_mint
    )
    if amount_bu is None or amount_bu <= 0:
        code = PaymentErrorCode.MALFORMED_TX if amount_bu is None else (
            PaymentErrorCode.WRONG_MINT if mint_found != expected_mint else PaymentErrorCode.WRONG_RECIPIENT
        )
        return ReconciliationResult(
            invoice_id="UNALLOCATED", invoice_status="UNKNOWN",
            reconciliation_status=ReconciliationStatus.ERROR,
            payment_status=PaymentStatus.INVALID, payment_signature=signature,
            amount_expected_base_units=None, amount_received_base_units=amount_bu,
            shortfall_base_units=None, excess_base_units=None,
            error_code=code,
            error_message="Transfer does not prove a positive USDC deposit to the configured treasury.",
            network_validated=True, recipient_validated=False,
            mint_validated=(mint_found == expected_mint), finalized=True,
        )
    if mint_found != expected_mint:
        return ReconciliationResult(
            invoice_id="UNALLOCATED", invoice_status="UNKNOWN",
            reconciliation_status=ReconciliationStatus.ERROR,
            payment_status=PaymentStatus.INVALID, payment_signature=signature,
            amount_expected_base_units=None, amount_received_base_units=amount_bu,
            shortfall_base_units=None, excess_base_units=None,
            error_code=PaymentErrorCode.WRONG_MINT,
            error_message="Transfer mint does not match the configured treasury USDC mint.",
            network_validated=True, mint_validated=False, finalized=True,
        )
    if not (
        recipient_found == expected_address
        or _is_ata_of_treasury(recipient_found, expected_address)
    ):
        return ReconciliationResult(
            invoice_id="UNALLOCATED", invoice_status="UNKNOWN",
            reconciliation_status=ReconciliationStatus.ERROR,
            payment_status=PaymentStatus.INVALID, payment_signature=signature,
            amount_expected_base_units=None, amount_received_base_units=amount_bu,
            shortfall_base_units=None, excess_base_units=None,
            error_code=PaymentErrorCode.WRONG_RECIPIENT,
            error_message="Transfer recipient does not match the configured treasury.",
            network_validated=True, recipient_validated=False,
            mint_validated=True, finalized=True,
        )

    import hashlib

    now = time.time()
    placeholder_id = "__unallocated__" + hashlib.sha256(
        signature.encode("utf-8")
    ).hexdigest()[:32]
    from database import get_db
    conn_ctx = db_conn if db_conn is not None else get_db()
    try:
        with (conn_ctx if db_conn is None else _noop_cm(db_conn)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """INSERT INTO invoices (
                       invoice_id, task_id, customer_id, amount, currency, status,
                       created_at, payment_network, payment_asset, payment_address,
                       expected_mint, payment_status, reconciliation_status
                   ) VALUES (?, NULL, NULL, 0, 'USDC', 'UNALLOCATED', ?, ?, 'USDC', ?, ?, 'INVALID', 'UNALLOCATED')
                   ON CONFLICT (invoice_id) DO NOTHING""",
                (placeholder_id, now, _network_label(), expected_address, expected_mint),
            )
            inserted = _record_payment_error(
                cursor,
                placeholder_id,
                signature,
                error_code,
                reason,
                PaymentStatus.INVALID,
                amount_base_units=amount_bu,
                mint=mint_found,
                sender=sender,
                recipient=recipient_found,
                slot=slot,
                observed_memo=observed_memo,
                reconciliation_status=ReconciliationStatus.UNALLOCATED,
            )
            if not _track_unallocated_payment(
                cursor, signature, amount_bu, mint_found, recipient_found,
                observed_memo, inserted,
            ):
                conn.rollback()
                return ReconciliationResult(
                    invoice_id="UNALLOCATED", invoice_status="UNKNOWN",
                    reconciliation_status=ReconciliationStatus.ERROR,
                    payment_status=PaymentStatus.INVALID, payment_signature=signature,
                    amount_expected_base_units=None, amount_received_base_units=amount_bu,
                    shortfall_base_units=None, excess_base_units=None,
                    error_code=PaymentErrorCode.ACCOUNTING_LEDGER_UNAVAILABLE,
                    error_message="Could not safely account for this unallocated payment.",
                    network_validated=True, mint_validated=True,
                    recipient_validated=True, finalized=True,
                )
            conn.commit()
    except Exception as exc:  # noqa: BLE001 - inability to persist must fail closed
        logger.error("Could not persist unallocated payment (%s).", type(exc).__name__)
        return ReconciliationResult(
            invoice_id="UNALLOCATED", invoice_status="UNKNOWN",
            reconciliation_status=ReconciliationStatus.ERROR,
            payment_status=PaymentStatus.INVALID, payment_signature=signature,
            amount_expected_base_units=None, amount_received_base_units=amount_bu,
            shortfall_base_units=None, excess_base_units=None,
            error_code=PaymentErrorCode.ACCOUNTING_LEDGER_UNAVAILABLE,
            error_message="Unallocated payment accounting persistence failed.",
            network_validated=True, mint_validated=True,
            recipient_validated=True, finalized=True,
        )

    return ReconciliationResult(
        invoice_id="UNALLOCATED",
        invoice_status="UNALLOCATED",
        reconciliation_status=ReconciliationStatus.UNALLOCATED,
        payment_status=PaymentStatus.INVALID,
        payment_signature=signature,
        amount_expected_base_units=None,
        amount_received_base_units=amount_bu,
        shortfall_base_units=None,
        excess_base_units=None,
        error_code=error_code,
        error_message=reason,
        network_validated=True,
        recipient_validated=True,
        mint_validated=True,
        amount_validated=False,
        finalized=True,
    )


# ---------------------------------------------------------------------------
# Core reconciliation logic
# ---------------------------------------------------------------------------

def reconcile_payment(
    invoice_id,
    signature: str,
    *,
    db_conn=None,
    rpc_url=None,
    _prefetched_tx: Optional[Dict[str, Any]] = None,
):
    from database import get_db
    # OBSERVER MODE: when invoice_id is None, discover from SPL Memo then delegate.
    if invoice_id is None:
        effective_rpc = rpc_url or SOLANA_RPC_URL
        try:
            _assert_devnet_rpc(effective_rpc)
        except ReconciliationError as exc:
            return ReconciliationResult(
                invoice_id="UNKNOWN", invoice_status="UNKNOWN",
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=None, amount_received_base_units=None,
                shortfall_base_units=None, excess_base_units=None,
                error_code=PaymentErrorCode.MAINNET_REJECTED,
                error_message=str(exc), network_validated=False,
            )
        try:
            tx_result = _rpc_get_transaction(signature, effective_rpc)
        except ReconciliationError as exc:
            return ReconciliationResult(
                invoice_id="UNKNOWN", invoice_status="UNKNOWN",
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=None, amount_received_base_units=None,
                shortfall_base_units=None, excess_base_units=None,
                error_code=PaymentErrorCode.RPC_FAILURE,
                error_message=str(exc), network_validated=True,
            )
        if tx_result is None:
            return ReconciliationResult(
                invoice_id="UNKNOWN", invoice_status="UNKNOWN",
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=None, amount_received_base_units=None,
                shortfall_base_units=None, excess_base_units=None,
                error_code=PaymentErrorCode.INVALID_SIGNATURE_FORMAT,
                error_message="Transaction not found on-chain", network_validated=True,
            )
        memo_found = _normalize_invoice_memo(_extract_spl_memo(tx_result))
        if not memo_found:
            return _record_observed_unallocated_transfer(
                signature,
                tx_result,
                None,
                PaymentErrorCode.NO_INVOICE_MEMO,
                "Validated treasury USDC transfer has no invoice memo; held as UNALLOCATED.",
                db_conn=db_conn,
            )

        # Observer mode must not silently drop valid treasury deposits whose memo
        # references no invoice, a cancelled/expired invoice, or an invoice already
        # paid by another signature. Only an exact replay of the paid signature
        # proceeds through the idempotent normal path.
        try:
            invoice_ctx = get_db() if db_conn is None else _noop_cm(db_conn)
            with invoice_ctx as conn:
                invoice_row = conn.execute(
                    "SELECT status, payment_signature FROM invoices WHERE invoice_id = ?",
                    (memo_found,),
                ).fetchone()
        except Exception as exc:  # noqa: BLE001 - can't prove invoice state
            return ReconciliationResult(
                invoice_id=memo_found, invoice_status="UNKNOWN",
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.INVALID, payment_signature=signature,
                amount_expected_base_units=None, amount_received_base_units=None,
                shortfall_base_units=None, excess_base_units=None,
                error_code=PaymentErrorCode.ACCOUNTING_LEDGER_UNAVAILABLE,
                error_message=f"Invoice lookup unavailable ({type(exc).__name__}); no remapping performed.",
                network_validated=True,
            )

        if not invoice_row:
            return _record_observed_unallocated_transfer(
                signature,
                tx_result,
                memo_found,
                PaymentErrorCode.INVOICE_NOT_FOUND,
                "Validated treasury USDC transfer memo references no existing invoice; held as UNALLOCATED.",
                db_conn=db_conn,
            )
        invoice_state = dict(invoice_row)
        status = str(invoice_state.get("status") or "").upper()
        if status != "OPEN" and not (
            status == "PAID" and invoice_state.get("payment_signature") == signature
        ):
            if status == "PAID":
                code = PaymentErrorCode.INVOICE_ALREADY_PAID
                reason = "Validated treasury USDC transfer targets an invoice paid by another signature; held as UNALLOCATED."
            elif status == "CANCELLED":
                code = PaymentErrorCode.INVOICE_CANCELLED
                reason = "Validated treasury USDC transfer targets a cancelled invoice; held as UNALLOCATED."
            elif status == "EXPIRED":
                code = PaymentErrorCode.INVOICE_EXPIRED
                reason = "Validated treasury USDC transfer targets an expired invoice; held as UNALLOCATED."
            else:
                code = PaymentErrorCode.INVOICE_NOT_FOUND
                reason = "Validated treasury USDC transfer targets an invoice not open for payment; held as UNALLOCATED."
            return _record_observed_unallocated_transfer(
                signature, tx_result, memo_found, code, reason, db_conn=db_conn
            )

        return reconcile_payment(
            invoice_id=memo_found,
            signature=signature,
            db_conn=db_conn,
            rpc_url=rpc_url,
            _prefetched_tx=tx_result,
        )

    effective_rpc = rpc_url or SOLANA_RPC_URL

    # --- 0. Network safety guard ---
    try:
        _assert_devnet_rpc(effective_rpc)
    except ReconciliationError as exc:
        return ReconciliationResult(
            invoice_id=invoice_id,
            invoice_status="UNKNOWN",
            reconciliation_status=ReconciliationStatus.ERROR,
            payment_status=PaymentStatus.INVALID,
            payment_signature=signature,
            amount_expected_base_units=None,
            amount_received_base_units=None,
            shortfall_base_units=None,
            excess_base_units=None,
            error_code=PaymentErrorCode.MAINNET_REJECTED,
            error_message=str(exc),
            network_validated=False,
        )

    def _open_conn():
        if db_conn is not None:
            return db_conn, False  # don't close injected conn
        return get_db().__enter__(), True  # will close

    conn, _should_close = _open_conn()

    try:
        cursor = conn.cursor()

        # --- 1. Fetch invoice ---
        cursor.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,))
        row = cursor.fetchone()
        if row is None:
            _record_payment_error(
                cursor, invoice_id, signature,
                PaymentErrorCode.INVOICE_NOT_FOUND,
                "Invoice not found",
                PaymentStatus.INVALID,
            )
            conn.commit()
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status="NOT_FOUND",
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=None,
                amount_received_base_units=None,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.INVOICE_NOT_FOUND,
                error_message="Invoice not found",
                network_validated=True,
            )

        invoice = dict(row)
        invoice_status = invoice.get("status", InvoiceStatus.DRAFT)
        expected_address = invoice.get("payment_address") or _resolve_treasury_usdc_address()
        expected_mint = invoice.get("expected_mint") or _effective_usdc_mint()
        expected_amount_bu = invoice.get("expected_amount_base_units")
        expires_at = invoice.get("expires_at")

        # --- 2. State machine guards ---
        if invoice_status == InvoiceStatus.PAID:
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status=invoice_status,
                reconciliation_status=ReconciliationStatus.RECONCILED,
                payment_status=PaymentStatus.EXACT,
                payment_signature=invoice.get("payment_signature"),
                amount_expected_base_units=expected_amount_bu,
                amount_received_base_units=None,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.INVOICE_ALREADY_PAID,
                error_message="Invoice already paid — no action taken",
                network_validated=True,
                recipient_validated=True,
                mint_validated=True,
                amount_validated=True,
                finalized=True,
            )

        if invoice_status == InvoiceStatus.CANCELLED:
            _record_payment_error(
                cursor, invoice_id, signature,
                PaymentErrorCode.INVOICE_CANCELLED,
                "Invoice is CANCELLED — reconciliation blocked",
                PaymentStatus.INVALID,
            )
            conn.commit()
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status=invoice_status,
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=expected_amount_bu,
                amount_received_base_units=None,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.INVOICE_CANCELLED,
                error_message="Invoice is CANCELLED",
                network_validated=True,
            )

        now = time.time()

        # --- 3. Expiration check (applies to OPEN invoices) ---
        is_expired = (
            invoice_status == InvoiceStatus.EXPIRED
            or (expires_at is not None and now > expires_at)
        )

        if is_expired and invoice_status != InvoiceStatus.EXPIRED:
            # Mark as expired in DB
            cursor.execute(
                "UPDATE invoices SET status = ? WHERE invoice_id = ?",
                (InvoiceStatus.EXPIRED, invoice_id),
            )
            invoice_status = InvoiceStatus.EXPIRED

        # --- 4. Duplicate signature check ---
        cursor.execute(
            "SELECT payment_id, status FROM invoice_payments WHERE signature = ?",
            (signature,),
        )
        existing_payment = cursor.fetchone()
        if existing_payment is not None:
            ep = dict(existing_payment)
            conn.commit()
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status=invoice_status,
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=ep.get("status", PaymentStatus.INVALID),
                payment_signature=signature,
                amount_expected_base_units=expected_amount_bu,
                amount_received_base_units=None,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.DUPLICATE_SIGNATURE,
                error_message="Signature already processed — idempotent, no credit",
                network_validated=True,
            )

        # --- 5. Fetch transaction from RPC (READ-ONLY) ---
        # Observer mode already fetched this immutable transaction; reuse that
        # evidence rather than issuing a second RPC request with a new failure mode.
        if _prefetched_tx is not None:
            tx_result = _prefetched_tx
        else:
            try:
                tx_result = _rpc_get_transaction(signature, effective_rpc)
            except ReconciliationError as exc:
                # P-2: transient — do not record the signature, so a retry can credit it.
                conn.commit()
                return ReconciliationResult(
                    invoice_id=invoice_id,
                    invoice_status=invoice_status,
                    reconciliation_status=ReconciliationStatus.ERROR,
                    payment_status=PaymentStatus.INVALID,
                    payment_signature=signature,
                    amount_expected_base_units=expected_amount_bu,
                    amount_received_base_units=None,
                    shortfall_base_units=None,
                    excess_base_units=None,
                    error_code=PaymentErrorCode.RPC_FAILURE,
                    error_message=str(exc),
                    network_validated=True,
                )

        # --- 6. Transaction existence ---
        if tx_result is None:
            # P-2: possibly not yet visible — do not record, keep it retryable.
            conn.commit()
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status=invoice_status,
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=expected_amount_bu,
                amount_received_base_units=None,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.INVALID_SIGNATURE_FORMAT,
                error_message="Transaction not found on-chain (signature may be wrong or tx dropped)",
                network_validated=True,
            )

        # --- 7. Transaction success / not failed ---
        meta = tx_result.get("meta") or {}
        tx_err = meta.get("err")
        if tx_err is not None:
            _record_payment_error(
                cursor, invoice_id, signature,
                PaymentErrorCode.TX_FAILED,
                f"Transaction failed on-chain: {tx_err}",
                PaymentStatus.INVALID,
            )
            conn.commit()
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status=invoice_status,
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=expected_amount_bu,
                amount_received_base_units=None,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.TX_FAILED,
                error_message=f"Transaction failed on-chain: {tx_err}",
                network_validated=True,
            )

        # --- 8. Finalization check ---
        # We use slot presence as proxy for finalized commitment
        tx_slot = tx_result.get("slot")
        is_finalized = tx_slot is not None

        if not is_finalized:
            # Finalization is transient state, not a terminal payment decision.
            # Do not create invoice_payments row for this signature: a later
            # finalized retry must be able to verify and settle it normally.
            conn.commit()
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status=invoice_status,
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.DETECTED,
                payment_signature=signature,
                amount_expected_base_units=expected_amount_bu,
                amount_received_base_units=None,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.NOT_FINALIZED,
                error_message="Transaction not yet finalized — retry later",
                network_validated=True,
                finalized=False,
            )

        # --- 9. Extract USDC transfer from transaction ---
        # Two-pass extraction:
        #   amount_bu=None  → no SPL transfer found at all → MALFORMED_TX
        #   amount_bu=0     → SPL transfer found but wrong mint/recipient → further validation below
        #   amount_bu>0     → valid transfer to expected recipient found
        amount_bu, mint_found, sender, recipient_found = _extract_usdc_transfer(
            tx_result, expected_address, expected_mint
        )

        if amount_bu is None:
            _record_payment_error(
                cursor, invoice_id, signature,
                PaymentErrorCode.MALFORMED_TX,
                "No SPL Token transfer found in transaction",
                PaymentStatus.INVALID,
            )
            conn.commit()
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status=invoice_status,
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=expected_amount_bu,
                amount_received_base_units=None,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.MALFORMED_TX,
                error_message="No SPL Token transferChecked instruction found",
                network_validated=True,
                finalized=True,
            )

        # --- 10. Mint validation ---
        # Fail-closed: if mint doesn't match, reject with WRONG_MINT
        mint_ok = (mint_found == expected_mint)
        if not mint_ok:
            _record_payment_error(
                cursor, invoice_id, signature,
                PaymentErrorCode.WRONG_MINT,
                f"Wrong mint: got {mint_found}, expected {expected_mint}",
                PaymentStatus.INVALID,
                amount_base_units=amount_bu,
                mint=mint_found,
                sender=sender,
                recipient=recipient_found,
                slot=tx_slot,
            )
            conn.commit()
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status=invoice_status,
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=expected_amount_bu,
                amount_received_base_units=amount_bu,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.WRONG_MINT,
                error_message=f"Wrong mint: got {mint_found}, expected {expected_mint}",
                network_validated=True,
                mint_validated=False,
                finalized=True,
            )

        # --- 11. Recipient validation ---
        # C1/C2/C3: Fail-closed if recipient=None (cannot determine destination safely).
        # The amount_bu may be 0 here if the transfer went to a wrong recipient.
        # We use recipient_found for error reporting.
        # Note: recipient_found is the ATA. We check that expected_address is the treasury.
        recipient_ok = (
            recipient_found == expected_address
            or _is_ata_of_treasury(recipient_found, expected_address)
        )
        if not recipient_ok:
            _record_payment_error(
                cursor, invoice_id, signature,
                PaymentErrorCode.WRONG_RECIPIENT,
                f"Wrong recipient: got {recipient_found}, expected {expected_address}",
                PaymentStatus.INVALID,
                amount_base_units=amount_bu,
                mint=mint_found,
                sender=sender,
                recipient=recipient_found,
                slot=tx_slot,
            )
            conn.commit()
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status=invoice_status,
                reconciliation_status=ReconciliationStatus.ERROR,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=expected_amount_bu,
                amount_received_base_units=amount_bu,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.WRONG_RECIPIENT,
                error_message=f"Wrong recipient: got {recipient_found}, expected {expected_address}",
                network_validated=True,
                mint_validated=True,
                recipient_validated=False,
                finalized=True,
            )

        # --- 12. SPL Memo validation (Phase 5) ---
        # A valid USDC transfer without a matching Memo is UNALLOCATED — not credited to any invoice.
        memo_found = _normalize_invoice_memo(_extract_spl_memo(tx_result))
        if memo_found is None:
            inserted = _record_payment_error(
                cursor, invoice_id, signature,
                PaymentErrorCode.MALFORMED_TX,
                "SPL Memo absent — cannot deterministically link payment to invoice",
                PaymentStatus.INVALID,
                amount_base_units=amount_bu,
                mint=mint_found,
                sender=sender,
                recipient=recipient_found,
                slot=tx_slot,
                reconciliation_status=ReconciliationStatus.UNALLOCATED,
            )
            if not _track_unallocated_payment(
                cursor, signature, amount_bu, mint_found, recipient_found, None, inserted
            ):
                conn.rollback()
                return ReconciliationResult(
                    invoice_id=invoice_id, invoice_status=invoice_status,
                    reconciliation_status=ReconciliationStatus.ERROR,
                    payment_status=PaymentStatus.INVALID, payment_signature=signature,
                    amount_expected_base_units=expected_amount_bu,
                    amount_received_base_units=amount_bu, shortfall_base_units=None,
                    excess_base_units=None,
                    error_code=PaymentErrorCode.ACCOUNTING_LEDGER_UNAVAILABLE,
                    error_message="Could not safely account for the unallocated payment.",
                    network_validated=True, finalized=True,
                )
            conn.commit()
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status=invoice_status,
                reconciliation_status=ReconciliationStatus.UNALLOCATED,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=expected_amount_bu,
                amount_received_base_units=amount_bu,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.MALFORMED_TX,
                error_message="SPL Memo absent — transfer classified as UNALLOCATED",
                network_validated=True,
                mint_validated=True,
                recipient_validated=True,
                finalized=True,
            )

        if memo_found.strip() != str(invoice_id).strip():
            inserted = _record_payment_error(
                cursor, invoice_id, signature,
                PaymentErrorCode.MALFORMED_TX,
                f"SPL Memo mismatch: got '{memo_found}', expected invoice_id '{invoice_id}'",
                PaymentStatus.INVALID,
                amount_base_units=amount_bu,
                mint=mint_found,
                sender=sender,
                recipient=recipient_found,
                slot=tx_slot,
                observed_memo=memo_found,
                reconciliation_status=ReconciliationStatus.UNALLOCATED,
            )
            if not _track_unallocated_payment(
                cursor, signature, amount_bu, mint_found, recipient_found, memo_found, inserted
            ):
                conn.rollback()
                return ReconciliationResult(
                    invoice_id=invoice_id, invoice_status=invoice_status,
                    reconciliation_status=ReconciliationStatus.ERROR,
                    payment_status=PaymentStatus.INVALID, payment_signature=signature,
                    amount_expected_base_units=expected_amount_bu,
                    amount_received_base_units=amount_bu, shortfall_base_units=None,
                    excess_base_units=None,
                    error_code=PaymentErrorCode.ACCOUNTING_LEDGER_UNAVAILABLE,
                    error_message="Could not safely account for the unallocated payment.",
                    network_validated=True, finalized=True,
                )
            conn.commit()
            return ReconciliationResult(
                invoice_id=invoice_id,
                invoice_status=invoice_status,
                reconciliation_status=ReconciliationStatus.UNALLOCATED,
                payment_status=PaymentStatus.INVALID,
                payment_signature=signature,
                amount_expected_base_units=expected_amount_bu,
                amount_received_base_units=amount_bu,
                shortfall_base_units=None,
                excess_base_units=None,
                error_code=PaymentErrorCode.MALFORMED_TX,
                error_message=f"SPL Memo '{memo_found}' does not match invoice_id — transfer classified as UNALLOCATED",
                network_validated=True,
                mint_validated=True,
                recipient_validated=True,
                finalized=True,
            )

        # --- 13. Amount validation ---
        final_payment_status: PaymentStatus
        final_reconciliation_status: ReconciliationStatus
        error_code: Optional[str] = None
        error_message: Optional[str] = None
        shortfall: Optional[int] = None
        excess: Optional[int] = None
        amount_validated = False

        if expected_amount_bu is None or int(expected_amount_bu) <= 0:
            # An invoice without a positive canonical amount cannot be settled.
            # Preserve the finalized treasury deposit as UNALLOCATED so it cannot
            # be credited as reconciled cash or realized revenue until reviewed.
            final_payment_status = PaymentStatus.INVALID
            final_reconciliation_status = ReconciliationStatus.UNALLOCATED
            error_code = PaymentErrorCode.INVOICE_AMOUNT_NOT_CONFIGURED
            error_message = (
                "Invoice has no positive expected_amount_base_units; "
                "deposit held as UNALLOCATED pending operator correction."
            )
            amount_validated = False
        elif amount_bu < expected_amount_bu:
            shortfall = expected_amount_bu - amount_bu
            final_payment_status = PaymentStatus.UNDERPAID
            final_reconciliation_status = ReconciliationStatus.ERROR
            error_code = PaymentErrorCode.UNDERPAID
            error_message = (
                f"Underpaid: received {amount_bu} base units, "
                f"expected {expected_amount_bu} (shortfall {shortfall})"
            )
        elif amount_bu > expected_amount_bu:
            excess = amount_bu - expected_amount_bu
            final_payment_status = PaymentStatus.OVERPAID
            final_reconciliation_status = ReconciliationStatus.ERROR
            error_code = PaymentErrorCode.OVERPAID
            error_message = (
                f"Overpaid: received {amount_bu} base units, "
                f"expected {expected_amount_bu} (excess {excess}). MANUAL_REVIEW required."
            )
        else:
            final_payment_status = PaymentStatus.EXACT
            final_reconciliation_status = ReconciliationStatus.RECONCILED
            amount_validated = True

        # --- 13. Late payment override ---
        if is_expired and final_payment_status == PaymentStatus.EXACT:
            final_payment_status = PaymentStatus.LATE
            final_reconciliation_status = ReconciliationStatus.ERROR
            error_code = PaymentErrorCode.LATE_PAYMENT
            error_message = (
                "Payment arrived after invoice expiry. "
                "Invoice remains EXPIRED. Manual review required."
            )
            amount_validated = False

        # --- 14. Record in invoice_payments ---
        payment_id = f"pay_{uuid.uuid4().hex[:12]}"
        detected_at = now
        finalized_at = now if is_finalized else None

        cursor.execute(
            """
            INSERT INTO invoice_payments (
                payment_id, invoice_id, signature, amount_base_units, mint,
                sender, recipient, slot, status, detected_at, finalized_at,
                reconciliation_status, error_code, error_message, observed_memo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payment_id,
                invoice_id,
                signature,
                amount_bu,
                mint_found,
                sender,
                recipient_found,
                tx_slot,
                final_payment_status,
                detected_at,
                finalized_at,
                final_reconciliation_status,
                error_code,
                error_message,
                memo_found,
            ),
        )

        # Known finalized treasury deposits that cannot settle the invoice
        # remain visible as invoice errors, but their liquidity must be held in
        # the unallocated bucket. The UPDATE is in this same transaction and is
        # idempotent on first INSERT only.
        if (
            (
                final_reconciliation_status == ReconciliationStatus.ERROR
                and error_code in {
                    PaymentErrorCode.UNDERPAID,
                    PaymentErrorCode.OVERPAID,
                    PaymentErrorCode.LATE_PAYMENT,
                }
            )
            or (
                final_reconciliation_status == ReconciliationStatus.UNALLOCATED
                and error_code == PaymentErrorCode.INVOICE_AMOUNT_NOT_CONFIGURED
            )
        ):
            if not _track_unallocated_payment(
                cursor,
                signature,
                amount_bu,
                mint_found,
                recipient_found,
                memo_found,
                inserted=True,
            ):
                conn.rollback()
                return ReconciliationResult(
                    invoice_id=invoice_id,
                    invoice_status=invoice_status,
                    reconciliation_status=ReconciliationStatus.ERROR,
                    payment_status=PaymentStatus.INVALID,
                    payment_signature=signature,
                    amount_expected_base_units=expected_amount_bu,
                    amount_received_base_units=amount_bu,
                    shortfall_base_units=shortfall,
                    excess_base_units=excess,
                    error_code=PaymentErrorCode.ACCOUNTING_LEDGER_UNAVAILABLE,
                    error_message="Could not safely account for the unresolved finalized deposit.",
                    network_validated=True,
                    mint_validated=True,
                    recipient_validated=True,
                    finalized=True,
                )

        from database import log_workflow_event
        log_workflow_event(
            event_type="PAYMENT_OBSERVED",
            task_id=invoice.get("task_id", ""),
            client_id=invoice.get("customer_id", ""),
            details={
                "signature": signature,
                "amount_base_units": amount_bu,
                "mint": mint_found,
                "payment_status": str(final_payment_status),
                "reconciliation_status": str(final_reconciliation_status)
            },
            conn=conn
        )

        # --- 15. Update invoice if PAID ---
        if (
            final_payment_status == PaymentStatus.EXACT
            and final_reconciliation_status == ReconciliationStatus.RECONCILED
            and not is_expired
        ):
            cursor.execute(
                """
                UPDATE invoices
                SET status = ?,
                    payment_status = ?,
                    payment_signature = ?,
                    confirmed_at = ?,
                    reconciliation_status = ?,
                    paid_at = ?
                WHERE invoice_id = ?
                """,
                (
                    InvoiceStatus.PAID,
                    PaymentStatus.EXACT,
                    signature,
                    now,
                    ReconciliationStatus.RECONCILED,
                    now,
                    invoice_id,
                ),
            )
            # --- 15b. Credit on-chain reconciled balance (Phase 5) ---
            # This is the ONLY place where a confirmed on-chain payment increments
            # on_chain_reconciled_bu. Virtual seed is never modified here.
            cursor.execute(
                """
                UPDATE treasury_allocations
                SET on_chain_reconciled_bu = on_chain_reconciled_bu + ?,
                    updated_at = ?
                WHERE id = 'default_treasury'
                """,
                (amount_bu, now),
            )
            # Record realized revenue now that payment is reconciled
            # We pass the cursor to execute everything in a single atomic transaction (Fixes A4)
            from economy import record_realized_revenue_from_reconciled_payment
            try:
                revenue_recorded = record_realized_revenue_from_reconciled_payment(
                    invoice_id, signature, cursor=cursor
                )
            except Exception as exc:  # noqa: BLE001 - accounting is part of payment commit
                conn.rollback()
                logger.error(
                    "Revenue recognition failed for payment %s (%s); transaction rolled back.",
                    signature,
                    type(exc).__name__,
                )
                return ReconciliationResult(
                    invoice_id=invoice_id,
                    invoice_status="UNKNOWN",
                    reconciliation_status=ReconciliationStatus.ERROR,
                    payment_status=PaymentStatus.INVALID,
                    payment_signature=signature,
                    amount_expected_base_units=expected_amount_bu,
                    amount_received_base_units=amount_bu,
                    shortfall_base_units=shortfall,
                    excess_base_units=excess,
                    error_code=PaymentErrorCode.ACCOUNTING_LEDGER_UNAVAILABLE,
                    error_message="Canonical revenue recognition failed; no payment credit was committed.",
                    network_validated=True,
                    mint_validated=True,
                    recipient_validated=True,
                    amount_validated=amount_validated,
                    finalized=True,
                )
            if not revenue_recorded:
                conn.rollback()
                logger.error(
                    "Revenue recognition declined payment %s; transaction rolled back.",
                    signature,
                )
                return ReconciliationResult(
                    invoice_id=invoice_id,
                    invoice_status="UNKNOWN",
                    reconciliation_status=ReconciliationStatus.ERROR,
                    payment_status=PaymentStatus.INVALID,
                    payment_signature=signature,
                    amount_expected_base_units=expected_amount_bu,
                    amount_received_base_units=amount_bu,
                    shortfall_base_units=shortfall,
                    excess_base_units=excess,
                    error_code=PaymentErrorCode.ACCOUNTING_LEDGER_UNAVAILABLE,
                    error_message="Canonical revenue recognition declined; no payment credit was committed.",
                    network_validated=True,
                    mint_validated=True,
                    recipient_validated=True,
                    amount_validated=amount_validated,
                    finalized=True,
                )

            # Invoice, payment row, reconciled treasury and realized revenue
            # form one atomic transaction. Any ledger refusal above rolls them back.
            conn.commit()

        else:
            # Update reconciliation status and payment_status without marking PAID
            cursor.execute(
                """
                UPDATE invoices
                SET payment_status = ?,
                    reconciliation_status = ?
                WHERE invoice_id = ?
                """,
                (final_payment_status, final_reconciliation_status, invoice_id),
            )
            conn.commit()


        return ReconciliationResult(
            invoice_id=invoice_id,
            invoice_status=(
                InvoiceStatus.PAID
                if final_payment_status == PaymentStatus.EXACT
                and not is_expired
                else invoice_status
            ),
            reconciliation_status=final_reconciliation_status,
            payment_status=final_payment_status,
            payment_signature=signature,
            amount_expected_base_units=expected_amount_bu,
            amount_received_base_units=amount_bu,
            shortfall_base_units=shortfall,
            excess_base_units=excess,
            error_code=error_code,
            error_message=error_message,
            network_validated=True,
            recipient_validated=recipient_ok,
            mint_validated=mint_ok,
            amount_validated=amount_validated,
            finalized=is_finalized,
        )

    finally:
        # Never close an injected connection (test fixture manages lifecycle)
        if _should_close and conn is not None:
            try:
                conn.close()
            except Exception as _close_exc:
                logger.debug("Suppressed error closing reconciliation DB conn: %s", _close_exc)



def _is_ata_of_treasury(recipient_account: str, treasury_address: str) -> bool:
    """
    Check if recipient_account is the ATA (Associated Token Account) of the treasury.

    In Solana SPL Token transfers, the destination of a transferChecked instruction
    is always an ATA — never the owner wallet directly. We perform a READ-ONLY
    on-chain getAccountInfo lookup to verify:
      1. The account is a valid SPL Token account.
      2. Its 'owner' field matches treasury_address.

    No signing, no broadcasting, no private-key access.
    Falls back to False on any RPC error (fail-closed).
    """
    import json
    import urllib.request

    # Also accept direct equality for legacy tests / mock paths
    if recipient_account == treasury_address:
        return True

    try:
        from config import config
        from security.network import assert_readonly_rpc_allowed

        # Use the same configured endpoint as reconciliation and enforce the
        # central allowlist even when this helper is called independently.
        rpc_url = str(config.SOLANA_RPC_URL or SOLANA_RPC_URL or "https://api.devnet.solana.com")
        assert_readonly_rpc_allowed(rpc_url)
        body = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getAccountInfo",
            "params": [recipient_account, {"encoding": "jsonParsed"}],
        }).encode()
        req = urllib.request.Request(
            rpc_url, data=body, headers={"Content-Type": "application/json"}
        )
        with urlopen_no_redirect(req, timeout=10) as resp:
            data = json.loads(resp.read())

        value = (data.get("result") or {}).get("value") or {}
        acct_data = value.get("data") or {}
        if not isinstance(acct_data, dict):
            return False
        parsed = acct_data.get("parsed") or {}
        info = parsed.get("info") or {}
        actual_owner = info.get("owner", "")
        return actual_owner == treasury_address

    except Exception as exc:  # noqa: BLE001
        logger.warning("_is_ata_of_treasury RPC lookup failed (fail-closed): %s", exc)
        return False



def _track_unallocated_payment(
    cursor,
    signature: str,
    amount_base_units: Optional[int],
    mint: Optional[str],
    recipient: Optional[str],
    observed_memo: Optional[str],
    inserted: bool,
) -> bool:
    """Track a validated-but-unmatched transfer without making it spendable.

    The unallocated ledger is credited only on the first successful payment-row
    insert. A duplicate signature must not increase the balance a second time.
    """
    row = cursor.execute(
        """SELECT amount_base_units, mint, recipient, observed_memo,
                  reconciliation_status, error_code, slot
           FROM invoice_payments WHERE signature = ?""",
        (signature,),
    ).fetchone()
    if not row:
        return False

    reconciliation_status = str(row["reconciliation_status"] or "").upper()
    error_code = str(row["error_code"] or "").upper()
    # Under/over/late payments are known deposits but cannot settle the invoice.
    # Keep them in the isolated unallocated balance while leaving the invoice
    # reconciliation state as ERROR so they require explicit human resolution.
    financially_unallocated = reconciliation_status == "UNALLOCATED"
    unresolved_amount_error = (
        reconciliation_status == "ERROR"
        and error_code in {"UNDERPAID", "OVERPAID", "LATE_PAYMENT"}
        and row["slot"] is not None
    )
    if not (financially_unallocated or unresolved_amount_error):
        return False
    if (
        row["amount_base_units"] != amount_base_units
        or row["mint"] != mint
        or row["recipient"] != recipient
        or row["observed_memo"] != observed_memo
    ):
        return False

    amount = int(amount_base_units or 0)
    if not inserted or amount <= 0:
        return True

    cursor.execute(
        """UPDATE treasury_allocations
           SET unallocated_onchain_funds_bu = unallocated_onchain_funds_bu + ?,
               updated_at = ?
           WHERE id = 'default_treasury'""",
        (amount, time.time()),
    )
    return cursor.rowcount == 1


def _record_payment_error(
    cursor,
    invoice_id: str,
    signature: str,
    error_code: str,
    error_message: str,
    status: str,
    amount_base_units: Optional[int] = None,
    mint: Optional[str] = None,
    sender: Optional[str] = None,
    recipient: Optional[str] = None,
    slot: Optional[int] = None,
    observed_memo: Optional[str] = None,
    reconciliation_status: Optional[str] = None,
) -> bool:
    """Insert a record; preserve terminal reconciliation status and memo evidence."""
    payment_id = f"pay_{uuid.uuid4().hex[:12]}"
    now = time.time()
    inserted = False
    try:
        cursor.execute(
            """
            INSERT INTO invoice_payments (
                payment_id, invoice_id, signature, amount_base_units, mint,
                sender, recipient, slot, status, detected_at, finalized_at,
                reconciliation_status, error_code, error_message, observed_memo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (signature) DO NOTHING
            """,
            (
                payment_id,
                invoice_id,
                signature,
                amount_base_units,
                mint,
                sender,
                recipient,
                slot,
                status,
                now,
                None,
                reconciliation_status or ReconciliationStatus.ERROR,
                error_code,
                error_message,
                observed_memo,
            ),
        )
        inserted = cursor.rowcount == 1
    except Exception as exc:
        logger.warning("Failed to record payment error: %s", exc)
    return inserted


# ---------------------------------------------------------------------------
# Invoice creation helper
# ---------------------------------------------------------------------------

def create_invoice_with_payment_instructions(
    task_id: str,
    customer_id: str,
    amount_usdc: float,
    currency: str = "USDC",
    description: Optional[str] = None,
    expires_in_seconds: int = 3600,
    idempotency_key: Optional[str] = None,
    *,
    db_conn=None,
) -> Dict[str, Any]:
    """
    Create an invoice record with Solana payment instructions.

    - Does NOT send any transaction.
    - Does NOT sign anything.
    - Does NOT access private keys.
    - Idempotent: same idempotency_key returns existing invoice.

    Returns a dict with invoice_id and payment_instructions.
    """
    from database import get_db

    if currency.upper() != "USDC":
        raise ValueError("Only USDC invoices are supported in Phase 3.")

    amount_bu = int(round(amount_usdc * USDC_FACTOR))
    if amount_bu <= 0:
        raise ValueError("Amount must be positive.")

    now = time.time()
    expires_at = now + expires_in_seconds if expires_in_seconds else None

    conn_ctx = db_conn if db_conn is not None else get_db()

    with (conn_ctx if db_conn is None else _noop_cm(db_conn)) as conn:
        cursor = conn.cursor()

        # Idempotency check
        if idempotency_key:
            cursor.execute(
                "SELECT * FROM invoices WHERE idempotency_key = ?",
                (idempotency_key,),
            )
            existing = cursor.fetchone()
            if existing:
                inv = dict(existing)
                return {
                    "invoice_id": inv["invoice_id"],
                    "status": inv["status"],
                    "already_existed": True,
                    "payment_instructions": _build_payment_instructions(inv, amount_bu),
                }

        invoice_id = f"inv_{uuid.uuid4().hex[:16]}"
        treasury_address = _resolve_treasury_usdc_address()
        cursor.execute(
            """
            INSERT INTO invoices (
                invoice_id, task_id, customer_id, amount, currency, status,
                created_at, paid_at, idempotency_key,
                payment_network, payment_asset, payment_address,
                expected_amount_base_units, expected_mint,
                payment_status, payment_signature, confirmed_at,
                expires_at, reconciliation_status
            ) VALUES (
                ?, ?, ?, ?, ?, 'OPEN',
                ?, NULL, ?,
                ?, 'USDC', ?,
                ?, ?,
                'PENDING', NULL, NULL,
                ?, 'PENDING'
            )
            """,
            (
                invoice_id,
                task_id,
                customer_id,
                amount_usdc,
                currency,
                now,
                idempotency_key,
                _network_label(),
                treasury_address,
                amount_bu,
                _effective_usdc_mint(),
                expires_at,
            ),
        )
        conn.commit()

        inv = {
            "invoice_id": invoice_id,
            "expected_amount_base_units": amount_bu,
            "payment_address": treasury_address,
            "expected_mint": _effective_usdc_mint(),
            "expires_at": expires_at,
        }

        return {
            "invoice_id": invoice_id,
            "status": "OPEN",
            "already_existed": False,
            "payment_instructions": _build_payment_instructions(inv, amount_bu),
        }


def _build_payment_instructions(inv: Dict[str, Any], amount_bu: int) -> Dict[str, Any]:
    """Build payment instructions dict from invoice record.

    The network label/mint of an EXISTING invoice come from the stored record
    (an invoice belongs to the network it was created on); fresh invoices fall
    back to the configured network, so a Mainnet deployment never emits the
    devnet mint again.
    """
    return {
        "payment_network": inv.get("payment_network") or _network_label(),
        "payment_asset": "USDC",
        "payment_address": inv.get("payment_address") or _resolve_treasury_usdc_address(),
        "expected_amount_usdc": amount_bu / USDC_FACTOR,
        "expected_amount_base_units": amount_bu,
        "expected_mint": inv.get("expected_mint") or _effective_usdc_mint(),
        "expires_at": inv.get("expires_at"),
        "memo_hint": f"invoice:{inv['invoice_id']}",
    }


class _noop_cm:
    """Context manager that wraps an existing connection without closing it."""
    def __init__(self, conn):
        self._conn = conn
    def __enter__(self):
        return self._conn
    def __exit__(self, *_):
        pass
