"""
verifier/verify_cartorio_checkpoint.py
======================================
Zero-API offline cryptographic verifier for Conway-01 Cartório Digital
Merkle checkpoints and dual post-quantum anchors:

  1. Deterministically recomputes SHA3-256 leaves & Merkle root over `/api/cartorio/ledger` records.
  2. Verifies per-record Merkle inclusion proofs (`CONWAY-CARTORIO-SHA3-256-MERKLE-V1`).
  3. Verifies one-time WOTS+-SHA3-256 (w=16, 67 chains) hash signatures in pure Python stdlib.
  4. Optionally verifies native NIST FIPS 204 ML-DSA-65 co-signatures when a local FIPS 204
     verifier library (`agent_core.simd_accel` or `pqcrypto.sign.ml_dsa_65`) is available.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

WOTS_W = 16
WOTS_LEN1 = 64
WOTS_LEN2 = 3
WOTS_CHAINS = WOTS_LEN1 + WOTS_LEN2  # 67
WOTS_HASH_BYTES = 32
CARTORIO_MERKLE_SCHEME = "CONWAY-CARTORIO-SHA3-256-MERKLE-V1"
CARTORIO_DUAL_ANCHOR_SCHEME = "CONWAY-WOTSPLUS-SHA3-256+FIPS204-MLDSA65-V1"
ML_DSA_65_PUBLIC_KEY_BYTES = 1952
ML_DSA_65_SIGNATURE_BYTES = 3309


def _sha3(data: bytes) -> bytes:
    return hashlib.sha3_256(data).digest()


def _chain_step(value: bytes, start: int, steps: int, pub_seed: bytes, chain_idx: int) -> bytes:
    if start < 0 or steps < 0 or start + steps > (WOTS_W - 1):
        raise ValueError("Invalid WOTS+ chain bounds")
    cur = value
    idx_b = struct.pack(">H", chain_idx)
    for step in range(start, start + steps):
        cur = _sha3(b"CONWAY-WOTS-STEP-V1:" + pub_seed + idx_b + bytes((step,)) + cur)
    return cur


def _base_w16_with_checksum(digest32: bytes) -> List[int]:
    if len(digest32) != WOTS_HASH_BYTES:
        raise ValueError("WOTS+ expects a 32-byte digest")
    nibbles: List[int] = []
    for b in digest32:
        nibbles.append((b >> 4) & 0x0F)
        nibbles.append(b & 0x0F)
    csum = sum((WOTS_W - 1) - x for x in nibbles)
    c_digits = [(csum >> 8) & 0x0F, (csum >> 4) & 0x0F, csum & 0x0F]
    return nibbles + c_digits


def wots_verify(pk_root_hex: str, pub_seed_hex: str, message: bytes, signature_hex: str) -> bool:
    """Verify a pure-hash WOTS+ (w=16, SHA3-256) signature in Python stdlib."""
    try:
        expected_root = bytes.fromhex((pk_root_hex or "").strip())
        p_seed = bytes.fromhex((pub_seed_hex or "").strip())
        sig_bytes = bytes.fromhex((signature_hex or "").strip())
    except ValueError:
        return False
    if len(expected_root) != 32 or len(p_seed) != 32 or len(sig_bytes) != WOTS_CHAINS * WOTS_HASH_BYTES:
        return False

    digest = _sha3(b"CONWAY-WOTS-MSG-V1:" + message)
    digits = _base_w16_with_checksum(digest)
    pk_parts: List[bytes] = []
    for i, val in enumerate(digits):
        chunk = sig_bytes[i * WOTS_HASH_BYTES : (i + 1) * WOTS_HASH_BYTES]
        pk_parts.append(_chain_step(chunk, val, (WOTS_W - 1) - val, p_seed, i))
    computed_root = _sha3(b"CONWAY-WOTS-PK-V1:" + p_seed + b"".join(pk_parts))
    return hmac.compare_digest(computed_root, expected_root)


def cartorio_leaf_hash(entry: Mapping[str, Any]) -> str:
    """Compute canonical domain-separated SHA3-256 leaf digest for a Cartório ledger entry."""
    pid = str(entry.get("id") or "").strip()
    seal = str(entry.get("hash") or entry.get("cartorio_seal") or "").strip().lower()
    status = str(entry.get("status") or "").strip().upper()
    return _sha3(f"CONWAY-CARTORIO-LEAF-V1:{pid}:{seal}:{status}".encode("utf-8")).hex()


def _merkle_levels(leaf_hashes_hex: Sequence[str]) -> List[List[bytes]]:
    if not leaf_hashes_hex:
        return [[_sha3(b"CONWAY-CARTORIO-EMPTY-TREE-V1")]]
    nodes = [bytes.fromhex(h) for h in leaf_hashes_hex]
    levels: List[List[bytes]] = [nodes]
    cur = nodes
    while len(cur) > 1:
        padded = list(cur)
        if len(padded) % 2 == 1:
            padded.append(padded[-1])
        nxt = [
            _sha3(b"CONWAY-CARTORIO-NODE-V1:" + padded[i] + padded[i + 1])
            for i in range(0, len(padded), 2)
        ]
        levels.append(nxt)
        cur = nxt
    return levels


def build_cartorio_merkle_checkpoint(entries: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    leaves = [cartorio_leaf_hash(e) for e in entries]
    levels = _merkle_levels(leaves)
    return {
        "scheme": CARTORIO_MERKLE_SCHEME,
        "hash_assumptions_only": True,
        "leaf_count": len(entries),
        "merkle_root_sha3_256": levels[-1][0].hex(),
    }


def build_merkle_inclusion_proof(entries: Sequence[Mapping[str, Any]], index: int) -> List[Dict[str, str]]:
    if not entries or index < 0 or index >= len(entries):
        raise IndexError("Cartório entry index out of range")
    leaves = [cartorio_leaf_hash(e) for e in entries]
    levels = _merkle_levels(leaves)
    proof: List[Dict[str, str]] = []
    idx = index
    for level in levels[:-1]:
        work = list(level)
        if len(work) % 2 == 1:
            work.append(work[-1])
        if idx % 2 == 0:
            proof.append({"position": "right", "hash": work[idx + 1].hex()})
        else:
            proof.append({"position": "left", "hash": work[idx - 1].hex()})
        idx //= 2
    return proof


def verify_merkle_inclusion_proof(
    leaf_hash_hex: str, proof: Sequence[Mapping[str, str]], merkle_root_hex: str
) -> bool:
    try:
        cur = bytes.fromhex((leaf_hash_hex or "").strip())
        expected = bytes.fromhex((merkle_root_hex or "").strip())
    except ValueError:
        return False
    if len(cur) != 32 or len(expected) != 32:
        return False
    for step in proof:
        pos = str(step.get("position") or "").strip().lower()
        try:
            sib = bytes.fromhex(str(step.get("hash") or "").strip())
        except ValueError:
            return False
        if len(sib) != 32 or pos not in ("left", "right"):
            return False
        if pos == "right":
            cur = _sha3(b"CONWAY-CARTORIO-NODE-V1:" + cur + sib)
        else:
            cur = _sha3(b"CONWAY-CARTORIO-NODE-V1:" + sib + cur)
    return hmac.compare_digest(cur, expected)


def _verify_native_mldsa65_optional(pk_bytes: bytes, message: bytes, sig_bytes: bytes) -> Optional[bool]:
    """Return True/False if a native FIPS 204 backend is present, or None if unavailable."""
    try:
        from agent_core.simd_accel import has_native_pq, pq_mldsa65_verify

        if has_native_pq():
            return bool(pq_mldsa65_verify(pk_bytes, message, sig_bytes))
    except Exception:
        pass
    try:
        from pqcrypto.sign.ml_dsa_65 import verify as pq_verify

        pq_verify(pk_bytes, message, sig_bytes)
        return True
    except ImportError:
        return None
    except Exception:
        return False


def verify_dual_cartorio_anchor(
    anchor: Mapping[str, Any], *, require_mldsa65: bool = False
) -> Tuple[bool, str, str]:
    """Verify WOTS+-SHA3-256 and optional/required NIST FIPS 204 ML-DSA-65 co-signature.

    Returns (ok, reason, mldsa65_status).
    """
    if anchor.get("scheme") != CARTORIO_DUAL_ANCHOR_SCHEME:
        return False, "unsupported_anchor_scheme", "not_checked"
    root_hex = str(anchor.get("merkle_root_sha3_256") or "").strip().lower()
    if len(root_hex) != 64:
        return False, "invalid_merkle_root", "not_checked"
    try:
        bytes.fromhex(root_hex)
    except ValueError:
        return False, "invalid_merkle_root_hex", "not_checked"

    msg = f"CONWAY-CARTORIO-ANCHOR-V1:{root_hex}".encode("utf-8")
    if not wots_verify(
        str(anchor.get("wots_pk_root_hex") or ""),
        str(anchor.get("wots_pub_seed_hex") or ""),
        msg,
        str(anchor.get("wots_sig_hex") or ""),
    ):
        return False, "invalid_wots_signature", "not_checked"

    try:
        pk_bytes = bytes.fromhex(str(anchor.get("mldsa65_pk_hex") or "").strip())
        sig_bytes = bytes.fromhex(str(anchor.get("mldsa65_sig_hex") or "").strip())
    except ValueError:
        return False, "invalid_mldsa65_hex", "failed"
    if len(pk_bytes) != ML_DSA_65_PUBLIC_KEY_BYTES or len(sig_bytes) != ML_DSA_65_SIGNATURE_BYTES:
        return False, "invalid_mldsa65_length", "failed"

    mldsa_ok = _verify_native_mldsa65_optional(pk_bytes, msg, sig_bytes)
    if mldsa_ok is False:
        return False, "invalid_mldsa65_signature", "failed"
    if mldsa_ok is None:
        if require_mldsa65:
            return False, "native_mldsa65_backend_unavailable", "unavailable"
        return True, "ok", "skipped_no_native_backend"
    return True, "ok", "verified"


def verify_ledger_offline(
    ledger_payload: Mapping[str, Any], *, require_mldsa65: bool = False
) -> Dict[str, Any]:
    """Verify `/api/cartorio/ledger` records, Merkle root, proofs, and dual anchor offline."""
    errors: List[str] = []
    records = ledger_payload.get("records")
    if not isinstance(records, list):
        records = []
        errors.append("missing_records_list")

    declared_total = ledger_payload.get("total_records")
    total_matches = declared_total == len(records)
    if not total_matches:
        errors.append("total_records_mismatch")

    recomputed = build_cartorio_merkle_checkpoint(records)
    expected_root = recomputed["merkle_root_sha3_256"]

    anchor_block = ledger_payload.get("merkle_anchor")
    merkle_matches = False
    inclusion_ok = False
    wots_ok: Optional[bool] = None
    mldsa_status = "not_present"

    if not isinstance(anchor_block, Mapping):
        errors.append("missing_merkle_anchor")
    else:
        if anchor_block.get("scheme") != CARTORIO_MERKLE_SCHEME:
            errors.append("unsupported_merkle_scheme")
        declared_root = str(anchor_block.get("merkle_root_sha3_256") or "").strip().lower()
        merkle_matches = (
            anchor_block.get("leaf_count") == len(records)
            and len(declared_root) == 64
            and hmac.compare_digest(declared_root, expected_root)
        )
        if not merkle_matches:
            errors.append("merkle_root_or_leaf_count_mismatch")
        else:
            inclusion_ok = all(
                verify_merkle_inclusion_proof(
                    cartorio_leaf_hash(rec),
                    build_merkle_inclusion_proof(records, i),
                    expected_root,
                )
                for i, rec in enumerate(records)
            )
            if not inclusion_ok:
                errors.append("merkle_inclusion_proof_failed")

        dual = anchor_block.get("dual_anchor")
        if dual is not None:
            if not isinstance(dual, Mapping):
                wots_ok = False
                errors.append("malformed_dual_anchor")
            else:
                dual_root = str(dual.get("merkle_root_sha3_256") or "").strip().lower()
                if not hmac.compare_digest(dual_root, expected_root):
                    wots_ok = False
                    errors.append("dual_anchor_root_mismatch")
                else:
                    ok_dual, reason, mldsa_status = verify_dual_cartorio_anchor(
                        dual, require_mldsa65=require_mldsa65
                    )
                    wots_ok = reason not in (
                        "unsupported_anchor_scheme",
                        "invalid_merkle_root",
                        "invalid_merkle_root_hex",
                        "invalid_wots_signature",
                    )
                    if not ok_dual:
                        errors.append(f"dual_anchor:{reason}")

    return {
        "verified_offline": not errors,
        "merkle_root_sha3_256": expected_root,
        "leaf_count": len(records),
        "checks": {
            "total_records_match": total_matches,
            "merkle_root_sha3_256": merkle_matches,
            "merkle_inclusion_proofs": inclusion_ok,
            "wots_plus_sha3_256": wots_ok,
            "mldsa65_status": mldsa_status,
        },
        "errors": errors,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Conway-01 Zero-API Offline Cartório Merkle & WOTS+ Verifier"
    )
    parser.add_argument("--ledger", required=True, help="Path to /api/cartorio/ledger JSON file")
    parser.add_argument(
        "--require-mldsa65",
        action="store_true",
        help="Fail closed unless native FIPS 204 ML-DSA-65 verification succeeds",
    )
    args = parser.parse_args(argv)
    payload = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
    result = verify_ledger_offline(payload, require_mldsa65=bool(args.require_mldsa65))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["verified_offline"] else 1


if __name__ == "__main__":
    sys.exit(main())
