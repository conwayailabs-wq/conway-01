"""Phase 1 Universal Participant Identity & Scoped Delegation (security/passport_v2.py).

Supports four participant categories in one shared economy:
- HUMAN (wallet-optional onboarding)
- BUSINESS (independent organization identity with employees, agents, machines)
- AI_AGENT (independent identity with owner/operator separation)
- AUTONOMOUS_MACHINE (cryptographic machine identity)

Strictly separates Identity, Ownership, Operation, Delegation, and Payment Address.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import time
import uuid
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from security.passport_auth import MAX_SKEW_SECONDS, _ensure_nonce_table, _header

PARTICIPANT_CATEGORIES = frozenset({"HUMAN", "BUSINESS", "AI_AGENT", "AUTONOMOUS_MACHINE"})
PARTICIPANT_STATUSES = frozenset({"ACTIVE", "SUSPENDED", "REVOKED"})


def ensure_passport_v2_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS participants (
            participant_id TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            display_name TEXT NOT NULL,
            legal_entity_name TEXT DEFAULT '',
            legacy_passport_id TEXT DEFAULT '',
            solana_pubkey TEXT DEFAULT '',
            ed25519_pubkey TEXT DEFAULT '',
            owner_participant_id TEXT DEFAULT '',
            operator_participant_id TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS organizations (
            org_id TEXT PRIMARY KEY,
            participant_id TEXT UNIQUE NOT NULL,
            legal_name TEXT NOT NULL,
            owner_participant_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS organization_members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id TEXT NOT NULL,
            participant_id TEXT NOT NULL,
            role TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            added_at REAL NOT NULL,
            UNIQUE (org_id, participant_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS participant_delegations (
            delegation_id TEXT PRIMARY KEY,
            grantor_participant_id TEXT NOT NULL,
            delegate_participant_id TEXT NOT NULL,
            scopes_json TEXT NOT NULL DEFAULT '[]',
            max_spend_usdc REAL NOT NULL DEFAULT 0.0,
            spent_usdc REAL NOT NULL DEFAULT 0.0,
            expires_at REAL,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            created_at REAL NOT NULL,
            revoked_at REAL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS participant_audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            participant_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            actor_id TEXT NOT NULL DEFAULT '',
            details_json TEXT NOT NULL DEFAULT '{}',
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS participant_credentials (
            participant_id TEXT PRIMARY KEY,
            secret_hash TEXT NOT NULL,
            created_at REAL NOT NULL,
            rotated_at REAL
        )
        """
    )


def _validate_optional_solana_pubkey(pubkey: str) -> str:
    cleaned = (pubkey or "").strip()
    if not cleaned:
        return ""
    from solders.pubkey import Pubkey

    Pubkey.from_string(cleaned)
    return cleaned


