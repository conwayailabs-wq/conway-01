"""Block 2 — the single signing boundary of the agent (agent side).

Every place that needs a signature calls ``sign_for_operation``. It:
  1. derives what the transaction really moves (independent decoder) and,
     when the caller states an intent (expected destinations/mints/amounts),
     refuses locally on any mismatch — nothing is sent;
  2. records the canonical lifecycle in ``signer_operations``
     (INTENT -> PREPARED -> SIGNED -> BROADCAST | UNKNOWN | FAILED);
  3. for the REMOTE signer, attaches operation metadata + operator approvals
     bound to the intent digest AND the exact message. Without approvals it
     files an approval request carrying the exact unsigned transaction bytes
     and raises ApprovalRequired (fail-closed, nothing is signed). Once
     approved, ONLY those approved bytes are ever sent for signing;
  4. never retries: an operation that reached SIGNED/BROADCAST/UNKNOWN can
     never be signed again under the same operation_id.

Broadcast sites call ``mark_broadcast`` / ``mark_send_failure`` with the signed bytes
(``mark_send_failure`` -> EXPIRED only when provably never landed, else UNKNOWN).
The on-chain reconciliation decides CONFIRMED / FAILED later.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, Dict, List, Mapping, Optional, Tuple

_log = logging.getLogger(__name__)

from database import assert_sql_identifier, get_db, log_audit

_ALLOWED_SIGNER_TABLES = frozenset({"signer_approval_requests", "signer_operations", "signer_approvals"})
_ALLOWED_SIGNER_DDL_COLS = frozenset({"tx_b64", "message_fingerprint", "last_valid_block_height", "pq_signature"})
_ALLOWED_SIGNER_DDL_TYPES = frozenset({"TEXT", "INTEGER"})
_ALLOWED_SIGNER_UPDATE_COLS = frozenset({"fingerprint", "signature", "detail", "last_valid_block_height"})

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS signer_operations (operation_id TEXT PRIMARY KEY, operation_type TEXT NOT NULL,"
    " network TEXT NOT NULL, intent_digest TEXT NOT NULL, fingerprint TEXT, signature TEXT, state TEXT NOT NULL,"
    " created_at REAL NOT NULL, updated_at REAL NOT NULL, detail TEXT NOT NULL DEFAULT '',"
    " last_valid_block_height INTEGER)",
    "CREATE INDEX IF NOT EXISTS ix_signer_operations_fp ON signer_operations(fingerprint)",
    "CREATE TABLE IF NOT EXISTS signer_approval_requests (operation_id TEXT PRIMARY KEY, intent_digest TEXT NOT NULL,"
    " intent_json TEXT NOT NULL, created_at REAL NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING',"
    " tx_b64 TEXT, message_fingerprint TEXT, last_valid_block_height INTEGER)",
    "CREATE TABLE IF NOT EXISTS signer_approvals (operation_id TEXT NOT NULL, operator_pubkey TEXT NOT NULL,"
    " expires_at INTEGER NOT NULL, signature TEXT NOT NULL, created_at REAL NOT NULL,"
    " pq_signature TEXT,"
    " PRIMARY KEY (operation_id, operator_pubkey))",
)

#: States from which the same operation_id may be (re)built and sent again.
#: PREPARED is NOT here: it means an attempt is in flight (or was interrupted).
_RETRYABLE = frozenset({"INTENT", "AWAITING_APPROVAL", "REJECTED"})
#: Terminal or ambiguous states: never sign again under this operation_id.
_LOCKED = frozenset({"SIGNED", "BROADCAST", "UNKNOWN", "EXPIRED", "CONFIRMED", "FAILED_ONCHAIN"})


class SigningRefused(RuntimeError):
    """Nothing was signed (intent mismatch, replay, policy)."""


class ApprovalRequired(SigningRefused):
    """Operator approvals are missing; a request was filed. Nothing was signed."""


def ensure_schema() -> None:
    with get_db() as conn:
        for stmt in _SCHEMA:
            conn.execute(stmt)
        # Backward-compatible columns. Existing rows keep NULL: a pre-binding
        # request is never approvable, and an operation without a block height
        # proven for ITS message can never be declared EXPIRED (stays UNKNOWN).
        added = (("signer_approval_requests", "tx_b64", "TEXT"),
                 ("signer_approval_requests", "message_fingerprint", "TEXT"),
                 ("signer_approval_requests", "last_valid_block_height", "INTEGER"),
                 ("signer_operations", "last_valid_block_height", "INTEGER"),
                 ("signer_approvals", "pq_signature", "TEXT"))
        for table, col, kind in added:
            safe_tbl = assert_sql_identifier(table, _ALLOWED_SIGNER_TABLES)
            safe_col = assert_sql_identifier(col, _ALLOWED_SIGNER_DDL_COLS)
            safe_kind = assert_sql_identifier(kind, _ALLOWED_SIGNER_DDL_TYPES)
            if safe_col not in {r[1] for r in conn.execute(f"PRAGMA table_info({safe_tbl})").fetchall()}:
                conn.execute(f"ALTER TABLE {safe_tbl} ADD COLUMN {safe_col} {safe_kind}")
        conn.commit()


def _now() -> float:
    return time.time()


def deployment_is_mainnet() -> bool:
    """Mainnet per the single source of truth (network label OR RPC URL)."""
    from config import config
    from security.network import is_mainnet

    return is_mainnet(str(getattr(config, "NETWORK", "") or ""), str(getattr(config, "SOLANA_RPC_URL", "") or ""))


def _set_state(operation_id: str, state: str, **fields: Any) -> None:
    cols = ", ".join(f"{assert_sql_identifier(k, _ALLOWED_SIGNER_UPDATE_COLS)} = ?" for k in fields)
    with get_db() as conn:
        conn.execute(f"UPDATE signer_operations SET state = ?, updated_at = ?{', ' + cols if cols else ''} "
                     "WHERE operation_id = ?", (state, _now(), *fields.values(), operation_id))
        conn.commit()


def operation_state(operation_id: str) -> Optional[str]:
    ensure_schema()
    with get_db() as conn:
        row = conn.execute("SELECT state FROM signer_operations WHERE operation_id = ?", (operation_id,)).fetchone()
    return row[0] if row else None


def _height(value: Any) -> Optional[int]:
    """A block height, or None (never coerced from bools / text / negatives)."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def load_approved_message(operation_id: str, digest: str
                          ) -> Tuple[Optional[bytes], List[Dict[str, Any]], Optional[int]]:
    """The exact message operators approved for this operation, its approvals
    (verified by the SIGNER, not here: the agent can store approvals but cannot
    forge them) and the lastValidBlockHeight filed WITH those bytes (None when
    unknown). Approvals are bound to that one message, so they are only returned
    together with its bytes; anything inconsistent -> none."""
    import base64

    from security.remote_signer import message_fingerprint

    ensure_schema()
    with get_db() as conn:
        req = conn.execute("SELECT intent_digest, tx_b64, message_fingerprint, last_valid_block_height "
                           "FROM signer_approval_requests WHERE operation_id = ?", (operation_id,)).fetchone()
        if not req or req[0] != digest or not req[1] or not req[2]:
            return None, [], None   # no request, another intent, or a pre-binding request
        try:
            approved = base64.b64decode(req[1], validate=True)
            if message_fingerprint(approved) != req[2]:
                return None, [], None
        except Exception:  # noqa: BLE001 - a corrupt stored message is never approvable
            return None, [], None
        rows = conn.execute("SELECT operator_pubkey, expires_at, signature, pq_signature FROM signer_approvals "
                            "WHERE operation_id = ? AND expires_at > ?", (operation_id, int(_now()))).fetchall()
    approvals = []
    for r in rows:
        item: Dict[str, Any] = {"operator_pubkey": r[0], "expires_at": int(r[1]), "signature": r[2]}
        if r[3]:
            item["pq_signature"] = str(r[3])
        approvals.append(item)
    return (approved, approvals, _height(req[3]))


