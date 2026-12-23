"""Hash-based Post-Quantum Root Anchoring & WOTS+ (SHA3-256) for Conway Cartório Digital.

Provides a lattice-independent cryptographic hedge (relying solely on NIST FIPS 202
SHA3-256 one-wayness, matching the security foundation of RFC 8391 / NIST FIPS 205
SLH-DSA WOTS+) alongside native NIST FIPS 204 ML-DSA-65 co-signatures:
  1. Deterministic SHA3-256 Merkle checkpoints & inclusion proofs for Cartório records.
  2. Pure-hash WOTS+ (w=16, 67 chains of 32B SHA3-256) one-time signatures with
     checksum integrity (`wots_keygen`, `wots_sign`, `wots_verify`).
  3. Dual-family (`WOTS+-SHA3-256` + `ML-DSA-65`) root checkpoint sealing/verification.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import pathlib
import struct
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

WOTS_W = 16
WOTS_LEN1 = 64
WOTS_LEN2 = 3
WOTS_CHAINS = WOTS_LEN1 + WOTS_LEN2  # 67
WOTS_HASH_BYTES = 32
CARTORIO_MERKLE_SCHEME = "CONWAY-CARTORIO-SHA3-256-MERKLE-V1"
CARTORIO_DUAL_ANCHOR_SCHEME = "CONWAY-WOTSPLUS-SHA3-256+FIPS204-MLDSA65-V1"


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
    # 64 * 15 = 960 < 4096 (3 base-16 digits), MSB first
    c_digits = [(csum >> 8) & 0x0F, (csum >> 4) & 0x0F, csum & 0x0F]
    return nibbles + c_digits


def wots_keygen(seed: Optional[bytes] = None, pub_seed: Optional[bytes] = None) -> Dict[str, str]:
    """Generate a one-time WOTS+ (w=16, SHA3-256) keypair.

    WARNING: One-time use only — each keypair must sign at most ONE checkpoint digest.
    """
    sk_seed = seed if seed is not None else os.urandom(32)
    p_seed = pub_seed if pub_seed is not None else os.urandom(32)
    if len(sk_seed) < 32 or len(p_seed) != 32:
        raise ValueError("seed must be >= 32 bytes and pub_seed must be 32 bytes")

    pk_parts: List[bytes] = []
    for i in range(WOTS_CHAINS):
        sk_i = _sha3(b"CONWAY-WOTS-SK-V1:" + sk_seed + p_seed + struct.pack(">H", i))
        pk_parts.append(_chain_step(sk_i, 0, WOTS_W - 1, p_seed, i))
    pk_root = _sha3(b"CONWAY-WOTS-PK-V1:" + p_seed + b"".join(pk_parts))
    return {
        "scheme": "WOTS+-SHA3-256-W16",
        "pk_root_hex": pk_root.hex(),
        "pub_seed_hex": p_seed.hex(),
        "sk_seed_hex": sk_seed.hex(),
    }


def wots_sign(sk_seed_hex: str, pub_seed_hex: str, message: bytes) -> str:
    """Produce a 2,144-byte (67 * 32B) WOTS+ hash signature over SHA3-256(message)."""
    sk_seed = bytes.fromhex((sk_seed_hex or "").strip())
    p_seed = bytes.fromhex((pub_seed_hex or "").strip())
    if len(sk_seed) < 32 or len(p_seed) != 32:
        raise ValueError("Invalid WOTS+ key seeds")
    digest = _sha3(b"CONWAY-WOTS-MSG-V1:" + message)
    digits = _base_w16_with_checksum(digest)
    sig_parts: List[bytes] = []
    for i, val in enumerate(digits):
        sk_i = _sha3(b"CONWAY-WOTS-SK-V1:" + sk_seed + p_seed + struct.pack(">H", i))
        sig_parts.append(_chain_step(sk_i, 0, val, p_seed, i))
    return b"".join(sig_parts).hex()


def wots_verify(pk_root_hex: str, pub_seed_hex: str, message: bytes, signature_hex: str) -> bool:
    """Verify a WOTS+ (w=16, SHA3-256) one-time signature cleanly in constant time."""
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
    """Build a deterministic SHA3-256 Merkle root checkpoint over Cartório Digital entries."""
    leaves = [cartorio_leaf_hash(e) for e in entries]
    levels = _merkle_levels(leaves)
    root_hex = levels[-1][0].hex()
    return {
        "scheme": CARTORIO_MERKLE_SCHEME,
        "hash_assumptions_only": True,
        "leaf_count": len(entries),
        "merkle_root_sha3_256": root_hex,
    }


def build_merkle_inclusion_proof(entries: Sequence[Mapping[str, Any]], index: int) -> List[Dict[str, str]]:
    """Build an audit inclusion proof [{position: 'left'|'right', hash: hex}, ...] for `index`."""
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
    """Verify a Cartório Merkle inclusion proof in constant time."""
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


def sign_dual_cartorio_anchor(
    merkle_root_hex: str,
    *,
    wots_key: Mapping[str, str],
    mldsa65_pk_hex: str,
    mldsa65_sk_hex: str,
) -> Dict[str, Any]:
    """Dual-sign a Cartório Merkle root with WOTS+-SHA3-256 (hash-only) + native ML-DSA-65 (lattice)."""
    from security.pq_passport import sign_native_mldsa65, validate_native_mldsa65_pubkey_hex

    canonical_pk = validate_native_mldsa65_pubkey_hex(mldsa65_pk_hex)
    root_clean = bytes.fromhex((merkle_root_hex or "").strip()).hex()
    if len(root_clean) != 64:
        raise ValueError("merkle_root_hex must be 32 bytes")
    msg = f"CONWAY-CARTORIO-ANCHOR-V1:{root_clean}".encode("utf-8")
    return {
        "scheme": CARTORIO_DUAL_ANCHOR_SCHEME,
        "merkle_root_sha3_256": root_clean,
        "wots_pk_root_hex": str(wots_key["pk_root_hex"]),
        "wots_pub_seed_hex": str(wots_key["pub_seed_hex"]),
        "wots_sig_hex": wots_sign(str(wots_key["sk_seed_hex"]), str(wots_key["pub_seed_hex"]), msg),
        "mldsa65_pk_hex": canonical_pk,
        "mldsa65_sig_hex": sign_native_mldsa65(mldsa65_sk_hex, msg),
    }


def verify_dual_cartorio_anchor(anchor: Mapping[str, Any]) -> Tuple[bool, str]:
    """Verify BOTH the WOTS+-SHA3-256 hash signature AND the native FIPS-204 ML-DSA-65 signature."""
    from security.pq_passport import validate_native_mldsa65_pubkey_hex, verify_native_mldsa65

    if anchor.get("scheme") != CARTORIO_DUAL_ANCHOR_SCHEME:
        return False, "unsupported_anchor_scheme"
    root_hex = str(anchor.get("merkle_root_sha3_256") or "").strip().lower()
    if len(root_hex) != 64:
        return False, "invalid_merkle_root"
    msg = f"CONWAY-CARTORIO-ANCHOR-V1:{root_hex}".encode("utf-8")

    try:
        canonical_pk = validate_native_mldsa65_pubkey_hex(str(anchor.get("mldsa65_pk_hex") or ""))
    except ValueError as exc:
        return False, f"invalid_mldsa65_pk:{exc}"

    if not wots_verify(
        str(anchor.get("wots_pk_root_hex") or ""),
        str(anchor.get("wots_pub_seed_hex") or ""),
        msg,
        str(anchor.get("wots_sig_hex") or ""),
    ):
        return False, "invalid_wots_signature"

    if not verify_native_mldsa65(canonical_pk, msg, str(anchor.get("mldsa65_sig_hex") or "")):
        return False, "invalid_mldsa65_signature"

    return True, "ok"


def extract_cartorio_ledger_entries(conn: Any, *, limit: int = 50) -> List[Dict[str, Any]]:
    """Query sovereign_agent_passports cleanly into canonical ledger entries for API and anchoring."""
    from security.pq_passport import ML_DSA_65_ALGORITHM

    tbl = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='sovereign_agent_passports'"
    ).fetchone()
    if not tbl:
        return []
    rows = conn.execute(
        """
        SELECT id, agent_id, card_id, pq_algorithm, cartorio_seal, status, created_at
        FROM sovereign_agent_passports
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (max(1, int(limit)),),
    ).fetchall()
    entries: List[Dict[str, Any]] = []
    for row in rows:
        created_ts = float(row[6] or 0.0)
        iso_ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(created_ts)) if created_ts > 0 else ""
        seal = str(row[4] or "")
        raw_card_id = str(row[2] or "")
        norm_card_id = "" if raw_card_id == "PENDING_AAC_CARD" else raw_card_id
        recorded_algo = str(row[3] or "")
        entry: Dict[str, Any] = {
            "id": str(row[0]),
            "agent": str(row[1]),
            "card_id": norm_card_id,
            "type": "SOVEREIGN_PASSPORT",
            "pq_algorithm": ML_DSA_65_ALGORITHM,
            "status": str(row[5] or "ACTIVE"),
            "timestamp": iso_ts,
        }
        if recorded_algo and recorded_algo != ML_DSA_65_ALGORITHM:
            entry["legacy_recorded_algorithm"] = recorded_algo
        if len(seal) == 64:
            entry["hash"] = seal
        else:
            canon = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
            entry["hash"] = _sha3(canon).hex()
        entry["seal_algorithm"] = "SHA3-256"
        entries.append(entry)
    return entries