def _audit_event(
    conn: sqlite3.Connection,
    participant_id: str,
    event_type: str,
    actor_id: str = "",
    details: Optional[Dict[str, Any]] = None,
) -> None:
    conn.execute(
        """
        INSERT INTO participant_audit_events (participant_id, event_type, actor_id, details_json, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (participant_id, event_type, actor_id, json.dumps(details or {}), time.time()),
    )


def create_participant(
    conn: sqlite3.Connection,
    *,
    category: str,
    display_name: str,
    legal_entity_name: str = "",
    solana_pubkey: str = "",
    ed25519_pubkey: str = "",
    owner_participant_id: str = "",
    operator_participant_id: str = "",
    legacy_passport_id: str = "",
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ensure_passport_v2_schema(conn)
    cat = (category or "").strip().upper()
    if cat not in PARTICIPANT_CATEGORIES:
        raise ValueError(f"Unsupported participant category: {category}")
    name = (display_name or "").strip()
    if len(name) < 2:
        raise ValueError("display_name must be at least 2 characters")

    clean_sol = _validate_optional_solana_pubkey(solana_pubkey)
    clean_ed = (ed25519_pubkey or "").strip()
    if cat in ("AI_AGENT", "AUTONOMOUS_MACHINE") and not (clean_sol or clean_ed or owner_participant_id):
        raise ValueError(f"{cat} requires a cryptographic pubkey or an owner_participant_id")

    pid = f"prt_{cat.lower()[:3]}_{uuid.uuid4().hex[:10]}"
    now = time.time()
    conn.execute(
        """
        INSERT INTO participants (
            participant_id, category, display_name, legal_entity_name,
            legacy_passport_id, solana_pubkey, ed25519_pubkey,
            owner_participant_id, operator_participant_id, status, metadata_json,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?)
        """,
        (
            pid,
            cat,
            name,
            (legal_entity_name or "").strip(),
            (legacy_passport_id or "").strip(),
            clean_sol,
            clean_ed,
            (owner_participant_id or "").strip(),
            (operator_participant_id or "").strip(),
            json.dumps(metadata or {}),
            now,
            now,
        ),
    )
    org_id = None
    if cat == "BUSINESS":
        org_id = f"org_{uuid.uuid4().hex[:10]}"
        conn.execute(
            """
            INSERT INTO organizations (org_id, participant_id, legal_name, owner_participant_id, status, created_at)
            VALUES (?, ?, ?, ?, 'ACTIVE', ?)
            """,
            (org_id, pid, (legal_entity_name or name).strip(), (owner_participant_id or pid).strip(), now),
        )
    _audit_event(conn, pid, "PARTICIPANT_CREATED", actor_id=owner_participant_id or pid, details={"category": cat})
    api_secret = f"cwv2_{secrets.token_urlsafe(32)}"
    secret_hash = hashlib.sha256(api_secret.encode("utf-8")).hexdigest()
    conn.execute(
        """
        INSERT INTO participant_credentials (participant_id, secret_hash, created_at)
        VALUES (?, ?, ?)
        """,
        (pid, secret_hash, now),
    )
    conn.commit()
    participant = get_participant(conn, pid)
    participant["api_secret"] = api_secret
    return participant


def get_participant(conn: sqlite3.Connection, participant_id: str) -> Dict[str, Any]:
    ensure_passport_v2_schema(conn)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM participants WHERE participant_id = ?", (participant_id,)).fetchone()
    if not row:
        raise KeyError(f"Participant not found: {participant_id}")
    res = dict(row)
    if res["category"] == "BUSINESS":
        org = conn.execute("SELECT org_id, legal_name, owner_participant_id FROM organizations WHERE participant_id = ?", (participant_id,)).fetchone()
        if org:
            res["organization"] = dict(org)
    return res


def add_organization_member(
    conn: sqlite3.Connection,
    *,
    org_id: str,
    participant_id: str,
    role: str,
) -> Dict[str, Any]:
    ensure_passport_v2_schema(conn)
    org = conn.execute("SELECT org_id, status FROM organizations WHERE org_id = ?", (org_id,)).fetchone()
    if not org or org[1] != "ACTIVE":
        raise KeyError(f"Active organization not found: {org_id}")
    part = conn.execute("SELECT participant_id, status FROM participants WHERE participant_id = ?", (participant_id,)).fetchone()
    if not part or part[1] != "ACTIVE":
        raise KeyError(f"Active participant not found: {participant_id}")
    now = time.time()
    conn.execute(
        """
        INSERT INTO organization_members (org_id, participant_id, role, status, added_at)
        VALUES (?, ?, ?, 'ACTIVE', ?)
        ON CONFLICT (org_id, participant_id) DO UPDATE SET role = excluded.role, status = 'ACTIVE'
        """,
        (org_id, participant_id, (role or "MEMBER").strip().upper(), now),
    )
    _audit_event(conn, participant_id, "ORG_MEMBER_ADDED", actor_id=org_id, details={"role": role})
    conn.commit()
    return {"ok": True, "org_id": org_id, "participant_id": participant_id, "role": role.upper()}


def grant_delegation(
    conn: sqlite3.Connection,
    *,
    grantor_participant_id: str,
    delegate_participant_id: str,
    scopes: List[str],
    max_spend_usdc: float = 0.0,
    expires_at: Optional[float] = None,
) -> Dict[str, Any]:
    ensure_passport_v2_schema(conn)
    for pid in (grantor_participant_id, delegate_participant_id):
        row = conn.execute("SELECT status FROM participants WHERE participant_id = ?", (pid,)).fetchone()
        if not row or row[0] != "ACTIVE":
            raise ValueError(f"Participant must be ACTIVE: {pid}")
    clean_scopes = sorted({str(s).strip() for s in (scopes or []) if str(s).strip()})
    if not clean_scopes:
        raise ValueError("At least one scope is required")
    did = f"dlg_{uuid.uuid4().hex[:10]}"
    now = time.time()
    conn.execute(
        """
        INSERT INTO participant_delegations
        (delegation_id, grantor_participant_id, delegate_participant_id, scopes_json, max_spend_usdc, spent_usdc, expires_at, status, created_at)
        VALUES (?, ?, ?, ?, ?, 0.0, ?, 'ACTIVE', ?)
        """,
        (did, grantor_participant_id, delegate_participant_id, json.dumps(clean_scopes), max(0.0, float(max_spend_usdc)), expires_at, now),
    )
    _audit_event(conn, grantor_participant_id, "DELEGATION_GRANTED", actor_id=grantor_participant_id, details={"delegation_id": did, "delegate": delegate_participant_id, "scopes": clean_scopes})
    conn.commit()
    return {
        "delegation_id": did,
        "grantor_participant_id": grantor_participant_id,
        "delegate_participant_id": delegate_participant_id,
        "scopes": clean_scopes,
        "max_spend_usdc": float(max_spend_usdc),
        "expires_at": expires_at,
        "status": "ACTIVE",
    }


def revoke_delegation(conn: sqlite3.Connection, delegation_id: str, actor_id: str = "") -> Dict[str, Any]:
    ensure_passport_v2_schema(conn)
    now = time.time()
    cur = conn.execute(
        "UPDATE participant_delegations SET status = 'REVOKED', revoked_at = ? WHERE delegation_id = ? AND status = 'ACTIVE'",
        (now, delegation_id),
    )
    if cur.rowcount != 1:
        raise KeyError(f"Active delegation not found: {delegation_id}")
    _audit_event(conn, delegation_id, "DELEGATION_REVOKED", actor_id=actor_id)
    conn.commit()
    return {"ok": True, "delegation_id": delegation_id, "status": "REVOKED"}


def suspend_participant(conn: sqlite3.Connection, participant_id: str, reason: str = "", actor_id: str = "") -> Dict[str, Any]:
    ensure_passport_v2_schema(conn)
    now = time.time()
    cur = conn.execute(
        "UPDATE participants SET status = 'SUSPENDED', updated_at = ? WHERE participant_id = ?",
        (now, participant_id),
    )
    if cur.rowcount != 1:
        raise KeyError(f"Participant not found: {participant_id}")
    _audit_event(conn, participant_id, "PARTICIPANT_SUSPENDED", actor_id=actor_id, details={"reason": reason})
    conn.commit()
    return {"ok": True, "participant_id": participant_id, "status": "SUSPENDED"}


def authorize_action(
    conn: sqlite3.Connection,
    *,
    actor_participant_id: str,
    scope: str,
    spend_usdc: float = 0.0,
    on_behalf_of_participant_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Verify actor is ACTIVE and either acting for self or holding a valid, unexpired, within-limit delegation."""
    ensure_passport_v2_schema(conn)
    actor = conn.execute("SELECT status FROM participants WHERE participant_id = ?", (actor_participant_id,)).fetchone()
    if not actor or actor[0] != "ACTIVE":
        raise PermissionError(f"Actor participant is not ACTIVE: {actor_participant_id}")

    principal = on_behalf_of_participant_id or actor_participant_id
    if principal == actor_participant_id:
        return {"authorized": True, "principal": principal, "actor": actor_participant_id, "mode": "DIRECT"}

    principal_row = conn.execute("SELECT status FROM participants WHERE participant_id = ?", (principal,)).fetchone()
    if not principal_row or principal_row[0] != "ACTIVE":
        raise PermissionError(f"Principal participant is not ACTIVE: {principal}")

    now = time.time()
    delegations = conn.execute(
        """
        SELECT delegation_id, scopes_json, max_spend_usdc, spent_usdc, expires_at
        FROM participant_delegations
        WHERE grantor_participant_id = ? AND delegate_participant_id = ? AND status = 'ACTIVE'
        ORDER BY created_at DESC
        """,
        (principal, actor_participant_id),
    ).fetchall()

    for did, scopes_json, max_spend, spent, exp in delegations:
        if exp is not None and now > float(exp):
            continue
        scopes = set(json.loads(scopes_json or "[]"))
        if scope not in scopes and "*" not in scopes:
            continue
        if float(spend_usdc) > 0.0 and (float(spent) + float(spend_usdc)) > float(max_spend):
            continue
        if float(spend_usdc) > 0.0:
            conn.execute(
                "UPDATE participant_delegations SET spent_usdc = spent_usdc + ? WHERE delegation_id = ?",
                (float(spend_usdc), did),
            )
            conn.commit()
        return {"authorized": True, "principal": principal, "actor": actor_participant_id, "mode": "DELEGATED", "delegation_id": did}

    raise PermissionError(f"No valid delegation for actor={actor_participant_id} on behalf of {principal} (scope={scope}, spend={spend_usdc})")


def v2_auth_message(action: str, participant_id: str, ts: int) -> bytes:
    return f"conway-v2|{action}|{participant_id}|{int(ts)}".encode("utf-8")


def get_organization_owner(conn: sqlite3.Connection, org_id: str) -> Dict[str, str]:
    ensure_passport_v2_schema(conn)
    row = conn.execute(
        "SELECT participant_id, owner_participant_id, status FROM organizations WHERE org_id = ?",
        (org_id,),
    ).fetchone()
    if not row or row[2] != "ACTIVE":
        raise KeyError(f"Active organization not found: {org_id}")
    return {"participant_id": str(row[0]), "owner_participant_id": str(row[1] or row[0])}


def get_delegation_grantor(conn: sqlite3.Connection, delegation_id: str) -> str:
    ensure_passport_v2_schema(conn)
    row = conn.execute(
        "SELECT grantor_participant_id FROM participant_delegations WHERE delegation_id = ?",
        (delegation_id,),
    ).fetchone()
    if not row:
        raise KeyError(f"Delegation not found: {delegation_id}")
    return str(row[0])


def _verify_ed25519_proof(
    conn: sqlite3.Connection,
    *,
    caller_id: str,
    pubkey_str: str,
    action: str,
    ts_raw: str,
    sig_raw: str,
) -> None:
    if not pubkey_str:
        raise HTTPException(status_code=401, detail="Participant has no Ed25519/Solana pubkey; use X-Participant-Secret")
    if len(sig_raw) > 128 or not ts_raw.isdigit():
        raise HTTPException(status_code=401, detail="Malformed v2 passport proof headers")
    ts = int(ts_raw)
    if abs(time.time() - ts) > MAX_SKEW_SECONDS:
        raise HTTPException(status_code=401, detail="Passport v2 proof expired (timestamp outside 300s window)")

    msg = v2_auth_message(action, caller_id, ts)
    try:
        from solders.pubkey import Pubkey
        from solders.signature import Signature

        pk = Pubkey.from_string(pubkey_str)
        sig = Signature.from_string(sig_raw)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid participant pubkey or signature encoding") from exc
    if not sig.verify(pk, msg):
        raise HTTPException(status_code=401, detail="Participant signature does not verify")

    _ensure_nonce_table(conn)
    now = time.time()
    conn.execute("DELETE FROM passport_auth_nonces WHERE created_at < ?", (now - (2 * MAX_SKEW_SECONDS),))
    cur = conn.execute(
        "INSERT OR IGNORE INTO passport_auth_nonces (signature, passport_id, action, created_at) VALUES (?, ?, ?, ?)",
        (sig_raw, caller_id, f"v2:{action}", now),
    )
    conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=401, detail="Passport v2 signature already used (replay blocked)")


