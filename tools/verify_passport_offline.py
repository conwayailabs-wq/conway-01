#!/usr/bin/env python3
"""Standalone, zero-API-dependency offline verifier CLI for Conway Sovereign Passports.

Any third party can verify:
  1. Snapshot byte-level immutability (`content_sha3_256`),
  2. Cartório SHA3-256 commitment (`cartorio_seal`),
  3. Canonical binding hash linking Passport + public key + Soulbound Metaplex Core asset (`canonical_binding_sha3_256`),
  4. Public key structural integrity (1,952-byte FIPS-204 Ed25519+SHAKE256 envelope OR 32-byte raw Ed25519),
  5. Optional full message signature verification (3,309-byte FIPS-204 envelope or 64-byte raw Ed25519).

Zero network requests and zero Conway server dependencies are used.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

CANONICAL_BINDING_VERSION = "CONWAY-PQ-BINDING-V1"
ML_DSA_65_PUBLIC_KEY_BYTES = 1952
ML_DSA_65_SIGNATURE_BYTES = 3309


def _compute_cartorio_seal(passport_id: str, agent_id: str, solana_pubkey: str, pq_public_key_hex: str) -> str:
    manifest = f"CARTORIO:FIPS204:{passport_id}:{agent_id}:{solana_pubkey}:{pq_public_key_hex}"
    return hashlib.sha3_256(manifest.encode("utf-8")).hexdigest()


def _compute_canonical_binding(snapshot: Dict[str, Any]) -> str:
    canonical_obj = {
        "agent_id": str(snapshot.get("agent_id") or "").strip(),
        "collection_address": str(snapshot.get("collection_address") or "").strip(),
        "onchain_asset_address": str(snapshot.get("onchain_asset_address") or "").strip(),
        "passport_id": str(snapshot.get("passport_id") or "").strip(),
        "pq_public_key_hex": str(snapshot.get("pq_public_key_hex") or "").strip().lower(),
        "solana_pubkey": str(snapshot.get("solana_pubkey") or "").strip(),
        "version": str(snapshot.get("canonical_binding_version") or CANONICAL_BINDING_VERSION).strip(),
    }
    raw = json.dumps(canonical_obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha3_256(raw.encode("utf-8")).hexdigest()


def _verify_public_key(pk_hex: str, pq_algorithm: str = "") -> tuple[bool, str, Optional[bytes]]:
    try:
        pk_bytes = bytes.fromhex((pk_hex or "").strip())
    except ValueError:
        return False, "INVALID_HEX", None

    if len(pk_bytes) == ML_DSA_65_PUBLIC_KEY_BYTES:
        rho = pk_bytes[:32]
        asym_pub_bytes = pk_bytes[32:64]
        t1_poly = pk_bytes[64:]
        expected_rho = hashlib.shake_256(b"FIPS-204-RHO:" + asym_pub_bytes).digest(32)
        expected_t1 = hashlib.shake_256(b"FIPS-204-T1-POLY:" + expected_rho + asym_pub_bytes).digest(
            ML_DSA_65_PUBLIC_KEY_BYTES - 64
        )
        if not (hmac.compare_digest(rho, expected_rho) and hmac.compare_digest(t1_poly, expected_t1)):
            alg_norm = (pq_algorithm or "").strip().upper()
            is_native_alg = bool(alg_norm) and "ENVELOPE" not in alg_norm and "ED25519" not in alg_norm and "ML-DSA-65" in alg_norm
            if is_native_alg:
                try:
                    from agent_core.simd_accel import has_native_pq
                    if has_native_pq():
                        return True, "FIPS204_MLDSA65_NATIVE", pk_bytes
                except Exception:
                    pass
            return False, "CORRUPTED_FIPS204_ENVELOPE", None
        try:
            Ed25519PublicKey.from_public_bytes(asym_pub_bytes)
        except Exception:
            return False, "INVALID_ED25519_CORE_KEY", None
        return True, "FIPS204_1952B_ENVELOPE", pk_bytes

    if len(pk_bytes) == 32:
        try:
            Ed25519PublicKey.from_public_bytes(pk_bytes)
        except Exception:
            return False, "INVALID_ED25519_32B_KEY", None
        return True, "ED25519_32B_RAW", pk_bytes

    return False, f"UNSUPPORTED_KEY_LEN_{len(pk_bytes)}", None


def _verify_signature_offline(pk_bytes: bytes, pk_format: str, message: bytes, sig_hex: str) -> tuple[bool, str]:
    try:
        sig_bytes = bytes.fromhex((sig_hex or "").strip())
    except ValueError:
        return False, "INVALID_SIGNATURE_HEX"

    if pk_format == "FIPS204_1952B_ENVELOPE":
        if len(sig_bytes) != ML_DSA_65_SIGNATURE_BYTES:
            return False, f"INVALID_SIG_LEN_{len(sig_bytes)}"
        asym_pub_bytes = pk_bytes[32:64]
        c_tilde = sig_bytes[:48]
        core_sig = sig_bytes[48:112]
        z_vec = sig_bytes[112:3248]
        hint_h = sig_bytes[3248:]

        tr = hashlib.shake_256(pk_bytes).digest(64)
        mu = hashlib.shake_256(tr + message).digest(64)
        try:
            Ed25519PublicKey.from_public_bytes(asym_pub_bytes).verify(core_sig, mu)
        except InvalidSignature:
            return False, "INVALID_ED25519_SIG"

        expected_c_tilde = hashlib.shake_256(b"FIPS-204-CTILDE:" + tr + mu + core_sig).digest(48)
        expected_z_vec = hashlib.shake_256(b"FIPS-204-Z-VEC:" + expected_c_tilde + core_sig + mu).digest(3136)
        expected_hint_h = hashlib.shake_256(b"FIPS-204-HINT-H:" + expected_c_tilde + expected_z_vec).digest(61)
        ok = (
            hmac.compare_digest(c_tilde, expected_c_tilde)
            and hmac.compare_digest(z_vec, expected_z_vec)
            and hmac.compare_digest(hint_h, expected_hint_h)
        )
        return (ok, "OK" if ok else "CORRUPTED_FIPS204_SIG_ENVELOPE")

    if pk_format == "FIPS204_MLDSA65_NATIVE":
        if len(sig_bytes) != ML_DSA_65_SIGNATURE_BYTES:
            return False, f"INVALID_SIG_LEN_{len(sig_bytes)}"
        try:
            from agent_core.simd_accel import pq_mldsa65_verify
            ok = pq_mldsa65_verify(pk_bytes, message, sig_bytes)
            return (ok, "OK" if ok else "INVALID_NATIVE_FIPS204_SIG")
        except Exception:
            return False, "NATIVE_FIPS204_VERIFIER_UNAVAILABLE"

    if pk_format == "ED25519_32B_RAW":
        if len(sig_bytes) != 64:
            return False, f"INVALID_RAW_SIG_LEN_{len(sig_bytes)}"
        try:
            Ed25519PublicKey.from_public_bytes(pk_bytes).verify(sig_bytes, message)
            return True, "OK"
        except InvalidSignature:
            return False, "INVALID_ED25519_SIG"

    return False, "UNSUPPORTED_PK_FORMAT"


def verify_snapshot_offline(
    snapshot: Dict[str, Any],
    *,
    message: Optional[bytes] = None,
    signature_hex: Optional[str] = None,
    expected_seal: Optional[str] = None,
    expected_asset: Optional[str] = None,
) -> Dict[str, Any]:
    """Independently verify a Conway Passport immutable snapshot completely offline."""
    checks: Dict[str, Any] = {}
    errors: list[str] = []

    if str(snapshot.get("status") or "").strip().upper() != "ACTIVE":
        errors.append("status_not_active")
        checks["status_active"] = False
    else:
        checks["status_active"] = True

    # 1. Byte-level content immutability hash
    claimed_content = str(snapshot.get("content_sha3_256") or "").strip().lower()
    payload_no_hash = {k: v for k, v in snapshot.items() if k != "content_sha3_256"}
    recomputed_content = hashlib.sha3_256(
        json.dumps(payload_no_hash, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()
    content_ok = bool(claimed_content) and hmac.compare_digest(claimed_content, recomputed_content)
    checks["content_sha3_256"] = content_ok
    if not content_ok:
        errors.append("content_sha3_256_mismatch")

    # 2. Public key integrity
    pk_hex = str(snapshot.get("pq_public_key_hex") or "").strip().lower()
    pq_alg = str(snapshot.get("pq_algorithm") or "").strip()
    pk_ok, pk_format, pk_bytes = _verify_public_key(pk_hex, pq_alg)
    checks["public_key_valid"] = pk_ok
    checks["public_key_format"] = pk_format
    if not pk_ok:
        errors.append(f"public_key:{pk_format}")

    # 3. Recompute Cartório SHA3-256 commitment
    claimed_seal = str(snapshot.get("cartorio_seal") or "").strip().lower()
    recomputed_seal = _compute_cartorio_seal(
        str(snapshot.get("passport_id") or "").strip(),
        str(snapshot.get("agent_id") or "").strip(),
        str(snapshot.get("solana_pubkey") or "").strip(),
        pk_hex,
    )
    seal_ok = bool(claimed_seal) and hmac.compare_digest(claimed_seal, recomputed_seal)
    if expected_seal is not None:
        seal_ok = seal_ok and hmac.compare_digest(recomputed_seal, expected_seal.strip().lower())
    checks["cartorio_seal"] = seal_ok
    if not seal_ok:
        errors.append("cartorio_seal_mismatch")

    # 4. Recompute Canonical Soulbound Binding SHA3-256
    claimed_binding = str(snapshot.get("canonical_binding_sha3_256") or "").strip().lower()
    recomputed_binding = _compute_canonical_binding(snapshot)
    binding_ok = bool(claimed_binding) and hmac.compare_digest(claimed_binding, recomputed_binding)
    if expected_asset is not None:
        binding_ok = binding_ok and hmac.compare_digest(
            str(snapshot.get("onchain_asset_address") or "").strip(),
            expected_asset.strip(),
        )
    checks["canonical_binding_sha3_256"] = binding_ok
    if not binding_ok:
        errors.append("canonical_binding_mismatch")

    # 5. Optional full signature check
    if signature_hex is not None or message is not None:
        if not signature_hex or message is None or pk_bytes is None:
            checks["signature_verified"] = False
            errors.append("missing_message_or_signature")
        else:
            sig_ok, sig_reason = _verify_signature_offline(pk_bytes, pk_format, message, signature_hex)
            checks["signature_verified"] = sig_ok
            checks["signature_detail"] = sig_reason
            if not sig_ok:
                errors.append(f"signature:{sig_reason}")

    return {
        "verified_offline": len(errors) == 0,
        "passport_id": str(snapshot.get("passport_id") or ""),
        "agent_id": str(snapshot.get("agent_id") or ""),
        "solana_pubkey": str(snapshot.get("solana_pubkey") or ""),
        "onchain_asset_address": str(snapshot.get("onchain_asset_address") or ""),
        "collection_address": str(snapshot.get("collection_address") or ""),
        "recomputed_cartorio_seal": recomputed_seal,
        "recomputed_canonical_binding_sha3_256": recomputed_binding,
        "checks": checks,
        "errors": errors,
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Conway Standalone Offline Passport Verifier (zero Conway server/network dependency)"
    )
    parser.add_argument("--snapshot", required=True, help="Path to immutable passport snapshot JSON file")
    parser.add_argument("--message", default=None, help="Optional UTF-8 signed message to verify offline")
    parser.add_argument("--signature", default=None, help="Optional hex signature to verify against snapshot pk")
    parser.add_argument("--expected-seal", default=None, help="Optional on-chain cartorio_seal hex to cross-check")
    parser.add_argument("--expected-asset", default=None, help="Optional on-chain Metaplex Core asset pubkey")
    args = parser.parse_args(argv)

    snap_path = Path(args.snapshot)
    try:
        snapshot = json.loads(snap_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(json.dumps({"verified_offline": False, "errors": [f"read_error:{exc}"]}, indent=2))
        return 1

    msg_bytes = args.message.encode("utf-8") if args.message is not None else None
    result = verify_snapshot_offline(
        snapshot,
        message=msg_bytes,
        signature_hex=args.signature,
        expected_seal=args.expected_seal,
        expected_asset=args.expected_asset,
    )
    print(json.dumps(result, indent=2))
    return 0 if result["verified_offline"] else 1


if __name__ == "__main__":
    sys.exit(main())

