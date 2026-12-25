"""Operator CLI for provisioning hybrid PQ DB KEK/DEK keys and rotating CNWYAEAD2 rows.

Subcommands:
  provision-hybrid-kek   Generate X25519 + ML-KEM-768 KEK pair and wrap a new 256-bit DEK
  rekey-kek              Rotate the recipient hybrid KEK in-place without re-encrypting DB rows
  rotate-db              Dry-run or apply online backup + CNWYAEAD2 row rotation per table
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from security import db_crypto  # noqa: E402

#: Canonical table rotation map (validated against db_crypto allowlists).
ROTATION_TARGETS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("work_orders", "id", ("request", "result")),
    ("invoices", "invoice_id", ("notes", "metadata_json")),
    ("sovereign_agent_passports", "id", ("mrz_line1", "mrz_line2")),
)


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def provision_hybrid_kek(
    secrets_dir: Path,
    *,
    key_id: str = "hyb1",
    force: bool = False,
) -> Dict[str, Any]:
    """Generate a hybrid X25519 + ML-KEM-768 KEK and wrap a fresh 32-byte DEK into `secrets_dir`."""
    kek_path = secrets_dir / "db_kek_hybrid.json"
    dek_path = secrets_dir / "db_dek_hybrid.json"
    if not force and (kek_path.exists() or dek_path.exists()):
        raise FileExistsError(
            f"Refusing to overwrite existing hybrid DB keys in {secrets_dir} without --force"
        )

    valid_kid = db_crypto._validate_key_id(key_id)
    (mlkem_ek, mlkem_dk), (x_pk, x_sk) = db_crypto.generate_hybrid_kem_keypair()
    raw_dek = os.urandom(32)
    env_json = db_crypto.seal_dek_hybrid(raw_dek, mlkem_ek, x_pk, key_id=valid_kid)
    env_obj = json.loads(env_json)
    kek_obj = {
        "scheme": db_crypto.HYBRID_KEM_SCHEME,
        "key_id": valid_kid,
        "mlkem_ek_hex": mlkem_ek,
        "mlkem_dk_hex": mlkem_dk,
        "x25519_pk_hex": x_pk,
        "x25519_sk_hex": x_sk,
    }
    _atomic_write_json(kek_path, kek_obj)
    _atomic_write_json(dek_path, env_obj)
    return {
        "status": "provisioned",
        "key_id": valid_kid,
        "kek_path": str(kek_path),
        "dek_path": str(dek_path),
        "scheme": db_crypto.HYBRID_KEM_SCHEME,
    }


def rekey_hybrid_kek(secrets_dir: Path, *, new_key_id: Optional[str] = None) -> Dict[str, Any]:
    """Rotate the hybrid X25519 + ML-KEM-768 KEK wrapping `db_dek_hybrid.json` without DB writes."""
    kek_path = secrets_dir / "db_kek_hybrid.json"
    dek_path = secrets_dir / "db_dek_hybrid.json"
    if not kek_path.is_file() or not dek_path.is_file():
        raise FileNotFoundError(f"Missing hybrid KEK/DEK files in {secrets_dir}")

    old_kek = json.loads(kek_path.read_text(encoding="utf-8"))
    old_env_raw = dek_path.read_text(encoding="utf-8")
    (new_ek, new_dk), (new_xpk, new_xsk) = db_crypto.generate_hybrid_kem_keypair()
    new_env_raw = db_crypto.rekey_hybrid_dek_envelope(
        old_env_raw,
        str(old_kek["mlkem_dk_hex"]),
        str(old_kek["x25519_sk_hex"]),
        new_ek,
        new_xpk,
        new_key_id=new_key_id,
    )
    new_env = json.loads(new_env_raw)
    effective_kid = str(new_env.get("key_id") or old_kek.get("key_id") or "hyb1")
    new_kek = {
        "scheme": db_crypto.HYBRID_KEM_SCHEME,
        "key_id": effective_kid,
        "mlkem_ek_hex": new_ek,
        "mlkem_dk_hex": new_dk,
        "x25519_pk_hex": new_xpk,
        "x25519_sk_hex": new_xsk,
    }
    _atomic_write_json(kek_path, new_kek)
    _atomic_write_json(dek_path, new_env)
    return {"status": "rekeyed", "key_id": effective_kid, "kek_path": str(kek_path), "dek_path": str(dek_path)}


def _existing_table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if not row:
        return set()
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _count_dry_run(
    conn: sqlite3.Connection,
    table: str,
    id_col: str,
    cols: List[str],
    expected_prefix: str,
) -> Dict[str, int]:
    select_cols = ", ".join([id_col, *cols])
    rows = conn.execute(f"SELECT {select_cols} FROM {table}").fetchall()
    scanned = 0
    needs_rotation = 0
    already_current = 0
    for row in rows:
        scanned += 1
        row_dirty = False
        for val in row[1:]:
            if val is None or str(val) == "":
                continue
            if str(val).startswith(expected_prefix):
                already_current += 1
            else:
                row_dirty = True
        if row_dirty:
            needs_rotation += 1
    return {"scanned": scanned, "needs_rotation": needs_rotation, "already_current": already_current}


def rotate_database_tables(
    db_path: Path,
    *,
    apply: bool = False,
    backup_dir: Optional[Path] = None,
    target_key_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Audit (dry-run) or execute backed-up CNWYAEAD2 rotation across eligible SQLite tables."""
    if not db_path.is_file():
        raise FileNotFoundError(f"SQLite database not found: {db_path}")

    ring = db_crypto.load_db_keyring()
    if ring["active_key"] is None:
        raise RuntimeError("No active DB encryption DEK configured (check CONWAY_SECRETS_DIR)")
    effective_kid = db_crypto._validate_key_id(target_key_id) if target_key_id else ring["active_key_id"]
    expected_prefix = f"{db_crypto.PREFIX_V2}{effective_kid}:" if effective_kid else db_crypto.PREFIX

    backup_path_str = ""
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA busy_timeout=3000")
    try:
        if apply:
            b_dir = backup_dir or db_path.parent
            b_dir.mkdir(parents=True, exist_ok=True)
            ts = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
            b_path = b_dir / f"{db_path.stem}.pre_pq_rotation_{ts}.sqlite"
            b_conn = sqlite3.connect(str(b_path))
            try:
                conn.backup(b_conn)
            finally:
                b_conn.close()
            backup_path_str = str(b_path)

        results: Dict[str, Any] = {}
        for tbl, id_col, cand_cols in ROTATION_TARGETS:
            present_cols = _existing_table_columns(conn, tbl)
            if id_col not in present_cols:
                continue
            active_cols = [c for c in cand_cols if c in present_cols]
            if not active_cols:
                continue
            if apply:
                results[tbl] = db_crypto.rotate_table_encryption(
                    conn,
                    tbl,
                    id_col,
                    active_cols,
                    target_key_id=effective_kid,
                )
            else:
                results[tbl] = _count_dry_run(conn, tbl, id_col, active_cols, expected_prefix)

        return {
            "mode": "apply" if apply else "dry_run",
            "db_path": str(db_path),
            "active_key_id": effective_kid or "",
            "backup_path": backup_path_str,
            "tables": results,
        }
    finally:
        conn.close()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_prov = sub.add_parser("provision-hybrid-kek")
    p_prov.add_argument("--secrets-dir", default=os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets")
    p_prov.add_argument("--key-id", default="hyb1")
    p_prov.add_argument("--force", action="store_true")

    p_rek = sub.add_parser("rekey-kek")
    p_rek.add_argument("--secrets-dir", default=os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets")
    p_rek.add_argument("--new-key-id")

    p_rot = sub.add_parser("rotate-db")
    p_rot.add_argument("--db-path", default=str(_REPO_ROOT / "data" / "conway_agent.db"))
    p_rot.add_argument("--apply", action="store_true")
    p_rot.add_argument("--backup-dir")
    p_rot.add_argument("--target-key-id")

    args = ap.parse_args(argv)
    if args.cmd == "provision-hybrid-kek":
        res = provision_hybrid_kek(Path(args.secrets_dir).expanduser(), key_id=args.key_id, force=bool(args.force))
    elif args.cmd == "rekey-kek":
        res = rekey_hybrid_kek(Path(args.secrets_dir).expanduser(), new_key_id=args.new_key_id)
    else:
        res = rotate_database_tables(
            Path(args.db_path).expanduser(),
            apply=bool(args.apply),
            backup_dir=Path(args.backup_dir).expanduser() if args.backup_dir else None,
            target_key_id=args.target_key_id,
        )
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())

