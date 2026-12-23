"""Row 22 - persistent, atomic, fail-closed social inbox (audit store only).

`UNIQUE(sender, nonce)` is the replay ledger: it survives restarts and a
duplicate INSERT is a rejection. A whole relay batch and the relay cursor are
committed in ONE transaction; any database error rolls everything back, the
cursor does not move and no message counts as accepted.

Nothing reads this table into the LLM, a wake event or a tool. Rows are
external content (`origin=external_content`), whoever the sender is.
"""
from __future__ import annotations

import sqlite3
import time
from typing import Any, Dict, Iterable, List, Optional

from agent_core.injection_defense import contains_override_markers
from agent_core.social.identity import decode_pubkey
from agent_core.social.protocol import verify_inbound
from config import config
from database import get_db

STATUS_RECEIVED = "RECEIVED"
STATUS_FLAGGED = "FLAGGED"  # stored for audit, carries injection markers
_CURSOR_KEY = "relay_cursor"
_MAX_CURSOR_LEN = 256


class SocialConfigError(ValueError):
    """Social configuration invalid: refuse everything."""


class SocialPersistenceError(RuntimeError):
    """Inbox write failed: the batch is rolled back, nothing is accepted."""


def allowed_peers() -> frozenset:
    """Operator-approved sender pubkeys. Empty by default; any malformed entry
    invalidates the whole list (fail-closed, never a partial allowlist)."""
    peers = set()
    for raw in (config.SOCIAL_ALLOWED_PEERS or "").split(","):
        entry = raw.strip()
        if not entry:
            continue
        try:
            decode_pubkey(entry)
        except ValueError as exc:
            raise SocialConfigError("SOCIAL_ALLOWED_PEERS has a malformed pubkey") from exc
        peers.add(entry)
    return frozenset(peers)


def ensure_social_schema() -> None:
    with get_db() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS social_inbox ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " relay_id TEXT NOT NULL DEFAULT '',"
            " sender TEXT NOT NULL,"
            " recipient TEXT NOT NULL,"
            " nonce TEXT NOT NULL,"
            " signed_at TEXT NOT NULL,"
            " reply_to TEXT NOT NULL DEFAULT '',"
            " content TEXT NOT NULL,"
            " content_sha256 TEXT NOT NULL,"
            " signature TEXT NOT NULL,"
            " status TEXT NOT NULL,"
            " origin TEXT NOT NULL DEFAULT 'external_content',"
            " received_at REAL NOT NULL,"
            " UNIQUE(sender, nonce))"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS social_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )


def get_cursor() -> Optional[str]:
    with get_db() as conn:
        row = conn.execute("SELECT value FROM social_state WHERE key = ?", (_CURSOR_KEY,)).fetchone()
    return row[0] if row else None


def ingest_batch(messages: Iterable[Any], *, own_pubkey: str, peers: frozenset,
                 next_cursor: Optional[str], now: Optional[float] = None) -> Dict[str, Any]:
    """Verify, deduplicate and store one relay batch atomically."""
    now = time.time() if now is None else now
    if next_cursor is not None and (not isinstance(next_cursor, str) or len(next_cursor) > _MAX_CURSOR_LEN):
        raise SocialPersistenceError("relay cursor malformed")
    stored: List[int] = []
    rejected: Dict[str, int] = {}
    samples: List[Dict[str, str]] = []

    def _reject(reason: str, msg: Any, sha: str = "") -> None:
        rejected[reason] = rejected.get(reason, 0) + 1
        if len(samples) < 10:
            sender = msg.get("from") if isinstance(msg, dict) else ""
            samples.append({"reason": reason, "sender": str(sender)[:8], "sha256": sha[:16]})

    try:
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for msg in messages:
                verdict = verify_inbound(msg, own_pubkey=own_pubkey, now=now,
                                         max_content_bytes=int(config.SOCIAL_MAX_CONTENT_BYTES))
                if not verdict.ok:
                    _reject(verdict.reason, msg)
                    continue
                f = verdict.fields
                if f["sender"] not in peers:
                    _reject("unauthorized_sender", msg, f["content_sha256"])
                    continue
                status = STATUS_FLAGGED if contains_override_markers(f["content"]) else STATUS_RECEIVED
                try:
                    cur = conn.execute(
                        "INSERT INTO social_inbox (relay_id, sender, recipient, nonce, signed_at,"
                        " reply_to, content, content_sha256, signature, status, received_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (f["relay_id"], f["sender"], f["recipient"], f["nonce"], f["signed_at"],
                         f["reply_to"], f["content"], f["content_sha256"], f["signature"],
                         status, now),
                    )
                except sqlite3.IntegrityError:
                    _reject("replay", msg, f["content_sha256"])
                    continue
                stored.append(int(cur.lastrowid))
            if next_cursor is not None:
                conn.execute(
                    "INSERT INTO social_state (key, value) VALUES (?, ?)"
                    " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (_CURSOR_KEY, next_cursor),
                )
    except sqlite3.Error as exc:
        raise SocialPersistenceError(f"social inbox write failed: {type(exc).__name__}") from exc
    return {"stored": len(stored), "stored_ids": stored, "rejected": rejected, "samples": samples}


def list_inbox_for_audit(limit: int = 50) -> List[Dict[str, Any]]:
    """Operator audit view. Content is untrusted external data."""
    limit = max(1, min(int(limit), 500))
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, relay_id, sender, nonce, signed_at, reply_to, content, content_sha256,"
            " status, origin, received_at FROM social_inbox ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) | {"trusted": False} for r in rows]
