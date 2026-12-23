
"""Authenticated runtime encryption at rest (`AES-256-GCM`) for SQLite sensitive columns.

Ciphertext wire formats:
  ``CNWYAEAD1:<urlsafe_base64(nonce_12B || aes256gcm_ciphertext_with_tag)>``
  ``CNWYAEAD2:<key_id>:<urlsafe_base64(nonce_12B || aes256gcm_ciphertext_with_tag)>``

Supports:
- Row/column-bound Additional Authenticated Data (`AAD`) to prevent cross-row ciphertext swapping.
- Transparent backwards-compatible reads of legacy plaintext and ``CNWYAEAD1:`` values.
- Runtime hybrid post-quantum DEK unwrapping (``X25519 + NIST FIPS 203 ML-KEM-768``) and epoch key rotation.
- Fail-closed decryption if encrypted data is tampered with or required key material is missing.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import re
from typing import Any, Dict, Iterable, Optional, Tuple

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "CNWYAEAD1:"
PREFIX_V2 = "CNWYAEAD2:"
_NONCE_LEN = 12
_KEY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_ALLOWED_ROTATION_TABLES = frozenset({"work_orders", "invoices", "sovereign_agent_passports"})
_ALLOWED_ROTATION_IDS = frozenset({"id", "invoice_id", "passport_id", "agent_id"})
_ALLOWED_ROTATION_COLUMNS = frozenset({"request", "result", "notes", "metadata_json", "mrz_line1", "mrz_line2"})


def _secrets_dir() -> pathlib.Path:
    explicit = os.getenv("CONWAY_SECRETS_DIR")
    if explicit:
        return pathlib.Path(explicit)
    if (os.getenv("TEST_ENV") or "").strip().lower() == "true":
        import tempfile

        return pathlib.Path(
            os.getenv("CONWAY_TEST_DB_SECRETS_DIR")
            or (pathlib.Path(tempfile.gettempdir()) / "conway_test_db_secrets")
        )
    return pathlib.Path(r"C:\conway-secrets")


def _parse_key_material(raw_str: str) -> bytes:
    cleaned = (raw_str or "").strip().strip("'\"")
    if not cleaned:
        raise ValueError("Empty encryption key material.")
    # Accept 64-char hex or base64 (standard / urlsafe) encoding 32 bytes
    if len(cleaned) == 64 and all(c in "0123456789abcdefABCDEF" for c in cleaned):
        key = bytes.fromhex(cleaned)
    else:
        padded = cleaned + "=" * (-len(cleaned) % 4)
        key = base64.urlsafe_b64decode(padded.encode("ascii"))
    if len(key) != 32:
        raise ValueError(f"DB encryption key must decode to 32 bytes, got {len(key)}")
    return key


def _validate_key_id(key_id: str) -> str:
    cleaned = str(key_id or "").strip()
    if not _KEY_ID_RE.match(cleaned):
        raise ValueError(f"Invalid DB key_id {key_id!r}: must match ^[A-Za-z0-9_-]{{1,32}}$")
    return cleaned


def _read_hybrid_runtime_dek() -> Tuple[Optional[str], Optional[bytes]]:
    """Resolve and unwrap an active 32-byte DEK from a hybrid X25519+ML-KEM-768 envelope if configured."""
    raw_env = (os.getenv("CONWAY_DB_HYBRID_DEK_ENVELOPE") or "").strip()
    secrets_dir = _secrets_dir()
    if not raw_env:
        default_env = secrets_dir / "db_dek_hybrid.json"
        if default_env.is_file():
            raw_env = default_env.read_text(encoding="utf-8").strip()
    elif not raw_env.startswith("{"):
        p = pathlib.Path(raw_env)
        if not p.is_file():
            raise RuntimeError(f"CONWAY_DB_HYBRID_DEK_ENVELOPE path not found: {p}")
        raw_env = p.read_text(encoding="utf-8").strip()

    if not raw_env:
        return None, None

    mlkem_dk_hex = (os.getenv("CONWAY_DB_HYBRID_MLKEM_DK_HEX") or "").strip()
    x25519_sk_hex = (os.getenv("CONWAY_DB_HYBRID_X25519_SK_HEX") or "").strip()
    if not (mlkem_dk_hex and x25519_sk_hex):
        kek_file = secrets_dir / "db_kek_hybrid.json"
        if kek_file.is_file():
            kek_obj = json.loads(kek_file.read_text(encoding="utf-8"))
            mlkem_dk_hex = mlkem_dk_hex or str(kek_obj.get("mlkem_dk_hex") or "").strip()
            x25519_sk_hex = x25519_sk_hex or str(kek_obj.get("x25519_sk_hex") or "").strip()

    if not (mlkem_dk_hex and x25519_sk_hex):
        raise RuntimeError(
            "Hybrid DB DEK envelope configured, but CONWAY_DB_HYBRID_MLKEM_DK_HEX / CONWAY_DB_HYBRID_X25519_SK_HEX are missing."
        )

    env_obj = json.loads(raw_env)
    dek = open_dek_hybrid(raw_env, mlkem_dk_hex, x25519_sk_hex)
    env_kid = str(env_obj.get("key_id") or os.getenv("CONWAY_DB_ACTIVE_KEY_ID") or "hyb1").strip()
    return _validate_key_id(env_kid), dek


def _load_legacy_master_key() -> Optional[bytes]:
    env_val = (os.getenv("CONWAY_DB_ENCRYPTION_KEY_B64") or "").strip()
    if env_val:
        return _parse_key_material(env_val)
    key_path = _secrets_dir() / "db_at_rest.key"
    if key_path.is_file():
        return _parse_key_material(key_path.read_text(encoding="utf-8"))
    return None


def load_db_keyring() -> Dict[str, Any]:
    """Resolve active DEK, optional active key_id, legacy key, and retired rotation keys."""
    legacy_key = _load_legacy_master_key()
    hybrid_kid, hybrid_dek = _read_hybrid_runtime_dek()

    keys_by_id: Dict[str, bytes] = {}
    prev_raw = (os.getenv("CONWAY_DB_PREVIOUS_KEYS_JSON") or "").strip()
    if prev_raw:
        prev_obj = json.loads(prev_raw)
        if not isinstance(prev_obj, dict):
            raise ValueError("CONWAY_DB_PREVIOUS_KEYS_JSON must be a JSON object")
        mlkem_dk_hex = (os.getenv("CONWAY_DB_HYBRID_MLKEM_DK_HEX") or "").strip()
        x25519_sk_hex = (os.getenv("CONWAY_DB_HYBRID_X25519_SK_HEX") or "").strip()
        for kid, val in prev_obj.items():
            clean_kid = _validate_key_id(str(kid))
            if isinstance(val, dict):
                if not (mlkem_dk_hex and x25519_sk_hex):
                    raise RuntimeError("Hybrid KEK missing to unwrap retired key in CONWAY_DB_PREVIOUS_KEYS_JSON")
                keys_by_id[clean_kid] = open_dek_hybrid(json.dumps(val), mlkem_dk_hex, x25519_sk_hex)
            else:
                keys_by_id[clean_kid] = _parse_key_material(str(val))

    explicit_kid = (os.getenv("CONWAY_DB_ACTIVE_KEY_ID") or "").strip()
    if hybrid_dek is not None:
        active_kid = _validate_key_id(explicit_kid or hybrid_kid or "hyb1")
        active_key: Optional[bytes] = hybrid_dek
        keys_by_id[active_kid] = hybrid_dek
    elif legacy_key is not None:
        active_key = legacy_key
        active_kid = _validate_key_id(explicit_kid) if explicit_kid else None
        if active_kid:
            keys_by_id[active_kid] = legacy_key
    else:
        active_key = None
        active_kid = None

    if active_key is None and (os.getenv("CONWAY_REQUIRE_DB_ENCRYPTION") or "").strip().lower() in ("1", "true", "yes"):
        raise RuntimeError(
            "CONWAY_REQUIRE_DB_ENCRYPTION=true but neither CONWAY_DB_ENCRYPTION_KEY_B64, "
            f"{_secrets_dir() / 'db_at_rest.key'}, nor CONWAY_DB_HYBRID_DEK_ENVELOPE is configured."
        )

    return {
        "active_key_id": active_kid,
        "active_key": active_key,
        "legacy_key": legacy_key,
        "keys_by_id": keys_by_id,
    }


def load_db_master_key() -> Optional[bytes]:
    """Resolve the active 256-bit runtime DEK (hybrid-unwrapped when configured, else env/secrets file).

    Returns ``None`` if unconfigured unless ``CONWAY_REQUIRE_DB_ENCRYPTION=true``,
    in which case missing key material fails closed with ``RuntimeError``.
    """
    return load_db_keyring()["active_key"]


def is_db_encryption_configured() -> bool:
    """True when an explicit 256-bit runtime encryption key or hybrid DEK is available."""
    return load_db_master_key() is not None


def _derive_subkey(master_key: bytes, aad: bytes, key_id: Optional[str] = None) -> bytes:
    # Domain-separated subkey per table/column context (and key_id for CNWYAEAD2).
    ctx = aad.split(b":", 2)[0] if b":" in aad else aad
    if key_id:
        return hashlib.sha3_256(
            b"CONWAY-SQLITE-AT-REST-V2:" + key_id.encode("ascii") + b":" + master_key + b":" + ctx
        ).digest()
    return hashlib.sha3_256(b"CONWAY-SQLITE-AT-REST-V1:" + master_key + b":" + ctx).digest()


def _aead_aad(aad_bytes: bytes, key_id: Optional[str] = None) -> bytes:
    if key_id:
        return aad_bytes + b"|kid=" + key_id.encode("ascii")
    return aad_bytes


def encrypt_field(plaintext: str, aad: str | bytes = b"", *, key_id: Optional[str] = None) -> str:
    """Encrypt ``plaintext`` with AES-256-GCM when a runtime key is configured.

    Emits ``CNWYAEAD2:<key_id>:<b64>`` when a hybrid/epoch ``key_id`` is active,
    or ``CNWYAEAD1:<b64>`` for unversioned master-key mode.
    """
    text = str(plaintext or "")
    if not text or text.startswith(PREFIX) or text.startswith(PREFIX_V2):
        return text
    ring = load_db_keyring()
    target_kid = _validate_key_id(key_id) if key_id else ring["active_key_id"]
    if key_id:
        enc_key = ring["keys_by_id"].get(target_kid)
        if enc_key is None:
            raise RuntimeError(f"Requested DB encryption key_id {target_kid!r} is not configured.")
    else:
        enc_key = ring["active_key"]
    if enc_key is None:
        return text

    aad_bytes = aad.encode("utf-8") if isinstance(aad, str) else bytes(aad)
    nonce = os.urandom(_NONCE_LEN)
    subkey = _derive_subkey(enc_key, aad_bytes, key_id=target_kid)
    ct = AESGCM(subkey).encrypt(nonce, text.encode("utf-8"), _aead_aad(aad_bytes, target_kid))
    encoded_b64 = base64.urlsafe_b64encode(nonce + ct).decode("ascii")
    if target_kid:
        return f"{PREFIX_V2}{target_kid}:{encoded_b64}"
    return f"{PREFIX}{encoded_b64}"


def decrypt_field(stored: str, aad: str | bytes = b"") -> str:
    """Decrypt a ``CNWYAEAD1:`` or ``CNWYAEAD2:<key_id>:`` value cleanly, failing closed on error."""
    raw = str(stored or "")
    aad_bytes = aad.encode("utf-8") if isinstance(aad, str) else bytes(aad)

    if raw.startswith(PREFIX_V2):
        rest = raw[len(PREFIX_V2) :]
        if ":" not in rest:
            raise ValueError("Malformed CNWYAEAD2 ciphertext envelope.")
        kid_raw, payload_b64 = rest.split(":", 1)
        kid = _validate_key_id(kid_raw)
        ring = load_db_keyring()
        dec_key = ring["keys_by_id"].get(kid)
        if dec_key is None:
            raise RuntimeError(f"Missing DB key material for CNWYAEAD2 key_id={kid!r}.")
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        blob = base64.urlsafe_b64decode(padded.encode("ascii"))
        if len(blob) <= _NONCE_LEN + 16:
            raise ValueError("Malformed CNWYAEAD2 ciphertext envelope.")
        nonce, ct = blob[:_NONCE_LEN], blob[_NONCE_LEN:]
        subkey = _derive_subkey(dec_key, aad_bytes, key_id=kid)
        pt = AESGCM(subkey).decrypt(nonce, ct, _aead_aad(aad_bytes, kid))
        return pt.decode("utf-8")

    if not raw.startswith(PREFIX):
        return raw
    ring = load_db_keyring()
    dec_key = ring["legacy_key"] if ring["legacy_key"] is not None else ring["active_key"]
    if dec_key is None:
        raise RuntimeError(
            "Encountered CNWYAEAD1-encrypted DB field, but no DB encryption key is configured."
        )
    payload_b64 = raw[len(PREFIX) :]
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    blob = base64.urlsafe_b64decode(padded.encode("ascii"))
    if len(blob) <= _NONCE_LEN + 16:
        raise ValueError("Malformed CNWYAEAD1 ciphertext envelope.")
    nonce, ct = blob[:_NONCE_LEN], blob[_NONCE_LEN:]
    subkey = _derive_subkey(dec_key, aad_bytes)
    pt = AESGCM(subkey).decrypt(nonce, ct, aad_bytes)
    return pt.decode("utf-8")


def seal_dek_with_mlkem768(dek_bytes: bytes, encaps_key_hex: str) -> str:
    """Wrap a 32-byte Data Encryption Key using NIST FIPS 203 ML-KEM-768 + AES-256-GCM."""
    if len(dek_bytes) != 32:
        raise ValueError("DEK must be 32 bytes")
    from security.pq_passport import encapsulate_mlkem768

    kem_ct_hex, ss_hex = encapsulate_mlkem768(encaps_key_hex)
    wrap_key = hashlib.sha3_256(b"CONWAY-MLKEM768-DEK-WRAP-V1:" + bytes.fromhex(ss_hex)).digest()
    nonce = os.urandom(_NONCE_LEN)
    wrapped = AESGCM(wrap_key).encrypt(nonce, dek_bytes, kem_ct_hex.encode("ascii"))
    return json.dumps(
        {
            "scheme": "FIPS-203-ML-KEM-768+AES-256-GCM",
            "kem_ct_hex": kem_ct_hex,
            "nonce_b64": base64.urlsafe_b64encode(nonce).decode("ascii"),
            "wrapped_dek_b64": base64.urlsafe_b64encode(wrapped).decode("ascii"),
        },
        sort_keys=True,
    )


def open_dek_with_mlkem768(envelope_json: str, decaps_key_hex: str) -> bytes:
    """Unwrap a 32-byte DEK sealed by ``seal_dek_with_mlkem768``."""
    from security.pq_passport import decapsulate_mlkem768

    env = json.loads(envelope_json)
    if env.get("scheme") != "FIPS-203-ML-KEM-768+AES-256-GCM":
        raise ValueError(f"Unsupported KEM DEK envelope scheme: {env.get('scheme')}")
    kem_ct_hex = str(env["kem_ct_hex"])
    ss_hex = decapsulate_mlkem768(decaps_key_hex, kem_ct_hex)
    wrap_key = hashlib.sha3_256(b"CONWAY-MLKEM768-DEK-WRAP-V1:" + bytes.fromhex(ss_hex)).digest()
    nonce = base64.urlsafe_b64decode(str(env["nonce_b64"]).encode("ascii"))
    wrapped = base64.urlsafe_b64decode(str(env["wrapped_dek_b64"]).encode("ascii"))
    return AESGCM(wrap_key).decrypt(nonce, wrapped, kem_ct_hex.encode("ascii"))


HYBRID_KEM_SCHEME = "CONWAY-HYBRID-X25519-MLKEM768+AES-256-GCM"


def _derive_hybrid_wrap_key(kem_ss_hex: str, x25519_ss: bytes) -> bytes:
    """Mix post-quantum ML-KEM-768 and classical X25519 shared secrets via domain-separated SHA3-256."""
    return hashlib.sha3_256(
        b"CONWAY-HYBRID-X25519-MLKEM768-V1:" + bytes.fromhex(kem_ss_hex) + b":" + x25519_ss
    ).digest()


def generate_hybrid_kem_keypair() -> Tuple[Tuple[str, str], Tuple[str, str]]:
    """Generate paired ((mlkem_ek_hex, mlkem_dk_hex), (x25519_pk_hex, x25519_sk_hex)) keys."""
    from security.pq_passport import generate_mlkem768_keypair

    mlkem_ek_hex, mlkem_dk_hex = generate_mlkem768_keypair()
    x_priv = X25519PrivateKey.generate()
    x_pk_hex = x_priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()
    x_sk_hex = x_priv.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    ).hex()
    return (mlkem_ek_hex, mlkem_dk_hex), (x_pk_hex, x_sk_hex)


def seal_dek_hybrid(
    dek_bytes: bytes,
    mlkem_encaps_hex: str,
    x25519_pub_hex: str,
    *,
    key_id: Optional[str] = None,
) -> str:
    """Wrap a 32-byte DEK combining ephemeral X25519 + NIST FIPS 203 ML-KEM-768 (defense-in-depth)."""
    if len(dek_bytes) != 32:
        raise ValueError("DEK must be 32 bytes")
    from security.pq_passport import encapsulate_mlkem768

    peer_pub = X25519PublicKey.from_public_bytes(bytes.fromhex((x25519_pub_hex or "").strip()))
    eph_priv = X25519PrivateKey.generate()
    eph_pub_hex = eph_priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()
    x_ss = eph_priv.exchange(peer_pub)

    kem_ct_hex, kem_ss_hex = encapsulate_mlkem768(mlkem_encaps_hex)
    wrap_key = _derive_hybrid_wrap_key(kem_ss_hex, x_ss)
    nonce = os.urandom(_NONCE_LEN)
    aad = f"{kem_ct_hex}:{eph_pub_hex}".encode("ascii")
    wrapped = AESGCM(wrap_key).encrypt(nonce, dek_bytes, aad)
    payload: Dict[str, Any] = {
        "scheme": HYBRID_KEM_SCHEME,
        "kem_ct_hex": kem_ct_hex,
        "eph_x25519_pk_hex": eph_pub_hex,
        "nonce_b64": base64.urlsafe_b64encode(nonce).decode("ascii"),
        "wrapped_dek_b64": base64.urlsafe_b64encode(wrapped).decode("ascii"),
    }
    if key_id is not None:
        payload["key_id"] = _validate_key_id(key_id)
    return json.dumps(payload, sort_keys=True)


def rekey_hybrid_dek_envelope(
    envelope_json: str,
    old_mlkem_decaps_hex: str,
    old_x25519_priv_hex: str,
    new_mlkem_encaps_hex: str,
    new_x25519_pub_hex: str,
    *,
    new_key_id: Optional[str] = None,
) -> str:
    """Re-wrap an existing hybrid DEK onto a rotated X25519 + ML-KEM-768 recipient KEK."""
    dek = open_dek_hybrid(envelope_json, old_mlkem_decaps_hex, old_x25519_priv_hex)
    old_kid = json.loads(envelope_json).get("key_id")
    return seal_dek_hybrid(
        dek,
        new_mlkem_encaps_hex,
        new_x25519_pub_hex,
        key_id=new_key_id if new_key_id is not None else old_kid,
    )


def rotate_table_encryption(
    conn: Any,
    table: str,
    id_col: str,
    columns: Iterable[str],
    *,
    allowed_tables: Optional[Iterable[str]] = None,
    allowed_columns: Optional[Iterable[str]] = None,
    target_key_id: Optional[str] = None,
) -> Dict[str, int]:
    """Re-encrypt legacy plaintext, CNWYAEAD1, or older CNWYAEAD2 rows to the active DEK."""
    from database import assert_sql_identifier

    tbl_allow = set(allowed_tables) if allowed_tables is not None else set(_ALLOWED_ROTATION_TABLES)
    col_allow = set(allowed_columns) if allowed_columns is not None else set(_ALLOWED_ROTATION_COLUMNS)
    safe_tbl = assert_sql_identifier(table, tbl_allow)
    safe_id = assert_sql_identifier(id_col, set(_ALLOWED_ROTATION_IDS))
    safe_cols = [assert_sql_identifier(c, col_allow) for c in columns]
    if not safe_cols:
        raise ValueError("At least one column is required for encryption rotation")

    ring = load_db_keyring()
    effective_kid = _validate_key_id(target_key_id) if target_key_id else ring["active_key_id"]
    if ring["active_key"] is None:
        raise RuntimeError("Cannot rotate encryption: no active DB DEK configured")
    expected_prefix = f"{PREFIX_V2}{effective_kid}:" if effective_kid else PREFIX

    select_cols = ", ".join([safe_id, *safe_cols])
    rows = conn.execute(f"SELECT {select_cols} FROM {safe_tbl}").fetchall()
    scanned = 0
    rotated = 0
    already_current = 0
    for row in rows:
        scanned += 1
        row_id = row[0]
        updates: Dict[str, str] = {}
        for idx, col in enumerate(safe_cols, start=1):
            raw_val = row[idx]
            if raw_val is None or str(raw_val) == "":
                continue
            raw_str = str(raw_val)
            if raw_str.startswith(expected_prefix):
                already_current += 1
                continue
            aad = f"{safe_tbl}:{col}:{row_id}"
            pt = decrypt_field(raw_str, aad=aad)
            updates[col] = encrypt_field(pt, aad=aad, key_id=effective_kid)
        if updates:
            set_clause = ", ".join(f"{c} = ?" for c in updates)
            conn.execute(
                f"UPDATE {safe_tbl} SET {set_clause} WHERE {safe_id} = ?",
                (*updates.values(), row_id),
            )
            rotated += 1
    conn.commit()
    return {"scanned": scanned, "rotated": rotated, "already_current": already_current}


def open_dek_hybrid(envelope_json: str, mlkem_decaps_hex: str, x25519_priv_hex: str) -> bytes:
    """Unwrap a 32-byte DEK sealed by ``seal_dek_hybrid``, failing closed on any mismatch."""
    from security.pq_passport import decapsulate_mlkem768

    env = json.loads(envelope_json)
    if env.get("scheme") != HYBRID_KEM_SCHEME:
        raise ValueError(f"Unsupported hybrid DEK envelope scheme: {env.get('scheme')}")
    kem_ct_hex = str(env["kem_ct_hex"])
    eph_pub_hex = str(env["eph_x25519_pk_hex"])
    x_priv = X25519PrivateKey.from_private_bytes(bytes.fromhex((x25519_priv_hex or "").strip()))
    eph_pub = X25519PublicKey.from_public_bytes(bytes.fromhex(eph_pub_hex))
    x_ss = x_priv.exchange(eph_pub)
    kem_ss_hex = decapsulate_mlkem768(mlkem_decaps_hex, kem_ct_hex)
    wrap_key = _derive_hybrid_wrap_key(kem_ss_hex, x_ss)
    nonce = base64.urlsafe_b64decode(str(env["nonce_b64"]).encode("ascii"))
    wrapped = base64.urlsafe_b64decode(str(env["wrapped_dek_b64"]).encode("ascii"))
    aad = f"{kem_ct_hex}:{eph_pub_hex}".encode("ascii")
    return AESGCM(wrap_key).decrypt(nonce, wrapped, aad)

