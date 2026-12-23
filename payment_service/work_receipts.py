"""Read-only, fail-closed verification for order-bound USDC receipts.

A public transaction signature is not a customer credential. The memo binds
payment to a request and the hash of a private client-held order key.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from decimal import Decimal
from typing import Any, Optional

from config import config
from payment_service.reconciliation import _derive_treasury_usdc_ata, _rpc_get_transaction

_MEMO_PROGRAMS = {"MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
                  "Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo"}

_DIAG_LOCK = threading.Lock()
_LAST_RECEIPT_DIAGNOSTIC: dict[str, dict[str, Any]] = {}
_MAX_DIAG_ENTRIES = 500


def _diag(
    ok: bool,
    settlement_id: str,
    payer: str,
    refusal_reason: Optional[str],
    retry_status: str,
) -> dict[str, Any]:
    return {
        "ok": ok,
        "payer": payer,
        "settlement_id": settlement_id,
        "refusal_reason": refusal_reason,
        "retry_status": retry_status,
    }


def _store_diagnostic(signature: str, diag: dict[str, Any]) -> None:
    sig_key = str(signature or "")
    with _DIAG_LOCK:
        if sig_key not in _LAST_RECEIPT_DIAGNOSTIC and len(_LAST_RECEIPT_DIAGNOSTIC) >= _MAX_DIAG_ENTRIES:
            oldest = next(iter(_LAST_RECEIPT_DIAGNOSTIC))
            del _LAST_RECEIPT_DIAGNOSTIC[oldest]
        _LAST_RECEIPT_DIAGNOSTIC[sig_key] = dict(diag)


def get_last_receipt_diagnostic(signature: str) -> Optional[dict[str, Any]]:
    """Return a copy of the latest receipt inspection diagnostic for `signature`, if any."""
    with _DIAG_LOCK:
        entry = _LAST_RECEIPT_DIAGNOSTIC.get(str(signature or ""))
        return dict(entry) if entry is not None else None


def _extract_payer(
    meta: dict[str, Any],
    keys: list[str],
    mint: str,
    recipient: str,
    ata: str,
) -> str:
    for field in ("preTokenBalances", "postTokenBalances"):
        for entry in meta.get(field) or ():
            if entry.get("mint") == mint and entry.get("owner") and entry.get("owner") != recipient:
                return str(entry["owner"])
    if keys and keys[0] not in (recipient, ata):
        return str(keys[0])
    return ""


def _read_ata_balance(
    meta: dict[str, Any],
    field: str,
    index: int,
    mint: str,
    recipient: str,
    allow_missing: bool,
) -> int:
    entries = [b for b in meta[field] if b["accountIndex"] == index]
    if not entries and allow_missing:
        return 0  # ATA created in this transaction
    if len(entries) != 1:
        raise ValueError("missing or ambiguous token balance")
    bal = entries[0]
    units = bal["uiTokenAmount"]
    if bal["mint"] != mint or bal["owner"] != recipient or units["decimals"] != 6:
        raise ValueError("unexpected token identity")
    raw = units["amount"]
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal():
        raise ValueError("invalid token amount")
    return int(raw)


def key_digest(key: str) -> str:
    if not isinstance(key, str) or not 32 <= len(key) <= 128 or not all(
        c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in key
    ):
        raise ValueError("X-Order-Key must contain 32-128 URL-safe characters")
    return hashlib.sha256(key.encode("ascii")).hexdigest()


def payment_memo(request: str, price: float, recipient: str, key: str) -> str:
    import math
    if isinstance(price, bool) or not math.isfinite(float(price)) or float(price) <= 0:
        raise ValueError(f"price must be finite and positive, got {price!r}")
    payload = [config.CAIP2_NETWORK, config.USDC_MINT, recipient,
               str(Decimal(str(price))), request, key_digest(key)]
    return "conway-work:" + hashlib.sha256(
        json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode()
    ).hexdigest()


def _inspect_tx_payload(
    tx: dict[str, Any],
    signature: str,
    amount: Decimal,
    recipient: str,
    ata: str,
    mint: str,
    memo: Optional[str],
) -> dict[str, Any]:
    meta = tx.get("meta")
    transaction = tx.get("transaction") or {}
    message = transaction.get("message") or {}
    keys = [k["pubkey"] if isinstance(k, dict) else k for k in message.get("accountKeys") or ()]
    meta_dict = meta if isinstance(meta, dict) else {}
    loaded = meta_dict.get("loadedAddresses") or {}
    if isinstance(loaded, dict):
        keys.extend(str(a) for a in (loaded.get("writable") or ()) if a)
        keys.extend(str(a) for a in (loaded.get("readonly") or ()) if a)
    payer = _extract_payer(meta_dict, keys, mint, recipient, ata)

    if not isinstance(meta, dict) or "err" not in meta or meta["err"] is not None:
        return _diag(False, signature, payer, "tx_execution_error", "NEW_PAYMENT_REQUIRED")
    stamp = tx.get("blockTime")
    if type(stamp) is not int or not 0 <= time.time() - stamp <= 600:
        return _diag(False, signature, payer, "deadline_expired", "NEW_PAYMENT_REQUIRED")
    sigs = transaction.get("signatures") or ()
    if not sigs or sigs[0] != signature:
        return _diag(False, signature, payer, "signature_mismatch", "NEW_PAYMENT_REQUIRED")
    if memo is not None and not any(
        ix.get("programId") in _MEMO_PROGRAMS and ix.get("parsed") == memo
        for ix in message.get("instructions") or ()
    ):
        return _diag(False, signature, payer, "memo_mismatch", "NEW_PAYMENT_REQUIRED")
    if keys.count(ata) != 1:
        return _diag(False, signature, payer, "missing_recipient_ata", "NEW_PAYMENT_REQUIRED")
    index = keys.index(ata)
    try:
        received = (
            _read_ata_balance(meta, "postTokenBalances", index, mint, recipient, False)
            - _read_ata_balance(meta, "preTokenBalances", index, mint, recipient, True)
        )
    except Exception:  # pylint: disable=broad-exception-caught
        return _diag(False, signature, payer, "invalid_token_balance", "NEW_PAYMENT_REQUIRED")
    if received != int(amount):
        return _diag(False, signature, payer, "amount_mismatch", "NEW_PAYMENT_REQUIRED")
    return _diag(True, signature, payer, None, "SETTLED")


def _is_valid_expected_memo(memo: str) -> bool:
    """Validate allowed server-issued memo formats for USDC receipt binding."""
    if not isinstance(memo, str) or len(memo) > 128 or any(ch.isspace() or ord(ch) < 32 for ch in memo):
        return False
    if memo.startswith("conway-work:"):
        digest = memo[len("conway-work:"):]
        return len(memo) == 76 and all(c in "0123456789abcdefABCDEF" for c in digest)
    if memo.startswith(("ord_card_", "ord_dev_")):
        return len(memo) >= 14 and all(c.isalnum() or c == "_" for c in memo)
    if memo.startswith("conway-card-topup:"):
        return len(memo) > len("conway-card-topup:")
    if memo.startswith("x402:"):
        return len(memo) >= 10
    if memo.startswith("plot_rent:"):
        return len(memo) > len("plot_rent:")
    if memo.startswith(("plot_", "chk_", "bb_", "auc_")):
        prefix_len = memo.index("_") + 1
        suffix = memo[prefix_len:]
        return len(suffix) >= 8 and all(c.isalnum() or c in "_-" for c in suffix)
    return False


def inspect_receipt(signature: str, price: float, recipient: str, memo: Optional[str]) -> dict[str, Any]:
    """Inspect a Solana transaction receipt and return diagnostic outcome without raising."""
    sig_str = str(signature or "")
    try:
        from solders.signature import Signature

        Signature.from_string(signature)
    except Exception:  # pylint: disable=broad-exception-caught
        return _diag(False, sig_str, "", "invalid_signature", "NEW_PAYMENT_REQUIRED")
    try:
        amount = Decimal(str(price)) * 1_000_000
        if not amount.is_finite() or amount <= 0 or amount != amount.to_integral_value():
            return _diag(False, sig_str, "", "invalid_price", "NEW_PAYMENT_REQUIRED")
    except Exception:  # pylint: disable=broad-exception-caught
        return _diag(False, sig_str, "", "invalid_price", "NEW_PAYMENT_REQUIRED")
    if memo is not None and not _is_valid_expected_memo(memo):
        return _diag(False, sig_str, "", "invalid_memo_format", "NEW_PAYMENT_REQUIRED")
    mint = config.USDC_MINT
    ata = _derive_treasury_usdc_ata(recipient, mint)
    if not ata:
        return _diag(False, sig_str, "", "invalid_recipient_ata", "NEW_PAYMENT_REQUIRED")
    try:
        tx = _rpc_get_transaction(signature, config.SOLANA_RPC_URL)
    except Exception:  # pylint: disable=broad-exception-caught
        tx = None
    if not isinstance(tx, dict):
        return _diag(
            False, sig_str, "", "tx_not_found_or_unfinalized", "SAFE_RETRY_SAME_PROOF"
        )
    try:
        return _inspect_tx_payload(tx, sig_str, amount, recipient, ata, mint, memo)
    except Exception:  # pylint: disable=broad-exception-caught
        return _diag(False, sig_str, "", "invalid_token_balance", "NEW_PAYMENT_REQUIRED")


def verify_receipt(signature: str, price: float, recipient: str, memo: Optional[str]) -> bool:
    """Require a recent finalized success with matching memo and net USDC credit.

    No mock-signature shortcut, no signer, no broadcast, no database mutation.
    Unsupported or incomplete RPC data is rejected rather than guessed.
    """
    diag = inspect_receipt(signature, price, recipient, memo)
    _store_diagnostic(signature, diag)
    return bool(diag["ok"])


def inspect_multiparty_receipt(
    signature: str,
    outputs: list[tuple[str, float]],
    memo: Optional[str] = None,
) -> dict[str, Any]:
    """Inspect a finalized Solana tx verifying exact USDC SPL credits for multiple recipients (e.g. seller + platform fee)."""
    sig_str = signature.strip() if isinstance(signature, str) else ""
    if not sig_str:
        return _diag(False, "", "", "invalid_signature", "NEW_PAYMENT_REQUIRED")
    try:
        from solders.signature import Signature

        Signature.from_string(signature)
    except Exception:
        return _diag(False, sig_str, "", "invalid_signature", "NEW_PAYMENT_REQUIRED")
    if not outputs:
        return _diag(False, sig_str, "", "empty_outputs", "NEW_PAYMENT_REQUIRED")
    if memo is not None and not _is_valid_expected_memo(memo):
        return _diag(False, sig_str, "", "invalid_memo_format", "NEW_PAYMENT_REQUIRED")

    mint = config.USDC_MINT
    resolved: list[tuple[str, str, int]] = []
    for recipient, price in outputs:
        try:
            amt = Decimal(str(price)) * 1_000_000
            if not amt.is_finite() or amt <= 0 or amt != amt.to_integral_value():
                return _diag(False, sig_str, "", "invalid_price", "NEW_PAYMENT_REQUIRED")
        except Exception:
            return _diag(False, sig_str, "", "invalid_price", "NEW_PAYMENT_REQUIRED")
        ata = _derive_treasury_usdc_ata(recipient, mint)
        if not ata:
            return _diag(False, sig_str, "", "invalid_recipient_ata", "NEW_PAYMENT_REQUIRED")
        resolved.append((recipient, ata, int(amt)))

    try:
        tx = _rpc_get_transaction(signature, config.SOLANA_RPC_URL)
    except Exception:
        tx = None
    if not isinstance(tx, dict):
        return _diag(False, sig_str, "", "tx_not_found_or_unfinalized", "SAFE_RETRY_SAME_PROOF")

    meta = tx.get("meta")
    transaction = tx.get("transaction") or {}
    message = transaction.get("message") or {}
    keys = [k["pubkey"] if isinstance(k, dict) else k for k in message.get("accountKeys") or ()]
    meta_dict = meta if isinstance(meta, dict) else {}
    loaded = meta_dict.get("loadedAddresses") or {}
    if isinstance(loaded, dict):
        keys.extend(str(a) for a in (loaded.get("writable") or ()) if a)
        keys.extend(str(a) for a in (loaded.get("readonly") or ()) if a)

    first_recipient, first_ata, _ = resolved[0]
    payer = _extract_payer(meta_dict, keys, mint, first_recipient, first_ata)

    if not isinstance(meta, dict) or "err" not in meta or meta["err"] is not None:
        return _diag(False, sig_str, payer, "tx_execution_error", "NEW_PAYMENT_REQUIRED")
    stamp = tx.get("blockTime")
    if type(stamp) is not int or not 0 <= time.time() - stamp <= 600:
        return _diag(False, sig_str, payer, "deadline_expired", "NEW_PAYMENT_REQUIRED")
    sigs = transaction.get("signatures") or ()
    if not sigs or sigs[0] != signature:
        return _diag(False, sig_str, payer, "signature_mismatch", "NEW_PAYMENT_REQUIRED")
    if memo is not None and not any(
        ix.get("programId") in _MEMO_PROGRAMS and ix.get("parsed") == memo
        for ix in message.get("instructions") or ()
    ):
        return _diag(False, sig_str, payer, "memo_mismatch", "NEW_PAYMENT_REQUIRED")

    for recipient, ata, expected_units in resolved:
        if keys.count(ata) != 1:
            return _diag(False, sig_str, payer, "missing_recipient_ata", "NEW_PAYMENT_REQUIRED")
        index = keys.index(ata)
        try:
            received = (
                _read_ata_balance(meta, "postTokenBalances", index, mint, recipient, False)
                - _read_ata_balance(meta, "preTokenBalances", index, mint, recipient, True)
            )
        except Exception:
            return _diag(False, sig_str, payer, "invalid_token_balance", "NEW_PAYMENT_REQUIRED")
        if received != expected_units:
            return _diag(False, sig_str, payer, "amount_mismatch", "NEW_PAYMENT_REQUIRED")

    return _diag(True, sig_str, payer, None, "SETTLED")


def verify_multiparty_receipt(
    signature: str,
    outputs: list[tuple[str, float]],
    memo: Optional[str] = None,
) -> bool:
    """Verify a finalized Solana tx containing multiple exact USDC SPL credits."""
    diag = inspect_multiparty_receipt(signature, outputs, memo)
    _store_diagnostic(signature, diag)
    return bool(diag["ok"])