def generate_fresh_wots_dual_checkpoint(
    entries: Sequence[Mapping[str, Any]],
    *,
    mldsa65_pk_hex: str,
    mldsa65_sk_hex: str,
) -> Dict[str, Any]:
    """Sign a Merkle checkpoint with a persistent ML-DSA-65 key and a single-use WOTS+ key.

    Each WOTS+ keypair is generated strictly for one checkpoint and its `sk_seed_hex`
    is discarded immediately after signing so one-time reuse cannot occur.
    """
    ckpt = build_cartorio_merkle_checkpoint(entries)
    wots_kp = wots_keygen()
    dual = sign_dual_cartorio_anchor(
        ckpt["merkle_root_sha3_256"],
        wots_key=wots_kp,
        mldsa65_pk_hex=mldsa65_pk_hex,
        mldsa65_sk_hex=mldsa65_sk_hex,
    )
    wots_kp.clear()
    return {
        "checkpoint": ckpt,
        "dual_anchor": dual,
        "issued_at": time.time(),
    }


def ensure_checkpoint_schema(conn: Any) -> None:
    """Create the Cartório dual-anchor checkpoint table if missing."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cartorio_pq_checkpoints (
            merkle_root_sha3_256 TEXT PRIMARY KEY,
            leaf_count INTEGER NOT NULL,
            anchor_json TEXT NOT NULL,
            issued_at REAL NOT NULL
        )
        """
    )


