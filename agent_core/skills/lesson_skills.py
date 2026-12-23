"""
agent_core/skills/lesson_skills.py
==================================
Phase 40 — Lesson Skills (the ABILITY TO LEARN FROM FAILURE).

Gives the agent the ability to derive declarative lessons from its own
hash-chained audit trail and store them as DATA (never code):

  - derive_lesson : read recent FAILED/WARNING audit entries (read-only,
                    returns the log hashes so a lesson can cite provenance)
  - store_lesson  : persist a declarative lesson (LOCAL-DB, data never code;
                    provenance must reference REAL audit log hashes)
  - list_lessons  : enumerate stored lessons (read-only)

SECURITY CONTRACT (mirrors agent_core/skills/earn_skills.py):
  - All handlers are LOCAL-DB-ONLY. No network I/O, no signing, no broadcast,
    no wallet access, no shell/exec/eval.
  - Lessons are DATA, never code: a lesson cites the audit entries it came
    from (log hashes) but contains NO executable content. The agent cannot
    turn a lesson into a capability it does not have — it can only remember.
  - store_lesson REJECTS fabricated provenance: every cited log_hash must
    exist in audit_logs, so lessons are always grounded in the real trail.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional

from database import get_db, log_audit

_LESSON_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,30}$")
_MAX_LESSON_SUMMARY = 500
_MAX_PROVENANCE = 10
_FAILURE_LEVELS = ("ERROR", "WARN", "WARNING", "CRITICAL")


# --------------------------------------------------------------------------
# Schema helper (idempotent)
# --------------------------------------------------------------------------

def ensure_lessons_schema(cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS lessons (
            name           TEXT PRIMARY KEY,
            summary        TEXT NOT NULL,
            provenance     TEXT NOT NULL,
            times_reviewed INTEGER NOT NULL DEFAULT 0,
            created_at     REAL NOT NULL
        );
        """
    )


# --------------------------------------------------------------------------
# Handlers (LOCAL-DB-ONLY)
# --------------------------------------------------------------------------

def _handler_derive_lesson(args: Dict[str, Any]) -> Dict[str, Any]:
    """Read-only: recent failure entries from the hash-chained audit trail."""
    limit = int(args.get("limit", 10))
    limit = max(1, min(limit, 50))
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_lessons_schema(cursor)
        placeholders = ",".join("?" for _ in _FAILURE_LEVELS)
        rows = cursor.execute(
            f"""
            SELECT log_type, level, message, details_json, timestamp, log_hash
            FROM audit_logs
            WHERE level IN ({placeholders})
            ORDER BY id DESC
            LIMIT ?
            """,
            (*_FAILURE_LEVELS, limit),
        ).fetchall()
    entries = [
        {
            "log_type": r["log_type"],
            "level": r["level"],
            "message": r["message"],
            "details": json.loads(r["details_json"]) if r["details_json"] else {},
            "timestamp": r["timestamp"],
            "log_hash": r["log_hash"],
        }
        for r in rows
    ]
    return {"failures": entries, "count": len(entries)}