def load_approvals(operation_id: str, digest: str) -> List[Dict[str, Any]]:
    """Approvals for this operation (see load_approved_message)."""
    return load_approved_message(operation_id, digest)[1]


def file_approval_request(operation_id: str, digest: str, intent: Mapping[str, Any],
                          tx_bytes: Optional[bytes] = None, fingerprint: Optional[str] = None,
                          last_valid_block_height: Optional[int] = None) -> None:
    """File (or, while nobody has approved yet, refresh) the request with the
    EXACT unsigned transaction operators must approve, and the
    lastValidBlockHeight returned together with ITS blockhash (or None)."""
    import base64

    ensure_schema()
    tx_b64 = base64.b64encode(tx_bytes).decode() if tx_bytes else None
    with get_db() as conn:
        conn.execute("INSERT INTO signer_approval_requests (operation_id, intent_digest, intent_json, created_at,"
                     " tx_b64, message_fingerprint, last_valid_block_height) VALUES (?, ?, ?, ?, ?, ?, ?)"
                     " ON CONFLICT(operation_id) DO UPDATE SET intent_digest = excluded.intent_digest,"
                     " intent_json = excluded.intent_json, created_at = excluded.created_at,"
                     " tx_b64 = excluded.tx_b64, message_fingerprint = excluded.message_fingerprint,"
                     " last_valid_block_height = excluded.last_valid_block_height"
                     " WHERE signer_approval_requests.status = 'PENDING'",
                     (operation_id, digest, json.dumps(intent, sort_keys=True), _now(), tx_b64, fingerprint,
                      _height(last_valid_block_height)))
        conn.commit()


