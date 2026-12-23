"""
agent_core/memory.py
====================
Phase 25 — Persistent 5-Tier Memory

Provides a robust, persistent memory API connecting the AgentCore to SQLite.
Supports Working, Episodic, Semantic, Procedural, and Relationship memory.

INVARIANTS:
  - Fail-closed: DB errors must not crash the cognitive loop.
  - No secret leakage: memory redaction applies (via Phase 15 config).
  - Solana-only product scope; this module never touches chain/signing.
"""
from __future__ import annotations

import json
import logging
import math
import time
import uuid
from enum import Enum
from typing import List, Dict, Any, Optional

from database import get_db
from agent_core.injection_defense import contains_override_markers

# Re-export for compatibility
from agent_core.context import MemoryEntry  # noqa: F401

_log = logging.getLogger(__name__)


class MemoryTier(str, Enum):
    WORKING      = "WORKING"      # Task-specific, fast TTL, short context
    EPISODIC     = "EPISODIC"     # Historical events, actions, results
    SEMANTIC     = "SEMANTIC"     # Facts, rules, general knowledge
    PROCEDURAL   = "PROCEDURAL"   # Learned procedures, success rates
    RELATIONSHIP = "RELATIONSHIP" # Reputation, entity history


def ensure_memory_schema() -> None:
    """Ensures indexes exist even on isolated/test connections."""
    try:
        with get_db() as conn:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_memory_v3_search ON agent_memory_v3(agent_id, tier, confidence, created_at DESC);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_memory_v3_expiry ON agent_memory_v3(agent_id, expires_at);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_memory_v3_expires_only ON agent_memory_v3(expires_at);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_memory_v3_lookup ON agent_memory_v3(agent_id, tier, content);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_memory_v3_cap ON agent_memory_v3(tier, agent_id, created_at DESC);")
            conn.commit()
    except Exception as exc:
        _log.debug("ensure_memory_schema: %s", exc)


def cleanup_expired(agent_id: Optional[str] = None) -> int:
    """Delete rows whose expires_at is in the past. Fail-closed returns 0."""
    try:
        now = time.time()
        with get_db() as conn:
            if agent_id:
                cur = conn.execute(
                    "DELETE FROM agent_memory_v3 WHERE expires_at IS NOT NULL "
                    "AND expires_at <= ? AND agent_id = ?",
                    (now, agent_id),
                )
            else:
                cur = conn.execute(
                    "DELETE FROM agent_memory_v3 WHERE expires_at IS NOT NULL "
                    "AND expires_at <= ?",
                    (now,),
                )
            deleted = cur.rowcount if cur.rowcount is not None else 0
            conn.commit()
            return int(deleted)
    except Exception as exc:
        _log.warning("memory.cleanup_expired failed (fail-closed): %s", exc)
        return 0


# ---------------------------------------------------------------------------
# Core Memory API
# ---------------------------------------------------------------------------

_MAX_MEMORY_CONTENT_CHARS = 8000
_MAX_MEMORY_META_BYTES = 16384
_MAX_CLEANUP_AGENTS_CACHE = 1024


