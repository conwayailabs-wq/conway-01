"""Automated Database Maintenance & Health Invariant for Conway-01 Agent.

Performs non-blocking WAL passive checkpoints, query planner optimization,
and fast integrity validation, ensuring the SQLite ledger remains high-performance
and zero-corruption without stalling the FastAPI server or background daemons.
"""

import re
import time
import logging
import sqlite3
from typing import Dict, Any, Optional

logger = logging.getLogger("db_maintenance")


def _resolve_db_path(db_path: Optional[str] = None) -> str:
    if db_path:
        return db_path
    from database import get_db_file
    return get_db_file()


def _open_sqlite(resolved: str, timeout: float = 10.0) -> sqlite3.Connection:
    conn = sqlite3.connect(resolved, timeout=timeout)
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def run_passive_checkpoint(db_path: Optional[str] = None) -> Dict[str, Any]:
    """Execute a non-blocking PASSIVE WAL checkpoint."""
    resolved = _resolve_db_path(db_path)
    t0 = time.time()
    result = {
        "success": False,
        "checkpoint_mode": "PASSIVE",
        "busy": -1,
        "log": -1,
        "checkpointed": -1,
        "duration_ms": 0.0,
    }
    try:
        conn = _open_sqlite(resolved, timeout=10.0)
        try:
            # PRAGMA wal_checkpoint(PASSIVE) does not wait for readers or writers
            cur = conn.cursor()
            row = cur.execute("PRAGMA wal_checkpoint(PASSIVE);").fetchone()
            if row:
                result["busy"] = row[0]
                result["log"] = row[1]
                result["checkpointed"] = row[2]
            # Run optimize for query planner stats
            cur.execute("PRAGMA optimize;")
            conn.commit()
            result["success"] = True
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("Passive checkpoint failed: %s", exc)
        result["error"] = str(exc)

    result["duration_ms"] = round((time.time() - t0) * 1000, 2)
    return result


def check_db_integrity(db_path: Optional[str] = None) -> bool:
    """Run quick_check to verify structural B-tree integrity."""
    resolved = _resolve_db_path(db_path)
    try:
        conn = _open_sqlite(resolved, timeout=10.0)
        try:
            cur = conn.cursor()
            row = cur.execute("PRAGMA quick_check;").fetchone()
            return bool(row and row[0] == "ok")
        finally:
            conn.close()
    except Exception:
        return False


def prune_redundant_episodic_memories(
    db_path: Optional[str] = None,
    window_size: int = 500,
    max_prune: int = 200,
) -> int:
    """Prune redundant EPISODIC observations while preserving newest representative and PROCEDURAL/SEMANTIC rows."""
    resolved = _resolve_db_path(db_path)
    if window_size <= 0 or max_prune <= 0:
        return 0
    try:
        conn = _open_sqlite(resolved, timeout=10.0)
        try:
            has_tbl = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_memory_v3'"
            ).fetchone()
            if not has_tbl:
                return 0
            rows = conn.execute(
                "SELECT id, content, confidence, created_at "
                "FROM agent_memory_v3 WHERE tier = 'EPISODIC' "
                "ORDER BY created_at DESC LIMIT ?",
                (int(window_size),),
            ).fetchall()
            seen_sigs: set[str] = set()
            dup_ids: list[str] = []
            for row_id, content, _conf, _ts in rows:
                sig = re.sub(r"[^a-z0-9]+", "", str(content or "").lower())[:80]
                if not sig:
                    continue
                if sig in seen_sigs:
                    dup_ids.append(row_id)
                    if len(dup_ids) >= max_prune:
                        break
                else:
                    seen_sigs.add(sig)
            if not dup_ids:
                return 0
            placeholders = ",".join("?" for _ in dup_ids)
            cur = conn.execute(
                f"DELETE FROM agent_memory_v3 WHERE id IN ({placeholders}) AND tier = 'EPISODIC'",  # nosec B608
                dup_ids,
            )
            conn.commit()
            return int(cur.rowcount or 0)
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("Redundant episodic pruning failed: %s", type(exc).__name__)
        return 0