def verify_v2_caller(
    conn: sqlite3.Connection,
    request: Any,
    *,
    action: str,
    target_participant_id: str,
    required_scope: str = "",
) -> str:
    """Authenticate caller (Ed25519 signature or wallet-optional secret) and verify authority over target."""
    ensure_passport_v2_schema(conn)
    target_id = (target_participant_id or "").strip()
    if not target_id:
        raise HTTPException(status_code=400, detail="target participant_id required")
    if request is None:
        raise HTTPException(status_code=401, detail="Authentication required (missing request context)")

    caller_id = _header(request, "X-Participant-ID") or target_id
    caller_row = conn.execute(
        "SELECT status, solana_pubkey, ed25519_pubkey FROM participants WHERE participant_id = ?",
        (caller_id,),
    ).fetchone()
    if not caller_row:
        raise HTTPException(status_code=401, detail=f"Caller participant not found: {caller_id}")
    if str(caller_row[0] or "").upper() != "ACTIVE":
        raise HTTPException(status_code=403, detail=f"Caller participant is not ACTIVE: {caller_id}")

    sig_raw = _header(request, "X-Passport-Signature")
    ts_raw = _header(request, "X-Passport-Timestamp")
    secret_raw = _header(request, "X-Participant-Secret")

    if sig_raw or ts_raw:
        if not (sig_raw and ts_raw):
            raise HTTPException(status_code=401, detail="Missing X-Passport-Timestamp or X-Passport-Signature")
        pubkey_str = str(caller_row[2] or caller_row[1] or "").strip()
        _verify_ed25519_proof(
            conn,
            caller_id=caller_id,
            pubkey_str=pubkey_str,
            action=action,
            ts_raw=ts_raw,
            sig_raw=sig_raw,
        )
    elif secret_raw:
        cred = conn.execute(
            "SELECT secret_hash FROM participant_credentials WHERE participant_id = ?",
            (caller_id,),
        ).fetchone()
        if not cred:
            raise HTTPException(status_code=401, detail="Participant credential not found")
        candidate = hashlib.sha256(secret_raw.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(candidate, str(cred[0])):
            raise HTTPException(status_code=401, detail="Invalid X-Participant-Secret")
    else:
        raise HTTPException(
            status_code=401,
            detail="Passport v2 authentication required (X-Passport-Timestamp + X-Passport-Signature or X-Participant-Secret)",
        )

    if caller_id == target_id:
        return caller_id

    target_row = conn.execute(
        "SELECT owner_participant_id, operator_participant_id FROM participants WHERE participant_id = ?",
        (target_id,),
    ).fetchone()
    if not target_row:
        raise HTTPException(status_code=404, detail=f"Target participant not found: {target_id}")
    if caller_id in (str(target_row[0] or ""), str(target_row[1] or "")):
        return caller_id

    if required_scope:
        now = time.time()
        dlgs = conn.execute(
            """
            SELECT scopes_json, expires_at FROM participant_delegations
            WHERE grantor_participant_id = ? AND delegate_participant_id = ? AND status = 'ACTIVE'
            """,
            (target_id, caller_id),
        ).fetchall()
        for scopes_json, exp in dlgs:
            if exp is not None and now > float(exp):
                continue
            scopes = set(json.loads(scopes_json or "[]"))
            if required_scope in scopes or "*" in scopes:
                return caller_id

    raise HTTPException(status_code=403, detail=f"{caller_id} is not authorized to act for {target_id}")