def store_approval(
    operation_id: str,
    operator_pubkey: str,
    expires_at: int,
    signature_b64: str,
    *,
    pq_signature: Optional[str] = None,
) -> None:
    if not str(operation_id or "").strip() or not str(operator_pubkey or "").strip() or not str(signature_b64 or "").strip():
        raise ValueError("operation_id, operator_pubkey, and signature_b64 are required")
    if isinstance(expires_at, bool) or not isinstance(expires_at, int) or expires_at <= 0:
        raise ValueError("expires_at must be a positive integer timestamp")
    pq_clean = str(pq_signature or "").strip().lower() or None
    ensure_schema()
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO signer_approvals "
            "(operation_id, operator_pubkey, expires_at, signature, created_at, pq_signature) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (operation_id, operator_pubkey, int(expires_at), signature_b64, _now(), pq_clean),
        )
        conn.execute("UPDATE signer_approval_requests SET status = 'APPROVED_BY_SOME' WHERE operation_id = ?",
                     (operation_id,))
        conn.commit()


def _check_expected(described: Mapping[str, Any], expected: Optional[Mapping[str, Any]]) -> List[str]:
    if not expected:
        return []
    bad = []
    for key in ("destinations", "mints"):
        if key in expected and sorted(expected[key]) != list(described[key]):
            bad.append(f"{key}: expected {sorted(expected[key])}, transaction has {described[key]}")
    if "amounts" in expected:
        exp_amounts = {}
        for k, v in expected["amounts"].items():
            if isinstance(v, bool) or not isinstance(v, int):
                bad.append(f"amounts: invalid expected amount for {k!r}")
                return bad
            exp_amounts[k] = v
        if exp_amounts != dict(described["amounts"]):
            bad.append(f"amounts: expected {dict(expected['amounts'])}, transaction has {described['amounts']}")
    return bad


