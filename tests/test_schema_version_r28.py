"""Matrix row 28 (2026-10): the schema is versioned. init_db records the
code's SCHEMA_VERSION in `schema_migrations` and REFUSES to touch a database
whose recorded version is newer than the running code (a stale checkout must
never run against — and "migrate" — a DB written by newer code). Hermetic:
each test uses its own temp DB file."""
import sqlite3
import time

import pytest

import database


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = str(tmp_path / "r28.db")
    monkeypatch.setenv("CONWAY_DB_PATH", path)
    return path


def _versions(path):
    with sqlite3.connect(path) as c:
        return [r[0] for r in c.execute("SELECT version FROM schema_migrations ORDER BY version")]


def test_init_records_current_version(fresh_db):
    database.init_db()
    assert _versions(fresh_db) == [database.SCHEMA_VERSION]


def test_init_is_idempotent(fresh_db):
    database.init_db()
    database.init_db()
    assert _versions(fresh_db) == [database.SCHEMA_VERSION]


def test_init_refuses_db_newer_than_code(fresh_db):
    database.init_db()
    with sqlite3.connect(fresh_db) as c:
        c.execute("CREATE TABLE probe_untouched (x INTEGER)")
        c.execute("INSERT INTO schema_migrations (version, applied_at, note) VALUES (?, ?, ?)",
                  (database.SCHEMA_VERSION + 1, time.time(), "future"))
    with pytest.raises(RuntimeError, match="newer"):
        database.init_db()


def test_legacy_db_without_table_is_adopted(fresh_db):
    with sqlite3.connect(fresh_db) as c:  # pre-versioning DB: tables, no schema_migrations
        c.execute("CREATE TABLE agent_state (id INTEGER PRIMARY KEY AUTOINCREMENT, agent_name TEXT,"
                  " is_paused INTEGER DEFAULT 0)")
        c.execute("INSERT INTO agent_state (agent_name, is_paused) VALUES ('legacy', 1)")
    database.init_db()
    assert _versions(fresh_db) == [database.SCHEMA_VERSION]
    with sqlite3.connect(fresh_db) as c:
        assert c.execute("SELECT is_paused FROM agent_state WHERE agent_name='legacy'").fetchone()[0] == 1
