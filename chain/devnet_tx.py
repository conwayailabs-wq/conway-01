"""Phase 4 — Real Devnet Transaction Staging + Broadcast.

Stages signed VersionedTransactions for SOL and SPL-token transfers on
Solana Devnet, then broadcasts them via JSON-RPC (sendRawTransaction).

Security invariants:
  - Network gate: refuses to run unless config.NETWORK == "solana-devnet".
  - Mainnet block: explicit assert in every public entry point.
  - Fail-closed KMS: signing requires SECURITY_KEYPAIR_PATH with a keypair
    whose pubkey matches AUTHORIZED_PUBKEY.
  - Audit trail: every stage + broadcast is logged via log_audit.
  - Idempotency: duplicate idempotency_key returns the existing row.
"""

from __future__ import annotations

import base64
import logging
import time
import uuid
from typing import Any, Dict, Optional

# pylint: disable=import-outside-toplevel

from config import config
from database import get_db, log_audit
from security.kms import DevnetEphemeralKeyManager
from security.network import assert_network_allowed, is_mainnet

logger = logging.getLogger(__name__)


class NetworkPolicyError(RuntimeError):
    """Raised when a real transaction is attempted outside solana-devnet."""


class DevnetSendOutcomeUnknown(RuntimeError):
    """A signed transaction may or may not be on-chain: reconcile, never re-send."""


#: SENDING: reserved and possibly in flight (also left behind by a crash).
#: UNKNOWN_RECOVERY: the send raised or answered unexpectedly. Both count
#: against the spend windows and block any new attempt for the same row.
AMBIGUOUS_STATUSES = ("SENDING", "UNKNOWN_RECOVERY")


def _first_signature(signed_tx_bytes: bytes) -> str:
    from solders.transaction import VersionedTransaction

    sigs = VersionedTransaction.from_bytes(signed_tx_bytes).signatures
    if not sigs or str(sigs[0]) == "1" * 64:
        raise RuntimeError("signed transaction carries no fee-payer signature")
    return str(sigs[0])


def _mark_unknown(tx_id: str, signature: str, detail: str) -> None:
    with get_db() as conn:
        conn.execute(
            "UPDATE transactions SET status='UNKNOWN_RECOVERY', "
            "status_onchain='INDETERMINATE_RECONCILIATION_REQUIRED' WHERE id=? AND status='SENDING'",
            (tx_id,),
        )
        conn.commit()
    log_audit("DEVNET_TX_OUTCOME_UNKNOWN", "ERROR",
              f"Devnet tx {tx_id}: send outcome UNKNOWN; not retried, reconciliation required.",
              details={"tx_id": tx_id, "signature": signature, "detail": detail[:300]})


def _resolve(tx_id: str, status: str, status_onchain: str, event: str, details: Dict[str, Any]) -> None:
    with get_db() as conn:
        cur = conn.execute(
            "UPDATE transactions SET status=?, status_onchain=?, tx_hash=COALESCE(tx_hash, solana_signature)"
            " WHERE id=? AND status IN ('SENDING', 'UNKNOWN_RECOVERY')",
            (status, status_onchain, tx_id),
        )
        conn.commit()
        if cur.rowcount != 1:
            raise ValueError(f"Transaction {tx_id} is not awaiting reconciliation")
    log_audit(event, "WARN", f"Devnet tx {tx_id} resolved: {status}/{status_onchain}",
              details={"tx_id": tx_id, **details})


