"""Hybrid Post-Quantum Encrypted & Authenticated RPC Channel (CONWAY-PQ-RPC-V1).

Protects RemoteSignerClient <-> scripts/remote_signer_server.py traffic against
Harvest-Now-Decrypt-Later (HNDL), MitM substitution, replay, and downgrade attacks
using:
  - NIST FIPS 203 ML-KEM-768 (native Rust `fips203` via `security.pq_passport`)
  - Ephemeral X25519 ECDH (classical hybrid forward secrecy)
  - AES-256-GCM authenticated encryption with domain/status-bound AAD
  - Optional NIST FIPS 204 ML-DSA-65 transport identity pinning + Turnstile guard
  - Nonce anti-replay cache with strict timestamp freshness window
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Tuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from security.pq_passport import (
    ML_KEM_768_CIPHERTEXT_BYTES,
    ML_KEM_768_DECAPS_KEY_BYTES,
    ML_KEM_768_ENCAPS_KEY_BYTES,
    decapsulate_mlkem768,
    encapsulate_mlkem768,
    generate_mlkem768_keypair,
    generate_native_mldsa65_keypair,
    has_native_fips204,
    sign_native_mldsa65,
    validate_native_mldsa65_pubkey_hex,
    verify_native_mldsa65,
)

SCHEME = "CONWAY-PQ-RPC-V1"
DEFAULT_MAX_SKEW_SECONDS = 60.0
_KEY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_HEX32_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_NONCE16_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_GCM_NONCE_BYTES = 12


class PQTransportError(ValueError):
    """Fail-closed error raised on any PQ transport validation/crypto failure."""


@dataclass(frozen=True)
class PQClientSession:
    """Ephemeral response decryption context held solely in client memory for one RPC."""

    request_id: str
    key_id: str
    resp_key: bytes
    bundle_fingerprint: str


class PQNonceReplayCache:
    """Bounded thread-safe in-memory nonce replay guard for encrypted RPC envelopes."""

    def __init__(self, ttl_seconds: float = 120.0, max_entries: int = 8192):
        self.ttl_seconds = float(ttl_seconds)
        self.max_entries = max(64, int(max_entries))
        self._seen: "OrderedDict[str, float]" = OrderedDict()
        self._lock = threading.Lock()

    def check_and_mark(self, replay_nonce: str, *, now: Optional[float] = None) -> None:
        current = time.time() if now is None else float(now)
        key = (replay_nonce or "").strip().lower()
        if not _NONCE16_RE.match(key):
            raise PQTransportError("Invalid PQ transport replay_nonce format")
        with self._lock:
            cutoff = current - self.ttl_seconds
            expired = [k for k, seen_at in self._seen.items() if seen_at < cutoff]
            for k in expired:
                del self._seen[k]
            if key in self._seen:
                raise PQTransportError("Replayed PQ transport nonce detected (fail-closed)")
            while len(self._seen) >= self.max_entries:
                self._seen.popitem(last=False)
            self._seen[key] = current


def _validate_key_id(key_id: str) -> str:
    cleaned = str(key_id or "").strip()
    if not _KEY_ID_RE.match(cleaned):
        raise PQTransportError(f"Invalid PQ transport key_id {key_id!r}")
    return cleaned


def _decode_fixed_hex(value: str, expected_bytes: int, label: str) -> bytes:
    cleaned = str(value or "").strip()
    if len(cleaned) != expected_bytes * 2:
        raise PQTransportError(
            f"{label} must be {expected_bytes} bytes ({expected_bytes * 2} hex chars)"
        )
    try:
        raw = bytes.fromhex(cleaned)
    except ValueError as exc:
        raise PQTransportError(f"{label} is not valid hex") from exc
    if len(raw) != expected_bytes:
        raise PQTransportError(f"{label} length mismatch after decode")
    return raw


def _transport_identity_transcript(key_id: str, mlkem_ek_hex: str, x25519_pk_hex: str) -> bytes:
    return (
        f"CONWAY-PQ-RPC-ID-V1:{key_id}:{mlkem_ek_hex.lower()}:{x25519_pk_hex.lower()}"
    ).encode("utf-8")


def bundle_fingerprint_sha3_256(key_id: str, mlkem_ek_hex: str, x25519_pk_hex: str) -> str:
    """Compute canonical SHA3-256 fingerprint of a server public PQ transport bundle."""
    return hashlib.sha3_256(
        _transport_identity_transcript(
            _validate_key_id(key_id),
            _decode_fixed_hex(mlkem_ek_hex, ML_KEM_768_ENCAPS_KEY_BYTES, "mlkem_ek_hex").hex(),
            _decode_fixed_hex(x25519_pk_hex, 32, "x25519_pk_hex").hex(),
        )
    ).hexdigest()


def generate_server_transport_identity(
    key_id: str = "sigpq1",
    *,
    include_mldsa65: bool = True,
) -> Dict[str, Any]:
    """Generate a hybrid X25519 + NIST FIPS 203 ML-KEM-768 server transport identity.

    Optionally binds a native NIST FIPS 204 ML-DSA-65 signing keypair to authenticate
    the transport bundle against MitM substitution.
    """
    if not has_native_fips204():
        raise PQTransportError("Native Rust FIPS 203/204 PQ engine is unavailable")
    kid = _validate_key_id(key_id)
    mlkem_ek_hex, mlkem_dk_hex = generate_mlkem768_keypair()
    x_sk = X25519PrivateKey.generate()
    x_pk_hex = x_sk.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()
    x_sk_hex = x_sk.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    ).hex()

    fp = bundle_fingerprint_sha3_256(kid, mlkem_ek_hex, x_pk_hex)
    identity: Dict[str, Any] = {
        "scheme": SCHEME,
        "key_id": kid,
        "mlkem_ek_hex": mlkem_ek_hex,
        "mlkem_dk_hex": mlkem_dk_hex,
        "x25519_pk_hex": x_pk_hex,
        "x25519_sk_hex": x_sk_hex,
        "fingerprint_sha3_256": fp,
    }
    if include_mldsa65:
        dsa_pk_hex, dsa_sk_hex = generate_native_mldsa65_keypair()
        transcript = _transport_identity_transcript(kid, mlkem_ek_hex, x_pk_hex)
        sig_hex = sign_native_mldsa65(dsa_sk_hex, transcript)
        identity["mldsa65_pk_hex"] = dsa_pk_hex
        identity["mldsa65_sk_hex"] = dsa_sk_hex
        identity["mldsa65_identity_sig_hex"] = sig_hex
    return identity


def export_public_transport_bundle(identity: Mapping[str, Any]) -> Dict[str, Any]:
    """Return ONLY public keys + optional ML-DSA-65 proof; never exposes secret keys."""
    if not isinstance(identity, Mapping):
        raise PQTransportError("Server transport identity must be a mapping")
    kid = _validate_key_id(str(identity.get("key_id") or ""))
    mlkem_ek_hex = _decode_fixed_hex(
        str(identity.get("mlkem_ek_hex") or ""), ML_KEM_768_ENCAPS_KEY_BYTES, "mlkem_ek_hex"
    ).hex()
    x25519_pk_hex = _decode_fixed_hex(
        str(identity.get("x25519_pk_hex") or ""), 32, "x25519_pk_hex"
    ).hex()
    bundle: Dict[str, Any] = {
        "scheme": SCHEME,
        "key_id": kid,
        "mlkem_ek_hex": mlkem_ek_hex,
        "x25519_pk_hex": x25519_pk_hex,
        "fingerprint_sha3_256": bundle_fingerprint_sha3_256(kid, mlkem_ek_hex, x25519_pk_hex),
    }
    dsa_pk = str(identity.get("mldsa65_pk_hex") or "").strip().lower()
    dsa_sig = str(identity.get("mldsa65_identity_sig_hex") or "").strip().lower()
    if dsa_pk or dsa_sig:
        bundle["mldsa65_pk_hex"] = validate_native_mldsa65_pubkey_hex(dsa_pk)
        if not dsa_sig:
            raise PQTransportError("mldsa65_identity_sig_hex missing alongside mldsa65_pk_hex")
        bundle["mldsa65_identity_sig_hex"] = dsa_sig
    return bundle


def verify_server_transport_bundle(
    bundle: Mapping[str, Any],
    *,
    expected_mldsa65_pk_hex: Optional[str] = None,
    expected_fingerprint: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate public PQ transport bundle and fail-closed on tamper/pin mismatch/downgrade."""
    if not isinstance(bundle, Mapping):
        raise PQTransportError("Public PQ transport bundle must be a JSON object")
    if str(bundle.get("scheme") or "") != SCHEME:
        raise PQTransportError(f"Unsupported PQ transport scheme: {bundle.get('scheme')!r}")
    kid = _validate_key_id(str(bundle.get("key_id") or ""))
    mlkem_ek_hex = _decode_fixed_hex(
        str(bundle.get("mlkem_ek_hex") or ""), ML_KEM_768_ENCAPS_KEY_BYTES, "mlkem_ek_hex"
    ).hex()
    x25519_pk_hex = _decode_fixed_hex(
        str(bundle.get("x25519_pk_hex") or ""), 32, "x25519_pk_hex"
    ).hex()
    computed_fp = bundle_fingerprint_sha3_256(kid, mlkem_ek_hex, x25519_pk_hex)

    declared_fp = str(bundle.get("fingerprint_sha3_256") or "").strip().lower()
    if declared_fp:
        if not _HEX32_RE.match(declared_fp) or not hmac.compare_digest(declared_fp, computed_fp):
            raise PQTransportError("PQ transport bundle fingerprint mismatch")

    if expected_fingerprint:
        pinned_fp = str(expected_fingerprint).strip().lower()
        if not _HEX32_RE.match(pinned_fp) or not hmac.compare_digest(pinned_fp, computed_fp):
            raise PQTransportError("PQ transport bundle does not match expected fingerprint")

    dsa_pk = str(bundle.get("mldsa65_pk_hex") or "").strip().lower()
    dsa_sig = str(bundle.get("mldsa65_identity_sig_hex") or "").strip().lower()
    if expected_mldsa65_pk_hex:
        try:
            pinned_dsa_pk = validate_native_mldsa65_pubkey_hex(expected_mldsa65_pk_hex)
        except ValueError as exc:
            raise PQTransportError(f"Invalid pinned mldsa65 public key: {exc}") from exc
        if not dsa_pk or not hmac.compare_digest(dsa_pk, pinned_dsa_pk):
            raise PQTransportError("PQ transport mldsa65 identity pin mismatch")
        if not dsa_sig:
            raise PQTransportError("PQ transport missing ML-DSA-65 identity signature")

    if dsa_pk or dsa_sig:
        if not (dsa_pk and dsa_sig):
            raise PQTransportError("Incomplete ML-DSA-65 identity proof in PQ bundle")
        try:
            dsa_pk = validate_native_mldsa65_pubkey_hex(dsa_pk)
        except ValueError as exc:
            raise PQTransportError(f"Invalid ML-DSA-65 identity key (Turnstile): {exc}") from exc
        transcript = _transport_identity_transcript(kid, mlkem_ek_hex, x25519_pk_hex)
        if not verify_native_mldsa65(dsa_pk, transcript, dsa_sig):
            raise PQTransportError("Invalid ML-DSA-65 signature on PQ transport bundle")

    return {
        "scheme": SCHEME,
        "key_id": kid,
        "mlkem_ek_hex": mlkem_ek_hex,
        "x25519_pk_hex": x25519_pk_hex,
        "fingerprint_sha3_256": computed_fp,
        "mldsa65_pk_hex": dsa_pk,
        "mldsa65_identity_sig_hex": dsa_sig,
    }