def sign_for_operation(key_manager: Any, tx_bytes: bytes, *, operation_type: str,
                       operation_id: Optional[str] = None, expected: Optional[Mapping[str, Any]] = None,
                       signer_index: Optional[int] = None,
                       last_valid_block_height: Optional[int] = None) -> bytes:
    """Sign ONE operation through the agent's signing boundary (see module doc).

    `last_valid_block_height` must come from the SAME getLatestBlockhash answer
    as `tx_bytes`' blockhash; it is recorded with the fingerprint of the message
    actually signed (for a substituted approved message: the value filed with
    those bytes, never this call's)."""
    from config import config
    from security.remote_signer import (RemoteSignerClient, RemoteSignerError, SignOperation,
                                        describe_transaction, intent_digest_for, message_fingerprint)

    ensure_schema()
    op_id = operation_id or f"{operation_type}_{uuid.uuid4().hex[:16]}"
    network = str(getattr(config, "NETWORK", "") or "")
    remote = isinstance(key_manager, RemoteSignerClient)
    if not remote and deployment_is_mainnet():
        # A local key on Mainnet would skip the signer's policy, limits and
        # operator quorum entirely: refuse before any state is recorded.
        log_audit("SIGN_LOCAL_KEY_ON_MAINNET", "CRITICAL",
                  f"[B2] {op_id}: refused local signing on Mainnet (remote signer required)",
                  details={"operation_id": op_id, "key_manager": type(key_manager).__name__})
        raise SigningRefused(f"{op_id}: Mainnet signing requires the remote signer (local key refused)")
    described = describe_transaction(tx_bytes)
    mismatch = _check_expected(described, expected)
    if mismatch:
        log_audit("SIGN_INTENT_MISMATCH", "ERROR", f"[B2] {op_id}: transaction does not match the stated intent",
                  details={"operation_id": op_id, "mismatch": mismatch})
        raise SigningRefused(f"intent mismatch for {op_id}: {'; '.join(mismatch)}")
    digest = intent_digest_for(tx_bytes, op_id, operation_type, network)
    fingerprint = message_fingerprint(tx_bytes)

    with get_db() as conn:
        row = conn.execute("SELECT state, intent_digest FROM signer_operations WHERE operation_id = ?", (op_id,)).fetchone()
        if row and (row[0] in _LOCKED or row[0] not in _RETRYABLE):
            raise SigningRefused(f"replay prevented: operation {op_id} is already {row[0]}")
        if row and row[1] != digest:
            raise SigningRefused(f"replay prevented: operation {op_id} already exists with a different intent")
        if not row:
            conn.execute("INSERT OR IGNORE INTO signer_operations (operation_id, operation_type, network, intent_digest,"
                         " fingerprint, state, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'INTENT', ?, ?)",
                         (op_id, operation_type, network, digest, fingerprint, _now(), _now()))
        # Atomic claim: exactly one caller moves the operation to PREPARED. A
        # PREPARED row means another attempt is in flight (or was interrupted
        # mid-signing: an operator must reconcile it) -> refuse, never race.
        cur = conn.execute("UPDATE signer_operations SET state = 'PREPARED', fingerprint = ?, updated_at = ? "
                           "WHERE operation_id = ? AND intent_digest = ? AND state IN ('INTENT', 'AWAITING_APPROVAL', 'REJECTED')",
                           (fingerprint, _now(), op_id, digest))
        conn.commit()
        if cur.rowcount != 1:
            raise SigningRefused(f"replay prevented: operation {op_id} is already in flight")

    signed_lvbh = _height(last_valid_block_height)
    try:
        if remote:
            approved_tx, approvals, approved_lvbh = load_approved_message(op_id, digest)
            if not approvals:
                file_approval_request(op_id, digest, {**described, "operation_id": op_id,
                                                      "operation_type": operation_type, "network": network},
                                      tx_bytes=tx_bytes, fingerprint=fingerprint,
                                      last_valid_block_height=last_valid_block_height)
                _set_state(op_id, "AWAITING_APPROVAL")
                log_audit("SIGN_APPROVAL_REQUIRED", "INFO", f"[B2] {op_id} waits for operator approvals (nothing signed)",
                          details={"operation_id": op_id, "intent_digest": digest})
                raise ApprovalRequired(f"operator approvals required for {op_id} (intent {digest[:16]}…)")
            # Approvals bind ONE exact message: sign the approved bytes, never a
            # rebuilt transaction (the signer would reject it anyway).
            if approved_tx != tx_bytes:
                if signer_index is not None:
                    raise SigningRefused(f"{op_id}: the approved message differs from this multi-signer "
                                         "transaction; it cannot be substituted (new approval required)")
                tx_bytes, fingerprint = approved_tx, message_fingerprint(approved_tx)
            # Same bytes or substituted: the height filed with the approved
            # message is the one proven for it (None for older requests).
            signed_lvbh = approved_lvbh
            op = SignOperation.from_transaction(tx_bytes, operation_id=op_id, operation_type=operation_type,
                                                network=network, approvals=tuple(approvals))
            if signer_index is None:
                signed = key_manager.sign_transaction(tx_bytes, operation=op)
            else:
                signed = key_manager.sign_transaction_at_index(tx_bytes, signer_index=signer_index, operation=op)
        else:
            signed = (key_manager.sign_transaction(tx_bytes) if signer_index is None
                      else key_manager.sign_transaction_at_index(tx_bytes, signer_index=signer_index))
    except ApprovalRequired:
        raise
    except RemoteSignerError as exc:
        _set_state(op_id, "REJECTED", detail=str(exc)[:300])
        raise SigningRefused(f"signer refused {op_id}: {exc}") from exc
    _set_state(op_id, "SIGNED", fingerprint=fingerprint, last_valid_block_height=signed_lvbh)
    return signed


def _op_for(tx_bytes: bytes) -> Optional[str]:
    from security.remote_signer import message_fingerprint

    try:
        fp = message_fingerprint(tx_bytes)
    except Exception:  # noqa: BLE001
        return None
    ensure_schema()
    with get_db() as conn:
        row = conn.execute("SELECT operation_id FROM signer_operations WHERE fingerprint = ? ORDER BY updated_at DESC LIMIT 1",
                           (fp,)).fetchone()
    return row[0] if row else None


def mark_broadcast(signed_tx_bytes: bytes, signature: str, key_manager: Any = None) -> Optional[str]:
    """RPC accepted the transaction: BROADCAST (not CONFIRMED — reconciliation decides)."""
    op_id = _op_for(signed_tx_bytes)
    if not op_id:
        return None
    _set_state(op_id, "BROADCAST", signature=str(signature))
    if key_manager is not None and hasattr(key_manager, "report_outcome"):
        try:
            key_manager.report_outcome(op_id, signed_tx_bytes, "BROADCAST")
        except Exception as exc:  # noqa: BLE001 - the signer keeps SIGNED; still never re-signs
            _log.warning("signing: report_outcome(BROADCAST) failed for %s: %s", op_id, exc)
    return op_id