def store(
    agent_id: str,
    tier: MemoryTier,
    content: str,
    task_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    confidence: float = 1.0,
    ttl_seconds: Optional[float] = None,
) -> str:
    """Stores a memory in the specified tier. Returns empty string on failure.

    Row 7 (2026-10): content or metadata carrying override / model-control
    markers is refused (it would be read back into the LLM context)."""
    if not isinstance(agent_id, str) or not agent_id.strip():
        return ""
    if isinstance(confidence, bool):
        return ""
    try:
        conf_val = float(confidence)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(conf_val) or not (0.0 <= conf_val <= 1.0):
        return ""
    if ttl_seconds is not None:
        if isinstance(ttl_seconds, bool):
            return ""
        try:
            ttl_val = float(ttl_seconds)
        except (TypeError, ValueError):
            return ""
        if not math.isfinite(ttl_val) or ttl_val <= 0.0:
            return ""
    bounded_content = str(content or "")[:_MAX_MEMORY_CONTENT_CHARS]
    if not bounded_content.strip():
        return ""
    try:
        meta_json = json.dumps(metadata or {})
    except (TypeError, ValueError):
        return ""
    if len(meta_json.encode("utf-8")) > _MAX_MEMORY_META_BYTES:
        return ""

    if contains_override_markers({"content": bounded_content, "metadata": metadata or {}}):
        _log.warning("memory.store refused: override/injection markers (agent=%s tier=%s)",
                     agent_id, getattr(tier, "value", tier))
        try:
            from database import log_audit
            log_audit("MEMORY_REFUSED", "WARNING",
                      "memory.store refused content carrying override/model-control markers",
                      details={"agent_id": agent_id, "tier": getattr(tier, "value", str(tier))})
        except Exception:  # pylint: disable=broad-except  # audit must not break the loop
            pass
        return ""
    mem_id = f"mem_{uuid.uuid4().hex[:12]}"
    created_at = time.time()
    expires_at = created_at + float(ttl_seconds) if ttl_seconds is not None else None

    try:
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO agent_memory_v3 (
                    id, agent_id, tier, task_id, content, metadata_json,
                    confidence, created_at, last_used_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mem_id, agent_id.strip(), tier.value, task_id, bounded_content, meta_json,
                    float(confidence), created_at, created_at, expires_at,
                ),
            )
            conn.commit()
        return mem_id
    except Exception as exc:
        _log.warning("memory.store failed (fail-closed): %s", exc)
        return ""