def _derive_session_keys(
    *,
    key_id: str,
    x25519_ss: bytes,
    mlkem_ss: bytes,
    auth_token: str,
    request_id: str,
) -> Tuple[bytes, bytes]:
    """Derive independent request and response AES-256 keys bound to X25519, ML-KEM-768, and auth."""
    auth_bind = hashlib.sha3_256(
        b"AUTH:" + (auth_token or "").encode("utf-8")
    ).digest()
    ikm = hashlib.sha3_256(
        b"CONWAY-PQ-RPC-IKM-V1|"
        + key_id.encode("utf-8")
        + b"|"
        + x25519_ss
        + b"|"
        + mlkem_ss
        + b"|"
        + auth_bind
        + b"|"
        + request_id.encode("utf-8")
    ).digest()
    req_key = hashlib.sha3_256(b"CONWAY-PQ-RPC-REQ-V1|" + ikm).digest()
    resp_key = hashlib.sha3_256(b"CONWAY-PQ-RPC-RESP-V1|" + ikm).digest()
    return req_key, resp_key


def _req_aad(key_id: str, request_id: str, replay_nonce: str) -> bytes:
    return f"{SCHEME}:REQ:{key_id}:{request_id}:{replay_nonce}".encode("utf-8")


def _resp_aad(key_id: str, request_id: str, http_status: int) -> bytes:
    return f"{SCHEME}:RESP:{key_id}:{request_id}:{int(http_status)}".encode("utf-8")


