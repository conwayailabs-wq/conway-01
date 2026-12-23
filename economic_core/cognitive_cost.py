"""
Phase 13C — Cognitive Cost Accounting
======================================
Records the internal USD cost of every LLM / tool invocation made by the
Conway Solana agent into a dedicated ``cognitive_cost_ledger`` table.

INVARIANTS:
  - amount MUST be > 0.
  - Idempotency guaranteed via (task_id, operation_id) UNIQUE constraint.
  - Agent ``usdc_balance`` is decremented atomically inside the same
    SQLite transaction — balance floor is 0.0 (never goes negative).
  - REALIZED_REVENUE history is NEVER touched.
  - NO on-chain signing, broadcast, or Mainnet access.
  - NO private-key handling.
  - NO autonomous spending.
"""
from __future__ import annotations

import json
import math
import sqlite3
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

from database import get_db, log_audit
from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent


# ---------------------------------------------------------------------------
# Schema helper
# ---------------------------------------------------------------------------

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS cognitive_cost_ledger (
    id              TEXT PRIMARY KEY,
    task_id         TEXT NOT NULL,
    operation_id    TEXT NOT NULL DEFAULT '',
    amount          REAL NOT NULL CHECK(amount > 0),
    provider        TEXT NOT NULL,
    model           TEXT NOT NULL,
    usage_json      TEXT NOT NULL DEFAULT '{}',
    note            TEXT NOT NULL DEFAULT '',
    agent_id        TEXT NOT NULL DEFAULT 'conway-01',
    recorded_at     REAL NOT NULL
);
"""

_CREATE_UNIQUE_IDX = """
CREATE UNIQUE INDEX IF NOT EXISTS idx_cogcost_task_op
    ON cognitive_cost_ledger(task_id, operation_id)
    WHERE operation_id != '';