def retrieve(mem_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves a specific memory by ID. Expired entries are purged on read."""
    if not mem_id:
        return None
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM agent_memory_v3 WHERE id = ?", (mem_id,))
            row = cursor.fetchone()
            if not row:
                return None

            d = dict(row)
            if contains_override_markers({"content": d.get("content"),
                                          "metadata": d.get("metadata_json")}):
                return None  # legacy row stored before the ingestion check (row 7)
            expires = d.get("expires_at")
            if expires is not None and float(expires) <= time.time():
                conn.execute("DELETE FROM agent_memory_v3 WHERE id = ?", (mem_id,))
                conn.commit()
                return None

            # Update last_used_at
            conn.execute(
                "UPDATE agent_memory_v3 SET last_used_at = ? WHERE id = ?",
                (time.time(), mem_id),
            )
            conn.commit()

            d["metadata"] = json.loads(d.pop("metadata_json") or "{}")
            return d
    except Exception as exc:
        _log.warning("memory.retrieve failed (fail-closed): %s", exc)
        return None


_LAST_SEARCH_CLEANUP_TS: Dict[str, float] = {}
_SEARCH_CLEANUP_INTERVAL_S = 30.0


def search(
    agent_id: str,
    tier: Optional[MemoryTier] = None,
    task_id: Optional[str] = None,
    limit: int = 50,
    min_confidence: float = 0.0,
) -> List[Dict[str, Any]]:
    """Searches memory with filters, excluding expired entries. Fail-closed -> []."""
    try:
        bounded_limit = max(1, min(int(limit), 500))
        safe_conf = float(min_confidence) if math.isfinite(float(min_confidence)) else 0.0
        # Purge expired rows periodically (throttled) so read queries do not contend on write locks.
        now_ts = time.time()
        if now_ts - _LAST_SEARCH_CLEANUP_TS.get(agent_id, 0.0) >= _SEARCH_CLEANUP_INTERVAL_S:
            cleanup_expired(agent_id)
            if len(_LAST_SEARCH_CLEANUP_TS) >= _MAX_CLEANUP_AGENTS_CACHE:
                _LAST_SEARCH_CLEANUP_TS.clear()
            _LAST_SEARCH_CLEANUP_TS[agent_id] = now_ts

        query = "SELECT * FROM agent_memory_v3 WHERE agent_id = ? AND confidence >= ?"
        params: List[Any] = [agent_id, safe_conf]

        if tier:
            query += " AND tier = ?"
            params.append(tier.value)
        if task_id:
            query += " AND task_id = ?"
            params.append(task_id)

        query += " AND (expires_at IS NULL OR expires_at > ?)"
        params.append(time.time())

        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(bounded_limit)

        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(query, tuple(params))
            rows = cursor.fetchall()

            result = []
            for r in rows:
                d = dict(r)
                d["metadata"] = json.loads(d.pop("metadata_json") or "{}")
                if contains_override_markers({"content": d.get("content"), "metadata": d["metadata"]}):
                    continue  # legacy row stored before the ingestion check (row 7)
                result.append(d)

            # Batch update last_used_at (only rows actually returned)
            if result:
                ids = [d["id"] for d in result]
                id_list = ",".join("?" for _ in ids)
                conn.execute(
                    f"UPDATE agent_memory_v3 SET last_used_at = ? WHERE id IN ({id_list})",
                    [time.time()] + ids,
                )
                conn.commit()
            return result
    except Exception as exc:
        _log.warning("memory.search failed (fail-closed): %s", exc)
        return []


def forget(mem_id: str) -> bool:
    """Deletes a memory. Fail-closed -> False."""
    if not mem_id:
        return False
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM agent_memory_v3 WHERE id = ?", (mem_id,))
            deleted = cursor.rowcount > 0
            conn.commit()
            return deleted
    except Exception as exc:
        _log.warning("memory.forget failed (fail-closed): %s", exc)
        return False


def promote(mem_id: str, new_tier: MemoryTier) -> bool:
    """Promotes a memory to a different tier. Fail-closed -> False."""
    if not mem_id:
        return False
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE agent_memory_v3 SET tier = ? WHERE id = ?",
                (new_tier.value, mem_id),
            )
            updated = cursor.rowcount > 0
            conn.commit()
            return updated
    except Exception as exc:
        _log.warning("memory.promote failed (fail-closed): %s", exc)
        return False


# ---------------------------------------------------------------------------
# Procedural Learning API
# ---------------------------------------------------------------------------

def record_outcome(
    agent_id: str,
    task_id: str,
    task_type: str,
    actions_taken: List[str],
    success: bool,
    cost_usd: float,
) -> str:
    """
    Records a procedural outcome. If the procedure for this task_type already
    exists, updates its success/failure counts. If not, stores it.
    Fail-closed -> empty string.
    """
    try:
        return _record_outcome_impl(
            agent_id, task_id, task_type, actions_taken, success, cost_usd
        )
    except Exception as exc:
        _log.warning("memory.record_outcome failed (fail-closed): %s", exc)
        return ""


def _record_outcome_impl(
    agent_id: str,
    task_id: str,
    task_type: str,
    actions_taken: List[str],
    success: bool,
    cost_usd: float,
) -> str:
    content = f"Procedure for {task_type}: {' -> '.join(actions_taken)}"

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, metadata_json FROM agent_memory_v3
            WHERE agent_id = ? AND tier = ? AND content = ?
            """,
            (agent_id, MemoryTier.PROCEDURAL.value, content),
        )
        row = cursor.fetchone()

        if row:
            mem_id = row["id"]
            meta = json.loads(row["metadata_json"] or "{}")
            if success:
                meta["success_count"] = int(meta.get("success_count", 0) or 0) + 1
            else:
                meta["failure_count"] = int(meta.get("failure_count", 0) or 0) + 1
            meta["occurrences"] = int(meta.get("success_count", 0) or 0) + int(meta.get("failure_count", 0) or 0)

            meta["last_cost_usd"] = cost_usd
            meta["last_task_id"] = task_id

            conn.execute(
                "UPDATE agent_memory_v3 SET task_id = ?, metadata_json = ?, last_used_at = ? WHERE id = ?",
                (task_id, json.dumps(meta), time.time(), mem_id),
            )
            conn.commit()
            return mem_id

    # Create new procedural memory
    meta = {
        "task_type": task_type,
        "last_task_id": task_id,
        "actions": actions_taken,
        "success_count": 1 if success else 0,
        "failure_count": 0 if success else 1,
        "occurrences": 1,
        "last_cost_usd": cost_usd,
    }
    return store(
        agent_id=agent_id,
        tier=MemoryTier.PROCEDURAL,
        content=content,
        task_id=task_id,
        metadata=meta,
    )


