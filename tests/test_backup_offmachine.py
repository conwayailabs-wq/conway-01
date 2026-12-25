"""Unit and security-invariant tests for off-machine encrypted SQLite backups."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import offmachine_backup_crypto as obc  # noqa: E402

_FAST_N = 2**10
_TEST_PASS = b"correct-horse-battery-staple-offmachine-backup-key"
_WRONG_PASS = b"wrong-horse-battery-staple-offmachine-backup-key-2"


def _create_sample_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE ledger (id INTEGER PRIMARY KEY, label TEXT NOT NULL, amount INTEGER NOT NULL)"
        )
        conn.execute(
            "INSERT INTO ledger (label, amount) VALUES ('conway_treasure_marker', 424242)"
        )
        conn.execute(
            "INSERT INTO ledger (label, amount) VALUES ('second_row_alpha', 9001)"
        )
        conn.commit()
    finally:
        conn.close()


def test_roundtrip_encrypt_decrypt_real_sqlite(tmp_path: Path) -> None:
    src = tmp_path / "conway_agent_sample.db"
    enc = tmp_path / "conway_agent_sample.db.gz.enc"
    restored = tmp_path / "restored.db"
    _create_sample_db(src)

    enc_meta = obc.encrypt_backup_file(src, enc, _TEST_PASS, scrypt_n=_FAST_N)
    raw_enc = enc.read_bytes()
    assert raw_enc.startswith(obc.MAGIC)
    assert b"conway_treasure_marker" not in raw_enc
    assert b"SQLite format 3" not in raw_enc
    assert enc_meta["enc_bytes"] == len(raw_enc)

    dec_meta = obc.decrypt_backup_file(enc, restored, _TEST_PASS, scrypt_n=_FAST_N)
    assert dec_meta["db_bytes"] == restored.stat().st_size

    conn = sqlite3.connect(restored)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        rows = conn.execute("SELECT id, label, amount FROM ledger ORDER BY id").fetchall()
        assert rows == [(1, "conway_treasure_marker", 424242), (2, "second_row_alpha", 9001)]
    finally:
        conn.close()


def test_roundtrip_with_default_scrypt_params(tmp_path: Path) -> None:
    src = tmp_path / "default_params.db"
    enc = tmp_path / "default_params.db.gz.enc"
    restored = tmp_path / "default_restored.db"
    _create_sample_db(src)

    obc.encrypt_backup_file(src, enc, _TEST_PASS)
    obc.decrypt_backup_file(enc, restored, _TEST_PASS)

    conn = sqlite3.connect(restored)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert conn.execute("SELECT COUNT(*) FROM ledger").fetchone() == (2,)
    finally:
        conn.close()


def test_wrong_passphrase_fails_closed_no_partial_file(tmp_path: Path) -> None:
    src = tmp_path / "sample.db"
    enc = tmp_path / "sample.db.gz.enc"
    restored = tmp_path / "should_not_exist.db"
    _create_sample_db(src)

    obc.encrypt_backup_file(src, enc, _TEST_PASS, scrypt_n=_FAST_N)
    with pytest.raises(InvalidTag):
        obc.decrypt_backup_file(enc, restored, _WRONG_PASS, scrypt_n=_FAST_N)

    assert not restored.exists()
    assert not restored.with_suffix(".db.tmp").exists()


def test_tampered_ciphertext_rejected(tmp_path: Path) -> None:
    src = tmp_path / "sample.db"
    enc = tmp_path / "sample.db.gz.enc"
    restored = tmp_path / "tampered_out.db"
    _create_sample_db(src)

    obc.encrypt_backup_file(src, enc, _TEST_PASS, scrypt_n=_FAST_N)
    buf = bytearray(enc.read_bytes())
    buf[-1] ^= 0x01
    enc.write_bytes(bytes(buf))

    with pytest.raises(InvalidTag):
        obc.decrypt_backup_file(enc, restored, _TEST_PASS, scrypt_n=_FAST_N)
    assert not restored.exists()


def test_tampered_header_aad_rejected(tmp_path: Path) -> None:
    src = tmp_path / "sample.db"
    enc = tmp_path / "sample.db.gz.enc"
    restored = tmp_path / "aad_out.db"
    _create_sample_db(src)

    obc.encrypt_backup_file(src, enc, _TEST_PASS, scrypt_n=_FAST_N)
    original = bytearray(enc.read_bytes())

    # Flip 1 bit in nonce (inside AAD header)
    bad_nonce = bytearray(original)
    bad_nonce[obc.HEADER_LEN - 1] ^= 0x01
    enc.write_bytes(bytes(bad_nonce))
    with pytest.raises(InvalidTag):
        obc.decrypt_backup_file(enc, restored, _TEST_PASS, scrypt_n=_FAST_N)

    # Flip 1 bit in magic header
    bad_magic = bytearray(original)
    bad_magic[0] ^= 0x01
    enc.write_bytes(bytes(bad_magic))
    with pytest.raises(ValueError, match="magic"):
        obc.decrypt_backup_file(enc, restored, _TEST_PASS, scrypt_n=_FAST_N)


def test_corrupt_sqlite_rejected_before_encryption(tmp_path: Path) -> None:
    bad_db = tmp_path / "bad.db"
    bad_db.write_bytes(b"definitely-not-a-sqlite-database-header-1234567890")
    enc = tmp_path / "bad.db.gz.enc"

    with pytest.raises(ValueError):
        obc.encrypt_backup_file(bad_db, enc, _TEST_PASS, scrypt_n=_FAST_N)
    assert not enc.exists()


@pytest.mark.parametrize(
    "bad_path",
    [
        Path(".env"),
        Path("wallet.key"),
        Path("id_ed25519"),
        Path("server.pem"),
        Path(r"C:\conway-secrets\conway_agent.db"),
        Path(".secrets/test.db"),
    ],
)
def test_secret_path_guard_blocks_env_keys_and_secrets_dir(
    bad_path: Path, tmp_path: Path
) -> None:
    enc = tmp_path / "blocked.enc"
    with pytest.raises(ValueError):
        obc.assert_not_secret_path(bad_path)
    with pytest.raises(ValueError):
        obc.encrypt_backup_file(bad_path, enc, _TEST_PASS, verify_sqlite=False, scrypt_n=_FAST_N)


def test_short_passphrase_rejected(tmp_path: Path) -> None:
    short_secret = "too-short-secret-123"
    pass_file = tmp_path / "short.pass"
    pass_file.write_text(short_secret + "\n", encoding="utf-8")

    with pytest.raises(ValueError) as exc_info:
        obc.load_passphrase(pass_file)
    assert short_secret not in str(exc_info.value)

    src = tmp_path / "sample.db"
    _create_sample_db(src)
    with pytest.raises(ValueError) as exc_enc:
        obc.encrypt_backup_file(
            src,
            tmp_path / "out.enc",
            short_secret.encode("utf-8"),
            scrypt_n=_FAST_N,
        )
    assert short_secret not in str(exc_enc.value)


def test_keygen_creates_strong_passphrase_and_refuses_overwrite(tmp_path: Path) -> None:
    pass_file = tmp_path / "secrets" / "offmachine_backup.pass"
    created = obc.generate_passphrase_file(pass_file)
    assert created == pass_file
    content = pass_file.read_text(encoding="utf-8").strip()
    assert len(content) >= 40

    with pytest.raises(FileExistsError):
        obc.generate_passphrase_file(pass_file)


def test_cli_encrypt_decrypt_and_sha256_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pass_file = tmp_path / "backup.pass"
    src_db = tmp_path / "cli_source.db"
    enc_file = tmp_path / "cli_source.db.gz.enc"
    sha_file = tmp_path / "cli_source.db.gz.enc.sha256"
    restored_db = tmp_path / "cli_restored.db"
    _create_sample_db(src_db)

    assert obc.main(["keygen", "--out", str(pass_file)]) == 0
    keygen_out = json.loads(capsys.readouterr().out)
    assert keygen_out["status"] == "ok"

    assert (
        obc.main(
            [
                "encrypt",
                "--src",
                str(src_db),
                "--dst",
                str(enc_file),
                "--passphrase-file",
                str(pass_file),
                "--sha256-out",
                str(sha_file),
            ]
        )
        == 0
    )
    enc_out = json.loads(capsys.readouterr().out)
    assert enc_out["status"] == "ok"
    expected_sha = obc.sha256_file(enc_file)
    assert enc_out["sha256"] == expected_sha
    assert sha_file.read_text(encoding="utf-8").strip() == f"{expected_sha}  {enc_file.name}"

    assert (
        obc.main(
            [
                "decrypt",
                "--src",
                str(enc_file),
                "--dst",
                str(restored_db),
                "--passphrase-file",
                str(pass_file),
            ]
        )
        == 0
    )
    dec_out = json.loads(capsys.readouterr().out)
    assert dec_out["status"] == "ok"

    conn = sqlite3.connect(restored_db)
    try:
        rows = conn.execute("SELECT label, amount FROM ledger ORDER BY id").fetchall()
        assert rows == [("conway_treasure_marker", 424242), ("second_row_alpha", 9001)]
    finally:
        conn.close()


def test_ps1_script_security_invariants() -> None:
    ps1_path = SCRIPTS_DIR / "backup_offmachine_vps.ps1"
    text = ps1_path.read_text(encoding="utf-8")

    assert "BatchMode=yes" in text
    assert "chmod 700" in text
    assert "sha256sum" in text
    assert "finally" in text
    assert "KeepRemoteSnapshots" in text
    assert "PqPubFile" in text
    assert "encrypt-pq" in text

    # Assert no hardcoded IPv4 addresses or secret literals exist in the script
    ipv4_matches = re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text)
    assert ipv4_matches == [], f"Unexpected hardcoded IP literal(s): {ipv4_matches}"
    assert "BEGIN PRIVATE KEY" not in text
    assert "BEGIN OPENSSH PRIVATE KEY" not in text


def test_pq_keygen_refuses_overwrite_without_force_and_redacts_stdout(
    tmp_path: Path, capsys
) -> None:
    pub_path = tmp_path / "bk_pq.pub.json"
    priv_path = tmp_path / "bk_pq.priv.json"

    assert (
        obc.main(
            [
                "pq-keygen",
                "--pub-out",
                str(pub_path),
                "--priv-out",
                str(priv_path),
                "--key-id",
                "bkqpq1",
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok"
    assert out["command"] == "pq-keygen"
    assert out["key_id"] == "bkqpq1"
    assert "mlkem_dk_hex" not in json.dumps(out)
    assert "x25519_sk_hex" not in json.dumps(out)

    pub_doc = json.loads(pub_path.read_text(encoding="utf-8"))
    priv_doc = json.loads(priv_path.read_text(encoding="utf-8"))
    assert "mlkem_dk_hex" not in pub_doc
    assert "x25519_sk_hex" not in pub_doc
    assert len(priv_doc["mlkem_dk_hex"]) > 0
    assert len(priv_doc["x25519_sk_hex"]) == 64

    with pytest.raises(FileExistsError):
        obc.generate_pq_backup_keypair_files(pub_path, priv_path, key_id="bkqpq2")

    res2 = obc.generate_pq_backup_keypair_files(
        pub_path, priv_path, key_id="bkqpq2", force=True
    )
    assert res2["key_id"] == "bkqpq2"


def test_pq_cli_roundtrip_public_only_encryption_and_manifest(
    tmp_path: Path, capsys
) -> None:
    src_db = tmp_path / "conway_agent_20261207.db"
    _create_sample_db(src_db)
    pub_path = tmp_path / "bk_pq.pub.json"
    priv_path = tmp_path / "bk_pq.priv.json"
    enc_file = tmp_path / "conway_agent_20261207.db.gz.enc"
    sha_file = tmp_path / "conway_agent_20261207.db.gz.enc.sha256"
    restored_db = tmp_path / "restored_pq.db"

    assert (
        obc.main(
            [
                "pq-keygen",
                "--pub-out",
                str(pub_path),
                "--priv-out",
                str(priv_path),
            ]
        )
        == 0
    )
    capsys.readouterr()

    # Producer uses ONLY public bundle; verify private fields are absent from pub_path
    pub_doc = json.loads(pub_path.read_text(encoding="utf-8"))
    assert set(pub_doc.keys()) >= {
        "scheme",
        "key_id",
        "mlkem_ek_hex",
        "x25519_pk_hex",
        "pubkey_fingerprint_sha3_256",
    }
    assert "mlkem_dk_hex" not in pub_doc
    assert "x25519_sk_hex" not in pub_doc

    assert (
        obc.main(
            [
                "encrypt-pq",
                "--src",
                str(src_db),
                "--dst",
                str(enc_file),
                "--pub-file",
                str(pub_path),
                "--sha256-out",
                str(sha_file),
            ]
        )
        == 0
    )
    enc_out = json.loads(capsys.readouterr().out)
    assert enc_out["status"] == "ok"
    assert enc_out["scheme"] == obc.PQ_BACKUP_SCHEME
    raw_enc = enc_file.read_bytes()
    assert raw_enc.startswith(obc.MAGIC_PQ)
    assert sha_file.read_text(encoding="utf-8").strip() == f"{obc.sha256_file(enc_file)}  {enc_file.name}"

    assert (
        obc.main(
            [
                "decrypt-pq",
                "--src",
                str(enc_file),
                "--dst",
                str(restored_db),
                "--priv-file",
                str(priv_path),
            ]
        )
        == 0
    )
    dec_out = json.loads(capsys.readouterr().out)
    assert dec_out["status"] == "ok"
    assert dec_out["scheme"] == obc.PQ_BACKUP_SCHEME

    conn = sqlite3.connect(restored_db)
    try:
        rows = conn.execute("SELECT label, amount FROM ledger ORDER BY id").fetchall()
        assert rows == [("conway_treasure_marker", 424242), ("second_row_alpha", 9001)]
    finally:
        conn.close()


def test_pq_wrong_keys_tampering_and_cross_format_fail_closed(tmp_path: Path) -> None:
    src_db = tmp_path / "sample_pq.db"
    _create_sample_db(src_db)

    pub_a = tmp_path / "a.pub.json"
    priv_a = tmp_path / "a.priv.json"
    pub_b = tmp_path / "b.pub.json"
    priv_b = tmp_path / "b.priv.json"
    obc.generate_pq_backup_keypair_files(pub_a, priv_a, key_id="ka")
    obc.generate_pq_backup_keypair_files(pub_b, priv_b, key_id="kb")

    bundle_pub_a = json.loads(pub_a.read_text(encoding="utf-8"))
    bundle_priv_a = json.loads(priv_a.read_text(encoding="utf-8"))
    bundle_priv_b = json.loads(priv_b.read_text(encoding="utf-8"))

    # Tampered public fingerprint rejected before encryption
    bad_pub = {**bundle_pub_a, "pubkey_fingerprint_sha3_256": "0" * 64}
    with pytest.raises(ValueError, match="fingerprint"):
        obc.encrypt_backup_file_pq(src_db, tmp_path / "nope.enc", bad_pub)

    enc_pq = tmp_path / "sample_pq.db.gz.enc"
    obc.encrypt_backup_file_pq(src_db, enc_pq, bundle_pub_a)
    restored = tmp_path / "should_not_exist.db"

    # 1) Wrong X25519 secret key alone must fail
    wrong_x = {**bundle_priv_a, "x25519_sk_hex": bundle_priv_b["x25519_sk_hex"]}
    with pytest.raises(InvalidTag):
        obc.decrypt_backup_file_pq(enc_pq, restored, wrong_x)
    assert not restored.exists()

    # 2) Wrong ML-KEM decapsulation key alone must fail
    wrong_mlkem = {**bundle_priv_a, "mlkem_dk_hex": bundle_priv_b["mlkem_dk_hex"]}
    with pytest.raises(InvalidTag):
        obc.decrypt_backup_file_pq(enc_pq, restored, wrong_mlkem)
    assert not restored.exists()

    # 3) Ciphertext bit flip rejected
    raw_orig = bytearray(enc_pq.read_bytes())
    bad_ct = bytearray(raw_orig)
    bad_ct[-1] ^= 0x01
    enc_pq.write_bytes(bytes(bad_ct))
    with pytest.raises(InvalidTag):
        obc.decrypt_backup_file_pq(enc_pq, restored, bundle_priv_a)

    # 4) JSON header AAD tamper (flip key_id value in JSON header) rejected
    bad_hdr = bytearray(raw_orig)
    target_idx = bad_hdr.find(b'"key_id":"ka"')
    assert target_idx != -1
    bad_hdr[target_idx + 11] = ord("z")
    enc_pq.write_bytes(bytes(bad_hdr))
    with pytest.raises(InvalidTag):
        obc.decrypt_backup_file_pq(enc_pq, restored, bundle_priv_a)

    # 5) Header length prefix / MAGIC tamper rejected
    bad_len = bytearray(raw_orig)
    bad_len[8] ^= 0x01
    enc_pq.write_bytes(bytes(bad_len))
    with pytest.raises(ValueError, match="header length"):
        obc.decrypt_backup_file_pq(enc_pq, restored, bundle_priv_a)

    bad_magic = bytearray(raw_orig)
    bad_magic[0] ^= 0x01
    enc_pq.write_bytes(bytes(bad_magic))
    with pytest.raises(ValueError, match="magic"):
        obc.decrypt_backup_file_pq(enc_pq, restored, bundle_priv_a)

    # 6) Cross-format rejection (CNWYBK01 <-> CNWYBK02)
    enc_pq.write_bytes(bytes(raw_orig))
    with pytest.raises(ValueError, match="magic"):
        obc.decrypt_backup_file(enc_pq, restored, _TEST_PASS, scrypt_n=_FAST_N)

    enc_v1 = tmp_path / "legacy.db.gz.enc"
    obc.encrypt_backup_file(src_db, enc_v1, _TEST_PASS, scrypt_n=_FAST_N)
    with pytest.raises(ValueError, match="magic"):
        obc.decrypt_backup_file_pq(enc_v1, restored, bundle_priv_a)
    assert not restored.exists()
