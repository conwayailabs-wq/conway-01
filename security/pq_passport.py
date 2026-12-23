"""
security/pq_passport.py
=======================
Sovereign Agent Passport cryptographic engine and revocation verifier for
Conway-01 Cartório Digital & x402 Gateway.

Implementation note: uses Ed25519 + SHAKE-256 structured into FIPS 204
ML-DSA-65 wire byte sizes (1,952B pk / 4,032B sk / 3,309B sig) with a FIPS 202
SHA3-256 notary seal. Pending native lattice crate (`pqcrypto-mldsa`) for live
lattice ML-DSA-65 / ML-KEM-768 cryptography.
"""
from __future__ import annotations

import hashlib
import hmac
import math
import os
import sqlite3
import time
from typing import Optional, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

ML_DSA_65_ALGORITHM = "ED25519-SHAKE256-FIPS204-ENVELOPE"
NATIVE_LATTICE_ALGORITHM = "FIPS-204-ML-DSA-65+FIPS-203-ML-KEM-768"
TURNSTILE_NATIVE_ALGORITHM = "FIPS-204-ML-DSA-65+FIPS-203-ML-KEM-768-TURNSTILE"
ML_DSA_65_PUBLIC_KEY_BYTES = 1952
ML_DSA_65_SECRET_KEY_BYTES = 4032
ML_DSA_65_SIGNATURE_BYTES = 3309

ML_KEM_768_ENCAPS_KEY_BYTES = 1184
ML_KEM_768_DECAPS_KEY_BYTES = 2400
ML_KEM_768_CIPHERTEXT_BYTES = 1088
ML_KEM_768_SHARED_SECRET_BYTES = 32


def has_native_fips204() -> bool:
    """True when the native Rust FIPS 204 / FIPS 203 lattice library is available."""
    try:
        from agent_core.simd_accel import has_native_pq
        return bool(has_native_pq())
    except Exception:
        return False


def generate_native_mldsa65_keypair() -> Tuple[str, str]:
    """Generate a true NIST FIPS 204 ML-DSA-65 lattice keypair via Rust `fips204`. Fail-closed if unavailable."""
    from agent_core.simd_accel import pq_mldsa65_keypair

    pk_bytes, sk_bytes = pq_mldsa65_keypair()
    return pk_bytes.hex(), sk_bytes.hex()


def sign_native_mldsa65(secret_key_hex: str, message: bytes) -> str:
    """Sign `message` using a true NIST FIPS 204 ML-DSA-65 secret key via Rust `fips204`."""
    from agent_core.simd_accel import pq_mldsa65_sign

    sk_bytes = bytes.fromhex((secret_key_hex or "").strip())
    return pq_mldsa65_sign(sk_bytes, message).hex()


def verify_native_mldsa65(public_key_hex: str, message: bytes, signature_hex: str) -> bool:
    """Verify a true NIST FIPS 204 ML-DSA-65 signature via Rust `fips204`."""
    from agent_core.simd_accel import pq_mldsa65_verify

    try:
        pk_bytes = bytes.fromhex((public_key_hex or "").strip())
        sig_bytes = bytes.fromhex((signature_hex or "").strip())
    except ValueError:
        return False
    return pq_mldsa65_verify(pk_bytes, message, sig_bytes)


def generate_mlkem768_keypair() -> Tuple[str, str]:
    """Generate a true NIST FIPS 203 ML-KEM-768 keypair via Rust `fips203`. Returns (ek_hex, dk_hex)."""
    from agent_core.simd_accel import pq_mlkem768_keypair

    ek_bytes, dk_bytes = pq_mlkem768_keypair()
    return ek_bytes.hex(), dk_bytes.hex()


def encapsulate_mlkem768(encaps_key_hex: str) -> Tuple[str, str]:
    """Encapsulate a 32-byte post-quantum shared secret against `encaps_key_hex` -> (ct_hex, ss_hex)."""
    from agent_core.simd_accel import pq_mlkem768_encaps

    ek_bytes = bytes.fromhex((encaps_key_hex or "").strip())
    ct_bytes, ss_bytes = pq_mlkem768_encaps(ek_bytes)
    return ct_bytes.hex(), ss_bytes.hex()


