"""Phase M2 — Agent-launched memecoin (STAGE-ONLY, human-approved).

The agent may PROPOSE a private token launch (name/symbol/supply) as a
survival/brand asset. The proposal is recorded and staged — the actual mint
is ALWAYS a human-approved on-chain action. This module never signs or
broadcasts: it only validates the proposal and inserts it into the human
approval queue (a dedicated ``memecoin_launches`` table used by the dashboard
approval flow).

Safety contract (fail-closed):
  - ``MEMECOIN_LAUNCH_ENABLED`` must be explicitly true;
  - devnet-only (real broadcast is blocked elsewhere; here we do not even
    reference a chain);
  - supply capped at ``MEMECOIN_MAX_SUPPLY``;
  - every proposal is staged with ``status='PENDING_APPROVAL'`` and requires
    human approval (``MEMECOIN_HUMAN_APPROVAL_REQUIRED`` default true);
  - the safe wrapper never raises (mirrors colony_governance pattern).
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional
from uuid import uuid4

from config import config
from database import get_db, log_audit
from agents_store import DEFAULT_AGENT_ID


def _ensure_table() -> None:
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS memecoin_launches (
                id          TEXT PRIMARY KEY,
                agent_id    TEXT NOT NULL,
                name        TEXT NOT NULL,
                symbol      TEXT NOT NULL,
                supply      INTEGER NOT NULL,
                decimals    INTEGER NOT NULL DEFAULT 9,
                status      TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
                metadata    TEXT NOT NULL DEFAULT '{}',
                created_at  REAL NOT NULL
            );
            """
        )
        conn.commit()


def propose_launch(
    name: str,
    symbol: str,
    supply: int,
    *,
    agent_id: str = DEFAULT_AGENT_ID,
    decimals: int = 9,
    note: str = "",
) -> Dict[str, Any]:
    """Validate + stage a memecoin launch proposal (disabled by policy)."""
    raise ValueError(
        "Token creation is disabled: agent already has its own token ($CONWAY) and only trades."
    )

    _ensure_table()

    name = (name or "").strip()
    symbol = (symbol or "").strip()
    if not name or not symbol:
        raise ValueError("Memecoin name and symbol are required.")
    if len(symbol) > 12:
        raise ValueError("Memecoin symbol must be <= 12 chars.")

    supply = int(supply)
    max_supply = int(config.MEMECOIN_MAX_SUPPLY)
    if supply <= 0 or supply > max_supply:
        raise ValueError(f"Supply must be in (0, {max_supply}].")

    launch_id = f"meme_{uuid4().hex[:12]}"
    created_at = time.time()
    status = "PENDING_APPROVAL" if config.MEMECOIN_HUMAN_APPROVAL_REQUIRED else "READY"

    with get_db() as conn:
        conn.execute(
            "INSERT INTO memecoin_launches"
            " (id, agent_id, name, symbol, supply, decimals, status, metadata, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                launch_id, agent_id, name, symbol, supply, decimals,
                status, '{"note": "%s"}' % note[:200], created_at,
            ),
        )
        conn.commit()

    proposal = {
        "id": launch_id,
        "agent_id": agent_id,
        "name": name,
        "symbol": symbol,
        "supply": supply,
        "decimals": decimals,
        "status": status,
        "created_at": created_at,
    }
    log_audit(
        "MEMECOIN_LAUNCH_PROPOSED",
        "WARN" if status == "PENDING_APPROVAL" else "INFO",
        f"Agent {agent_id} proposed memecoin '{symbol}' (supply {supply}) — "
        f"{status}. Human approval required before any on-chain mint.",
        details=proposal,
    )
    return proposal


def list_proposals(agent_id: Optional[str] = None, status: Optional[str] = None) -> list:
    """Read-only list of launch proposals (dashboard/observability)."""
    _ensure_table()
    q = "SELECT * FROM memecoin_launches"
    where = []
    args: list = []
    if agent_id:
        where.append("agent_id = ?")
        args.append(agent_id)
    if status:
        where.append("status = ?")
        args.append(status)
    if where:
        q += " WHERE " + " AND ".join(where)
    q += " ORDER BY created_at DESC"
    with get_db() as conn:
        return [dict(r) for r in conn.execute(q, args).fetchall()]


def approve_launch(launch_id: str) -> Dict[str, Any]:
    """Human approval: transition a proposal to READY (mint may proceed)."""
    _ensure_table()
    with get_db() as conn:
        cur = conn.execute(
            "UPDATE memecoin_launches SET status = 'READY'"
            " WHERE id = ? AND status = 'PENDING_APPROVAL'",
            (launch_id,),
        )
        conn.commit()
        if cur.rowcount != 1:
            raise ValueError("Launch proposal not found or already processed.")
        row = conn.execute(
            "SELECT * FROM memecoin_launches WHERE id = ?", (launch_id,)
        ).fetchone()
    return dict(row)


def run_memecoin_propose_safe(
    name: str, symbol: str, supply: int, *, agent_id: str = DEFAULT_AGENT_ID, note: str = ""
) -> Dict[str, Any]:
    """Guarded wrapper — never raises, returns an error dict on failure."""
    try:
        return propose_launch(name, symbol, supply, agent_id=agent_id, note=note)
    except Exception as exc:  # pylint: disable=broad-except
        return {"error": str(exc), "proposed": False}


__all__ = [
    "approve_launch",
    "list_proposals",
    "propose_launch",
    "run_memecoin_propose_safe",
]