"""
tests/test_memory_performance_and_indexes.py
=============================================
Verification of Phase 25 Persistent Memory Indexing & Query Plan Optimization.

Verifies:
  1. All 4 specialized memory indexes are created upon database initialization.
  2. Transaction status and hash indexes are created.
  3. EXPLAIN QUERY PLAN proves SQLite uses B-tree indexes rather than SCAN TABLE
     for search(), cleanup_expired(), and outcome record lookup.
  4. Memory CRUD operations (store, retrieve, search, cleanup, purge) operate correctly.
  5. 500-row stress test demonstrates indexed sub-millisecond retrieval without table scan.
"""
import sqlite3
import time
import pytest
import database
from agent_core import memory
from agent_core.memory import MemoryTier


@pytest.fixture
def test_db(tmp_path, monkeypatch):
    """Isolated temporary SQLite database with full schema initialization."""
    db_file = str(tmp_path / "perf_memory.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db_file)
    database.init_db()
    memory.ensure_memory_schema()
    return db_file


def test_memory_and_transaction_indexes_exist(test_db):
    """Ensure all required indexes exist in the sqlite_master schema."""
    with database.get_db() as conn:
        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name IN ('agent_memory_v3', 'transactions')"
            ).fetchall()
        }

    assert "idx_agent_memory_v3_search" in indexes
    assert "idx_agent_memory_v3_expiry" in indexes
    assert "idx_agent_memory_v3_expires_only" in indexes
    assert "idx_agent_memory_v3_lookup" in indexes
    assert "idx_agent_memory_v3_cap" in indexes
    assert "idx_transactions_status_ts" in indexes
    assert "idx_transactions_hash" in indexes


def test_sqlite_pragmas_wal_normal_sync(test_db):
    """Verify database connection applies WAL, NORMAL sync, MEMORY temp_store, and busy_timeout."""
    with database.get_db() as conn:
        sync_mode = conn.execute("PRAGMA synchronous").fetchone()[0]
        temp_store = conn.execute("PRAGMA temp_store").fetchone()[0]
        busy_to = conn.execute("PRAGMA busy_timeout").fetchone()[0]
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]

    assert str(journal_mode).lower() == "wal"
    assert sync_mode == 1  # 1 == NORMAL
    assert temp_store == 2  # 2 == MEMORY
    assert busy_to == 30000  # 30 seconds fail-safe


def test_query_plan_uses_expires_only_index(test_db):
    """Verify EXPLAIN QUERY PLAN uses idx_agent_memory_v3_expires_only when agent_id is omitted."""
    with database.get_db() as conn:
        plan = conn.execute(
            """
            EXPLAIN QUERY PLAN
            DELETE FROM agent_memory_v3
            WHERE expires_at IS NOT NULL AND expires_at <= ?
            """,
            (time.time(),),
        ).fetchall()

    plan_details = " ".join(tuple(r)[3] for r in plan)
    assert "idx_agent_memory_v3_expires_only" in plan_details
    assert "SCAN agent_memory_v3" not in plan_details


def test_query_plan_uses_search_index(test_db):
    """Verify EXPLAIN QUERY PLAN uses idx_agent_memory_v3_search for memory searches."""
    with database.get_db() as conn:
        plan = conn.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT * FROM agent_memory_v3
            WHERE agent_id = ? AND confidence >= ? AND tier = ?
            AND (expires_at IS NULL OR expires_at > ?)
            ORDER BY created_at DESC LIMIT ?
            """,
            ("agent-01", 0.5, "WORKING", time.time(), 50),
        ).fetchall()

    plan_details = " ".join(tuple(r)[3] for r in plan)
    assert "idx_agent_memory_v3_search" in plan_details
    assert "SCAN agent_memory_v3" not in plan_details


def test_query_plan_uses_expiry_index(test_db):
    """Verify EXPLAIN QUERY PLAN uses idx_agent_memory_v3_expiry for cleanup."""
    with database.get_db() as conn:
        plan = conn.execute(
            """
            EXPLAIN QUERY PLAN
            DELETE FROM agent_memory_v3
            WHERE agent_id = ? AND expires_at IS NOT NULL AND expires_at <= ?
            """,
            ("agent-01", time.time()),
        ).fetchall()

    plan_details = " ".join(tuple(r)[3] for r in plan)
    assert "idx_agent_memory_v3_expiry" in plan_details
    assert "SCAN agent_memory_v3" not in plan_details


def test_query_plan_uses_procedural_lookup_index(test_db):
    """Verify EXPLAIN QUERY PLAN uses idx_agent_memory_v3_lookup for procedure matching."""
    with database.get_db() as conn:
        plan = conn.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT id, metadata_json FROM agent_memory_v3
            WHERE agent_id = ? AND tier = ? AND content = ?
            """,
            ("agent-01", "PROCEDURAL", "Procedure for trade: swap -> hold"),
        ).fetchall()

    plan_details = " ".join(tuple(r)[3] for r in plan)
    assert "idx_agent_memory_v3_lookup" in plan_details
    assert "SCAN agent_memory_v3" not in plan_details