def reconcile_unknown(tx_id: str) -> Dict[str, Any]:
    """Resolve a SENDING / UNKNOWN_RECOVERY row from ON-CHAIN EVIDENCE only.

    * signature found without error   -> SUBMITTED (settlement takes over);
    * signature found with an error   -> FAILED (FAILED_ONCHAIN: nothing moved);
    * not found AND the finalized block height is past the message's
      lastValidBlockHeight, re-checked AFTER that height -> FAILED
      (EXPIRED_NOT_LANDED: it can never land);
    * anything else (RPC error, not yet expired, no recorded height) -> stays
      UNKNOWN. An exception or a missing answer is never treated as "not sent".
    """
    from chain.rpc import rpc_call

    with get_db() as conn:
        row = conn.execute("SELECT status, solana_signature, last_valid_block_height FROM transactions"
                           " WHERE id = ?", (tx_id,)).fetchone()
    if not row:
        raise ValueError(f"Transaction {tx_id} not found")
    status, signature, lvbh = row[0], row[1], row[2]
    if status not in AMBIGUOUS_STATUSES:
        return {"tx_id": tx_id, "status": status, "changed": False}
    if not signature:
        return {"tx_id": tx_id, "status": status, "changed": False, "reason": "no recorded signature"}

    def lookup() -> Optional[Dict[str, Any]]:
        resp = rpc_call(config.SOLANA_RPC_URL, "getSignatureStatuses",
                        [[signature], {"searchTransactionHistory": True}], timeout=8.0)
        if not resp.get("ok"):
            raise RuntimeError(f"getSignatureStatuses failed: {resp.get('error')}")
        value = (resp.get("result") or {}).get("value")
        if not isinstance(value, list) or len(value) != 1:
            raise RuntimeError("getSignatureStatuses answer is malformed")
        if value[0] is not None and not isinstance(value[0], dict):
            raise RuntimeError("getSignatureStatuses entry is malformed")
        return value[0]

    def landed(item: Dict[str, Any]) -> Dict[str, Any]:
        if item.get("err"):
            _resolve(tx_id, "FAILED", "FAILED_ONCHAIN", "DEVNET_TX_RECONCILED",
                     {"signature": signature, "err": str(item.get("err"))[:200]})
            return {"tx_id": tx_id, "status": "FAILED", "changed": True, "evidence": "signature_failed_onchain"}
        if item.get("confirmationStatus") not in ("confirmed", "finalized"):
            return {"tx_id": tx_id, "status": status, "changed": False, "reason": "signature not yet confirmed"}
        _resolve(tx_id, "SUBMITTED", str(item["confirmationStatus"]).upper(), "DEVNET_TX_RECONCILED",
                 {"signature": signature})
        return {"tx_id": tx_id, "status": "SUBMITTED", "changed": True, "evidence": "signature_landed"}

    try:
        item = lookup()
        if item is not None:
            return landed(item)
        if not isinstance(lvbh, int) or lvbh <= 0:
            return {"tx_id": tx_id, "status": status, "changed": False, "reason": "no recorded expiry height"}
        resp = rpc_call(config.SOLANA_RPC_URL, "getBlockHeight", [{"commitment": "finalized"}], timeout=8.0)
        height = resp.get("result") if resp.get("ok") else None
        if not isinstance(height, int) or isinstance(height, bool):
            return {"tx_id": tx_id, "status": status, "changed": False, "reason": "block height unavailable"}
        if height <= lvbh:
            return {"tx_id": tx_id, "status": status, "changed": False, "reason": "blockhash not expired yet"}
        item = lookup()            # after the expiry is finalized: a landing would be visible now
        if item is not None:
            return landed(item)
    except RuntimeError as exc:
        return {"tx_id": tx_id, "status": status, "changed": False, "reason": str(exc)[:200]}
    _resolve(tx_id, "FAILED", "EXPIRED_NOT_LANDED", "DEVNET_TX_RECONCILED",
             {"signature": signature, "finalized_height": height, "last_valid_block_height": lvbh})
    return {"tx_id": tx_id, "status": "FAILED", "changed": True, "evidence": "expired_not_landed"}