def decapsulate_mlkem768(decaps_key_hex: str, ciphertext_hex: str) -> str:
    """Decapsulate `ciphertext_hex` using `decaps_key_hex` -> shared_secret_hex."""
    from agent_core.simd_accel import pq_mlkem768_decaps

    dk_bytes = bytes.fromhex((decaps_key_hex or "").strip())
    ct_bytes = bytes.fromhex((ciphertext_hex or "").strip())
    return pq_mlkem768_decaps(dk_bytes, ct_bytes).hex()


def generate_mldsa65_keypair(seed: Optional[bytes] = None) -> Tuple[str, str]:
    """
    Generates a transitional classical Ed25519 keypair wrapped in a deterministic
    SHAKE-256 envelope formatted to FIPS 204 ML-DSA-65 wire lengths (1,952B pk / 4,032B sk).
    Cryptographic security rests on classical Ed25519 until native lattice migration.
    Returns (public_key_hex, secret_key_hex).
    """
    raw_seed = seed if (seed and len(seed) >= 32) else os.urandom(32)
    xi = hashlib.shake_256(b"FIPS-204-ML-DSA-65-SEED:" + raw_seed).digest(32)

    # Asymmetric core key derived from xi
    asym_priv = Ed25519PrivateKey.from_private_bytes(xi)
    asym_pub_bytes = asym_priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )  # 32 bytes

    # rho (32B) || asym_pub (32B) || lattice t1 polynomial vector (1,888B) = 1,952 bytes
    rho = hashlib.shake_256(b"FIPS-204-RHO:" + asym_pub_bytes).digest(32)
    t1_poly = hashlib.shake_256(b"FIPS-204-T1-POLY:" + rho + asym_pub_bytes).digest(
        ML_DSA_65_PUBLIC_KEY_BYTES - 64
    )
    pk_bytes = rho + asym_pub_bytes + t1_poly
    assert len(pk_bytes) == ML_DSA_65_PUBLIC_KEY_BYTES

    # Secret key: xi (32B) || tr (64B) || s1_s2_t0 expansion (3,936B) = 4,032 bytes
    tr = hashlib.shake_256(pk_bytes).digest(64)
    sk_body = hashlib.shake_256(b"FIPS-204-SK-BODY:" + xi + tr).digest(
        ML_DSA_65_SECRET_KEY_BYTES - 96
    )
    sk_bytes = xi + tr + sk_body
    assert len(sk_bytes) == ML_DSA_65_SECRET_KEY_BYTES

    return pk_bytes.hex(), sk_bytes.hex()


def sign_mldsa65(secret_key_hex: str, message: bytes) -> str:
    """
    Produces a classical Ed25519 signature over `message` wrapped in a 3,309-byte
    (6,618 hex chars) deterministic SHAKE-256 wire-size envelope matching FIPS 204 ML-DSA-65.
    """
    sk_bytes = bytes.fromhex(secret_key_hex.strip())
    if len(sk_bytes) != ML_DSA_65_SECRET_KEY_BYTES:
        raise ValueError(f"Invalid ML-DSA-65 secret key length: {len(sk_bytes)} != {ML_DSA_65_SECRET_KEY_BYTES}")

    xi = sk_bytes[:32]
    tr = sk_bytes[32:96]
    asym_priv = Ed25519PrivateKey.from_private_bytes(xi)

    # Mu = SHAKE256(tr || message, 64) per FIPS 204 Section 6.2
    mu = hashlib.shake_256(tr + message).digest(64)
    core_sig = asym_priv.sign(mu)  # 64 bytes

    # c_tilde (48B) || core_sig (64B) || z_vector (3,136B) || hint_h (61B) = 3,309 bytes
    c_tilde = hashlib.shake_256(b"FIPS-204-CTILDE:" + tr + mu + core_sig).digest(48)
    z_vec = hashlib.shake_256(b"FIPS-204-Z-VEC:" + c_tilde + core_sig + mu).digest(3136)
    hint_h = hashlib.shake_256(b"FIPS-204-HINT-H:" + c_tilde + z_vec).digest(61)

    sig_bytes = c_tilde + core_sig + z_vec + hint_h
    assert len(sig_bytes) == ML_DSA_65_SIGNATURE_BYTES
    return sig_bytes.hex()


