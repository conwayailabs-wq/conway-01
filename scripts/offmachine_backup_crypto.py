"""Client-side encryption for off-machine SQLite backups (`CNWYBK01` & `CNWYBK02`).

Formats:
  - `CNWYBK01` (legacy passphrase):
    - bytes 0..8   : MAGIC (`b"CNWYBK01"`)
    - bytes 8..24  : 16-byte random Scrypt salt
    - bytes 24..36 : 12-byte random AES-GCM nonce
    - bytes 36..   : AES-256-GCM ciphertext + tag over gzipped SQLite (36B header as AAD)

  - `CNWYBK02` (post-quantum hybrid public-key, zero private key on producer):
    - bytes 0..8             : MAGIC_PQ (`b"CNWYBK02"`)
    - bytes 8..12            : 4-byte big-endian uint32 header length (<= 65536)
    - bytes 12..12+hdr_len   : UTF-8 JSON header (`scheme`, `key_id`, `nonce_b64`,
                               `dek_envelope` wrapped with X25519 + NIST FIPS 203 ML-KEM-768,
                               `pubkey_fingerprint_sha3_256`)
    - bytes 12+hdr_len..     : AES-256-GCM ciphertext + tag over gzipped SQLite, with
                               the entire prefix (magic + length + JSON header) bound as AAD.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import io
import json
import os
import secrets
import shutil
import sqlite3
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from security import db_crypto  # noqa: E402

MAGIC = b"CNWYBK01"
MAGIC_PQ = b"CNWYBK02"
PQ_BACKUP_SCHEME = "CNWYBK02-HYBRID-X25519-MLKEM768+AES256GCM"
MAX_PQ_HEADER_BYTES = 65536
SALT_LEN = 16
NONCE_LEN = 12
HEADER_LEN = len(MAGIC) + SALT_LEN + NONCE_LEN  # 36 bytes
MIN_PASSPHRASE_LEN = 24
DEFAULT_SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
ALLOWED_DB_SUFFIXES = {".db", ".sqlite", ".sqlite3"}

_SECRET_INDICATORS = (
    ".env",
    ".secrets",
    "conway-secrets",
    "secret",
    "private",
    "mnemonic",
    "seed",
    "id_rsa",
    "id_ed25519",
    ".key",
    ".pem",
    ".pass",
)
_CHUNK_SIZE = 65536


def assert_not_secret_path(path: Path) -> None:
    """Reject non-database paths and paths referencing secrets or key material."""
    p = Path(path)
    if p.suffix.lower() not in ALLOWED_DB_SUFFIXES:
        raise ValueError(
            f"Unsupported backup source extension '{p.suffix}'; "
            f"allowed: {sorted(ALLOWED_DB_SUFFIXES)}"
        )

    parts_lower = [part.lower() for part in p.parts]
    name_lower = p.name.lower()
    for indicator in _SECRET_INDICATORS:
        if any(indicator in part for part in parts_lower) or indicator in name_lower:
            raise ValueError(
                f"Refusing to back up path matching secret indicator '{indicator}': {p.name}"
            )


def load_passphrase(path: Path) -> bytes:
    """Read passphrase file (UTF-8), enforce minimum length, and return UTF-8 bytes."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Passphrase file not found: {p}")
    text = p.read_text(encoding="utf-8").rstrip("\r\n")
    if len(text) < MIN_PASSPHRASE_LEN:
        raise ValueError(
            f"Passphrase length ({len(text)}) is below minimum required "
            f"({MIN_PASSPHRASE_LEN} characters)"
        )
    return text.encode("utf-8")