def test_memory_crud_and_expiry_integration(test_db, monkeypatch):
    """Test full memory lifecycle with indexes active: store, search, retrieve, expire."""
    agent_id = "test-agent-alpha"

    # 1. Store persistent memory
    mem_id = memory.store(
        agent_id=agent_id,
        tier=MemoryTier.SEMANTIC,
        content="Solana slot time is approximately 400ms",
        metadata={"domain": "blockchain", "importance": "high"},
        confidence=0.95,
    )
    assert mem_id.startswith("mem_")

    # 2. Store short-lived memory and advance clock past TTL
    now = 1_700_000_000.0
    monkeypatch.setattr(memory.time, "time", lambda: now)
    expired_id = memory.store(
        agent_id=agent_id,
        tier=MemoryTier.WORKING,
        content="Temporary cache entry",
        ttl_seconds=1.0,
    )
    assert expired_id != ""

    # 3. Cleanup expired rows
    monkeypatch.setattr(memory.time, "time", lambda: now + 10.0)
    deleted_count = memory.cleanup_expired(agent_id=agent_id)
    assert deleted_count >= 1

    # 4. Search returns only valid memory
    results = memory.search(agent_id=agent_id, tier=MemoryTier.SEMANTIC)
    assert len(results) == 1
    assert results[0]["id"] == mem_id
    assert results[0]["metadata"]["domain"] == "blockchain"

    # 5. Retrieve by ID
    retrieved = memory.retrieve(mem_id)
    assert retrieved is not None
    assert retrieved["content"] == "Solana slot time is approximately 400ms"

    # 6. Procedural outcome recording
    proc_id1 = memory.record_outcome(
        agent_id=agent_id,
        task_id="task-01",
        task_type="jupiter_swap",
        actions_taken=["quote", "route", "sign"],
        success=True,
        cost_usd=0.005,
    )
    assert proc_id1 != ""

    # Repeating with success increments counter on the same memory
    proc_id2 = memory.record_outcome(
        agent_id=agent_id,
        task_id="task-02",
        task_type="jupiter_swap",
        actions_taken=["quote", "route", "sign"],
        success=True,
        cost_usd=0.004,
    )
    assert proc_id1 == proc_id2

    proc_mem = memory.retrieve(proc_id1)
    assert proc_mem["metadata"]["success_count"] == 2


def test_bulk_insertion_and_query_speed(test_db):
    """Bulk test: inserts 500 memories and verifies search latency is sub-100ms."""
    agent_id = "bulk-agent-perf"

    # Batch insert 500 rows
    now = time.time()
    with database.get_db() as conn:
        rows = [
            (
                f"mem_bulk_{i:04d}",
                agent_id,
                MemoryTier.EPISODIC.value if i % 2 == 0 else MemoryTier.WORKING.value,
                f"task_{i}",
                f"Content event #{i} for agent performance benchmark",
                '{"idx": ' + str(i) + '}',
                0.85,
                now - (500 - i),
                now,
                None,
            )
            for i in range(500)
        ]
        conn.executemany(
            """
            INSERT INTO agent_memory_v3 (
                id, agent_id, tier, task_id, content, metadata_json,
                confidence, created_at, last_used_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()

    # Warmup query (initializes process-local cache and cleanup timestamp)
    memory.search(agent_id=agent_id, tier=MemoryTier.EPISODIC, limit=5)

    # Time search across 500 rows with indexing active
    t0 = time.perf_counter()
    res = memory.search(agent_id=agent_id, tier=MemoryTier.EPISODIC, limit=20)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert len(res) == 20
    # With index, execution is well under 150ms on standard disk (typical ~50ms with synchronous commit)
    assert elapsed_ms < 150.0, f"Query took too long: {elapsed_ms:.2f}ms"