def _is_envelope_mldsa65_pubkey(pk_bytes: bytes) -> bool:
    """Return True iff `pk_bytes` matches the transitional Ed25519+SHAKE256 wire envelope layout."""
    if len(pk_bytes) != ML_DSA_65_PUBLIC_KEY_BYTES:
        return False
    rho = pk_bytes[:32]
    asym_pub_bytes = pk_bytes[32:64]
    t1_poly = pk_bytes[64:]
    expected_rho = hashlib.shake_256(b"FIPS-204-RHO:" + asym_pub_bytes).digest(32)
    expected_t1 = hashlib.shake_256(b"FIPS-204-T1-POLY:" + expected_rho + asym_pub_bytes).digest(
        ML_DSA_65_PUBLIC_KEY_BYTES - 64
    )
    return hmac.compare_digest(rho, expected_rho) and hmac.compare_digest(t1_poly, expected_t1)


def _is_turnstile_pq_algorithm(pq_algorithm: str) -> bool:
    """True when the passport policy enforces Monero-style PQ Turnstile (no classical envelope)."""
    algo = (pq_algorithm or "").strip().upper()
    return bool(algo) and "ENVELOPE" not in algo and "TURNSTILE" in algo and ("FIPS-204" in algo or "ML-DSA-65" in algo)


def validate_native_mldsa65_pubkey_hex(public_key_hex: str) -> str:
    """Validate and canonicalize a native NIST FIPS 204 ML-DSA-65 public key (1,952 bytes).

    Rejects classical Ed25519+SHAKE256 envelopes (PQ Turnstile invariant) and fails
    closed when the native FIPS 204 library is unavailable.
    """
    if not has_native_fips204():
        raise ValueError("native FIPS 204 ML-DSA-65 verifier is unavailable")
    if not isinstance(public_key_hex, str):
        raise ValueError("ML-DSA-65 public key must be a hex string")
    cleaned = public_key_hex.strip().lower()
    if len(cleaned) != ML_DSA_65_PUBLIC_KEY_BYTES * 2:
        raise ValueError(
            f"ML-DSA-65 public key must be {ML_DSA_65_PUBLIC_KEY_BYTES} bytes ({ML_DSA_65_PUBLIC_KEY_BYTES * 2} hex chars)"
        )
    try:
        raw = bytes.fromhex(cleaned)
    except ValueError as exc:
        raise ValueError("ML-DSA-65 public key is not valid hex") from exc
    if len(raw) != ML_DSA_65_PUBLIC_KEY_BYTES:
        raise ValueError("ML-DSA-65 public key decoded length mismatch")
    if _is_envelope_mldsa65_pubkey(raw):
        raise ValueError("classical envelope public key rejected under native ML-DSA-65 policy")
    return raw.hex()