def resolve_unknown_by_operator(tx_id: str, outcome: str, *, operator: str, note: str) -> Dict[str, Any]:
    """Explicit operator decision when on-chain evidence is insufficient.
    outcome: "LANDED" -> SUBMITTED, "NOT_LANDED" -> FAILED. Audit-logged."""
    if outcome not in ("LANDED", "NOT_LANDED"):
        raise ValueError("outcome must be LANDED or NOT_LANDED")
    if not (operator or "").strip() or not (note or "").strip():
        raise ValueError("operator and note are required")
    status = "SUBMITTED" if outcome == "LANDED" else "FAILED"
    _resolve(tx_id, status, f"OPERATOR_RESOLVED_{outcome}", "DEVNET_TX_OPERATOR_RESOLVED",
             {"operator": operator.strip(), "note": note.strip()[:300]})
    return {"tx_id": tx_id, "status": status, "changed": True, "evidence": "operator"}


def _require_devnet() -> None:
    """Fail-closed: refuse to sign or broadcast unless network policy allows it.

    This module signs with the local devnet key: it is DEVNET ONLY, also in
    Automaton Mode (where assert_network_allowed lets Mainnet through)."""
    if is_mainnet(config.NETWORK, config.SOLANA_RPC_URL):
        raise NetworkPolicyError("chain.devnet_tx is devnet-only: Mainnet deployment refused.")
    assert_network_allowed(
        network=config.NETWORK,
        simulation_mode=config.SIMULATION_MODE,
        allow_onchain_broadcast=config.ALLOW_ONCHAIN_BROADCAST,
        rpc_url=config.SOLANA_RPC_URL,
        finance_backend=config.FINANCE_BACKEND,
    )


def _kms() -> DevnetEphemeralKeyManager:
    """Construct the KMS — fail-closed if the funded keypair is unavailable."""
    return DevnetEphemeralKeyManager()


def _latest_blockhash_info() -> tuple:
    """(blockhash, lastValidBlockHeight) via JSON-RPC (read-only, no signing)."""
    from chain.rpc import rpc_call

    resp = rpc_call(
        config.SOLANA_RPC_URL,
        "getLatestBlockhash",
        [{"commitment": "confirmed"}],
        timeout=8.0,
    )
    if not resp.get("ok"):
        raise RuntimeError(f"getLatestBlockhash failed: {resp.get('error')}")
    val = (resp.get("result") or {}).get("value") or {}
    bh = val.get("blockhash")
    if not bh:
        raise RuntimeError("getLatestBlockhash returned no blockhash")
    lvbh = val.get("lastValidBlockHeight")
    return bh, (lvbh if isinstance(lvbh, int) and not isinstance(lvbh, bool) and lvbh > 0 else None)


def _latest_blockhash() -> str:
    """Fetch a recent blockhash via JSON-RPC (read-only, no signing)."""
    return _latest_blockhash_info()[0]
def _build_sol_tx(
    from_pubkey: str, to_pubkey: str, lamports: int, blockhash: str
) -> bytes:
    """Build a legacy SOL-transfer transaction and serialize it to bytes."""
    from solders.hash import Hash
    from solders.message import Message
    from solders.pubkey import Pubkey
    from solders.system_program import TransferParams, transfer
    from solders.transaction import Transaction

    ix = transfer(
        TransferParams(
            from_pubkey=Pubkey.from_string(from_pubkey),
            to_pubkey=Pubkey.from_string(to_pubkey),
            lamports=lamports,
        )
    )
    # a blockhash is a Hash, not a Pubkey: solders rejects the latter (the
    # builders raised TypeError before any signing, L-5 review 2026-10).
    msg = Message.new_with_blockhash([ix], None, Hash.from_string(blockhash))
    tx = Transaction.new_unsigned(msg)
    return bytes(tx)


def _build_spl_tx(
    owner: str, source_token: str, dest_token: str, amount_units: int, blockhash: str
) -> bytes:
    """Build an SPL-token transfer and serialize to bytes."""
    from solders.hash import Hash
    from solders.message import Message
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from spl.token.constants import TOKEN_PROGRAM_ID
    from spl.token.instructions import transfer as spl_transfer
    from spl.token.models import TransferParams

    ix = spl_transfer(
        TransferParams(
            program_id=TOKEN_PROGRAM_ID,
            source=Pubkey.from_string(source_token),
            dest=Pubkey.from_string(dest_token),
            owner=Pubkey.from_string(owner),
            amount=amount_units,
        )
    )
    # a blockhash is a Hash, not a Pubkey: solders rejects the latter (the
    # builders raised TypeError before any signing, L-5 review 2026-10).
    msg = Message.new_with_blockhash([ix], None, Hash.from_string(blockhash))
    tx = Transaction.new_unsigned(msg)
    return bytes(tx)


