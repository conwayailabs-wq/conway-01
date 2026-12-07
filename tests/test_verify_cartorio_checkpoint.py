"""Offline verification and tamper tests for verifier/verify_cartorio_checkpoint.py."""
from __future__ import annotations

import copy
import hashlib
import os
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "verifier"))

import verify_cartorio_checkpoint as vcc  # noqa: E402


def _test_wots_keygen(seed: bytes, pub_seed: bytes) -> dict:
    pk_parts = []
    for i in range(vcc.WOTS_CHAINS):
        sk_i = vcc._sha3(b"CONWAY-WOTS-SK-V1:" + seed + pub_seed + struct.pack(">H", i))
        pk_parts.append(vcc._chain_step(sk_i, 0, vcc.WOTS_W - 1, pub_seed, i))
    pk_root = vcc._sha3(b"CONWAY-WOTS-PK-V1:" + pub_seed + b"".join(pk_parts))
    return {"pk_root_hex": pk_root.hex(), "pub_seed_hex": pub_seed.hex(), "sk_seed_hex": seed.hex()}


def _test_wots_sign(sk_seed_hex: str, pub_seed_hex: str, message: bytes) -> str:
    sk_seed = bytes.fromhex(sk_seed_hex)
    p_seed = bytes.fromhex(pub_seed_hex)
    digest = vcc._sha3(b"CONWAY-WOTS-MSG-V1:" + message)
    digits = vcc._base_w16_with_checksum(digest)
    sig_parts = []
    for i, val in enumerate(digits):
        sk_i = vcc._sha3(b"CONWAY-WOTS-SK-V1:" + sk_seed + p_seed + struct.pack(">H", i))
        sig_parts.append(vcc._chain_step(sk_i, 0, val, p_seed, i))
    return b"".join(sig_parts).hex()


def test_ledger_merkle_wots_verify_and_tamper_rejection() -> None:
    records = [
        {"id": "aac_pass_8e9bbd45a508", "hash": "11" * 32, "status": "ACTIVE"},
        {"id": "aac_pass_second02", "hash": "22" * 32, "status": "ACTIVE"},
        {"id": "aac_pass_third03", "hash": "33" * 32, "status": "REVOKED"},
    ]
    ckpt = vcc.build_cartorio_merkle_checkpoint(records)
    root = ckpt["merkle_root_sha3_256"]

    wots_kp = _test_wots_keygen(os.urandom(32), os.urandom(32))
    msg = f"CONWAY-CARTORIO-ANCHOR-V1:{root}".encode("utf-8")
    wots_sig = _test_wots_sign(wots_kp["sk_seed_hex"], wots_kp["pub_seed_hex"], msg)

    ledger = {
        "total_records": 3,
        "records": records,
        "merkle_anchor": {
            **ckpt,
            "dual_anchor": {
                "scheme": vcc.CARTORIO_DUAL_ANCHOR_SCHEME,
                "merkle_root_sha3_256": root,
                "wots_pk_root_hex": wots_kp["pk_root_hex"],
                "wots_pub_seed_hex": wots_kp["pub_seed_hex"],
                "wots_sig_hex": wots_sig,
                "mldsa65_pk_hex": "aa" * vcc.ML_DSA_65_PUBLIC_KEY_BYTES,
                "mldsa65_sig_hex": "bb" * vcc.ML_DSA_65_SIGNATURE_BYTES,
            },
        },
    }

    res = vcc.verify_ledger_offline(ledger, require_mldsa65=False)
    assert res["verified_offline"] is True
    assert res["checks"]["merkle_root_sha3_256"] is True
    assert res["checks"]["merkle_inclusion_proofs"] is True
    assert res["checks"]["wots_plus_sha3_256"] is True

    # Requiring native ML-DSA-65 when dummy/unavailable fails closed while still reporting WOTS+ status truthfully
    res_req = vcc.verify_ledger_offline(ledger, require_mldsa65=True)
    assert res_req["verified_offline"] is False
    assert res_req["checks"]["wots_plus_sha3_256"] is True

    # Tamper 1-char in a ledger record -> fails closed
    bad_record = copy.deepcopy(ledger)
    bad_record["records"][1]["status"] = "REVOKED"
    res_rec = vcc.verify_ledger_offline(bad_record)
    assert res_rec["verified_offline"] is False
    assert "merkle_root_or_leaf_count_mismatch" in res_rec["errors"]

    # Tamper 1-hex char in WOTS+ signature -> fails closed
    bad_sig = copy.deepcopy(ledger)
    ws = bad_sig["merkle_anchor"]["dual_anchor"]["wots_sig_hex"]
    bad_sig["merkle_anchor"]["dual_anchor"]["wots_sig_hex"] = ("0" if ws[0] != "0" else "1") + ws[1:]
    res_sig = vcc.verify_ledger_offline(bad_sig)
    assert res_sig["verified_offline"] is False
    assert "dual_anchor:invalid_wots_signature" in res_sig["errors"]


def test_genesis_single_record_merkle_root_matches_live_format() -> None:
    single = [{"id": "aac_pass_8e9bbd45a508", "hash": hashlib.sha3_256(b"demo").hexdigest(), "status": "ACTIVE"}]
    ckpt = vcc.build_cartorio_merkle_checkpoint(single)
    proof = vcc.build_merkle_inclusion_proof(single, 0)
    assert proof == []
    assert vcc.verify_merkle_inclusion_proof(vcc.cartorio_leaf_hash(single[0]), proof, ckpt["merkle_root_sha3_256"]) is True