def compact_exact_duplicate_memories(db_path: Optional[str] = None) -> Dict[str, int]:
    """
    Losslessly folds exact-match duplicate rows in (agent_id, tier, content) for
    PROCEDURAL and EPISODIC tiers into the newest survivor row, summing
    occurrences / success_count / failure_count in metadata_json.
    """
    import json

    resolved = _resolve_db_path(db_path)
    folded = {"PROCEDURAL": 0, "EPISODIC": 0}
    try:
        conn = _open_sqlite(resolved, timeout=10.0)
        try:
            has_tbl = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_memory_v3'"
            ).fetchone()
            if not has_tbl:
                return folded
            cols = {r[1] for r in conn.execute("PRAGMA table_info(agent_memory_v3)").fetchall()}
            if not {"id", "agent_id", "tier", "content", "metadata_json", "created_at"}.issubset(cols):
                return folded

            for tier_name in ("PROCEDURAL", "EPISODIC"):
                dup_groups = conn.execute(
                    "SELECT agent_id, content, COUNT(*) AS cnt "
                    "FROM agent_memory_v3 WHERE tier = ? "
                    "GROUP BY agent_id, content HAVING cnt > 1",
                    (tier_name,),
                ).fetchall()
                for agent_id, content, _cnt in dup_groups:
                    rows = conn.execute(
                        "SELECT id, metadata_json, confidence, created_at "
                        "FROM agent_memory_v3 WHERE agent_id IS ? AND tier = ? AND content IS ? "
                        "ORDER BY created_at DESC, rowid DESC",
                        (agent_id, tier_name, content),
                    ).fetchall()
                    if len(rows) <= 1:
                        continue
                    keep_id, keep_meta_raw, keep_conf, _keep_ts = rows[0]
                    try:
                        merged_meta = json.loads(keep_meta_raw or "{}")
                    except Exception:
                        merged_meta = {}
                    if not isinstance(merged_meta, dict):
                        merged_meta = {}

                    tot_succ = 0
                    tot_fail = 0
                    tot_occ = 0
                    max_conf = float(keep_conf or 0.0)
                    for _rid, m_raw, r_conf, _rts in rows:
                        max_conf = max(max_conf, float(r_conf or 0.0))
                        m_dict = {}
                        if m_raw:
                            try:
                                parsed = json.loads(m_raw)
                                if isinstance(parsed, dict):
                                    m_dict = parsed
                            except Exception:
                                pass
                        sc = int(m_dict.get("success_count", 0) or 0)
                        fc = int(m_dict.get("failure_count", 0) or 0)
                        occ = int(m_dict.get("occurrences", 0) or (sc + fc) or 1)
                        tot_succ += sc
                        tot_fail += fc
                        tot_occ += max(1, occ)

                    if tier_name == "PROCEDURAL" or tot_succ or tot_fail:
                        merged_meta["success_count"] = tot_succ
                        merged_meta["failure_count"] = tot_fail
                    merged_meta["occurrences"] = tot_occ

                    conn.execute(
                        "UPDATE agent_memory_v3 SET metadata_json = ?, confidence = ? WHERE id = ?",
                        (json.dumps(merged_meta), max_conf, keep_id),
                    )
                    del_ids = [r[0] for r in rows[1:]]
                    for i in range(0, len(del_ids), 500):
                        chunk = del_ids[i : i + 500]
                        placeholders = ",".join("?" for _ in chunk)
                        cur = conn.execute(
                            f"DELETE FROM agent_memory_v3 WHERE id IN ({placeholders}) AND tier = ?",  # nosec B608
                            chunk + [tier_name],
                        )
                        folded[tier_name] += int(cur.rowcount or 0)
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("Exact duplicate memory compaction failed: %s", type(exc).__name__)
    return folded


def prune_telemetry_tables(
    db_path: Optional[str] = None,
    max_runway_rows: int = 50000,
    max_radar_rows: int = 10000,
    batch_size: int = 20000,
) -> Dict[str, int]:
    """Bounded retention pruning for append-heavy telemetry tables (preserves hash-chained audit_logs)."""
    resolved = _resolve_db_path(db_path)
    deleted: Dict[str, int] = {
        "expired_memory": 0,
        "redundant_episodic_memory": 0,
        "runway_snapshots": 0,
        "radar_sweeps": 0,
    }
    try:
        conn = _open_sqlite(resolved, timeout=10.0)
        try:
            tables = {
                r[0]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "agent_memory_v3" in tables:
                cur = conn.execute(
                    "DELETE FROM agent_memory_v3 WHERE expires_at IS NOT NULL AND expires_at <= ?",
                    (time.time(),),
                )
                deleted["expired_memory"] = int(cur.rowcount or 0)

            for tbl, max_rows in (("runway_snapshots", max_runway_rows), ("radar_sweeps", max_radar_rows)):
                if tbl not in tables:
                    continue
                cnt = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])  # nosec B608
                if cnt > max_rows:
                    to_del = min(cnt - max_rows, batch_size)
                    cur = conn.execute(
                        f"DELETE FROM {tbl} WHERE rowid IN (SELECT rowid FROM {tbl} ORDER BY rowid ASC LIMIT ?)",  # nosec B608
                        (to_del,),
                    )
                    deleted[tbl] = int(cur.rowcount or 0)
            conn.commit()
        finally:
            conn.close()
        deleted["redundant_episodic_memory"] = prune_redundant_episodic_memories(resolved)
    except Exception as exc:
        logger.warning("Telemetry retention pruning failed: %s", type(exc).__name__)
    return deleted


def run_full_maintenance(db_path: Optional[str] = None) -> Dict[str, Any]:
    """Comprehensive scheduled maintenance sweep."""
    resolved = _resolve_db_path(db_path)
    chk = run_passive_checkpoint(resolved)
    integrity = check_db_integrity(resolved)
    pruned = prune_telemetry_tables(resolved)

    summary = {
        "checkpoint": chk,
        "integrity_ok": integrity,
        "pruned": pruned,
        "timestamp": time.time(),
    }

    try:
        from database import log_audit
        log_audit(
            log_type="DB_MAINTENANCE_PASSIVE_CHECKPOINT",
            level="INFO" if chk.get("success") and integrity else "WARNING",
            message=f"DB Maintenance finished in {chk.get('duration_ms')}ms. Integrity: {'OK' if integrity else 'FAIL'}",
            details=summary,
        )
    except Exception:
        pass

    return summary

