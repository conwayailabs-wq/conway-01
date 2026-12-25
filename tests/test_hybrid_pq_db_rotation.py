"""Tests for Hybrid X25519 + ML-KEM-768 DEK Runtime Keyring & CNWYAEAD2 Rotation (`security/db_crypto.py`)."""
from __future__ import annotations

import base64
import json
import os
import sqlite3
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

from security import db_crypto


def test_hybrid_dek_runtime_keyring_cnwyaead2_and_fail_closed(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("CONWAY_SECRETS_DIR", str(tmp_path / "sec"))
    monkeypatch.delenv("CONWAY_DB_ENCRYPTION_KEY_B64", raising=False)
    monkeypatch.delenv("CONWAY_DB_HYBRID_DEK_ENVELOPE", raising=False)
    monkeypatch.delenv("CONWAY_DB_HYBRID_MLKEM_DK_HEX", raising=False)
    monkeypatch.delenv("CONWAY_DB_HYBRID_X25519_SK_HEX", raising=False)
    monkeypatch.delenv("CONWAY_DB_PREVIOUS_KEYS_JSON", raising=False)
    monkeypatch.delenv("CONWAY_DB_ACTIVE_KEY_ID", raising=False)

    dek1 = os.urandom(32)
    (ek1, dk1), (xpk1, xsk1) = db_crypto.generate_hybrid_kem_keypair()
    env1 = db_crypto.seal_dek_hybrid(dek1, ek1, xpk1, key_id="hyb2026a")

    # Envelope configured without private KEKs -> fails closed
    monkeypatch.setenv("CONWAY_DB_HYBRID_DEK_ENVELOPE", env1)
    with pytest.raises(RuntimeError, match="missing"):
        db_crypto.load_db_master_key()

    # Wrong X25519 private key -> InvalidTag fail-closed
    (_, _), (_, bad_xsk) = db_crypto.generate_hybrid_kem_keypair()
    monkeypatch.setenv("CONWAY_DB_HYBRID_MLKEM_DK_HEX", dk1)
    monkeypatch.setenv("CONWAY_DB_HYBRID_X25519_SK_HEX", bad_xsk)
    with pytest.raises(InvalidTag):
        db_crypto.load_db_master_key()

    # Correct hybrid KEKs -> unwraps DEK1 cleanly & emits CNWYAEAD2:hyb2026a:...
    monkeypatch.setenv("CONWAY_DB_HYBRID_X25519_SK_HEX", xsk1)
    assert db_crypto.load_db_master_key() == dek1

    ct2 = db_crypto.encrypt_field("SENSITIVE_ORDER_PROMPT", aad="work_orders:request:wo_hyb_1")
    assert ct2.startswith("CNWYAEAD2:hyb2026a:")
    assert db_crypto.decrypt_field(ct2, aad="work_orders:request:wo_hyb_1") == "SENSITIVE_ORDER_PROMPT"

    # Cross-row AAD swap or tampered key_id prefix fails closed
    with pytest.raises(InvalidTag):
        db_crypto.decrypt_field(ct2, aad="work_orders:request:wo_hyb_2")
    tampered_kid = ct2.replace("hyb2026a", "hyb2026b", 1)
    with pytest.raises(RuntimeError, match="Missing DB key material"):
        db_crypto.decrypt_field(tampered_kid, aad="work_orders:request:wo_hyb_1")


def test_kek_rekey_and_zero_downtime_table_rotation(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("CONWAY_SECRETS_DIR", str(tmp_path / "sec"))
    monkeypatch.delenv("CONWAY_DB_PREVIOUS_KEYS_JSON", raising=False)
    monkeypatch.delenv("CONWAY_DB_ACTIVE_KEY_ID", raising=False)

    # Phase A: Legacy CNWYAEAD1 + plaintext rows in work_orders
    legacy_dek = os.urandom(32)
    monkeypatch.setenv("CONWAY_DB_ENCRYPTION_KEY_B64", base64.urlsafe_b64encode(legacy_dek).decode("ascii"))
    monkeypatch.delenv("CONWAY_DB_HYBRID_DEK_ENVELOPE", raising=False)

    conn = sqlite3.connect(str(tmp_path / "rot.db"))
    conn.execute("CREATE TABLE work_orders (id TEXT PRIMARY KEY, request TEXT, result TEXT)")
    enc_v1 = db_crypto.encrypt_field("LEGACY_SECRET_REQ", aad="work_orders:request:wo_1")
    assert enc_v1.startswith(db_crypto.PREFIX)
    conn.execute("INSERT INTO work_orders VALUES (?, ?, ?)", ("wo_1", enc_v1, "PLAINTEXT_RESULT"))
    conn.commit()

    # Phase B: Provision hybrid PQ DEK #1 ("hyb1") while keeping legacy_key env for CNWYAEAD1 reads
    hyb_dek1 = os.urandom(32)
    (ek1, dk1), (xpk1, xsk1) = db_crypto.generate_hybrid_kem_keypair()
    env_hyb1 = db_crypto.seal_dek_hybrid(hyb_dek1, ek1, xpk1, key_id="hyb1")

    monkeypatch.setenv("CONWAY_DB_HYBRID_DEK_ENVELOPE", env_hyb1)
    monkeypatch.setenv("CONWAY_DB_HYBRID_MLKEM_DK_HEX", dk1)
    monkeypatch.setenv("CONWAY_DB_HYBRID_X25519_SK_HEX", xsk1)

    # Rotate all rows into CNWYAEAD2:hyb1:...
    stats1 = db_crypto.rotate_table_encryption(conn, "work_orders", "id", ["request", "result"])
    assert stats1 == {"scanned": 1, "rotated": 1, "already_current": 0}
    row_after_1 = conn.execute("SELECT request, result FROM work_orders WHERE id = 'wo_1'").fetchone()
    assert row_after_1[0].startswith("CNWYAEAD2:hyb1:")
    assert row_after_1[1].startswith("CNWYAEAD2:hyb1:")
    assert db_crypto.decrypt_field(row_after_1[0], aad="work_orders:request:wo_1") == "LEGACY_SECRET_REQ"
    assert db_crypto.decrypt_field(row_after_1[1], aad="work_orders:result:wo_1") == "PLAINTEXT_RESULT"

    # Idempotent re-run skips already-current rows
    stats_noop = db_crypto.rotate_table_encryption(conn, "work_orders", "id", ["request", "result"])
    assert stats_noop == {"scanned": 1, "rotated": 0, "already_current": 2}

    # Phase C: Re-wrap DEK under new recipient hybrid KEK (rekey_hybrid_dek_envelope) without touching DB
    (ek2, dk2), (xpk2, xsk2) = db_crypto.generate_hybrid_kem_keypair()
    rekeyed_env = db_crypto.rekey_hybrid_dek_envelope(env_hyb1, dk1, xsk1, ek2, xpk2)
    monkeypatch.setenv("CONWAY_DB_HYBRID_DEK_ENVELOPE", rekeyed_env)
    monkeypatch.setenv("CONWAY_DB_HYBRID_MLKEM_DK_HEX", dk2)
    monkeypatch.setenv("CONWAY_DB_HYBRID_X25519_SK_HEX", xsk2)
    assert db_crypto.decrypt_field(row_after_1[0], aad="work_orders:request:wo_1") == "LEGACY_SECRET_REQ"

    # Phase D: Epoch rotation to hyb_dek2 ("hyb2") with hyb_dek1 archived in CONWAY_DB_PREVIOUS_KEYS_JSON
    hyb_dek2 = os.urandom(32)
    env_hyb2 = db_crypto.seal_dek_hybrid(hyb_dek2, ek2, xpk2, key_id="hyb2")
    monkeypatch.setenv("CONWAY_DB_HYBRID_DEK_ENVELOPE", env_hyb2)
    monkeypatch.setenv("CONWAY_DB_PREVIOUS_KEYS_JSON", json.dumps({"hyb1": json.loads(rekeyed_env)}))

    assert db_crypto.decrypt_field(row_after_1[0], aad="work_orders:request:wo_1") == "LEGACY_SECRET_REQ"
    stats2 = db_crypto.rotate_table_encryption(conn, "work_orders", "id", ["request", "result"])
    assert stats2 == {"scanned": 1, "rotated": 1, "already_current": 0}
    row_after_2 = conn.execute("SELECT request, result FROM work_orders WHERE id = 'wo_1'").fetchone()
    assert row_after_2[0].startswith("CNWYAEAD2:hyb2:")
    assert db_crypto.decrypt_field(row_after_2[0], aad="work_orders:request:wo_1") == "LEGACY_SECRET_REQ"

    # Reject disallowed SQL table identifiers fail-closed
    with pytest.raises(ValueError, match="Disallowed SQL identifier"):
        db_crypto.rotate_table_encryption(conn, "users; DROP TABLE work_orders", "id", ["request"])
    conn.close()