def save_signed_checkpoint(conn: Any, bundle: Mapping[str, Any]) -> None:
    """Verify and atomically persist a signed Cartório dual-anchor checkpoint."""
    anchor = bundle.get("dual_anchor")
    ckpt = bundle.get("checkpoint")
    if not isinstance(anchor, Mapping) or not isinstance(ckpt, Mapping):
        raise ValueError("Invalid signed checkpoint bundle")
    ok, reason = verify_dual_cartorio_anchor(anchor)
    if not ok:
        raise ValueError(f"Refusing to persist unverified Cartório checkpoint: {reason}")
    root_hex = str(ckpt.get("merkle_root_sha3_256") or "").strip().lower()
    if not hmac.compare_digest(root_hex, str(anchor.get("merkle_root_sha3_256") or "").strip().lower()):
        raise ValueError("Checkpoint Merkle root mismatch")
    ensure_checkpoint_schema(conn)
    conn.execute(
        """
        INSERT INTO cartorio_pq_checkpoints (merkle_root_sha3_256, leaf_count, anchor_json, issued_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(merkle_root_sha3_256) DO UPDATE SET
            leaf_count = excluded.leaf_count,
            anchor_json = excluded.anchor_json,
            issued_at = excluded.issued_at
        """,
        (
            root_hex,
            int(ckpt.get("leaf_count") or 0),
            json.dumps(dict(anchor), sort_keys=True),
            float(bundle.get("issued_at") or time.time()),
        ),
    )
    conn.commit()


def load_verified_signed_checkpoint(conn: Any, expected_merkle_root_hex: str) -> Optional[Dict[str, Any]]:
    """Read-only lookup and cryptographic verification of a persisted Cartório dual anchor.

    Returns ``None`` fail-closed if the table does not exist, no checkpoint matches
    ``expected_merkle_root_hex``, or signature verification fails.
    """
    tbl = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='cartorio_pq_checkpoints'"
    ).fetchone()
    if not tbl:
        return None
    root_clean = (expected_merkle_root_hex or "").strip().lower()
    if len(root_clean) != 64:
        return None
    row = conn.execute(
        "SELECT anchor_json, issued_at, leaf_count FROM cartorio_pq_checkpoints WHERE merkle_root_sha3_256 = ?",
        (root_clean,),
    ).fetchone()
    if not row:
        return None
    try:
        anchor = json.loads(str(row[0]))
    except (ValueError, TypeError):
        return None
    if not isinstance(anchor, dict):
        return None
    if not hmac.compare_digest(str(anchor.get("merkle_root_sha3_256") or "").strip().lower(), root_clean):
        return None
    ok, _ = verify_dual_cartorio_anchor(anchor)
    if not ok:
        return None
    return {
        "issued_at": float(row[1] or 0.0),
        "leaf_count": int(row[2] or 0),
        "dual_anchor": anchor,
    }


def refresh_cartorio_checkpoint_if_configured(
    conn: Any,
    *,
    notary_path: Optional[pathlib.Path] = None,
    limit: int = 50,
) -> Optional[Dict[str, Any]]:
    """Sign and persist a fresh WOTS+ + ML-DSA-65 checkpoint if notary credentials exist."""
    if notary_path is not None:
        target = pathlib.Path(notary_path).expanduser()
    else:
        sec_dir = pathlib.Path(os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets").expanduser()
        target = sec_dir / "cartorio_notary_mldsa65.json"
    if not target.is_file():
        return None
    notary = json.loads(target.read_text(encoding="utf-8"))
    entries = extract_cartorio_ledger_entries(conn, limit=limit)
    bundle = generate_fresh_wots_dual_checkpoint(
        entries,
        mldsa65_pk_hex=str(notary["mldsa65_pk_hex"]),
        mldsa65_sk_hex=str(notary["mldsa65_sk_hex"]),
    )
    save_signed_checkpoint(conn, bundle)
    return bundle

