"""Operator CLI for Cartório Digital dual-anchored (WOTS+ + FIPS 204 ML-DSA-65) checkpoints.

Subcommands:
  init-notary   Generate a persistent NIST FIPS 204 ML-DSA-65 notary keypair in secrets dir
  sign-ledger   Compute live Cartório Merkle root and persist a dual-signed checkpoint
  verify        Verify persisted dual-anchor checkpoint against the live Cartório ledger
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from security import cartorio_pq_anchor as cpa  # noqa: E402
from security import pq_passport as pqp  # noqa: E402


def _default_notary_path() -> Path:
    sec_dir = Path(os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets").expanduser()
    return sec_dir / "cartorio_notary_mldsa65.json"


def init_notary_key(notary_path: Path, *, force: bool = False) -> Dict[str, Any]:
    if notary_path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing notary key {notary_path} without --force")
    pk_hex, sk_hex = pqp.generate_native_mldsa65_keypair()
    notary_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = notary_path.with_suffix(notary_path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(
            {
                "algorithm": pqp.TURNSTILE_NATIVE_ALGORITHM,
                "mldsa65_pk_hex": pk_hex,
                "mldsa65_sk_hex": sk_hex,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, notary_path)
    return {
        "status": "initialized",
        "notary_path": str(notary_path),
        "mldsa65_pk_sha3_256": hashlib.sha3_256(bytes.fromhex(pk_hex)).hexdigest(),
    }


def sign_ledger_checkpoint(db_path: Path, notary_path: Path) -> Dict[str, Any]:
    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")
    if not notary_path.is_file():
        raise FileNotFoundError(f"Notary key not found: {notary_path}")
    notary = json.loads(notary_path.read_text(encoding="utf-8"))
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA busy_timeout=3000")
    try:
        entries = cpa.extract_cartorio_ledger_entries(conn, limit=50)
        bundle = cpa.generate_fresh_wots_dual_checkpoint(
            entries,
            mldsa65_pk_hex=str(notary["mldsa65_pk_hex"]),
            mldsa65_sk_hex=str(notary["mldsa65_sk_hex"]),
        )
        cpa.save_signed_checkpoint(conn, bundle)
        root_hex = bundle["checkpoint"]["merkle_root_sha3_256"]
        verified = cpa.load_verified_signed_checkpoint(conn, root_hex)
        if not verified:
            raise RuntimeError("Saved checkpoint failed read-back verification")
        return {
            "status": "signed",
            "leaf_count": bundle["checkpoint"]["leaf_count"],
            "merkle_root_sha3_256": root_hex,
            "scheme": cpa.CARTORIO_DUAL_ANCHOR_SCHEME,
            "issued_at": verified["issued_at"],
        }
    finally:
        conn.close()


def verify_ledger_checkpoint(db_path: Path) -> Dict[str, Any]:
    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA busy_timeout=3000")
    try:
        entries = cpa.extract_cartorio_ledger_entries(conn, limit=50)
        ckpt = cpa.build_cartorio_merkle_checkpoint(entries)
        verified = cpa.load_verified_signed_checkpoint(conn, ckpt["merkle_root_sha3_256"])
        return {
            "verified": verified is not None,
            "leaf_count": ckpt["leaf_count"],
            "merkle_root_sha3_256": ckpt["merkle_root_sha3_256"],
            "issued_at": verified["issued_at"] if verified else None,
        }
    finally:
        conn.close()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init-notary")
    p_init.add_argument("--notary-file", default=str(_default_notary_path()))
    p_init.add_argument("--force", action="store_true")

    p_sign = sub.add_parser("sign-ledger")
    p_sign.add_argument("--db-path", default=str(_REPO_ROOT / "data" / "conway_agent.db"))
    p_sign.add_argument("--notary-file", default=str(_default_notary_path()))

    p_ver = sub.add_parser("verify")
    p_ver.add_argument("--db-path", default=str(_REPO_ROOT / "data" / "conway_agent.db"))

    args = ap.parse_args(argv)
    if args.cmd == "init-notary":
        res = init_notary_key(Path(args.notary_file).expanduser(), force=bool(args.force))
    elif args.cmd == "sign-ledger":
        res = sign_ledger_checkpoint(Path(args.db_path).expanduser(), Path(args.notary_file).expanduser())
    else:
        res = verify_ledger_checkpoint(Path(args.db_path).expanduser())
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0 if res.get("verified", True) else 2


if __name__ == "__main__":
    sys.exit(main())