def _handler_store_lesson(args: Dict[str, Any]) -> Dict[str, Any]:
    """Persist a declarative lesson. Data, never code. Provenance is real."""
    name = str(args.get("name", "")).strip()
    summary = str(args.get("summary", "")).strip()
    provenance = args.get("provenance", [])

    if not _LESSON_NAME_RE.match(name):
        raise ValueError(
            "Lesson name must match ^[a-z][a-z0-9_]{2,30}$ (declarative id)."
        )
    if not summary:
        raise ValueError("Lesson summary must be a non-empty string.")
    if len(summary) > _MAX_LESSON_SUMMARY:
        raise ValueError(
            f"Lesson summary must be at most {_MAX_LESSON_SUMMARY} chars."
        )
    if not isinstance(provenance, list) or not provenance:
        raise ValueError(
            "Lesson provenance must be a non-empty list of audit log hashes."
        )
    if len(provenance) > _MAX_PROVENANCE:
        raise ValueError(
            f"Lesson provenance must cite at most {_MAX_PROVENANCE} log hashes."
        )
    provenance = [str(h) for h in provenance]

    # Grounded provenance: every cited log_hash must exist in audit_logs.
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_lessons_schema(cursor)
        for log_hash in provenance:
            row = cursor.execute(
                "SELECT id FROM audit_logs WHERE log_hash = ?", (log_hash,)
            ).fetchone()
            if row is None:
                raise ValueError(
                    f"Provenance log_hash '{log_hash[:16]}...' does not exist "
                    "in audit_logs — lessons must cite the real trail."
                )
        ts = time.time()
        cursor.execute(
            """
            INSERT OR IGNORE INTO lessons (name, summary, provenance, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (name, summary, json.dumps(provenance), ts),
        )
        stored = cursor.execute(
            "SELECT name, created_at FROM lessons WHERE name = ?", (name,)
        ).fetchone()
        conn.commit()
    if stored is None:  # pragma: no cover — defensive
        raise RuntimeError("Lesson storage failed unexpectedly.")
    log_audit(
        "lesson_stored", "INFO",
        f"Declarative lesson '{name}' stored with {len(provenance)} provenance "
        "log hashes.",
        {"lesson": name},
    )
    return {
        "lesson": name,
        "status": "STORED" if stored["created_at"] == ts else "ALREADY_STORED",
        "provenance_count": len(provenance),
    }


def _handler_list_lessons(args: Dict[str, Any]) -> Dict[str, Any]:
    """Read-only: enumerate every stored declarative lesson."""
    limit = int(args.get("limit", 50))
    limit = max(1, min(limit, 200))
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_lessons_schema(cursor)
        rows = cursor.execute(
            """
            SELECT name, summary, provenance, times_reviewed, created_at
            FROM lessons
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    lessons = [
        {
            "name": r["name"],
            "summary": r["summary"],
            "provenance": json.loads(r["provenance"]),
            "times_reviewed": r["times_reviewed"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]
    return {"lessons": lessons, "count": len(lessons)}


# --------------------------------------------------------------------------
# Registration (idempotent — mirrors register_earn_skills)
# --------------------------------------------------------------------------

def store_lesson_internal(name: str, summary: str, provenance: List[str]) -> Dict[str, Any]:
    """Store a lesson from SYSTEM code (income learner, self-knowledge).

    These callers used to go through agent_core.tools.execute_tool, the LLM's
    tool boundary, which now enforces the per-tool policy (L-4): store_lesson
    is not a cognition-allowed tool. Code-originated lessons call the same
    validated handler directly instead — same name/summary/provenance checks,
    no policy bypass for anything the LLM chooses."""
    return _handler_store_lesson({"name": name, "summary": summary, "provenance": provenance})


def register_lesson_skills() -> None:
    """Register the lesson skills into the SkillRegistry (idempotent)."""
    from agent_core.skills.registry import Skill, SkillRegistry
    registry = SkillRegistry()

    def _reg(name: str, desc: str, props: Dict[str, Any], required: List[str],
             handler, timeout: float = 5.0) -> None:
        if registry.get_skill(name):
            return
        registry.register(Skill(
            name=name, version="1.0.0", description=desc,
            input_schema={"type": "object", "properties": props, "required": required},
            output_schema={"type": "object"},
            timeout_sec=timeout, permissions=["learning", "lessons"],
            handler=handler,
        ))

    _reg(
        "derive_lesson",
        "Reads recent ERROR/WARNING entries from the hash-chained audit trail "
        "so the agent can formulate a lesson. Read-only; returns log hashes "
        "for provenance.",
        {"limit": {"type": "number"}},
        [],
        _handler_derive_lesson,
    )
    _reg(
        "store_lesson",
        "Persists a declarative lesson as DATA (never code). Provenance must "
        "cite REAL audit log hashes — fabricated provenance is rejected.",
        {"name": {"type": "string"}, "summary": {"type": "string"},
         "provenance": {"type": "array"}},
        ["name", "summary", "provenance"],
        _handler_store_lesson,
        timeout=10.0,
    )
    _reg(
        "list_lessons",
        "Enumerates every stored declarative lesson. Read-only.",
        {"limit": {"type": "number"}},
        [],
        _handler_list_lessons,
    )


def materialize_lesson_skill(
    agent_id: str,
    task_type: str,
    failed_actions: List[str],
    patterns: List[str],
) -> Optional[Dict[str, Any]]:
    """Materialize a recurring-failure reflection pattern as a lesson.

    Called by SelfReflectionEngine (Phase LEARN-1, opt-in flag). Given a
    recurring pattern, derives the REAL failure entries from the
    hash-chained audit trail and stores a declarative lesson citing them
    as provenance. Data, never code. Fail-closed: returns None on any
    degradation — must never break the reflection loop.
    """
    recurring = [p for p in (patterns or []) if p.startswith("recurring_")]
    if not recurring:
        return None

    slug = re.sub(r"[^a-z0-9_]+", "_", (task_type or "").lower()).strip("_")[:20]
    slug = slug or "unknown"
    name = f"lesson_{slug}"
    if not _LESSON_NAME_RE.match(name):
        return None

    try:
        derived = _handler_derive_lesson({"limit": 20})
        failures = derived.get("failures", [])
        if not failures:
            return None

        # Prefer failures matching this task_type's failed actions; fall
        # back to the most recent failures (the trail IS the evidence).
        failed_set = {a.lower() for a in (failed_actions or [])}
        matched = [
            f for f in failures
            if failed_set and any(a in str(f.get("message", "")).lower() for a in failed_set)
        ]
        chosen = matched or failures
        provenance = [f["log_hash"] for f in chosen[:_MAX_PROVENANCE]]
        if not provenance:
            return None

        failed_s = ", ".join(sorted(set(failed_actions or [])))[:150] or "none"
        summary = (
            f"task_type '{slug}' shows recurring failures "
            f"({'; '.join(recurring)[:100]}). Failed actions: {failed_s}. "
            "Review approach and consult procedural memory before retrying."
        )[:_MAX_LESSON_SUMMARY]

        result = _handler_store_lesson(
            {"name": name, "summary": summary, "provenance": provenance}
        )
        result.update({"task_type": slug, "patterns": recurring})
        return result
    except Exception:  # noqa: BLE001 - learning must never break reflection
        return None
