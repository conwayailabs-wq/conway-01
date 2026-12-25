"""
policy/policy_audit.py — Persistent Policy Decision Audit Trail.

Additive module. Records every economic-policy decision (ALLOW/DENY) into an
append-only table so that:

  * the operator can audit WHY a task was authorized or rejected (traceability),
  * future rate-limit rules can count recent decisions in a time window
    (same pattern as Conway-Research/automaton policy-decisions table).

Contract:
  - Append-only: rows are never updated or deleted (only INSERT + SELECT).
  - No new external dependencies (stdlib + database.get_db).
  - Fail-soft: a logging error must NEVER fail the decision itself.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict, Optional

from database import get_db


def _ensure_policy_decisions_table(cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS policy_decisions (
            id          TEXT PRIMARY KEY,
            decision    TEXT NOT NULL,            -- ALLOW | DENY
            reason_code TEXT NOT NULL DEFAULT '',
            message     TEXT NOT NULL DEFAULT '',
            task_id     TEXT NOT NULL DEFAULT '',
            actor       TEXT NOT NULL DEFAULT '', -- agent id / caller
            details     TEXT NOT NULL DEFAULT '{}',
            created_at  REAL NOT NULL
        );
        """
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_policy_decisions_created "
        "ON policy_decisions(created_at)"
    )


def log_policy_decision(
    decision: str,
    reason_code: str = "",
    message: str = "",
    *,
    task_id: str = "",
    actor: str = "",
    details: Optional[Dict[str, Any]] = None,
) -> str:
    """Persist one policy decision. Returns the row id ('' on failure).

    Fail-soft: never raises — a logging failure must not break authorization.
    """
    decision_id = f"pol_{uuid.uuid4().hex[:12]}"
    details_json = _safe_json(details)
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            _ensure_policy_decisions_table(cursor)
            cursor.execute(
                """
                INSERT INTO policy_decisions (
                    id, decision, reason_code, message,
                    task_id, actor, details, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id,
                    str(decision).upper(),
                    reason_code or "",
                    message or "",
                    task_id or "",
                    actor or "",
                    details_json,
                    time.time(),
                ),
            )
            conn.commit()
        return decision_id
    except Exception:  # pylint: disable=broad-except  # audit must never raise
        return ""


def count_recent_decisions(
    *,
    decision: Optional[str] = None,
    reason_code: Optional[str] = None,
    task_id: Optional[str] = None,
    window_seconds: float = 86400.0,
) -> int:
    """Count policy decisions in a trailing time window (for rate-limit rules).

    All filters are optional; at least a window must bound the query.
    Fail-soft: returns 0 on any DB error.
    """
    try:
        cutoff = time.time() - float(window_seconds)
        clauses = ["created_at >= ?"]
        params: list[Any] = [cutoff]
        if decision:
            clauses.append("decision = ?")
            params.append(str(decision).upper())
        if reason_code:
            clauses.append("reason_code = ?")
            params.append(reason_code)
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        with get_db() as conn:
            row = conn.execute(
                f"SELECT COUNT(*) AS n FROM policy_decisions WHERE {' AND '.join(clauses)}",
                params,
            ).fetchone()
        return int(row["n"]) if row else 0
    except Exception:  # pylint: disable=broad-except  # read must never raise
        return 0


def get_recent_decisions(limit: int = 50) -> list[Dict[str, Any]]:
    """Return the most recent decisions (newest first) for dashboard/audit UI."""
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT * FROM policy_decisions ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception:  # pylint: disable=broad-except
        return []


def _safe_json(details: Optional[Dict[str, Any]]) -> str:
    import json

    if details is None:
        return "{}"
    try:
        return json.dumps(details, default=str, ensure_ascii=False)
    except Exception:  # pylint: disable=broad-except
        return "{}"
