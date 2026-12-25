"""Tests for scripts/pq_db_rotation.py (hybrid KEK provisioning, rekey, backed-up rotation)."""
from __future__ import annotations

import base64
import json
import os
import sqlite3
from pathlib import Path

import pytest

import scripts.pq_db_rotation as rot_cli
from security import db_crypto


def test_provision_rekey_and_rotate_cli_end_to_end(tmp_path: Path, monkeypatch, capsys):
    sec_dir = tmp_path / "secrets"
    db_file = tmp_path / "agent.db"
    backup_dir = tmp_path / "backups"

    monkeypatch.setenv("CONWAY_SECRETS_DIR", str(sec_dir))
    monkeypatch.delenv("CONWAY_DB_ENCRYPTION_KEY_B64", raising=False)
    monkeypatch.delenv("CONWAY_DB_HYBRID_DEK_ENVELOPE", raising=False)
    monkeypatch.delenv("CONWAY_DB_HYBRID_MLKEM_DK_HEX", raising=False)
    monkeypatch.delenv("CONWAY_DB_HYBRID_X25519_SK_HEX", raising=False)
    monkeypatch.delenv("CONWAY_DB_ACTIVE_KEY_ID", raising=False)

    # 1. Seed legacy CNWYAEAD1 + plaintext rows
    legacy_dek = os.urandom(32)
    monkeypatch.setenv("CONWAY_DB_ENCRYPTION_KEY_B64", base64.urlsafe_b64encode(legacy_dek).decode("ascii"))
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE work_orders (id TEXT PRIMARY KEY, request TEXT, result TEXT)")
    conn.execute("CREATE TABLE sovereign_agent_passports (id TEXT PRIMARY KEY, mrz_line1 TEXT, mrz_line2 TEXT)")
    conn.execute(
        "INSERT INTO work_orders VALUES (?, ?, ?)",
        ("wo_1", db_crypto.encrypt_field("ORDER_SECRET", aad="work_orders:request:wo_1"), "PLAIN_RES"),
    )
    conn.execute(
        "INSERT INTO sovereign_agent_passports VALUES (?, ?, ?)",
        ("pass_1", "P<CNWYAGENT1", "MRZ2SECRET"),
    )
    conn.commit()
    conn.close()

    # 2. Provision hybrid KEK + wrapped DEK without printing secret key material
    assert rot_cli.main(["provision-hybrid-kek", "--secrets-dir", str(sec_dir), "--key-id", "hyb1"]) == 0
    out_prov = capsys.readouterr().out
    kek_obj = json.loads((sec_dir / "db_kek_hybrid.json").read_text(encoding="utf-8"))
    assert kek_obj["mlkem_dk_hex"] not in out_prov
    assert kek_obj["x25519_sk_hex"] not in out_prov

    # Refuses accidental overwrite without --force
    with pytest.raises(FileExistsError):
        rot_cli.provision_hybrid_kek(sec_dir, key_id="hyb1")

    # 3. Dry-run reports pending rows without modifying DB or writing backups
    assert rot_cli.main(["rotate-db", "--db-path", str(db_file)]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["mode"] == "dry_run"
    assert dry["backup_path"] == ""
    assert dry["tables"]["work_orders"]["needs_rotation"] == 1
    assert dry["tables"]["sovereign_agent_passports"]["needs_rotation"] == 1

    # 4. Apply rotation with online backup created automatically
    assert rot_cli.main(["rotate-db", "--db-path", str(db_file), "--apply", "--backup-dir", str(backup_dir)]) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["mode"] == "apply"
    assert Path(applied["backup_path"]).is_file()
    assert applied["tables"]["work_orders"] == {"scanned": 1, "rotated": 1, "already_current": 0}
    assert applied["tables"]["sovereign_agent_passports"] == {"scanned": 1, "rotated": 1, "already_current": 0}

    # Verify rotated ciphertext uses CNWYAEAD2:hyb1: and decrypts cleanly
    conn = sqlite3.connect(str(db_file))
    req_ct, res_ct = conn.execute("SELECT request, result FROM work_orders WHERE id='wo_1'").fetchone()
    mrz1_ct, mrz2_ct = conn.execute("SELECT mrz_line1, mrz_line2 FROM sovereign_agent_passports WHERE id='pass_1'").fetchone()
    conn.close()
    assert req_ct.startswith("CNWYAEAD2:hyb1:") and res_ct.startswith("CNWYAEAD2:hyb1:")
    assert mrz1_ct.startswith("CNWYAEAD2:hyb1:") and mrz2_ct.startswith("CNWYAEAD2:hyb1:")
    assert db_crypto.decrypt_field(req_ct, aad="work_orders:request:wo_1") == "ORDER_SECRET"
    assert db_crypto.decrypt_field(mrz2_ct, aad="sovereign_agent_passports:mrz_line2:pass_1") == "MRZ2SECRET"

    # 5. Rekey hybrid KEK in-place: same DEK decrypts existing DB rows under brand-new X25519+ML-KEM-768 keys
    assert rot_cli.main(["rekey-kek", "--secrets-dir", str(sec_dir)]) == 0
    capsys.readouterr()
    new_kek = json.loads((sec_dir / "db_kek_hybrid.json").read_text(encoding="utf-8"))
    assert new_kek["mlkem_dk_hex"] != kek_obj["mlkem_dk_hex"]
    assert new_kek["x25519_sk_hex"] != kek_obj["x25519_sk_hex"]
    assert db_crypto.decrypt_field(req_ct, aad="work_orders:request:wo_1") == "ORDER_SECRET"

