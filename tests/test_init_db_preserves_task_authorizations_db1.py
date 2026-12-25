"""DB-1 (audit 2026-10-13): init_db() ran `DROP TABLE task_authorizations` on
every start. A restart wiped AUTHORIZED rows while
treasury_allocations.committed_funds_bu kept the locked amount, and
release_task_budget (which reads the row) could never free it. init_db must be
idempotent for authorization rows, and a legacy-shaped table must be rebuilt
without losing data. Hermetic: each test uses its own temp DB file."""
import sqlite3
import time
import uuid

import pytest

import database


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    path = str(tmp_path / "db1_task_auth.db")
    monkeypatch.setenv("CONWAY_DB_PATH", path)
    return path


def _seed_authorized(path):
    tid = "db1_" + uuid.uuid4().hex
    with sqlite3.connect(path) as c:
        c.execute(
            "INSERT INTO task_authorizations (authorization_id, auth_id, task_id,"
            " policy_id_used, status, authorization_status, budget_locked_bu,"
            " execution_budget_base_units, created_at, authorized_at)"
            " VALUES (?, ?, ?, 'p', 'AUTHORIZED', 'AUTHORIZED', 10000000,"
            " 10000000, ?, ?)",
            ("a_" + tid, "a_" + tid, tid, time.time(), time.time()),
        )
    return tid


def _rows(path):
    with sqlite3.connect(path) as c:
        return c.execute(
            "SELECT task_id, status, budget_locked_bu FROM task_authorizations"
        ).fetchall()


def test_init_db_twice_keeps_authorized_rows(fresh_db):
    database.init_db()
    tid = _seed_authorized(fresh_db)
    database.init_db()  # simulated restart
    assert _rows(fresh_db) == [(tid, "AUTHORIZED", 10000000)]


def test_fresh_db_has_unified_schema(fresh_db):
    database.init_db()
    with sqlite3.connect(fresh_db) as c:
        info = {r[1]: r for r in c.execute("PRAGMA table_info(task_authorizations)")}
    assert info["authorization_id"][5] == 1  # primary key
    assert info["policy_id_used"][3] == 0  # legacy NOT NULL gone
    assert info["created_at"][3] == 0


def test_legacy_shaped_table_is_rebuilt_without_data_loss(fresh_db):
    with sqlite3.connect(fresh_db) as c:
        c.execute(
            "CREATE TABLE task_authorizations (auth_id TEXT PRIMARY KEY,"
            " task_id TEXT NOT NULL, policy_id_used TEXT NOT NULL,"
            " status TEXT NOT NULL, budget_locked_bu INTEGER NOT NULL,"
            " reason TEXT, created_at REAL NOT NULL)"
        )
        c.execute(
            "INSERT INTO task_authorizations VALUES"
            " ('legacy_a', 'legacy_t', 'p', 'AUTHORIZED', 7000000, 'r', ?)",
            (time.time(),),
        )
    database.init_db()
    with sqlite3.connect(fresh_db) as c:
        row = c.execute(
            "SELECT authorization_id, auth_id, task_id, status, budget_locked_bu"
            " FROM task_authorizations"
        ).fetchone()
        pk = {r[1]: r[5] for r in c.execute("PRAGMA table_info(task_authorizations)")}
    assert row == ("legacy_a", "legacy_a", "legacy_t", "AUTHORIZED", 7000000)
    assert pk["authorization_id"] == 1
