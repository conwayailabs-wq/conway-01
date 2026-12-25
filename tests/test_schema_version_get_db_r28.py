"""Matrix row 28 follow-up (2026-10-13): the "DB newer than code" refusal must
not depend on init_db running first. Processes that never call init_db (API
workers, autonomous_runner) still run `ensure_*_schema` ALTER/CREATE through
get_db(), so get_db() itself refuses a newer SQLite database. Hermetic: each
test uses its own temp DB file."""
import sqlite3
import time

import pytest

import database
from agent_core import task_engine


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = str(tmp_path / "r28_get_db.db")
    monkeypatch.setenv("CONWAY_DB_PATH", path)
    return path


def _mark_newer(path):
    with sqlite3.connect(path) as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version INTEGER PRIMARY KEY, applied_at REAL NOT NULL, note TEXT)"
        )
        c.execute(
            "INSERT INTO schema_migrations VALUES (?, ?, 'newer code')",
            (database.SCHEMA_VERSION + 1, time.time()),
        )


def _tables(path):
    with sqlite3.connect(path) as c:
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_get_db_refuses_db_newer_than_code(fresh_db):
    _mark_newer(fresh_db)
    with pytest.raises(RuntimeError, match="newer than this code"):
        database.get_db()


def test_ensure_schema_without_init_db_does_not_touch_newer_db(fresh_db):
    _mark_newer(fresh_db)
    before = _tables(fresh_db)
    with pytest.raises(RuntimeError, match="newer than this code"):
        task_engine.ensure_task_schema()
    assert _tables(fresh_db) == before


def test_get_db_accepts_fresh_and_current_db(fresh_db):
    with database.get_db() as conn:  # no schema_migrations table yet
        conn.execute("SELECT 1")
    database.init_db()
    with database.get_db() as conn:
        conn.execute("SELECT 1")
    task_engine.ensure_task_schema()


def test_db_marked_newer_after_first_open_is_still_refused(fresh_db):
    database.init_db()
    with database.get_db() as conn:
        conn.execute("SELECT 1")
    _mark_newer(fresh_db)
    with pytest.raises(RuntimeError, match="newer than this code"):
        database.get_db()