"""

_CREATE_TASK_IDX = "CREATE INDEX IF NOT EXISTS idx_cogcost_task_id ON cognitive_cost_ledger(task_id);"
_CREATE_TIME_IDX = "CREATE INDEX IF NOT EXISTS idx_cogcost_recorded_at ON cognitive_cost_ledger(recorded_at);"


def ensure_cognitive_cost_schema(cursor) -> None:
    """Idempotently create the cognitive_cost_ledger table + indexes."""
    cursor.execute(_CREATE_TABLE)
    cursor.execute(_CREATE_UNIQUE_IDX)
    cursor.execute(_CREATE_TASK_IDX)
    cursor.execute(_CREATE_TIME_IDX)


# ---------------------------------------------------------------------------
# Public data-class
# ---------------------------------------------------------------------------

@dataclass
class CognitiveCostEntry:
    id: str
    task_id: str
    operation_id: str
    amount: float
    provider: str
    model: str
    usage: Dict[str, Any]
    note: str
    agent_id: str
    recorded_at: float
    idempotent: bool = False  # True if a pre-existing entry was returned

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        return d


# ---------------------------------------------------------------------------
# Core function
# ---------------------------------------------------------------------------

def record_cognitive_cost(
    amount: float,
    provider: str,
    model: str,
    usage_metadata: Dict[str, Any],
    task_id: str,
    operation_id: str = "",
    note: str = "",
    agent_id: str = DEFAULT_AGENT_ID,
) -> CognitiveCostEntry:
    """Record one cognitive cost event in the ledger.

    Args:
        amount:         Positive cost in USD (e.g. 0.000042).
        provider:       LLM provider name, e.g. ``"openai"``.
        model:          Model name, e.g. ``"gpt-4o"``.
        usage_metadata: Token counts or any tracing metadata (serialised to JSON).
        task_id:        The task this cost belongs to. Required.
        operation_id:   Optional stable identifier for idempotency.
                        When provided, a second call with the same
                        (task_id, operation_id) returns the existing entry
                        without inserting a duplicate.
        note:           Free-form label.
        agent_id:       Agent whose budget is debited.

    Returns:
        A :class:`CognitiveCostEntry` (``idempotent=True`` if already existed).

    Raises:
        ValueError: When ``amount <= 0``, ``task_id`` is empty, or
                    ``provider``/``model`` are empty.
    """
    # --- Input validation -----------------------------------------------
    if isinstance(amount, bool):
        raise ValueError(f"Cognitive cost amount must be positive and finite, got {amount!r}.")
    raw_amount = float(amount)
    if not math.isfinite(raw_amount):
        raise ValueError(f"Cognitive cost amount must be positive and finite, got {amount!r}.")
    amount = round(raw_amount, 8)
    if amount <= 0:
        raise ValueError(f"Cognitive cost amount must be positive, got {amount!r}.")
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("task_id is required and must not be empty.")
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider is required and must not be empty.")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("model is required and must not be empty.")

    usage_json = json.dumps(usage_metadata or {}, sort_keys=True)
    entry_id = f"cogcost_{uuid.uuid4().hex[:12]}"
    recorded_at = time.time()

    with get_db() as conn:
        cursor = conn.cursor()
        ensure_cognitive_cost_schema(cursor)
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as _exc:
            import logging; logging.getLogger(__name__).debug('suppressed: %s', _exc)

        # --- Idempotency check ------------------------------------------
        if operation_id:
            cursor.execute(
                """
                SELECT id, task_id, operation_id, amount, provider, model,
                       usage_json, note, agent_id, recorded_at
                FROM cognitive_cost_ledger
                WHERE task_id = ? AND operation_id = ?
                """,
                (task_id, operation_id),
            )
            existing = cursor.fetchone()
            if existing:
                conn.commit()  # release locks
                return CognitiveCostEntry(
                    id=existing["id"],
                    task_id=existing["task_id"],
                    operation_id=existing["operation_id"],
                    amount=existing["amount"],
                    provider=existing["provider"],
                    model=existing["model"],
                    usage=json.loads(existing["usage_json"] or "{}"),
                    note=existing["note"],
                    agent_id=existing["agent_id"],
                    recorded_at=existing["recorded_at"],
                    idempotent=True,
                )

        # --- Insert cognitive cost entry --------------------------------
        cursor.execute(
            """
            INSERT INTO cognitive_cost_ledger
                (id, task_id, operation_id, amount, provider, model,
                 usage_json, note, agent_id, recorded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry_id,
                task_id,
                operation_id or "",
                amount,
                provider,
                model,
                usage_json,
                note or "",
                agent_id,
                recorded_at,
            ),
        )

        # --- Debit agent balance atomically in the SAME transaction (A11 fix) ---
        # Using `MAX(0.0, usdc_balance - ?)` ensures floor of 0 at the DB level,
        # and `SET col = col + ?` is atomic inside SQLite's serialised writer.
        # Cognitive cost IS real spending: it increments total_spent (all
        # spending) AND compute_spent (cognitive/compute-specific subcategory)
        # so the dashboard and adversarial tests see a consistent picture.
        cursor.execute(
            """
            UPDATE agents
            SET usdc_balance       = MAX(0.0, usdc_balance - ?),
                total_spent        = COALESCE(total_spent, 0.0) + ?,
                compute_spent      = COALESCE(compute_spent, 0.0) + ?,
                bucket_operational = bucket_operational + ?,
                updated_at         = ?
            WHERE agent_id = ?
            """,
            (amount, amount, amount, amount, time.time(), agent_id),
        )

        # --- Unified spend ledger (Automaton spend-tracker parity) -----------
        # Mirror every cognitive debit into economic_core/spend.py so budget
        # gates read ONE ledger instead of scattered counters. Fail-closed:
        # if the mirror write fails, the debit above already committed — the
        # spend entry is best-effort telemetry, never a blocker.
        try:
            from economic_core.spend import (
                ensure_spend_schema as _ensure_spend_schema,
                CATEGORY_INFERENCE as _CAT_INFERENCE,
            )
            _ensure_spend_schema(cursor)
            cursor.execute(
                """
                INSERT OR IGNORE INTO unified_spend_ledger
                    (id, task_id, category, amount_usd, agent_id,
                     metadata, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"cog_{entry_id}",
                    task_id,
                    _CAT_INFERENCE,
                    amount,
                    agent_id,
                    json.dumps({
                        "provider": provider,
                        "model": model,
                        "operation_id": operation_id or "",
                    }),
                    recorded_at,
                ),
            )
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")  # mirror is telemetry; the debit above is authoritative

        conn.commit()


    # --- Audit trail ----------------------------------------------------
    log_audit(
        "COGNITIVE_COST",
        "INFO",
        f"[Phase13C] {provider}/{model} cost ${amount:.6f} for task {task_id}",
        details={
            "entry_id": entry_id,
            "task_id": task_id,
            "operation_id": operation_id,
            "amount": amount,
            "provider": provider,
            "model": model,
            "agent_id": agent_id,
        },
    )

    return CognitiveCostEntry(
        id=entry_id,
        task_id=task_id,
        operation_id=operation_id or "",
        amount=amount,
        provider=provider,
        model=model,
        usage=usage_metadata or {},
        note=note or "",
        agent_id=agent_id,
        recorded_at=recorded_at,
        idempotent=False,
    )


# ---------------------------------------------------------------------------
# Query helpers
# ---------------------------------------------------------------------------

def get_cognitive_costs_for_task(task_id: str) -> List[CognitiveCostEntry]:
    """Return all cognitive cost entries for a given task_id."""
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_cognitive_cost_schema(cursor)
        cursor.execute(
            """
            SELECT id, task_id, operation_id, amount, provider, model,
                   usage_json, note, agent_id, recorded_at
            FROM cognitive_cost_ledger
            WHERE task_id = ?
            ORDER BY recorded_at ASC
            """,
            (task_id,),
        )
        rows = cursor.fetchall()

    return [
        CognitiveCostEntry(
            id=r["id"],
            task_id=r["task_id"],
            operation_id=r["operation_id"],
            amount=r["amount"],
            provider=r["provider"],
            model=r["model"],
            usage=json.loads(r["usage_json"] or "{}"),
            note=r["note"],
            agent_id=r["agent_id"],
            recorded_at=r["recorded_at"],
        )
        for r in rows
    ]


def get_total_cognitive_cost(
    agent_id: Optional[str] = None,
    since: Optional[float] = None,
) -> float:
    """Sum of all recorded cognitive costs (optionally filtered by agent/time)."""
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_cognitive_cost_schema(cursor)
        clauses = []
        params: List[Any] = []
        if agent_id:
            clauses.append("agent_id = ?")
            params.append(agent_id)
        if since is not None:
            clauses.append("recorded_at >= ?")
            params.append(since)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        cursor.execute(
            f"SELECT COALESCE(SUM(amount), 0.0) AS total FROM cognitive_cost_ledger {where}",
            params,
        )
        row = cursor.fetchone()
    return round(float(row["total"]), 8) if row else 0.0


def get_cognitive_cost_summary(agent_id: Optional[str] = None) -> Dict[str, Any]:
    """Return a dict suitable for dashboard / API consumption."""
    total = get_total_cognitive_cost(agent_id=agent_id)
    since_24h = time.time() - 86400
    last_24h = get_total_cognitive_cost(agent_id=agent_id, since=since_24h)

    with get_db() as conn:
        cursor = conn.cursor()
        ensure_cognitive_cost_schema(cursor)
        q = "SELECT COUNT(*) AS cnt FROM cognitive_cost_ledger"
        params: List[Any] = []
        if agent_id:
            q += " WHERE agent_id = ?"
            params.append(agent_id)
        cursor.execute(q, params)
        count = cursor.fetchone()["cnt"]

    return {
        "agent_id": agent_id or DEFAULT_AGENT_ID,
        "total_cognitive_cost_usd": total,
        "last_24h_usd": round(last_24h, 8),
        "entry_count": count,
        "note": (
            "Phase13C — cognitive cost ledger. "
            "SIGNING=ZERO BROADCAST=ZERO MAINNET=ZERO."
        ),
    }