def upsert_procedural_memory(
    agent_id: str,
    content: str,
    task_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    confidence: float = 1.0,
) -> str:
    """
    Upserts a PROCEDURAL memory by (agent_id, tier='PROCEDURAL', content).
    If an identical procedural pattern already exists, increments success_count,
    failure_count, and occurrences in-place instead of inserting duplicate rows.
    Fail-closed -> empty string.
    """
    if contains_override_markers({"content": content, "metadata": metadata or {}}):
        return store(agent_id, MemoryTier.PROCEDURAL, content, task_id=task_id, metadata=metadata, confidence=confidence)

    inc_meta = dict(metadata or {})
    inc_succ = int(inc_meta.get("success_count", 0) or 0)
    inc_fail = int(inc_meta.get("failure_count", 0) or 0)
    inc_occ = max(1, int(inc_meta.get("occurrences", 0) or (inc_succ + inc_fail) or 1))
    now_ts = time.time()

    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, metadata_json, confidence FROM agent_memory_v3
                WHERE agent_id = ? AND tier = ? AND content = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (agent_id, MemoryTier.PROCEDURAL.value, content),
            )
            row = cursor.fetchone()
            if row:
                mem_id = row["id"]
                try:
                    existing_meta = json.loads(row["metadata_json"] or "{}")
                except Exception:
                    existing_meta = {}
                if not isinstance(existing_meta, dict):
                    existing_meta = {}

                new_succ = int(existing_meta.get("success_count", 0) or 0) + inc_succ
                new_fail = int(existing_meta.get("failure_count", 0) or 0) + inc_fail
                prev_occ = int(
                    existing_meta.get("occurrences")
                    or (int(existing_meta.get("success_count", 0) or 0) + int(existing_meta.get("failure_count", 0) or 0))
                    or 1
                )
                existing_meta.update(inc_meta)
                existing_meta["success_count"] = new_succ
                existing_meta["failure_count"] = new_fail
                existing_meta["occurrences"] = prev_occ + inc_occ
                if task_id:
                    existing_meta["last_task_id"] = task_id

                new_conf = max(float(row["confidence"] or 0.0), float(confidence or 0.0))
                conn.execute(
                    """
                    UPDATE agent_memory_v3
                    SET task_id = COALESCE(?, task_id),
                        metadata_json = ?,
                        confidence = ?,
                        last_used_at = ?
                    WHERE id = ?
                    """,
                    (task_id, json.dumps(existing_meta), new_conf, now_ts, mem_id),
                )
                conn.commit()
                return str(mem_id)
    except Exception as exc:
        _log.warning("memory.upsert_procedural_memory lookup failed (fail-closed): %s", exc)

    inc_meta.setdefault("occurrences", inc_occ)
    return store(
        agent_id=agent_id,
        tier=MemoryTier.PROCEDURAL,
        content=content,
        task_id=task_id,
        metadata=inc_meta,
        confidence=confidence,
    )


# ---------------------------------------------------------------------------
# Legacy Compatibility Layer (used by parts not yet on Phase 25)
# ---------------------------------------------------------------------------

WORKING_MEMORY_CAP = 1000  # 13G contract: SHORT_TERM memory purged to 1000 rows


def _purge_working_cap(agent_id: str, cap: int = WORKING_MEMORY_CAP) -> None:
    """Keeps at most ``cap`` WORKING memories per agent (newest retained)."""
    try:
        with get_db() as conn:
            conn.execute(
                """
                DELETE FROM agent_memory_v3
                WHERE tier = ? AND agent_id = ? AND id NOT IN (
                    SELECT id FROM agent_memory_v3
                    WHERE tier = ? AND agent_id = ?
                    ORDER BY created_at DESC LIMIT ?
                )
                """,
                (
                    MemoryTier.WORKING.value,
                    agent_id,
                    MemoryTier.WORKING.value,
                    agent_id,
                    cap,
                ),
            )
            conn.commit()
    except Exception as exc:
        _log.warning("memory._purge_working_cap failed (fail-closed): %s", exc)