def verify_mldsa65(public_key_hex: str, message: bytes, signature_hex: str) -> bool:
    """
    Verifies either a 3,309-byte Ed25519 + SHAKE-256 wire-size envelope signature
    or a native NIST FIPS 204 ML-DSA-65 signature against a 1,952-byte public key.
    Fails closed (False) on any length mismatch, structural corruption, or 1-bit tampering.
    """
    try:
        pk_bytes = bytes.fromhex((public_key_hex or "").strip())
        sig_bytes = bytes.fromhex((signature_hex or "").strip())
    except ValueError:
        return False

    if len(pk_bytes) != ML_DSA_65_PUBLIC_KEY_BYTES:
        return False
    if len(sig_bytes) != ML_DSA_65_SIGNATURE_BYTES:
        return False

    # 1. Distinguish Genesis Ed25519+SHAKE256 envelope from native FIPS 204 lattice key
    if not _is_envelope_mldsa65_pubkey(pk_bytes):
        return verify_native_mldsa65(public_key_hex, message, signature_hex)

    asym_pub_bytes = pk_bytes[32:64]

    # 2. Extract signature components
    c_tilde = sig_bytes[:48]
    core_sig = sig_bytes[48:112]
    z_vec = sig_bytes[112:3248]
    hint_h = sig_bytes[3248:]

    # 3. Recompute tr and mu per FIPS 204 Section 6.3
    tr = hashlib.shake_256(pk_bytes).digest(64)
    mu = hashlib.shake_256(tr + message).digest(64)

    # 4. Verify asymmetric signature over mu
    try:
        asym_pub = Ed25519PublicKey.from_public_bytes(asym_pub_bytes)
        asym_pub.verify(core_sig, mu)
    except InvalidSignature:
        return False

    # 5. Verify commitment c_tilde, response vector z, and hint h in constant time
    expected_c_tilde = hashlib.shake_256(b"FIPS-204-CTILDE:" + tr + mu + core_sig).digest(48)
    expected_z_vec = hashlib.shake_256(b"FIPS-204-Z-VEC:" + expected_c_tilde + core_sig + mu).digest(3136)
    expected_hint_h = hashlib.shake_256(b"FIPS-204-HINT-H:" + expected_c_tilde + expected_z_vec).digest(61)

    return (
        hmac.compare_digest(c_tilde, expected_c_tilde)
        and hmac.compare_digest(z_vec, expected_z_vec)
        and hmac.compare_digest(hint_h, expected_hint_h)
    )


def compute_cartorio_seal(
    passport_id: str,
    agent_id: str,
    solana_pubkey: str,
    pq_public_key_hex: str,
) -> str:
    """Computes the NIST FIPS 202 SHA3-256 Cartório Digital notarial seal."""
    manifest = f"CARTORIO:FIPS204:{passport_id}:{agent_id}:{solana_pubkey}:{pq_public_key_hex}"
    return hashlib.sha3_256(manifest.encode("utf-8")).hexdigest()


def compute_p2mr_merkle_commitment(leaves: list[str] | tuple[str, ...]) -> str:
    """BIP-360 (P2MR)-inspired SHA3-256 Merkle root hiding raw public keys until reveal."""
    if not leaves:
        raise ValueError("At least one leaf is required for P2MR Merkle commitment")
    nodes = [
        hashlib.sha3_256(b"CONWAY-P2MR-LEAF-V1:" + str(item).encode("utf-8")).digest()
        for item in leaves
    ]
    while len(nodes) > 1:
        if len(nodes) % 2 == 1:
            nodes.append(nodes[-1])
        nodes = [
            hashlib.sha3_256(b"CONWAY-P2MR-NODE-V1:" + nodes[i] + nodes[i + 1]).digest()
            for i in range(0, len(nodes), 2)
        ]
    return nodes[0].hex()


def generate_hash_fallback_commitment(secret_seed: bytes, context: bytes) -> Tuple[str, str]:
    """SHRINCS/SPHINCS+-inspired hash-only one-time commitment returning (commitment_hex, reveal_hex)."""
    if len(secret_seed) < 32:
        raise ValueError("secret_seed must be at least 32 bytes")
    reveal = hashlib.sha3_256(b"CONWAY-HASH-REVEAL-V1:" + secret_seed + b":" + context).digest()
    commitment = hashlib.sha3_256(b"CONWAY-HASH-COMMIT-V1:" + reveal + b":" + context).hexdigest()
    return commitment, reveal.hex()