def encrypt_rpc_request(
    public_bundle: Mapping[str, Any],
    inner_payload: bytes,
    *,
    auth_token: str = "",
    request_id: Optional[str] = None,
    expected_mldsa65_pk_hex: Optional[str] = None,
    expected_fingerprint: Optional[str] = None,
) -> Tuple[Dict[str, Any], PQClientSession]:
    """Wrap a JSON-RPC request in a hybrid X25519 + ML-KEM-768 + AES-256-GCM envelope."""
    if not has_native_fips204():
        raise PQTransportError("Native Rust FIPS 203/204 PQ engine is unavailable")
    if not isinstance(inner_payload, (bytes, bytearray)) or not inner_payload:
        raise PQTransportError("inner_payload must be non-empty bytes")
    verified = verify_server_transport_bundle(
        public_bundle,
        expected_mldsa65_pk_hex=expected_mldsa65_pk_hex,
        expected_fingerprint=expected_fingerprint,
    )
    kid = verified["key_id"]
    req_id = str(request_id or f"pq_{uuid.uuid4().hex[:16]}").strip()
    if not req_id:
        raise PQTransportError("request_id cannot be empty")

    # Hybrid KEM: ephemeral X25519 + FIPS 203 ML-KEM-768
    srv_x_pub = X25519PublicKey.from_public_bytes(bytes.fromhex(verified["x25519_pk_hex"]))
    cli_x_sk = X25519PrivateKey.generate()
    cli_x_pk_hex = cli_x_sk.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()
    x25519_ss = cli_x_sk.exchange(srv_x_pub)

    mlkem_ct_hex, mlkem_ss_hex = encapsulate_mlkem768(verified["mlkem_ek_hex"])
    mlkem_ss = bytes.fromhex(mlkem_ss_hex)

    req_key, resp_key = _derive_session_keys(
        key_id=kid,
        x25519_ss=x25519_ss,
        mlkem_ss=mlkem_ss,
        auth_token=auth_token,
        request_id=req_id,
    )

    replay_nonce = os.urandom(16).hex()
    ts = time.time()
    plaintext_envelope = json.dumps(
        {
            "ts": ts,
            "replay_nonce": replay_nonce,
            "payload_b64": base64.b64encode(bytes(inner_payload)).decode("ascii"),
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")

    gcm_nonce = os.urandom(_GCM_NONCE_BYTES)
    aad = _req_aad(kid, req_id, replay_nonce)
    ciphertext = AESGCM(req_key).encrypt(gcm_nonce, plaintext_envelope, aad)

    outer_request = {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "pq_envelope",
        "params": [
            {
                "scheme": SCHEME,
                "key_id": kid,
                "request_id": req_id,
                "replay_nonce": replay_nonce,
                "cli_x25519_pk_hex": cli_x_pk_hex,
                "mlkem_ct_hex": mlkem_ct_hex,
                "nonce_b64": base64.b64encode(gcm_nonce).decode("ascii"),
                "ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"),
            }
        ],
    }
    session = PQClientSession(
        request_id=req_id,
        key_id=kid,
        resp_key=resp_key,
        bundle_fingerprint=verified["fingerprint_sha3_256"],
    )
    return outer_request, session


def decrypt_rpc_request(
    server_identity: Mapping[str, Any],
    envelope: Mapping[str, Any],
    *,
    auth_token: str = "",
    nonce_cache: Optional[PQNonceReplayCache] = None,
    max_skew_seconds: float = DEFAULT_MAX_SKEW_SECONDS,
    now: Optional[float] = None,
) -> Tuple[bytes, Dict[str, Any]]:
    """Decrypt and authenticate an incoming CONWAY-PQ-RPC-V1 envelope (fail-closed)."""
    if not has_native_fips204():
        raise PQTransportError("Native Rust FIPS 203/204 PQ engine is unavailable")
    if not isinstance(server_identity, Mapping) or not isinstance(envelope, Mapping):
        raise PQTransportError("Invalid PQ server identity or envelope object")
    if str(envelope.get("scheme") or "") != SCHEME:
        raise PQTransportError(f"Unsupported PQ envelope scheme: {envelope.get('scheme')!r}")

    expected_kid = _validate_key_id(str(server_identity.get("key_id") or ""))
    req_kid = _validate_key_id(str(envelope.get("key_id") or ""))
    if not hmac.compare_digest(expected_kid, req_kid):
        raise PQTransportError("PQ transport key_id mismatch")

    req_id = str(envelope.get("request_id") or "").strip()
    replay_nonce = str(envelope.get("replay_nonce") or "").strip().lower()
    if not req_id or not _NONCE16_RE.match(replay_nonce):
        raise PQTransportError("Invalid request_id or replay_nonce")

    cli_x_raw = _decode_fixed_hex(
        str(envelope.get("cli_x25519_pk_hex") or ""), 32, "cli_x25519_pk_hex"
    )
    srv_x_sk_raw = _decode_fixed_hex(
        str(server_identity.get("x25519_sk_hex") or ""), 32, "x25519_sk_hex"
    )
    mlkem_dk_raw = _decode_fixed_hex(
        str(server_identity.get("mlkem_dk_hex") or ""), ML_KEM_768_DECAPS_KEY_BYTES, "mlkem_dk_hex"
    )
    mlkem_ct_raw = _decode_fixed_hex(
        str(envelope.get("mlkem_ct_hex") or ""), ML_KEM_768_CIPHERTEXT_BYTES, "mlkem_ct_hex"
    )

    try:
        gcm_nonce = base64.b64decode(str(envelope.get("nonce_b64") or ""), validate=True)
        ciphertext = base64.b64decode(str(envelope.get("ciphertext_b64") or ""), validate=True)
    except Exception as exc:  # noqa: BLE001
        raise PQTransportError("Invalid base64 nonce or ciphertext in PQ envelope") from exc
    if len(gcm_nonce) != _GCM_NONCE_BYTES or len(ciphertext) < 16:
        raise PQTransportError("Malformed GCM nonce or ciphertext length")

    try:
        cli_x_pub = X25519PublicKey.from_public_bytes(cli_x_raw)
        srv_x_sk = X25519PrivateKey.from_private_bytes(srv_x_sk_raw)
        x25519_ss = srv_x_sk.exchange(cli_x_pub)
        mlkem_ss = bytes.fromhex(decapsulate_mlkem768(mlkem_dk_raw.hex(), mlkem_ct_raw.hex()))
    except Exception as exc:  # noqa: BLE001
        raise PQTransportError(f"Hybrid PQ KEM decapsulation failed: {exc}") from exc

    req_key, resp_key = _derive_session_keys(
        key_id=expected_kid,
        x25519_ss=x25519_ss,
        mlkem_ss=mlkem_ss,
        auth_token=auth_token,
        request_id=req_id,
    )
    aad = _req_aad(expected_kid, req_id, replay_nonce)
    try:
        plaintext_raw = AESGCM(req_key).decrypt(gcm_nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise PQTransportError("PQ request AEAD authentication failed") from exc

    try:
        inner_env = json.loads(plaintext_raw.decode("utf-8"))
        ts = float(inner_env["ts"])
        inner_nonce = str(inner_env["replay_nonce"]).strip().lower()
        payload_bytes = base64.b64decode(str(inner_env["payload_b64"]), validate=True)
    except Exception as exc:  # noqa: BLE001
        raise PQTransportError("Malformed decrypted PQ inner envelope") from exc

    if not hmac.compare_digest(inner_nonce, replay_nonce):
        raise PQTransportError("PQ envelope replay_nonce binding mismatch")

    current = time.time() if now is None else float(now)
    if abs(current - ts) > float(max_skew_seconds):
        raise PQTransportError("PQ envelope timestamp expired or outside skew window")

    if nonce_cache is not None:
        nonce_cache.check_and_mark(replay_nonce, now=current)

    response_ctx = {
        "scheme": SCHEME,
        "key_id": expected_kid,
        "request_id": req_id,
        "resp_key": resp_key,
    }
    return payload_bytes, response_ctx


def encrypt_rpc_response(
    response_ctx: Mapping[str, Any],
    http_status: int,
    inner_response_bytes: bytes,
) -> Dict[str, Any]:
    """Encrypt server HTTP status + JSON body under the session's response AEAD key."""
    kid = _validate_key_id(str(response_ctx.get("key_id") or ""))
    req_id = str(response_ctx.get("request_id") or "").strip()
    resp_key = bytes(response_ctx.get("resp_key") or b"")
    if not req_id or len(resp_key) != 32:
        raise PQTransportError("Invalid response encryption context")
    gcm_nonce = os.urandom(_GCM_NONCE_BYTES)
    aad = _resp_aad(kid, req_id, int(http_status))
    ciphertext = AESGCM(resp_key).encrypt(gcm_nonce, bytes(inner_response_bytes), aad)
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "result": {
            "scheme": SCHEME,
            "key_id": kid,
            "request_id": req_id,
            "http_status": int(http_status),
            "nonce_b64": base64.b64encode(gcm_nonce).decode("ascii"),
            "ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"),
        },
    }