def save_memory(
    agent_id: str,
    turn_id: str,
    task_id: str,
    timestamp: float,
    memory_type: str,
    action: Optional[str] = None,
    result: Optional[str] = None,
    observation: Optional[str] = None,
    reflection: Optional[str] = None,
    cost_usd: float = 0.0,
    survival_tier: str = "NORMAL",
) -> str:
    """Legacy save_memory mapping to v3 Working/Episodic memory.
    Returns the memory id, or "" when nothing was stored (refused/failed)."""
    meta = {
        "turn_id": turn_id,
        "memory_type": memory_type,
        "action": action,
        "result": result,
        "observation": observation,
        "reflection": reflection,
        "cost_usd": cost_usd,
        "survival_tier": survival_tier,
    }

    if memory_type == "REFLECTION":
        content = f"Reflection: {reflection}"
        if contains_override_markers({"content": content, "metadata": meta}):
            return store(agent_id, MemoryTier.EPISODIC, content, task_id, metadata=meta)
        now_ts = time.time()
        try:
            with get_db() as conn:
                row = conn.execute(
                    """
                    SELECT id, metadata_json FROM agent_memory_v3
                    WHERE agent_id = ? AND tier = ? AND content = ?
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (agent_id, MemoryTier.EPISODIC.value, content),
                ).fetchone()
                if row:
                    mem_id = row["id"]
                    try:
                        existing_meta = json.loads(row["metadata_json"] or "{}")
                    except Exception:
                        existing_meta = {}
                    if not isinstance(existing_meta, dict):
                        existing_meta = {}
                    prev_occ = int(existing_meta.get("occurrences", 1) or 1)
                    existing_meta.update(meta)
                    existing_meta["occurrences"] = prev_occ + 1
                    conn.execute(
                        """
                        UPDATE agent_memory_v3
                        SET task_id = ?, metadata_json = ?, created_at = ?, last_used_at = ?
                        WHERE id = ?
                        """,
                        (task_id, json.dumps(existing_meta), now_ts, now_ts, mem_id),
                    )
                    conn.commit()
                    return str(mem_id)
        except Exception as exc:
            _log.warning("memory.save_memory episodic upsert failed (fail-closed): %s", exc)
        meta["occurrences"] = 1
        return store(agent_id, MemoryTier.EPISODIC, content, task_id, metadata=meta)
    else:
        # short_term
        content = f"{action} -> {result}" if action else str(observation)
        mem_id = store(
            agent_id,
            MemoryTier.WORKING,
            content,
            task_id,
            metadata=meta,
            ttl_seconds=3600,
        )
        if mem_id:
            _purge_working_cap(agent_id)
        return mem_id


def get_recent_memories(agent_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    """
    Legacy get_recent_memories mapping to v3 Working + Episodic memory.
    Returns the 13G legacy record shape (memory_type / reflection keys).

    Optimization (Sprint U): uses a single SQL query with tier-aware ordering
    instead of two round-trips (Working + Episodic) merged in Python.
    Uses idx_agent_memory_v3_search index for sub-millisecond retrieval.
    """
    try:
        now_ts = time.time()
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT * FROM agent_memory_v3
                WHERE agent_id = ?
                  AND tier IN (?, ?)
                  AND (expires_at IS NULL OR expires_at > ?)
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (
                    agent_id,
                    MemoryTier.WORKING.value,
                    MemoryTier.EPISODIC.value,
                    now_ts,
                    limit,
                ),
            )
            rows = cursor.fetchall()

        out = []
        for r in rows:
            d = dict(r)
            meta = json.loads(d.pop("metadata_json") or "{}")
            if contains_override_markers({"content": d.get("content"), "metadata": meta}):
                continue
            memory_type = (
                "REFLECTION"
                if d.get("tier") == MemoryTier.EPISODIC.value
                else "SHORT_TERM"
            )
            observation = meta.get("observation")
            out.append(
                {
                    "observation": (
                        observation if observation is not None else d["content"]
                    ),
                    "timestamp": d["created_at"],
                    "turn_id": meta.get("turn_id"),
                    "task_id": d.get("task_id"),
                    "action": meta.get("action"),
                    "result": meta.get("result"),
                    "memory_type": memory_type,
                    "reflection": meta.get("reflection"),
                }
            )
        return out
    except Exception as exc:
        _log.warning("memory.get_recent_memories failed (fail-closed): %s", exc)
        return []


