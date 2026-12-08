#!/usr/bin/env python3
"""5-second zero-trust demonstration: verify a dual-anchored Cartório checkpoint,
then flip 1 bit in memory to watch the verifier fail closed.

Usage:
  python examples/tamper_demo.py             # fetches live mainnet ledger (falls back to offline demo)
  python examples/tamper_demo.py --offline   # purely offline deterministic SHA3-256 + WOTS+ demo
  python examples/tamper_demo.py --ledger ledger.json
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import struct
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "verifier"))

import verify_cartorio_checkpoint as vcc  # noqa: E402

LIVE_LEDGER_URL = "https://conwayagent.net/api/cartorio/ledger"


def _build_offline_demo_ledger() -> dict:
    records = [
        {"id": "aac_pass_8e9bbd45a508", "hash": "11" * 32, "status": "ACTIVE"},
        {"id": "conway_burn_verified_06", "hash": "22" * 32, "status": "ACTIVE"},
        {"id": "conway_jup_lock_escrow_06", "hash": "33" * 32, "status": "ACTIVE"},
    ]
    ckpt = vcc.build_cartorio_merkle_checkpoint(records)
    root = ckpt["merkle_root_sha3_256"]
    seed = vcc._sha3(b"CONWAY-DEMO-SEED-V1")
    pub_seed = vcc._sha3(b"CONWAY-DEMO-PUBSEED-V1")
    pk_parts = [
        vcc._chain_step(
            vcc._sha3(b"CONWAY-WOTS-SK-V1:" + seed + pub_seed + struct.pack(">H", i)),
            0,
            vcc.WOTS_W - 1,
            pub_seed,
            i,
        )
        for i in range(vcc.WOTS_CHAINS)
    ]
    pk_root = vcc._sha3(b"CONWAY-WOTS-PK-V1:" + pub_seed + b"".join(pk_parts)).hex()
    msg = f"CONWAY-CARTORIO-ANCHOR-V1:{root}".encode("utf-8")
    digest = vcc._sha3(b"CONWAY-WOTS-MSG-V1:" + msg)
    digits = vcc._base_w16_with_checksum(digest)
    sig_parts = [
        vcc._chain_step(
            vcc._sha3(b"CONWAY-WOTS-SK-V1:" + seed + pub_seed + struct.pack(">H", i)),
            0,
            val,
            pub_seed,
            i,
        )
        for i, val in enumerate(digits)
    ]
    return {
        "source": "offline-deterministic-demo",
        "total_records": len(records),
        "records": records,
        "merkle_anchor": {
            **ckpt,
            "dual_anchor": {
                "scheme": vcc.CARTORIO_DUAL_ANCHOR_SCHEME,
                "merkle_root_sha3_256": root,
                "wots_pk_root_hex": pk_root,
                "wots_pub_seed_hex": pub_seed.hex(),
                "wots_sig_hex": b"".join(sig_parts).hex(),
                "mldsa65_pk_hex": "aa" * vcc.ML_DSA_65_PUBLIC_KEY_BYTES,
                "mldsa65_sig_hex": "bb" * vcc.ML_DSA_65_SIGNATURE_BYTES,
            },
        },
    }


def _flip_one_hex_char(hex_str: str) -> str:
    if not hex_str:
        return "00"
    flipped = "0" if hex_str[-1].lower() != "0" else "1"
    return hex_str[:-1] + flipped


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Cartório ledger and test fail-closed 1-bit tamper rejection.")
    parser.add_argument("--ledger", type=Path, default=None, help="Path to saved /api/cartorio/ledger JSON file.")
    parser.add_argument("--offline", action="store_true", help="Run purely offline deterministic SHA3-256 + WOTS+ demo.")
    args = parser.parse_args()

    mode = "offline"
    if args.ledger:
        ledger = json.loads(args.ledger.read_text(encoding="utf-8"))
        mode = f"file:{args.ledger}"
    elif args.offline:
        ledger = _build_offline_demo_ledger()
    else:
        try:
            req = urllib.request.Request(LIVE_LEDGER_URL, headers={"Accept": "application/json", "User-Agent": "conway01-tamper-demo/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                ledger = json.loads(resp.read().decode("utf-8"))
            mode = f"live:{LIVE_LEDGER_URL}"
        except Exception as exc:
            print(f"[i] Live fetch skipped ({exc}); using offline deterministic SHA3-256 + WOTS+ ledger.")
            ledger = _build_offline_demo_ledger()

    print(f"\n=== 1) VERIFYING AUTHENTIC LEDGER ({mode}) ===")
    if mode.startswith("offline"):
        # Pure stdlib WOTS+ + Merkle checks (offline demo omits native ML-DSA-65 private key)
        ckpt = vcc.build_cartorio_merkle_checkpoint(ledger["records"])
        root = ckpt["merkle_root_sha3_256"]
        anchor = ledger["merkle_anchor"]["dual_anchor"]
        msg = f"CONWAY-CARTORIO-ANCHOR-V1:{root}".encode("utf-8")
        wots_ok = vcc.wots_verify(anchor["wots_pk_root_hex"], anchor["wots_pub_seed_hex"], msg, anchor["wots_sig_hex"])
        proof0 = vcc.build_merkle_inclusion_proof(ledger["records"], 0)
        merkle_ok = vcc.verify_merkle_inclusion_proof(vcc.cartorio_leaf_hash(ledger["records"][0]), proof0, root)
        print(f"  merkle_root_sha3_256 : {root}")
        print(f"  merkle_inclusion_ok  : {merkle_ok}")
        print(f"  wots_plus_sha3_256   : {wots_ok}")
        if not (wots_ok and merkle_ok):
            return 1
    else:
        res = vcc.verify_ledger_offline(ledger, require_mldsa65=False)
        print(json.dumps(res, indent=2))
        if not res["verified_offline"]:
            return 1

    print("\n=== 2) TAMPER TEST A: FLIP 1 NIBBLE IN WOTS+ HASH SIGNATURE ===")
    bad_wots = copy.deepcopy(ledger)
    anchor_bad = bad_wots["merkle_anchor"]["dual_anchor"]
    anchor_bad["wots_sig_hex"] = _flip_one_hex_char(anchor_bad["wots_sig_hex"])
    if mode.startswith("offline"):
        root = vcc.build_cartorio_merkle_checkpoint(bad_wots["records"])["merkle_root_sha3_256"]
        msg = f"CONWAY-CARTORIO-ANCHOR-V1:{root}".encode("utf-8")
        rejected = not vcc.wots_verify(anchor_bad["wots_pk_root_hex"], anchor_bad["wots_pub_seed_hex"], msg, anchor_bad["wots_sig_hex"])
        print(f"  FAIL-CLOSED REJECTED : {rejected} (invalid_wots_signature)")
    else:
        res_bad_wots = vcc.verify_ledger_offline(bad_wots, require_mldsa65=False)
        print(f"  verified_offline     : {res_bad_wots['verified_offline']} | errors={res_bad_wots['errors']}")
        rejected = (not res_bad_wots["verified_offline"]) and any("invalid_wots_signature" in e for e in res_bad_wots["errors"])
    if not rejected:
        return 2

    print("\n=== 3) TAMPER TEST B: ALTER 1 RECORD STATUS IN MERKLE TREE ===")
    bad_rec = copy.deepcopy(ledger)
    if bad_rec.get("records"):
        bad_rec["records"][0]["status"] = "TAMPERED"
    if mode.startswith("offline"):
        expected_root = bad_rec["merkle_anchor"]["merkle_root_sha3_256"]
        recomputed_root = vcc.build_cartorio_merkle_checkpoint(bad_rec["records"])["merkle_root_sha3_256"]
        rec_rejected = recomputed_root != expected_root
        print(f"  expected_root        : {expected_root}")
        print(f"  tampered_root        : {recomputed_root}")
        print(f"  FAIL-CLOSED REJECTED : {rec_rejected} (merkle_root_mismatch)")
    else:
        res_bad_rec = vcc.verify_ledger_offline(bad_rec, require_mldsa65=False)
        print(f"  verified_offline     : {res_bad_rec['verified_offline']} | errors={res_bad_rec['errors']}")
        rec_rejected = not res_bad_rec["verified_offline"]
    if not rec_rejected:
        return 3

    print("\nPASS: Authentic proof verified and all 1-bit tamper attempts failed closed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
