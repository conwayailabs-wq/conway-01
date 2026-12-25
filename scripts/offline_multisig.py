"""Offline Multi-Sig Approval Protocol (Block 2 Extension).

Allows operators to export unapproved intents from the central Conway server,
sign them purely offline on isolated/air-gapped devices with their own keys,
and import verified signatures back into the central SQLite database.
"""
from __future__ import annotations

import base64
import hmac
import json
import time
from pathlib import Path
from typing import Any, Dict, Optional

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from scripts.approve_operation import (
    APPROVAL_PAYLOAD_VERSION,
    IntentMismatch,
    approval_message,
    decode_transaction,
    intent_digest,
    intent_from_transaction,
    load_operator_key,
    load_verified_request,
    public_b64,
    render,
)

INTENT_PACKAGE_VERSION = 1
APPROVAL_PACKAGE_VERSION = 1


def export_intent(operation_id: str, network: str) -> Dict[str, Any]:
    """Export an unapproved operation intent package for offline signing."""
    decoded, canon, digest = load_verified_request(operation_id, network)
    from database import get_db

    with get_db() as conn:
        row = conn.execute(
            "SELECT tx_b64, status FROM signer_approval_requests WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()
    if not row or not row[0]:
        raise SystemExit(f"no valid pending transaction bytes for {operation_id}")
    tx_b64, status = row
    if status in ("COMPLETED", "REJECTED", "EXPIRED"):
        raise SystemExit(f"operation {operation_id} is already finalized ({status})")

    return {
        "version": INTENT_PACKAGE_VERSION,
        "operation_id": operation_id,
        "network": network,
        "operation_type": canon["operation_type"],
        "tx_b64": tx_b64,
        "intent_digest": digest,
        "message_fingerprint": decoded["message_fingerprint"],
        "exported_at": int(time.time()),
    }


def sign_offline(
    intent_pkg: Dict[str, Any],
    key: Any,
    ttl: int = 600,
    *,
    expected_network: Optional[str] = None,
    pq_secret_key_hex: Optional[str] = None,
) -> Dict[str, Any]:
    """Sign an intent package purely offline. Requires NO database or network connection."""
    if not isinstance(intent_pkg, dict) or intent_pkg.get("version") != INTENT_PACKAGE_VERSION:
        raise SystemExit("invalid intent package version")
    op_id = intent_pkg.get("operation_id")
    network = intent_pkg.get("network")
    op_type = intent_pkg.get("operation_type")
    tx_b64 = intent_pkg.get("tx_b64")
    pkg_digest = intent_pkg.get("intent_digest")
    pkg_fp = intent_pkg.get("message_fingerprint")

    if not (op_id and network and op_type and tx_b64 and pkg_digest and pkg_fp):
        raise SystemExit("malformed intent package: missing required fields")
    if expected_network and network != expected_network:
        raise IntentMismatch(f"REFUSED: intent network is {network!r}, expected {expected_network!r}")

    try:
        decoded = decode_transaction(base64.b64decode(tx_b64, validate=True))
    except ValueError as exc:
        raise IntentMismatch(f"REFUSED: invalid transaction bytes in package: {exc}")

    canon = intent_from_transaction(decoded, op_id, op_type, network)
    computed_digest = intent_digest(canon)
    computed_fp = decoded["message_fingerprint"]

    if not hmac.compare_digest(pkg_digest, computed_digest):
        raise IntentMismatch("REFUSED: package intent_digest does not match real transaction bytes")
    if not hmac.compare_digest(pkg_fp, computed_fp):
        raise IntentMismatch("REFUSED: package message_fingerprint does not match real transaction bytes")

    exp = int(time.time()) + int(ttl)
    msg_bytes = approval_message(computed_digest, computed_fp, op_id, exp)
    sig = base64.b64encode(key.sign(msg_bytes)).decode()
    pub = public_b64(key)

    pkg = {
        "version": APPROVAL_PACKAGE_VERSION,
        "operation_id": op_id,
        "network": network,
        "operator_pubkey": pub,
        "expires_at": exp,
        "signature": sig,
        "intent_digest": computed_digest,
        "message_fingerprint": computed_fp,
        "signed_at": int(time.time()),
    }
    if pq_secret_key_hex is not None and str(pq_secret_key_hex).strip():
        from security.pq_passport import sign_native_mldsa65

        pkg["pq_signature"] = sign_native_mldsa65(pq_secret_key_hex, msg_bytes)
    return pkg


def import_approval(approval_pkg: Dict[str, Any], *, policy_cfg: Any) -> Dict[str, Any]:
    from finance.signing import store_approval

    if not isinstance(approval_pkg, dict) or approval_pkg.get('version') != APPROVAL_PACKAGE_VERSION:
        raise SystemExit('invalid approval package version')

    if policy_cfg is None:
        raise IntentMismatch('REFUSED: authoritative signer policy is required (policy_cfg cannot be None)')

    # Quorum rules are the signer's own (security.signer_policy): at least
    # MIN_APPROVAL_THRESHOLD distinct, valid operator keys; never a single operator.
    from security.signer_policy import MIN_APPROVAL_THRESHOLD, operator_key_set

    threshold = getattr(policy_cfg, 'approval_threshold', 0)
    allowed_ops = getattr(policy_cfg, 'operator_pubkeys_b64', None)
    if not allowed_ops:
        raise IntentMismatch('REFUSED: operator_pubkeys_b64 in signer policy is missing, empty or below threshold')
    try:
        n_ops = len(operator_key_set(allowed_ops))
    except ValueError as exc:
        raise IntentMismatch(f'REFUSED: malformed operator pubkey in signer policy: {exc}') from exc
    if isinstance(threshold, bool) or not isinstance(threshold, int) or threshold < MIN_APPROVAL_THRESHOLD:
        raise IntentMismatch('REFUSED: invalid or unconfigured approval threshold in signer policy '
                             f'(minimum {MIN_APPROVAL_THRESHOLD})')
    if n_ops < threshold:
        raise IntentMismatch('REFUSED: operator_pubkeys_b64 in signer policy is missing, empty or below threshold')

    op_id = approval_pkg.get('operation_id')
    network = approval_pkg.get('network')
    pub = approval_pkg.get('operator_pubkey')
    exp = approval_pkg.get('expires_at')
    sig = approval_pkg.get('signature')
    pkg_digest = approval_pkg.get('intent_digest')
    pkg_fp = approval_pkg.get('message_fingerprint')

    if not (op_id and network and pub and exp and sig and pkg_digest and pkg_fp):
        raise SystemExit('malformed approval package: missing required fields')

    now = int(time.time())
    if int(exp) <= now:
        raise IntentMismatch(f'REFUSED: approval for {op_id} is expired')

    max_ttl = getattr(policy_cfg, 'approval_max_ttl_seconds', 0)
    if max_ttl > 0 and int(exp) > now + max_ttl:
        raise IntentMismatch(f'REFUSED: approval TTL exceeds policy maximum ({max_ttl}s)')

    policy_net = getattr(policy_cfg, 'network', None)
    if policy_net and network != policy_net:
        raise IntentMismatch(f'REFUSED:approval network {network!r} does not match signer policy network {policy_net!r}')

    if pub not in allowed_ops:
        raise IntentMismatch(f'REFUSED: operator pubkey {pub} not authorized in signer policy')

    decoded, canon, db_digest = load_verified_request(op_id, network)
    db_fp = decoded['message_fingerprint']

    if not hmac.compare_digest(pkg_digest, db_digest):
        raise IntentMismatch('REFUSED: approval digest does not match server transaction digest')
    if not hmac.compare_digest(pkg_fp, db_fp):
        raise IntentMismatch('REFUSED:approval fingerprint does not match server transaction fingerprint')

    msg = approval_message(db_digest, db_fp, op_id, int(exp))
    try:
        sig_raw = base64.b64decode(sig, validate=True)
        pub_raw = base64.b64decode(pub, validate=True)
        pub_key = Ed25519PublicKey.from_public_bytes(pub_raw)
        pub_key.verify(sig_raw, msg)
    except Exception as exc:
        raise IntentMismatch(f'REFUSED: invalid Ed25519 approval signature: {exc}')

    require_pq = bool(getattr(policy_cfg, 'require_pq_approvals', False))
    pq_map = getattr(policy_cfg, 'operator_pq_pubkeys_hex', None) or {}
    pq_sig = str(approval_pkg.get('pq_signature') or '').strip() or None
    if require_pq or pub in pq_map:
        from security.pq_passport import validate_native_mldsa65_pubkey_hex, verify_native_mldsa65

        pq_pk = pq_map.get(pub)
        if not pq_pk:
            raise IntentMismatch(f'REFUSED: operator {pub} missing ML-DSA-65 public key in signer policy')
        try:
            canonical_pq_pk = validate_native_mldsa65_pubkey_hex(str(pq_pk))
        except ValueError as exc:
            raise IntentMismatch(f'REFUSED: invalid operator ML-DSA-65 public key in signer policy: {exc}') from exc
        if not pq_sig or not verify_native_mldsa65(canonical_pq_pk, msg, pq_sig):
            raise IntentMismatch('REFUSED: invalid or missing ML-DSA-65 PQ approval signature')

    store_approval(op_id, pub, int(exp), sig, pq_signature=pq_sig)
    return {
        'operation_id': op_id,
        'operator_pubkey': pub,
        'expires_at': int(exp),
        'pq_verified': bool(pq_sig),
        'status': 'STORED',
    }
