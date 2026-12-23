"""Credential-backed identity for public catalog clients.

Client IDs are identifiers, not credentials. Every public catalog request must
present the per-client bearer token, whose SHA-256 digest alone is persisted.
The client token grants access only to tasks bound to its own client ID; it is
not an operator token and cannot authorize or execute work.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from typing import Optional

from fastapi import Header, HTTPException, Request

from config import config
from database import get_db
from security.auth import require_operator


_CLIENT_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS catalog_client_credentials (
    client_id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_used_at REAL,
    revoked_at REAL
)
"""


def require_catalog_operator(
    x_operator_token: Optional[str] = Header(None, alias="X-Operator-Token"),
) -> None:
    """Require an operator token for privileged catalog actions, regardless of dev toggles."""
    if not config.REQUIRE_OPERATOR_AUTH:
        raise HTTPException(
            status_code=503,
            detail="Privileged catalog action blocked while REQUIRE_OPERATOR_AUTH is false.",
        )
    require_operator(x_operator_token or "")


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _ensure_client_table(conn) -> None:
    conn.execute(_CLIENT_TABLE_SQL)


def issue_catalog_client_credential(client_id: Optional[str] = None) -> dict:
    """Create a client identity or rotate the token for an operator-selected ID.

    The raw token is returned exactly once and is never stored or logged.
    """
    cid = client_id or f"cli_{uuid.uuid4().hex}"
    if not isinstance(cid, str) or not cid.strip() or len(cid) > 128:
        raise HTTPException(status_code=400, detail="Invalid client ID.")

    token = secrets.token_urlsafe(32)
    now = time.time()
    try:
        with get_db() as conn:
            _ensure_client_table(conn)
            existing = conn.execute(
                "SELECT client_id FROM catalog_client_credentials WHERE client_id = ?",
                (cid,),
            ).fetchone()
            if existing:
                conn.execute(
                    """UPDATE catalog_client_credentials
                       SET token_hash = ?, created_at = ?, last_used_at = NULL, revoked_at = NULL
                       WHERE client_id = ?""",
                    (_token_digest(token), now, cid),
                )
            else:
                conn.execute(
                    """INSERT INTO catalog_client_credentials
                       (client_id, token_hash, created_at, last_used_at, revoked_at)
                       VALUES (?, ?, ?, NULL, NULL)""",
                    (cid, _token_digest(token), now),
                )
            conn.commit()
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - auth setup must fail closed
        raise HTTPException(
            status_code=503,
            detail="Client credential storage unavailable; request blocked.",
        ) from exc

    return {"client_id": cid, "client_token": token}


def require_catalog_client(
    request: Request,
    x_client_id: Optional[str] = Header(None, alias="X-Client-ID"),
    x_client_token: Optional[str] = Header(None, alias="X-Client-Token"),
) -> str:
    """Validate the bearer token and, for task routes, enforce task ownership."""
    if (
        not isinstance(x_client_id, str)
        or not x_client_id.strip()
        or len(x_client_id) > 128
        or not isinstance(x_client_token, str)
        or not x_client_token
        or len(x_client_token) > 256
    ):
        raise HTTPException(
            status_code=401,
            detail="Client credentials required (X-Client-ID and X-Client-Token).",
        )

    try:
        with get_db() as conn:
            # Schema is created/migrated by database.init_db(). Do not issue
            # DDL on every request; missing schema fails closed below.
            row = conn.execute(
                """SELECT token_hash, revoked_at
                   FROM catalog_client_credentials WHERE client_id = ?""",
                (x_client_id,),
            ).fetchone()
            if (
                not row
                or row["revoked_at"] is not None
                or not hmac.compare_digest(str(row["token_hash"]), _token_digest(x_client_token))
            ):
                raise HTTPException(status_code=401, detail="Invalid client credentials.")

            task_id = request.path_params.get("task_id")
            if task_id:
                task = conn.execute(
                    "SELECT client_id FROM tasks WHERE id = ?",
                    (task_id,),
                ).fetchone()
                if not task:
                    raise HTTPException(status_code=404, detail="Task not found.")
                if task["client_id"] != x_client_id:
                    raise HTTPException(status_code=403, detail="Client does not own this task.")
            conn.execute(
                "UPDATE catalog_client_credentials SET last_used_at = ? WHERE client_id = ?",
                (time.time(), x_client_id),
            )
            conn.commit()
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - missing schema/DB errors are not auth
        raise HTTPException(
            status_code=503,
            detail="Client authentication unavailable; request blocked.",
        ) from exc

    return x_client_id
