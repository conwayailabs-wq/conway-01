"""Proof-of-possession for Conway City passports.

SECURITY (2026-11-26): passport IDs are public (city state, cartório ledger, x402 peers,
Telegram broadcasts). They were used as if they were credentials: anyone who knew an ID
could list someone else's plot in a buyback auction, bid, overwrite a dev-guild payout
wallet, add products to another founder's startup, or cast "constituent" votes.

A passport stores the Solana pubkey chosen at issuance (`sovereign_agent_passports.
solana_pubkey`). Acting as a passport now requires an Ed25519 signature by that key over

    conway-city|<action>|<passport_id>|<unix_ts>

sent as headers:
    X-Passport-Timestamp: <unix_ts>        (must be within +/- 300 s)
    X-Passport-Signature: <base58 sig>     (Phantom/Solflare `signMessage` output)
    X-Passport-PQ-Signature: <hex sig>     (optional/required FIPS-204 ML-DSA-65 sig)

Each signature is single-use (stored in `passport_auth_nonces`).
"""
from __future__ import annotations

import hashlib
import os
import time
from typing import Any, Optional

from fastapi import HTTPException

MAX_SKEW_SECONDS = 300
_NONCE_TTL_SECONDS = 2 * MAX_SKEW_SECONDS


def auth_message(action: str, passport_id: str, ts: int) -> bytes:
    return f"conway-city|{action}|{passport_id}|{int(ts)}".encode("utf-8")


def _ensure_nonce_table(conn: Any) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS passport_auth_nonces ("
        " signature TEXT PRIMARY KEY, passport_id TEXT NOT NULL, action TEXT NOT NULL, created_at REAL NOT NULL)"
    )


def _header(request: Any, name: str) -> str:
    headers = getattr(request, "headers", None)
    if headers is None or not hasattr(headers, "get"):
        return ""
    return str(headers.get(name) or "").strip()


def _verify(conn: Any, passport_id: str, request: Any, action: str) -> Optional[str]:
    """Return None when the proof is valid, else a human-readable reason."""
    pid = (passport_id or "").strip()
    if not pid:
        return "passport_id required"
    ts_raw = _header(request, "X-Passport-Timestamp")
    sig_raw = _header(request, "X-Passport-Signature")
    if not ts_raw or not sig_raw:
        return "missing X-Passport-Timestamp / X-Passport-Signature (wallet signature required)"
    if len(sig_raw) > 128 or not ts_raw.isdigit():
        return "malformed passport proof headers"
    ts = int(ts_raw)
    if abs(time.time() - ts) > MAX_SKEW_SECONDS:
        return "passport proof expired (timestamp outside 300 s window)"

    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(sovereign_agent_passports)").fetchall()}
    alg_expr = "pq_algorithm" if "pq_algorithm" in cols else "''"
    pk_expr = "pq_public_key_hex" if "pq_public_key_hex" in cols else "''"
    row = conn.execute(
        f"SELECT solana_pubkey, status, {alg_expr}, {pk_expr} FROM sovereign_agent_passports WHERE id = ?",
        (pid,),
    ).fetchone()
    if not row:
        return "passport not found"
    pubkey_str = str(row[0] or "")
    status = str(row[1] or "")
    pq_algo = str(row[2] or "")
    pq_pk_hex = str(row[3] or "").strip()
    if status.upper() != "ACTIVE":
        return "passport is not ACTIVE"

    msg = auth_message(action, pid, ts)
    try:
        from solders.pubkey import Pubkey
        from solders.signature import Signature

        pubkey = Pubkey.from_string(pubkey_str)
        sig = Signature.from_string(sig_raw)
    except Exception:  # noqa: BLE001 - malformed key/signature is a failed proof
        return "invalid passport pubkey or signature encoding"
    if not sig.verify(pubkey, msg):
        return "passport signature does not verify"

    pq_sig_hex = _header(request, "X-Passport-PQ-Signature")
    require_pq_env = os.getenv("CONWAY_REQUIRE_PQ_PASSPORT_AUTH", "").strip().lower() in ("1", "true", "yes", "on")
    from security.pq_passport import (
        _is_envelope_mldsa65_pubkey,
        _is_turnstile_pq_algorithm,
        validate_native_mldsa65_pubkey_hex,
        verify_mldsa65,
        verify_native_mldsa65,
    )

    enforce_turnstile = bool(require_pq_env or _is_turnstile_pq_algorithm(pq_algo))
    if enforce_turnstile or pq_sig_hex:
        if not pq_pk_hex:
            return "passport missing ML-DSA-65 public key"
        if enforce_turnstile:
            try:
                pq_pk_hex = validate_native_mldsa65_pubkey_hex(pq_pk_hex)
            except ValueError as exc:
                return f"pq_turnstile_downgrade_blocked: {exc}"
        if not pq_sig_hex:
            return "missing X-Passport-PQ-Signature (ML-DSA-65 signature required)"
        if enforce_turnstile:
            ok_pq = verify_native_mldsa65(pq_pk_hex, msg, pq_sig_hex)
        else:
            ok_pq = verify_mldsa65(pq_pk_hex, msg, pq_sig_hex)
        if not ok_pq:
            return "passport PQ signature does not verify"

    _ensure_nonce_table(conn)
    conn.execute("DELETE FROM passport_auth_nonces WHERE created_at < ?", (time.time() - _NONCE_TTL_SECONDS,))
    try:
        now = time.time()
        conn.execute(
            "INSERT INTO passport_auth_nonces (signature, passport_id, action, created_at) VALUES (?, ?, ?, ?)",
            (sig_raw, pid, action, now),
        )
        if pq_sig_hex:
            pq_digest = "pq:" + hashlib.sha3_256(pq_sig_hex.encode("utf-8")).hexdigest()
            conn.execute(
                "INSERT INTO passport_auth_nonces (signature, passport_id, action, created_at) VALUES (?, ?, ?, ?)",
                (pq_digest, pid, action, now),
            )
    except Exception:  # noqa: BLE001 - PRIMARY KEY violation => replay
        return "passport proof already used (replay)"
    return None


def require_passport_owner(conn: Any, passport_id: str, request: Any, action: str) -> None:
    """Raise 401 unless the caller proves control of the passport's Solana key."""
    reason = _verify(conn, passport_id, request, action)
    if reason is not None:
        raise HTTPException(status_code=401, detail=f"Passport ownership proof failed: {reason}")


def passport_owner_verified(conn: Any, passport_id: str, request: Any, action: str) -> bool:
    """Soft variant: True only with a valid proof (used for vote weight / constituent badge)."""
    if not (passport_id or "").strip():
        return False
    return _verify(conn, passport_id, request, action) is None