def _send_raw_tx(signed_tx_bytes: bytes) -> Dict[str, Any]:
    """Broadcast a signed transaction via sendRawTransaction."""
    from chain.rpc import rpc_call

    encoded = base64.b64encode(signed_tx_bytes).decode("ascii")
    resp = rpc_call(
        config.SOLANA_RPC_URL,
        "sendRawTransaction",
        [
            encoded,
            {"skipPreflight": False, "preflightCommitment": "confirmed", "maxRetries": 2},
        ],
        timeout=30.0,
    )
    if not resp.get("ok"):
        raise RuntimeError(f"sendRawTransaction failed: {resp.get('error')}")
    return resp.get("result") or {}


def _save_or_idempotent(
    tx: Dict[str, Any],
    idempotency_key: Optional[str],
) -> Dict[str, Any]:
    """Persist the staged transaction, honoring idempotency_key if provided."""
    if idempotency_key:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM transactions WHERE idempotency_key = ?",
                (idempotency_key,),
            )
            row = cur.fetchone()
            if row:
                existing = dict(row)
                if (
                    existing["recipient"] != tx["recipient"]
                    or existing["amount"] != tx["amount"]
                    or existing["tx_type"] != tx["tx_type"]
                ):
                    raise ValueError(
                        "Idempotency conflict: same key with different parameters"
                    )
                return existing

    from database import save_transaction
    save_transaction(tx)
    return tx