def decrypt_rpc_response(
    session: PQClientSession,
    outer_response: Mapping[str, Any],
) -> Tuple[int, bytes]:
    """Decrypt and verify a server CONWAY-PQ-RPC-V1 response (fail-closed)."""
    if not isinstance(outer_response, Mapping):
        raise PQTransportError("Outer PQ response must be a JSON object")
    if outer_response.get("error"):
        raise PQTransportError(f"Server returned unencrypted PQ transport error: {outer_response['error']}")
    result = outer_response.get("result")
    if not isinstance(result, Mapping):
        raise PQTransportError("Missing result object in PQ transport response")
    if str(result.get("scheme") or "") != SCHEME:
        raise PQTransportError("PQ response downgrade or scheme mismatch (fail-closed)")
    if not hmac.compare_digest(str(result.get("key_id") or ""), session.key_id):
        raise PQTransportError("PQ response key_id mismatch")
    if not hmac.compare_digest(str(result.get("request_id") or ""), session.request_id):
        raise PQTransportError("PQ response request_id mismatch")
    try:
        http_status = int(result["http_status"])
        gcm_nonce = base64.b64decode(str(result.get("nonce_b64") or ""), validate=True)
        ciphertext = base64.b64decode(str(result.get("ciphertext_b64") or ""), validate=True)
    except Exception as exc:  # noqa: BLE001
        raise PQTransportError("Malformed PQ encrypted response fields") from exc
    if len(gcm_nonce) != _GCM_NONCE_BYTES or len(ciphertext) < 16:
        raise PQTransportError("Malformed PQ response nonce or ciphertext length")
    aad = _resp_aad(session.key_id, session.request_id, http_status)
    try:
        plaintext = AESGCM(session.resp_key).decrypt(gcm_nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise PQTransportError("PQ response AEAD authentication failed") from exc
    return http_status, plaintext


__all__ = [
    "DEFAULT_MAX_SKEW_SECONDS",
    "PQClientSession",
    "PQNonceReplayCache",
    "PQTransportError",
    "SCHEME",
    "bundle_fingerprint_sha3_256",
    "decrypt_rpc_request",
    "decrypt_rpc_response",
    "encrypt_rpc_request",
    "encrypt_rpc_response",
    "export_public_transport_bundle",
    "generate_server_transport_identity",
    "verify_server_transport_bundle",
]