def mark_unknown(signed_tx_bytes: bytes, error: str, key_manager: Any = None) -> Optional[str]:
    """Send raised after signing: the tx MAY be on-chain. UNKNOWN, never retried."""
    op_id = _op_for(signed_tx_bytes)
    if not op_id:
        return None
    _set_state(op_id, "UNKNOWN", detail=str(error)[:300])
    log_audit("SIGN_OPERATION_UNKNOWN", "ERROR", f"[B2] {op_id} outcome UNKNOWN after signing; not retried",
              details={"operation_id": op_id, "error": str(error)[:200]})
    if key_manager is not None and hasattr(key_manager, "report_outcome"):
        try:
            key_manager.report_outcome(op_id, signed_tx_bytes, "UNKNOWN_RECOVERY")
        except Exception as exc:  # noqa: BLE001
            _log.warning("signing: report_outcome(UNKNOWN_RECOVERY) failed for %s: %s", op_id, exc)
    return op_id


def signed_message_last_valid_height(signed_tx_bytes: bytes) -> Optional[int]:
    """lastValidBlockHeight recorded for EXACTLY this signed message (matched by
    its fingerprint), or None when none was proven for it."""
    from security.remote_signer import message_fingerprint

    try:
        fp = message_fingerprint(signed_tx_bytes)
    except Exception:  # noqa: BLE001
        return None
    ensure_schema()
    with get_db() as conn:
        row = conn.execute("SELECT last_valid_block_height FROM signer_operations WHERE fingerprint = ? "
                           "ORDER BY updated_at DESC LIMIT 1", (fp,)).fetchone()
    return _height(row[0]) if row else None


def is_blockhash_not_found(error: Any) -> bool:
    """The RPC rejected the transaction because its blockhash is unknown."""
    text = str(error).lower()
    return "blockhashnotfound" in text or "blockhash not found" in text


def mark_expired(signed_tx_bytes: bytes, error: str, key_manager: Any = None, evidence: str = "") -> Optional[str]:
    """Signed, and PROVEN never to have landed: EXPIRED. Only for the full proof
    gathered by the broadcast site (see mark_send_failure). Terminal for this
    operation_id (never re-signed); unlike UNKNOWN it does not put the signer into
    recovery."""
    op_id = _op_for(signed_tx_bytes)
    if not op_id:
        return None
    _set_state(op_id, "EXPIRED", detail=f"{evidence} | {error}"[:300])
    log_audit("SIGN_OPERATION_EXPIRED", "WARN", f"[B2] {op_id} expired: blockhash past its last valid block "
              "height and the signature is absent from the node's history; never re-signed",
              details={"operation_id": op_id, "evidence": evidence[:300], "error": str(error)[:200]})
    if key_manager is not None and hasattr(key_manager, "report_outcome"):
        try:
            key_manager.report_outcome(op_id, signed_tx_bytes, "EXPIRED")
        except Exception as exc:  # noqa: BLE001 - the signer keeps SIGNED; still never re-signs
            _log.warning("signing: report_outcome(EXPIRED) failed for %s: %s", op_id, exc)
    return op_id


def mark_send_failure(signed_tx_bytes: bytes, error: Any, key_manager: Any = None,
                      expiry_evidence: Optional[str] = None) -> Optional[str]:
    """Classify a failed send of a SIGNED transaction.

    EXPIRED only when the broadcast site supplies `expiry_evidence`: the full
    proof (lastValidBlockHeight of THIS message, finalized block height past it,
    blockhash invalid at the node, usable signature history with no status).
    A BlockhashNotFound refusal or an isBlockhashValid=false alone is NOT proof.
    Anything else is ambiguous -> UNKNOWN (never retried, signer recovery,
    reconciliation decides)."""
    if is_blockhash_not_found(error) and expiry_evidence:
        return mark_expired(signed_tx_bytes, str(error), key_manager, evidence=expiry_evidence)
    return mark_unknown(signed_tx_bytes, str(error), key_manager)


__all__ = ["sign_for_operation", "mark_broadcast", "mark_unknown", "mark_expired", "mark_send_failure",
           "is_blockhash_not_found", "signed_message_last_valid_height", "SigningRefused", "ApprovalRequired",
           "load_approvals", "load_approved_message", "store_approval", "file_approval_request", "operation_state", "ensure_schema"]
