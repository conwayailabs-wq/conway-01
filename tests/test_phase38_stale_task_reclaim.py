"""Phase 38 — stale RUNNING task reclaim (crash/restart safety net)."""
import json
import time

from agent_core import task_engine as te


def _reset(monkeypatch, tmp_path):
    db = tmp_path / "tasks.db"
    monkeypatch.setattr(te, "get_db", None, raising=False)
    import database
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    # rewire task_engine's get_db to the patched database.get_db
    monkeypatch.setattr(te, "get_db", database.get_db)


def test_stale_running_task_is_reclaimed(monkeypatch, tmp_path):
    _reset(monkeypatch, tmp_path)
    task_id = te.enqueue_task("KNOWLEDGE_WORK", {"description": "x"})
    # Simulate a claim, then a crash before completion: backdate claimed_at
    claimed = te.claim_task()
    assert claimed["task_id"] == task_id
    import sqlite3
    conn = sqlite3.connect(tmp_path / "tasks.db")
    old = time.time() - te.STALE_RUNNING_TIMEOUT_SEC - 60
    conn.execute("UPDATE agent_tasks_v2 SET claimed_at = ? WHERE task_id = ?", (old, task_id))
    conn.commit()
    conn.close()

    # Next claim must reclaim the stale RUNNING task and hand it back
    reclaimed = te.claim_task()
    assert reclaimed is not None
    assert reclaimed["task_id"] == task_id
    assert reclaimed["attempts"] == 2


def test_exhausted_stale_task_fails_instead_of_spinning(monkeypatch, tmp_path):
    _reset(monkeypatch, tmp_path)
    task_id = te.enqueue_task("KNOWLEDGE_WORK", {"description": "x"}, max_attempts=1)
    claimed = te.claim_task()
    assert claimed["task_id"] == task_id
    import sqlite3
    conn = sqlite3.connect(tmp_path / "tasks.db")
    old = time.time() - te.STALE_RUNNING_TIMEOUT_SEC - 60
    conn.execute("UPDATE agent_tasks_v2 SET claimed_at = ? WHERE task_id = ?", (old, task_id))
    conn.commit()
    conn.close()

    # attempts already == max_attempts -> FAILED, queue empty afterwards
    assert te.claim_task() is None
    conn = sqlite3.connect(tmp_path / "tasks.db")
    row = conn.execute("SELECT status, error FROM agent_tasks_v2 WHERE task_id = ?", (task_id,)).fetchone()
    conn.close()
    assert row[0] == "FAILED"
    assert "stale" in (row[1] or "")


def test_fresh_running_task_is_not_reclaimed(monkeypatch, tmp_path):
    _reset(monkeypatch, tmp_path)
    task_id = te.enqueue_task("KNOWLEDGE_WORK", {"description": "x"})
    te.claim_task()
    # claim again: nothing QUEUED and the fresh RUNNING task must NOT be touched
    assert te.claim_task() is None
    import sqlite3
    conn = sqlite3.connect(tmp_path / "tasks.db")
    row = conn.execute("SELECT status, attempts FROM agent_tasks_v2 WHERE task_id = ?", (task_id,)).fetchone()
    conn.close()
    assert row == ("RUNNING", 1)