def stage_sol_transfer(
    *,
    recipient: str,
    amount_sol: float,
    task_step_id: str = "",
    agent_id: str = "",
    idempotency_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Stage a SOL transfer: build + sign (no broadcast until approve)."""
    _require_devnet()
    if amount_sol <= 0:
        raise ValueError("amount_sol must be positive")
    lamports = int(amount_sol * 1_000_000_000)

    kms = _kms()
    owner = kms.get_public_key()
    blockhash = _latest_blockhash()

    _build_sol_tx(owner, recipient, lamports, blockhash)
    # Note: signing happens at broadcast time, not staging time.
    # The tx is staged for human approval first.

    tx_id = f"tx_{uuid.uuid4().hex[:10]}"
    ts = time.time()
    tx: Dict[str, Any] = {
        "id": tx_id,
        "tx_hash": "",
        "tx_type": "SOL_TRANSFER",
        "amount": amount_sol,
        "recipient": recipient,
        "token": "SOL",
        "status": "PENDING_APPROVAL",
        "timestamp": ts,
        "approved_by_human": False,
        "task_step_id": task_step_id,
        "locked_amount": amount_sol,
        "agent_id": agent_id,
        "idempotency_key": idempotency_key,
        "status_onchain": "STAGED",
    }

    saved = _save_or_idempotent(tx, idempotency_key)
    log_audit(
        "DEVNET_SOL_STAGED",
        "WARN",
        f"Devnet SOL staged: {amount_sol} SOL to {recipient[:12]}... (id={saved['id']})",
        details={
            "tx_id": saved["id"],
            "amount_sol": amount_sol,
            "recipient": recipient,
            "status": saved["status"],
        },
    )
    return saved


def stage_usdc_transfer(
    *,
    recipient: str,
    amount_usd: float,
    task_step_id: str = "",
    agent_id: str = "",
    idempotency_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Stage a USDC (SPL) transfer on Devnet."""
    _require_devnet()
    if amount_usd <= 0:
        raise ValueError("amount_usd must be positive")
    amount_units = int(amount_usd * 1_000_000)

    kms = _kms()
    owner = kms.get_public_key()
    blockhash = _latest_blockhash()

    from solders.pubkey import Pubkey
    from spl.token.instructions import get_associated_token_address

    owner_pk = Pubkey.from_string(owner)
    dest_pk = Pubkey.from_string(recipient)
    mint_pk = Pubkey.from_string(config.DEVNET_USDC_MINT)

    source_token = str(get_associated_token_address(owner_pk, mint_pk))
    dest_token = str(get_associated_token_address(dest_pk, mint_pk))

    _build_spl_tx(owner, source_token, dest_token, amount_units, blockhash)
    # Note: signing happens at broadcast time, not staging time.
    # The tx is staged for human approval first.

    tx_id = f"tx_{uuid.uuid4().hex[:10]}"
    ts = time.time()
    tx: Dict[str, Any] = {
        "id": tx_id,
        "tx_hash": "",
        "tx_type": "USDC_TRANSFER",
        "amount": amount_usd,
        "recipient": recipient,
        "token": "USDC-DEVNET",
        "status": "PENDING_APPROVAL",
        "timestamp": ts,
        "approved_by_human": False,
        "task_step_id": task_step_id,
        "locked_amount": amount_usd,
        "agent_id": agent_id,
        "idempotency_key": idempotency_key,
        "status_onchain": "STAGED",
    }

    saved = _save_or_idempotent(tx, idempotency_key)
    log_audit(
        "DEVNET_USDC_STAGED",
        "WARN",
        f"Devnet USDC staged: {amount_usd} USDC to {recipient[:12]}... (id={saved['id']})",
        details={
            "tx_id": saved["id"],
            "amount_usd": amount_usd,
            "recipient": recipient,
            "status": saved["status"],
        },
    )
    return saved

def broadcast_transaction(tx_id: str) -> Dict[str, Any]:
    """Broadcast a previously-staged (PENDING_APPROVAL) transaction."""
    _require_devnet()

    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError(f"Transaction {tx_id} not found")
        tx = dict(row)

    if tx["status"] in AMBIGUOUS_STATUSES:
        raise DevnetSendOutcomeUnknown(
            f"Transaction {tx_id} is {tx['status']}: a previous send may be on-chain. "
            "Reconcile it (reconcile_unknown) or have an operator resolve it; never rebuilt or re-sent."
        )
    if tx["status"] != "PENDING_APPROVAL":
        raise ValueError(
            f"Transaction {tx_id} has status '{tx['status']}', expected PENDING_APPROVAL"
        )

    blockhash, last_valid_height = _latest_blockhash_info()
    kms = _kms()
    owner = kms.get_public_key()

    if tx["tx_type"] == "SOL_TRANSFER":
        lamports = int(tx["amount"] * 1_000_000_000)
        tx_bytes = _build_sol_tx(owner, tx["recipient"], lamports, blockhash)
    elif tx["tx_type"] == "USDC_TRANSFER":
        amount_units = int(tx["amount"] * 1_000_000)
        from solders.pubkey import Pubkey
        from spl.token.instructions import get_associated_token_address

        owner_pk = Pubkey.from_string(owner)
        dest_pk = Pubkey.from_string(tx["recipient"])
        mint_pk = Pubkey.from_string(config.DEVNET_USDC_MINT)
        source_token = str(get_associated_token_address(owner_pk, mint_pk))
        dest_token = str(get_associated_token_address(dest_pk, mint_pk))
        tx_bytes = _build_spl_tx(owner, source_token, dest_token, amount_units, blockhash)
    else:
        raise ValueError(f"Unsupported tx_type: {tx['tx_type']}")

    signed = kms.sign_transaction(tx_bytes)
    signature = _first_signature(signed)

    # L-5: reserve BEFORE the network sees anything. Exactly one caller moves
    # the row PENDING_APPROVAL -> SENDING, recording the signature, the exact
    # signed bytes and the blockhash expiry height; a concurrent attempt loses
    # here and sends nothing. From now on the row never returns to
    # PENDING_APPROVAL: it can only be resolved by on-chain evidence or an
    # operator, so an ambiguous send is never rebuilt with a new blockhash.
    with get_db() as conn:
        cur = conn.execute(
            "UPDATE transactions SET status='SENDING', status_onchain='SENDING', solana_signature=?,"
            " signed_tx_b64=?, last_valid_block_height=?, spend_reserved_at=? WHERE id=? AND status='PENDING_APPROVAL'",
            (signature, base64.b64encode(signed).decode("ascii"), last_valid_height, time.time(), tx_id),
        )
        conn.commit()
        if cur.rowcount != 1:
            raise ValueError(f"Transaction {tx_id} is already being sent (concurrent attempt refused)")

    try:
        result = _send_raw_tx(signed)
    except Exception as exc:  # noqa: BLE001 - an exception is NOT proof the tx was not sent
        _mark_unknown(tx_id, signature, f"send raised: {exc}")
        raise DevnetSendOutcomeUnknown(
            f"Devnet send of {tx_id} has an UNKNOWN outcome (signature {signature[:16]}...): {exc}"
        ) from exc
    if str(result) != signature:
        _mark_unknown(tx_id, signature, f"RPC returned an unexpected signature: {str(result)[:20]}")
        raise DevnetSendOutcomeUnknown(f"Devnet send of {tx_id}: RPC answer does not match the signed tx")

    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE transactions SET status='SUBMITTED', tx_hash=?, "
            "status_onchain='SUBMITTED', approved_by_human=1 WHERE id=? AND status='SENDING'",
            (signature, tx_id),
        )
        conn.commit()

    log_audit(
        "DEVNET_TX_BROADCAST",
        "WARN",
        f"Devnet tx broadcast: id={tx_id} sig={signature[:16]}...",
        details={
            "tx_id": tx_id,
            "signature": signature,
            "tx_type": tx["tx_type"],
            "amount": tx["amount"],
            "recipient": tx["recipient"],
        },
    )

    # Phase 6: post-broadcast settlement polling (never raises — the tx
    # remains SUBMITTED when the RPC is down; reconciliation catches up).
    # Skip when confirmation polling is disabled (0 attempts).
    if int(config.TX_CONFIRM_MAX_ATTEMPTS) > 0:
        try:
            from chain.tx_confirm import confirm_broadcast

            settlement = confirm_broadcast(tx_id)
            log_audit(
                "TX_SETTLEMENT_POLL",
                "INFO" if settlement.get("ok") else "WARN",
                f"Settlement for {tx_id}: {settlement.get('status')}",
                details={
                    "tx_id": tx_id,
                    "status": settlement.get("status"),
                    "attempts": settlement.get("attempts"),
                },
            )
        except Exception as exc:  # noqa: BLE001 - settlement must not break return
            log_audit(
                "TX_SETTLEMENT_ERROR",
                "WARN",
                f"Settlement poll failed for {tx_id}: {exc}",
                details={"tx_id": tx_id},
            )

    return {"tx_id": tx_id, "signature": signature, "status": "SUBMITTED"}


def approve_and_broadcast(
    tx_id: str, *, operator_authorized: bool = False
) -> Dict[str, Any]:
    """Safe wrapper: checks REQUIRE_HUMAN_APPROVAL gate, then broadcasts."""
    _require_devnet()
    if config.REQUIRE_HUMAN_APPROVAL and not operator_authorized:
        raise PermissionError(
            "Human approval required but operator_authorized=False"
        )
    return broadcast_transaction(tx_id)


__all__ = [
    "NetworkPolicyError",
    "DevnetSendOutcomeUnknown",
    "AMBIGUOUS_STATUSES",
    "reconcile_unknown",
    "resolve_unknown_by_operator",
    "stage_sol_transfer",
    "stage_usdc_transfer",
    "broadcast_transaction",
    "approve_and_broadcast",
]