def verify_sqlite_integrity(db_path: Path) -> None:
    """Open SQLite file read-only and verify PRAGMA integrity_check == ('ok',)."""
    p = Path(db_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"SQLite file not found: {p}")
    uri = f"{p.as_uri()}?mode=ro"
    conn: Optional[sqlite3.Connection] = None
    try:
        try:
            conn = sqlite3.connect(uri, uri=True)
        except sqlite3.OperationalError:
            conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
        row = conn.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.DatabaseError as exc:
        raise ValueError(f"SQLite integrity check failed for {p.name}: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()

    if row != ("ok",):
        raise ValueError(f"SQLite integrity check returned {row!r} for {p.name}")


def sha256_file(path: Path) -> str:
    """Compute lowercase SHA-256 hex digest streaming in 1 MiB chunks."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def derive_key(
    passphrase: bytes,
    salt: bytes,
    *,
    scrypt_n: int = DEFAULT_SCRYPT_N,
) -> bytes:
    """Derive a 256-bit AES key from passphrase and salt via Scrypt."""
    if len(passphrase) < MIN_PASSPHRASE_LEN:
        raise ValueError(
            f"Passphrase must be at least {MIN_PASSPHRASE_LEN} bytes/characters"
        )
    if len(salt) != SALT_LEN:
        raise ValueError(f"Salt must be exactly {SALT_LEN} bytes")
    kdf = Scrypt(salt=salt, length=32, n=scrypt_n, r=SCRYPT_R, p=SCRYPT_P)
    return kdf.derive(passphrase)


def _compress_sqlite_to_gz(src: Path, *, verify_sqlite: bool) -> Tuple[int, bytes]:
    """Validate path/SQLite integrity and gzip-compress database bytes."""
    assert_not_secret_path(src)
    if not src.is_file():
        raise FileNotFoundError(f"Source database not found: {src}")
    if verify_sqlite:
        verify_sqlite_integrity(src)

    src_bytes = src.stat().st_size
    tmp_gz_path: Optional[Path] = None
    try:
        fd, tmp_gz_str = tempfile.mkstemp(prefix="cnwy_gz_", suffix=".gz")
        os.close(fd)
        tmp_gz_path = Path(tmp_gz_str)

        with src.open("rb") as f_in, gzip.open(
            tmp_gz_path, "wb", compresslevel=6
        ) as f_gz:
            shutil.copyfileobj(f_in, f_gz, length=_CHUNK_SIZE)

        return src_bytes, tmp_gz_path.read_bytes()
    finally:
        if tmp_gz_path is not None and tmp_gz_path.exists():
            tmp_gz_path.unlink(missing_ok=True)


def _atomic_write_chunks(dst: Path, *chunks: bytes) -> None:
    """Atomically write binary chunks to `dst` via `.tmp` + `os.replace`."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dst.with_suffix(dst.suffix + ".tmp")
    try:
        with tmp_path.open("wb") as f_out:
            for chunk in chunks:
                f_out.write(chunk)
        os.replace(tmp_path, dst)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _restore_sqlite_from_gz(
    gz_data: bytes, dst: Path, *, verify_sqlite: bool
) -> int:
    """Gunzip SQLite bytes atomically into `dst` and optionally verify integrity."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = dst.with_suffix(dst.suffix + ".tmp")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(gz_data), mode="rb") as f_gz:
            with tmp_db.open("wb") as f_out:
                shutil.copyfileobj(f_gz, f_out, length=_CHUNK_SIZE)
        if verify_sqlite:
            verify_sqlite_integrity(tmp_db)
        os.replace(tmp_db, dst)
    except Exception:
        if tmp_db.exists():
            tmp_db.unlink(missing_ok=True)
        raise
    return dst.stat().st_size


def _compute_pq_pubkey_fingerprint(mlkem_ek_hex: str, x25519_pk_hex: str) -> str:
    """Return deterministic SHA3-256 fingerprint of the paired hybrid public keys."""
    material = f"{mlkem_ek_hex.strip().lower()}:{x25519_pk_hex.strip().lower()}".encode(
        "ascii"
    )
    return hashlib.sha3_256(material).hexdigest()


def encrypt_backup_file(
    src_db: Path,
    dst_enc: Path,
    passphrase: bytes,
    *,
    verify_sqlite: bool = True,
    scrypt_n: int = DEFAULT_SCRYPT_N,
) -> dict:
    """Gzip-compress and AES-256-GCM-encrypt `src_db` atomically to `dst_enc`."""
    src = Path(src_db)
    dst = Path(dst_enc)

    if len(passphrase) < MIN_PASSPHRASE_LEN:
        raise ValueError(
            f"Passphrase must be at least {MIN_PASSPHRASE_LEN} bytes/characters"
        )

    src_bytes, gz_data = _compress_sqlite_to_gz(src, verify_sqlite=verify_sqlite)
    gz_bytes = len(gz_data)

    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    header = MAGIC + salt + nonce
    key = derive_key(passphrase, salt, scrypt_n=scrypt_n)
    ciphertext = AESGCM(key).encrypt(nonce, gz_data, header)
    _atomic_write_chunks(dst, header, ciphertext)

    return {
        "scheme": "CNWYBK01-SCRYPT-AES256GCM",
        "src_bytes": src_bytes,
        "gz_bytes": gz_bytes,
        "enc_bytes": dst.stat().st_size,
        "sha256": sha256_file(dst),
    }


def decrypt_backup_file(
    src_enc: Path,
    dst_db: Path,
    passphrase: bytes,
    *,
    verify_sqlite: bool = True,
    scrypt_n: int = DEFAULT_SCRYPT_N,
) -> dict:
    """Authenticate, decrypt, gunzip, and optionally verify SQLite integrity."""
    src = Path(src_enc)
    dst = Path(dst_db)

    if len(passphrase) < MIN_PASSPHRASE_LEN:
        raise ValueError(
            f"Passphrase must be at least {MIN_PASSPHRASE_LEN} bytes/characters"
        )
    if not src.is_file():
        raise FileNotFoundError(f"Encrypted backup not found: {src}")

    raw = src.read_bytes()
    if len(raw) <= HEADER_LEN:
        raise ValueError("Encrypted backup file is truncated or too small")
    if raw[: len(MAGIC)] != MAGIC:
        raise ValueError("Invalid backup file magic header")

    header = raw[:HEADER_LEN]
    salt = raw[len(MAGIC) : len(MAGIC) + SALT_LEN]
    nonce = raw[len(MAGIC) + SALT_LEN : HEADER_LEN]
    ciphertext = raw[HEADER_LEN:]

    key = derive_key(passphrase, salt, scrypt_n=scrypt_n)
    gz_data = AESGCM(key).decrypt(nonce, ciphertext, header)
    db_bytes = _restore_sqlite_from_gz(gz_data, dst, verify_sqlite=verify_sqlite)

    return {
        "enc_bytes": len(raw),
        "db_bytes": db_bytes,
        "sha256": sha256_file(dst),
    }


def _load_json_bundle(path: Path, label: str) -> Dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"{label} file not found: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid {label} JSON object in {p}")
    return data


def generate_pq_backup_keypair_files(
    pub_out: Path,
    priv_out: Path,
    *,
    key_id: str = "bkqpq1",
    force: bool = False,
) -> Dict[str, Any]:
    """Generate paired X25519 + NIST FIPS 203 ML-KEM-768 backup keypair files."""
    pub_path = Path(pub_out)
    priv_path = Path(priv_out)
    if not force:
        if pub_path.exists():
            raise FileExistsError(f"Refusing to overwrite existing public bundle: {pub_path}")
        if priv_path.exists():
            raise FileExistsError(f"Refusing to overwrite existing private bundle: {priv_path}")

    safe_key_id = db_crypto._validate_key_id(key_id)
    (mlkem_ek_hex, mlkem_dk_hex), (x_pk_hex, x_sk_hex) = (
        db_crypto.generate_hybrid_kem_keypair()
    )
    fingerprint = _compute_pq_pubkey_fingerprint(mlkem_ek_hex, x_pk_hex)

    pub_doc: Dict[str, Any] = {
        "scheme": PQ_BACKUP_SCHEME,
        "kem_scheme": db_crypto.HYBRID_KEM_SCHEME,
        "key_id": safe_key_id,
        "mlkem_ek_hex": mlkem_ek_hex,
        "x25519_pk_hex": x_pk_hex,
        "pubkey_fingerprint_sha3_256": fingerprint,
    }
    priv_doc: Dict[str, Any] = {
        **pub_doc,
        "mlkem_dk_hex": mlkem_dk_hex,
        "x25519_sk_hex": x_sk_hex,
    }

    _atomic_write_chunks(
        pub_path, (json.dumps(pub_doc, indent=2, sort_keys=True) + "\n").encode("utf-8")
    )
    _atomic_write_chunks(
        priv_path, (json.dumps(priv_doc, indent=2, sort_keys=True) + "\n").encode("utf-8")
    )
    try:
        os.chmod(priv_path, 0o600)
    except OSError:
        # Windows ACL hardening is managed separately via icacls.
        pass

    return {
        "scheme": PQ_BACKUP_SCHEME,
        "kem_scheme": db_crypto.HYBRID_KEM_SCHEME,
        "key_id": safe_key_id,
        "pubkey_fingerprint_sha3_256": fingerprint,
        "pub_path": str(pub_path),
        "priv_path": str(priv_path),
    }


def encrypt_backup_file_pq(
    src_db: Path,
    dst_enc: Path,
    public_bundle: Dict[str, Any],
    *,
    verify_sqlite: bool = True,
) -> Dict[str, Any]:
    """Compress and hybrid-PQ encrypt `src_db` using ONLY the recipient public bundle."""
    mlkem_ek_hex = str(public_bundle.get("mlkem_ek_hex") or "").strip()
    x25519_pk_hex = str(public_bundle.get("x25519_pk_hex") or "").strip()
    if not mlkem_ek_hex or not x25519_pk_hex:
        raise ValueError("PQ backup public bundle missing mlkem_ek_hex or x25519_pk_hex")

    expected_fp = _compute_pq_pubkey_fingerprint(mlkem_ek_hex, x25519_pk_hex)
    declared_fp = str(public_bundle.get("pubkey_fingerprint_sha3_256") or "").strip().lower()
    if declared_fp and declared_fp != expected_fp:
        raise ValueError("PQ backup public bundle fingerprint mismatch")

    key_id_raw = public_bundle.get("key_id")
    key_id = db_crypto._validate_key_id(str(key_id_raw)) if key_id_raw else None

    src_bytes, gz_data = _compress_sqlite_to_gz(Path(src_db), verify_sqlite=verify_sqlite)
    gz_bytes = len(gz_data)

    dek = os.urandom(32)
    dek_envelope_json = db_crypto.seal_dek_hybrid(
        dek,
        mlkem_ek_hex,
        x25519_pk_hex,
        key_id=key_id,
    )
    nonce = os.urandom(NONCE_LEN)
    header_obj: Dict[str, Any] = {
        "scheme": PQ_BACKUP_SCHEME,
        "kem_scheme": db_crypto.HYBRID_KEM_SCHEME,
        "key_id": key_id,
        "pubkey_fingerprint_sha3_256": expected_fp,
        "nonce_b64": base64.urlsafe_b64encode(nonce).decode("ascii"),
        "dek_envelope": json.loads(dek_envelope_json),
    }
    header_bytes = json.dumps(
        header_obj, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    if len(header_bytes) > MAX_PQ_HEADER_BYTES:
        raise ValueError("CNWYBK02 header exceeds MAX_PQ_HEADER_BYTES")

    prefix = MAGIC_PQ + struct.pack(">I", len(header_bytes)) + header_bytes
    ciphertext = AESGCM(dek).encrypt(nonce, gz_data, prefix)
    dst = Path(dst_enc)
    _atomic_write_chunks(dst, prefix, ciphertext)

    return {
        "scheme": PQ_BACKUP_SCHEME,
        "key_id": key_id,
        "pubkey_fingerprint_sha3_256": expected_fp,
        "src_bytes": src_bytes,
        "gz_bytes": gz_bytes,
        "enc_bytes": dst.stat().st_size,
        "sha256": sha256_file(dst),
    }


def decrypt_backup_file_pq(
    src_enc: Path,
    dst_db: Path,
    private_bundle: Dict[str, Any],
    *,
    verify_sqlite: bool = True,
) -> Dict[str, Any]:
    """Authenticate, unwrap hybrid DEK, decrypt, gunzip, and verify a `CNWYBK02` backup."""
    src = Path(src_enc)
    dst = Path(dst_db)
    if not src.is_file():
        raise FileNotFoundError(f"Encrypted backup not found: {src}")

    mlkem_dk_hex = str(private_bundle.get("mlkem_dk_hex") or "").strip()
    x25519_sk_hex = str(private_bundle.get("x25519_sk_hex") or "").strip()
    if not mlkem_dk_hex or not x25519_sk_hex:
        raise ValueError("PQ backup private bundle missing mlkem_dk_hex or x25519_sk_hex")

    raw = src.read_bytes()
    prefix_min = len(MAGIC_PQ) + 4
    if len(raw) <= prefix_min:
        raise ValueError("Encrypted CNWYBK02 backup file is truncated or too small")
    if raw[: len(MAGIC_PQ)] != MAGIC_PQ:
        raise ValueError("Invalid CNWYBK02 backup file magic header")

    (hdr_len,) = struct.unpack(">I", raw[len(MAGIC_PQ) : prefix_min])
    if hdr_len == 0 or hdr_len > MAX_PQ_HEADER_BYTES:
        raise ValueError(f"Invalid CNWYBK02 header length: {hdr_len}")

    hdr_end = prefix_min + hdr_len
    if len(raw) <= hdr_end:
        raise ValueError("Encrypted CNWYBK02 backup file header or payload truncated")

    prefix = raw[:hdr_end]
    ciphertext = raw[hdr_end:]
    header_obj = json.loads(raw[prefix_min:hdr_end].decode("utf-8"))
    if not isinstance(header_obj, dict) or header_obj.get("scheme") != PQ_BACKUP_SCHEME:
        raise ValueError("Unsupported or invalid CNWYBK02 scheme")

    nonce = base64.urlsafe_b64decode(str(header_obj.get("nonce_b64") or "").encode("ascii"))
    if len(nonce) != NONCE_LEN:
        raise ValueError("Invalid CNWYBK02 AES-GCM nonce length")

    dek_env = header_obj.get("dek_envelope")
    if isinstance(dek_env, dict):
        dek_env_json = json.dumps(dek_env, sort_keys=True)
    elif isinstance(dek_env, str):
        dek_env_json = dek_env
    else:
        raise ValueError("Missing or invalid CNWYBK02 dek_envelope")

    dek = db_crypto.open_dek_hybrid(dek_env_json, mlkem_dk_hex, x25519_sk_hex)
    gz_data = AESGCM(dek).decrypt(nonce, ciphertext, prefix)
    db_bytes = _restore_sqlite_from_gz(gz_data, dst, verify_sqlite=verify_sqlite)

    return {
        "scheme": PQ_BACKUP_SCHEME,
        "key_id": header_obj.get("key_id"),
        "enc_bytes": len(raw),
        "db_bytes": db_bytes,
        "sha256": sha256_file(dst),
    }


def generate_passphrase_file(out_path: Path) -> Path:
    """Generate a high-entropy passphrase file, refusing to overwrite existing files."""
    out = Path(out_path)
    if out.exists():
        raise FileExistsError(f"Refusing to overwrite existing passphrase file: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(36)
    out.write_text(token + "\n", encoding="utf-8")
    try:
        os.chmod(out, 0o600)
    except OSError:
        # Windows ACL hardening is handled separately by icacls/filesystem ACLs.
        pass
    return out


def _write_sha256_manifest(sha_out: Optional[Path], dst: Path, digest: str) -> None:
    if sha_out is None:
        return
    sha_path = Path(sha_out)
    sha_path.parent.mkdir(parents=True, exist_ok=True)
    sha_path.write_text(f"{digest}  {Path(dst).name}\n", encoding="utf-8")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Client-side AES-256-GCM / Hybrid-PQ encryption for off-machine SQLite backups."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_keygen = sub.add_parser("keygen", help="Generate a new passphrase file.")
    p_keygen.add_argument("--out", required=True, type=Path, help="Output passphrase file.")

    p_pq_keygen = sub.add_parser(
        "pq-keygen",
        help="Generate an X25519 + ML-KEM-768 public/private keypair for CNWYBK02 backups.",
    )
    p_pq_keygen.add_argument("--pub-out", required=True, type=Path, help="Output public bundle JSON.")
    p_pq_keygen.add_argument("--priv-out", required=True, type=Path, help="Output private bundle JSON.")
    p_pq_keygen.add_argument("--key-id", default="bkqpq1", help="Key identifier (default: bkqpq1).")
    p_pq_keygen.add_argument("--force", action="store_true", help="Overwrite existing key files.")

    p_enc = sub.add_parser("encrypt", help="Compress and encrypt a SQLite backup (CNWYBK01).")
    p_enc.add_argument("--src", required=True, type=Path, help="Source SQLite file.")
    p_enc.add_argument("--dst", required=True, type=Path, help="Destination .enc file.")
    p_enc.add_argument(
        "--passphrase-file", required=True, type=Path, help="Passphrase file path."
    )
    p_enc.add_argument(
        "--sha256-out",
        type=Path,
        default=None,
        help="Optional path to write '<sha256>  <filename>'.",
    )
    p_enc.add_argument(
        "--no-verify-sqlite",
        action="store_true",
        help="Skip PRAGMA integrity_check before encryption.",
    )

    p_enc_pq = sub.add_parser(
        "encrypt-pq",
        help="Compress and hybrid-PQ encrypt a SQLite backup using public bundle only (CNWYBK02).",
    )
    p_enc_pq.add_argument("--src", required=True, type=Path, help="Source SQLite file.")
    p_enc_pq.add_argument("--dst", required=True, type=Path, help="Destination .enc file.")
    p_enc_pq.add_argument(
        "--pub-file", required=True, type=Path, help="Recipient PQ public bundle JSON."
    )
    p_enc_pq.add_argument(
        "--sha256-out",
        type=Path,
        default=None,
        help="Optional path to write '<sha256>  <filename>'.",
    )
    p_enc_pq.add_argument(
        "--no-verify-sqlite",
        action="store_true",
        help="Skip PRAGMA integrity_check before encryption.",
    )

    p_dec = sub.add_parser("decrypt", help="Decrypt and restore a CNWYBK01 SQLite backup.")
    p_dec.add_argument("--src", required=True, type=Path, help="Encrypted .enc file.")
    p_dec.add_argument("--dst", required=True, type=Path, help="Restored SQLite path.")
    p_dec.add_argument(
        "--passphrase-file", required=True, type=Path, help="Passphrase file path."
    )
    p_dec.add_argument(
        "--no-verify-sqlite",
        action="store_true",
        help="Skip PRAGMA integrity_check after decryption.",
    )

    p_dec_pq = sub.add_parser(
        "decrypt-pq",
        help="Decrypt and restore a CNWYBK02 SQLite backup using private bundle.",
    )
    p_dec_pq.add_argument("--src", required=True, type=Path, help="Encrypted .enc file.")
    p_dec_pq.add_argument("--dst", required=True, type=Path, help="Restored SQLite path.")
    p_dec_pq.add_argument(
        "--priv-file", required=True, type=Path, help="Offline PQ private bundle JSON."
    )
    p_dec_pq.add_argument(
        "--no-verify-sqlite",
        action="store_true",
        help="Skip PRAGMA integrity_check after decryption.",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "keygen":
        out = generate_passphrase_file(args.out)
        print(json.dumps({"status": "ok", "command": "keygen", "path": str(out)}))
        return 0

    if args.command == "pq-keygen":
        result = generate_pq_backup_keypair_files(
            args.pub_out,
            args.priv_out,
            key_id=args.key_id,
            force=args.force,
        )
        print(json.dumps({"status": "ok", "command": "pq-keygen", **result}))
        return 0

    if args.command == "encrypt":
        passphrase = load_passphrase(args.passphrase_file)
        result = encrypt_backup_file(
            args.src,
            args.dst,
            passphrase,
            verify_sqlite=not args.no_verify_sqlite,
        )
        _write_sha256_manifest(args.sha256_out, args.dst, result["sha256"])
        print(json.dumps({"status": "ok", "command": "encrypt", **result}))
        return 0

    if args.command == "encrypt-pq":
        pub_bundle = _load_json_bundle(args.pub_file, "PQ backup public bundle")
        result = encrypt_backup_file_pq(
            args.src,
            args.dst,
            pub_bundle,
            verify_sqlite=not args.no_verify_sqlite,
        )
        _write_sha256_manifest(args.sha256_out, args.dst, result["sha256"])
        print(json.dumps({"status": "ok", "command": "encrypt-pq", **result}))
        return 0

    if args.command == "decrypt":
        passphrase = load_passphrase(args.passphrase_file)
        result = decrypt_backup_file(
            args.src,
            args.dst,
            passphrase,
            verify_sqlite=not args.no_verify_sqlite,
        )
        print(json.dumps({"status": "ok", "command": "decrypt", **result}))
        return 0

    if args.command == "decrypt-pq":
        priv_bundle = _load_json_bundle(args.priv_file, "PQ backup private bundle")
        result = decrypt_backup_file_pq(
            args.src,
            args.dst,
            priv_bundle,
            verify_sqlite=not args.no_verify_sqlite,
        )
        print(json.dumps({"status": "ok", "command": "decrypt-pq", **result}))
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