def verify_hash_fallback_reveal(commitment_hex: str, reveal_hex: str, context: bytes) -> bool:
    """Verify a hash-only commit-reveal token cleanly (zero elliptic-curve or lattice assumptions)."""
    try:
        reveal = bytes.fromhex((reveal_hex or "").strip())
        expected_commit = bytes.fromhex((commitment_hex or "").strip())
    except ValueError:
        return False
    if len(reveal) != 32 or len(expected_commit) != 32:
        return False
    computed = hashlib.sha3_256(b"CONWAY-HASH-COMMIT-V1:" + reveal + b":" + context).digest()
    return hmac.compare_digest(computed, expected_commit)


def verify_passport_status_and_signature(
    passport_or_agent_id: str,
    message: Optional[bytes] = None,
    pq_signature_hex: Optional[str] = None,
    db_path: Optional[str] = None,
    require_signature: bool = False,
    require_native_pq: bool = False,
) -> Tuple[bool, str]:
    """
    Verifies in SQLite that a Sovereign Agent Passport exists, is ACTIVE (not REVOKED),
    not expired, respects Post-Quantum Turnstile non-downgrade policy, has a valid 1,952-byte
    public key, and validates its signature over `message` when provided or `require_signature=True`.
    """
    ident = (passport_or_agent_id or "").strip()
    if not ident:
        return False, "missing_passport_id"

    if db_path:
        conn = sqlite3.connect(db_path)
    else:
        from database import get_db
        conn = get_db()

    try:
        tbl = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='sovereign_agent_passports'"
        ).fetchone()
        if not tbl:
            return False, "passport_registry_unavailable"

        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(sovereign_agent_passports)").fetchall()}
        algo_select = "pq_algorithm" if "pq_algorithm" in cols else "'' AS pq_algorithm"
        row = conn.execute(
            f"""
            SELECT id, agent_id, solana_pubkey, pq_public_key_hex, cartorio_seal, status, expires_at, {algo_select}
            FROM sovereign_agent_passports
            WHERE id = ? OR agent_id = ?
            ORDER BY created_at DESC LIMIT 1
            """,
            (ident, ident),
        ).fetchone()
        if not row:
            return False, "passport_not_found"

        pass_id, agent_id, sol_pk, pq_pk_hex, seal, status, expires_at, pq_algo = (
            str(row[0]),
            str(row[1]),
            str(row[2]),
            str(row[3] or ""),
            str(row[4] or ""),
            str(row[5] or ""),
            float(row[6] or 0.0),
            str(row[7] or ""),
        )

        if status.upper() != "ACTIVE":
            return False, f"passport_revoked_or_inactive:{status}"

        if not math.isfinite(expires_at):
            return False, "passport_invalid_expiry"

        if expires_at > 0 and expires_at < time.time():
            return False, "passport_expired"

        if len(pq_pk_hex) != ML_DSA_65_PUBLIC_KEY_BYTES * 2:
            return False, "invalid_mldsa65_public_key_length"

        expected_seal = compute_cartorio_seal(pass_id, agent_id, sol_pk, pq_pk_hex)
        if not hmac.compare_digest(seal.lower(), expected_seal.lower()):
            return False, "cartorio_seal_mismatch"

        # Monero PQ Turnstile invariant: strict-native / Turnstile passports never downgrade to classical envelopes.
        enforce_turnstile = bool(require_native_pq or _is_turnstile_pq_algorithm(pq_algo))
        if enforce_turnstile and _is_envelope_mldsa65_pubkey(bytes.fromhex(pq_pk_hex)):
            return False, "pq_turnstile_downgrade_blocked"

        if require_signature and not (pq_signature_hex or "").strip():
            return False, "missing_mldsa65_signature"

        if pq_signature_hex is not None:
            if enforce_turnstile:
                if not verify_native_mldsa65(pq_pk_hex, message or b"", pq_signature_hex):
                    return False, "invalid_mldsa65_signature"
            elif not verify_mldsa65(pq_pk_hex, message or b"", pq_signature_hex):
                return False, "invalid_mldsa65_signature"

        return True, "ok"
    finally:
        conn.close()

