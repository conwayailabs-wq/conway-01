"""DB-2 (audit 2026-10-13): authorize_and_lock_task's daily spending limit.
(a) The SUM ran before BEGIN EXCLUSIVE, so concurrent callers all saw the
same total and overshot the cap. (b) It counted only AUTHORIZED rows, and
release_task_budget flips them to COMPLETED, so authorize+release in a loop
spent past the cap. Hermetic: each test uses its own temp DB file."""
import threading
import time
import uuid

import pytest

import database
from policy.engine import authorize_and_lock_task, release_task_budget
from policy.models import AuthorizationStatus

DAILY_LIMIT_USD = 100.0
TASK_USD = 40.0


@pytest.fixture()
def capped_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "db2_daily_cap.db"))
    database.init_db()
    with database.get_db() as c:
        c.execute("DELETE FROM economic_policies")
        c.execute("DELETE FROM treasury_allocations")
        c.execute(
            "INSERT INTO economic_policies (policy_id, autonomy_level,"
            " min_margin_percent, max_task_budget_base_units,"
            " daily_spending_limit_base_units, min_operating_reserve_base_units,"
            " updated_at) VALUES ('p', 2, 0.10, 50000000, ?, 100000000, ?)",
            (int(DAILY_LIMIT_USD * 1_000_000), time.time()),
        )
        c.execute(
            "INSERT INTO treasury_allocations (id, total_balance_bu, virtual_seed_bu,"
            " on_chain_reconciled_bu, unallocated_onchain_funds_bu, operating_reserve_bu,"
            " profit_retained_bu, operating_budget_bu, committed_funds_bu, updated_at)"
            " VALUES ('t', 5000000000, 4100000000, 0, 0, 100000000, 0, 4000000000, 0, ?)",
            (time.time(),),
        )
        c.execute("UPDATE agent_state SET status='ALIVE', is_paused=0")


def _authorize(task_id):
    return authorize_and_lock_task(task_id, None, TASK_USD, 100.0).status


def test_sequential_authorize_release_respects_daily_cap(capped_db):
    spent = 0.0
    for _ in range(6):
        tid = "seq_" + uuid.uuid4().hex
        if _authorize(tid) == AuthorizationStatus.AUTHORIZED:
            spent += TASK_USD
            release_task_budget(tid, TASK_USD, 100.0)
    assert spent <= DAILY_LIMIT_USD


@pytest.mark.parametrize("trial", range(5))
def test_concurrent_authorizations_respect_daily_cap(capped_db, trial):
    n = 8
    barrier = threading.Barrier(n)
    results = []

    def worker():
        barrier.wait()
        results.append(_authorize("par_" + uuid.uuid4().hex))

    threads = [threading.Thread(target=worker) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    authorized = sum(1 for s in results if s == AuthorizationStatus.AUTHORIZED)
    assert len(results) == n
    assert authorized * TASK_USD <= DAILY_LIMIT_USD


def test_under_cap_still_authorizes(capped_db):
    assert _authorize("ok_" + uuid.uuid4().hex) == AuthorizationStatus.AUTHORIZED
    assert _authorize("ok_" + uuid.uuid4().hex) == AuthorizationStatus.AUTHORIZED
    assert _authorize("ok_" + uuid.uuid4().hex) != AuthorizationStatus.AUTHORIZED
