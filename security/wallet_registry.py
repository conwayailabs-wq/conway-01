"""Phase 5 — Multi-wallet registry (keyless, public material only).

The autonomy runtime keeps a single hot wallet via `security.kms`. This
module adds a per-agent registry of ADDITIONAL wallets so a deployment can
track treasury/cold/profit wallets alongside the hot one:

  - Only PUBLIC keys and labels live here — never secret material;
  - Records are informational for the dashboard and read-only observers
    (balances can be watched via `finance.observer.read_devnet_balances`);
  - Exactly one wallet per agent is `is_primary` (the hot wallet);
  - Every mutation is audited via `log_audit`.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from database import get_db, log_audit


def ensure_wallets_schema(cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_wallets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id TEXT NOT NULL,
            label TEXT NOT NULL,
            public_key TEXT NOT NULL,
            is_primary INTEGER DEFAULT 0,
            created_at REAL,
            UNIQUE (agent_id, label)
        );
        """
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_wallets_agent ON agent_wallets(agent_id)"
    )


def _valid_pubkey(public_key: str) -> bool:
    try:
        from solders.pubkey import Pubkey

        Pubkey.from_string(public_key)
        return True
    except Exception:
        return False


def register_wallet(
    agent_id: str,
    label: str,
    public_key: str,
    make_primary: bool = False,
) -> Dict[str, Any]:
    """Register (or update) a public wallet for an agent. Fail-closed on
    invalid keys; never stores secret material."""
    agent_id = (agent_id or "").strip()
    label = (label or "").strip()
    public_key = (public_key or "").strip()
    if not agent_id or any(ch in agent_id for ch in "\x00\r\n"):
        raise ValueError("agent_id is required and must not contain control characters.")
    if not label or len(label) > 64:
        raise ValueError("label must be a non-empty string (max 64 chars).")
    if not _valid_pubkey(public_key):
        raise ValueError("public_key must be a valid Solana Base58 address.")
    if any(ch in label for ch in "\x00\r\n"):
        raise ValueError("label contains control characters.")

    now = time.time()
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_wallets_schema(cursor)
        # No-op detection: registering the SAME (label, pubkey, primary) state
        # again is not a wallet event. Auditing it every autonomy cycle flooded
        # the audit trail with 5.8k+ duplicate WALLET_REGISTERED entries.
        cursor.execute(
            "SELECT public_key, is_primary FROM agent_wallets "
            "WHERE agent_id = ? AND label = ?",
            (agent_id, label),
        )
        existing = cursor.fetchone()
        primary_flag = 1 if make_primary else 0
        if existing and existing["public_key"] == public_key \
                and int(existing["is_primary"] or 0) == primary_flag:
            return {
                "agent_id": agent_id, "label": label,
                "public_key": public_key, "is_primary": make_primary,
                "changed": False,
            }
        if make_primary:
            cursor.execute(
                "UPDATE agent_wallets SET is_primary = 0 WHERE agent_id = ?",
                (agent_id,),
            )
        cursor.execute(
            """
            INSERT INTO agent_wallets (agent_id, label, public_key, is_primary, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (agent_id, label)
            DO UPDATE SET public_key = excluded.public_key,
                          is_primary = excluded.is_primary
            """,
            (agent_id, label, public_key, primary_flag, now),
        )
        conn.commit()
    log_audit(
        "WALLET_REGISTERED",
        "INFO",
        f"Wallet '{label}' registered for agent {agent_id} (primary={make_primary}).",
        details={"agent_id": agent_id, "label": label, "primary": make_primary},
    )
    return {"agent_id": agent_id, "label": label, "public_key": public_key, "is_primary": make_primary, "changed": True}


def list_wallets(agent_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """List registered wallets, optionally filtered by agent."""
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_wallets_schema(cursor)
        if agent_id:
            cursor.execute(
                "SELECT agent_id, label, public_key, is_primary, created_at "
                "FROM agent_wallets WHERE agent_id = ? ORDER BY is_primary DESC, label",
                (agent_id,),
            )
        else:
            cursor.execute(
                "SELECT agent_id, label, public_key, is_primary, created_at "
                "FROM agent_wallets ORDER BY agent_id, is_primary DESC, label"
            )
        rows = cursor.fetchall()
    return [dict(r) for r in rows]


def get_primary_wallet(agent_id: str) -> Optional[Dict[str, Any]]:
    """Return the agent's primary wallet, falling back to any single wallet."""
    wallets = list_wallets(agent_id)
    if not wallets:
        return None
    for w in wallets:
        if w["is_primary"]:
            return w
    return wallets[0]


def remove_wallet(agent_id: str, label: str) -> bool:
    """Remove a non-primary wallet. Primary removal is blocked to avoid
    orphaning the agent's observed balance source."""
    agent_id = (agent_id or "").strip()
    label = (label or "").strip()
    if not agent_id or not label:
        raise ValueError("agent_id and label must not be blank.")
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_wallets_schema(cursor)
        cursor.execute(
            "SELECT is_primary FROM agent_wallets WHERE agent_id = ? AND label = ?",
            (agent_id, label),
        )
        row = cursor.fetchone()
        if not row:
            return False
        if row["is_primary"]:
            raise ValueError("Cannot remove the primary wallet. Register another primary first.")
        cursor.execute(
            "DELETE FROM agent_wallets WHERE agent_id = ? AND label = ?",
            (agent_id, label),
        )
        conn.commit()
    log_audit(
        "WALLET_REMOVED",
        "WARN",
        f"Wallet '{label}' removed from agent {agent_id}.",
        details={"agent_id": agent_id, "label": label},
    )
    return True


__all__ = [
    "ensure_wallets_schema",
    "register_wallet",
    "list_wallets",
    "get_primary_wallet",
    "remove_wallet",
]
