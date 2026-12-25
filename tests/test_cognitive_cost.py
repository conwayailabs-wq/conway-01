"""
tests/test_cognitive_cost.py
============================
Phase 13C acceptance tests for the cognitive cost ledger.

ALL tests run against a temporary SQLite database (CONWAY_DB_PATH is
set by conftest.py to a mkstemp path before any project module is
imported).  The production ``conway_agent.db`` is NEVER touched.

Test matrix:
  TC-01  Valid cost is recorded and returned correctly.
  TC-02  cost appears in the cognitive_cost_ledger table.
  TC-03  Agent usdc_balance decreases by exactly the cost amount.
  TC-04  Amount <= 0 raises ValueError — no DB row created.
  TC-05  Empty task_id raises ValueError.
  TC-06  Empty provider raises ValueError.
  TC-07  Empty model raises ValueError.
  TC-08  REALIZED_REVENUE history is not altered by cost recording.
  TC-09  Repeated call with same operation_id returns idempotent=True.
  TC-10  Idempotent call does NOT create a duplicate DB row.
  TC-11  Agent balance never goes below 0.0.
  TC-12  Multiple sequential costs accumulate correctly.
  TC-13  Concurrent (thread-safe) inserts remain consistent (WAL mode).
  TC-14  No Solana signing or on-chain broadcast occurs.
  TC-15  get_total_cognitive_cost sums correctly.
  TC-16  get_cognitive_cost_summary returns expected shape.
  TC-17  get_cognitive_costs_for_task returns all entries for a task.
"""
from __future__ import annotations

import threading
import time
import uuid
from typing import List

import pytest

# ── project imports (DB path already redirected by conftest.py) ────────────
from database import get_db, init_db
from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from economy import init_economy_schema
from economic_core.cognitive_cost import (
    CognitiveCostEntry,
    ensure_cognitive_cost_schema,
    get_cognitive_cost_summary,
    get_cognitive_costs_for_task,
    get_total_cognitive_cost,
    record_cognitive_cost,
)


# ── helpers ────────────────────────────────────────────────────────────────

def _fresh_db(starting_balance: float = 10.0) -> None:
    """Re-initialise all schemas and reset the agent's balance."""
    init_db()
    init_economy_schema()
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_cognitive_cost_schema(cursor)
        cursor.execute("DELETE FROM cognitive_cost_ledger")
        # Wipe ledger entries so tests are independent.
        cursor.execute("DELETE FROM economy_ledger")
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {
        "usdc_balance": starting_balance,
        "total_spent": 0.0,
        "bucket_operational": 0.0,
    })


def _row_count() -> int:
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) AS n FROM cognitive_cost_ledger")
        return cursor.fetchone()["n"]


def _realized_revenue_count() -> int:
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) AS n FROM realized_revenues")
        return cursor.fetchone()["n"]


def _unique_task() -> str:
    return f"task_{uuid.uuid4().hex[:8]}"


# ── TC-01 ──────────────────────────────────────────────────────────────────

def test_tc01_valid_cost_recorded():
    """TC-01: Valid cost is recorded and the entry has the expected fields."""
    _fresh_db()
    task_id = _unique_task()
    entry = record_cognitive_cost(
        amount=0.000500,
        provider="openai",
        model="gpt-4o",
        usage_metadata={"prompt_tokens": 100, "completion_tokens": 50},
        task_id=task_id,
        operation_id="op_tc01",
        note="TC-01 test",
    )
    assert isinstance(entry, CognitiveCostEntry)
    assert entry.task_id == task_id
    assert entry.provider == "openai"
    assert entry.model == "gpt-4o"
    assert entry.amount == pytest.approx(0.000500, rel=1e-6)
    assert entry.idempotent is False
    assert entry.id.startswith("cogcost_")


# ── TC-02 ──────────────────────────────────────────────────────────────────

def test_tc02_row_appears_in_db():
    """TC-02: A row with matching data exists in cognitive_cost_ledger."""
    _fresh_db()
    task_id = _unique_task()
    entry = record_cognitive_cost(
        amount=0.001,
        provider="anthropic",
        model="claude-3-5-sonnet",
        usage_metadata={},
        task_id=task_id,
        operation_id="op_tc02",
    )
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM cognitive_cost_ledger WHERE id = ?", (entry.id,)
        )
        row = cursor.fetchone()
    assert row is not None
    assert row["task_id"] == task_id
    assert row["provider"] == "anthropic"
    assert float(row["amount"]) == pytest.approx(0.001, rel=1e-6)


# ── TC-03 ──────────────────────────────────────────────────────────────────

def test_tc03_balance_decreases():
    """TC-03: Agent usdc_balance decreases by exactly the cost amount."""
    _fresh_db(starting_balance=5.0)
    before = float(get_agent(DEFAULT_AGENT_ID)["usdc_balance"])
    cost = 0.1234
    record_cognitive_cost(
        amount=cost,
        provider="openai",
        model="gpt-4o-mini",
        usage_metadata={},
        task_id=_unique_task(),
        operation_id="op_tc03",
    )
    after = float(get_agent(DEFAULT_AGENT_ID)["usdc_balance"])
    assert after == pytest.approx(before - cost, rel=1e-5)


# ── TC-04 ──────────────────────────────────────────────────────────────────

def test_tc04_invalid_amount_raises():
    """TC-04: amount <= 0 raises ValueError, no row is written."""
    _fresh_db()
    before = _row_count()
    with pytest.raises(ValueError, match="positive"):
        record_cognitive_cost(
            amount=0.0,
            provider="openai",
            model="gpt-4o",
            usage_metadata={},
            task_id=_unique_task(),
        )
    assert _row_count() == before

    with pytest.raises(ValueError):
        record_cognitive_cost(
            amount=-5.0,
            provider="openai",
            model="gpt-4o",
            usage_metadata={},
            task_id=_unique_task(),
        )
    assert _row_count() == before


# ── TC-05 ──────────────────────────────────────────────────────────────────

def test_tc05_empty_task_id_raises():
    """TC-05: Empty task_id raises ValueError."""
    _fresh_db()
    with pytest.raises(ValueError, match="task_id"):
        record_cognitive_cost(
            amount=0.01,
            provider="openai",
            model="gpt-4o",
            usage_metadata={},
            task_id="",
        )


# ── TC-06 ──────────────────────────────────────────────────────────────────

def test_tc06_empty_provider_raises():
    """TC-06: Empty provider raises ValueError."""
    _fresh_db()
    with pytest.raises(ValueError, match="provider"):
        record_cognitive_cost(
            amount=0.01,
            provider="",
            model="gpt-4o",
            usage_metadata={},
            task_id=_unique_task(),
        )


# ── TC-07 ──────────────────────────────────────────────────────────────────

def test_tc07_empty_model_raises():
    """TC-07: Empty model raises ValueError."""
    _fresh_db()
    with pytest.raises(ValueError, match="model"):
        record_cognitive_cost(
            amount=0.01,
            provider="openai",
            model="",
            usage_metadata={},
            task_id=_unique_task(),
        )


# ── TC-08 ──────────────────────────────────────────────────────────────────

def test_tc08_realized_revenue_untouched():
    """TC-08: recording cognitive costs does NOT alter realized_revenues."""
    _fresh_db()
    before = _realized_revenue_count()
    record_cognitive_cost(
        amount=0.0042,
        provider="openai",
        model="gpt-4o",
        usage_metadata={},
        task_id=_unique_task(),
        operation_id="op_tc08",
    )
    after = _realized_revenue_count()
    assert after == before, "realized_revenues must not be modified by cognitive cost recording."


# ── TC-09 ──────────────────────────────────────────────────────────────────

def test_tc09_idempotent_returns_existing():
    """TC-09: Second call with same operation_id returns idempotent=True."""
    _fresh_db()
    task_id = _unique_task()
    op_id = "op_tc09_unique"
    first = record_cognitive_cost(
        amount=0.005,
        provider="openai",
        model="gpt-4o",
        usage_metadata={},
        task_id=task_id,
        operation_id=op_id,
    )
    assert first.idempotent is False

    second = record_cognitive_cost(
        amount=0.005,
        provider="openai",
        model="gpt-4o",
        usage_metadata={},
        task_id=task_id,
        operation_id=op_id,
    )
    assert second.idempotent is True
    assert second.id == first.id


# ── TC-10 ──────────────────────────────────────────────────────────────────

def test_tc10_idempotent_no_duplicate_row():
    """TC-10: Idempotent call must not insert a second row."""
    _fresh_db()
    task_id = _unique_task()
    op_id = "op_tc10_unique"
    record_cognitive_cost(
        amount=0.003,
        provider="openai",
        model="gpt-4o",
        usage_metadata={},
        task_id=task_id,
        operation_id=op_id,
    )
    before = _row_count()
    record_cognitive_cost(
        amount=0.003,
        provider="openai",
        model="gpt-4o",
        usage_metadata={},
        task_id=task_id,
        operation_id=op_id,
    )
    assert _row_count() == before


# ── TC-11 ──────────────────────────────────────────────────────────────────

def test_tc11_balance_floor_zero():
    """TC-11: Agent balance never goes below 0.0 even if cost > balance."""
    _fresh_db(starting_balance=0.001)
    record_cognitive_cost(
        amount=1.0,  # far exceeds balance
        provider="openai",
        model="gpt-4o",
        usage_metadata={},
        task_id=_unique_task(),
        operation_id="op_tc11",
    )
    balance_after = float(get_agent(DEFAULT_AGENT_ID)["usdc_balance"])
    assert balance_after == pytest.approx(0.0, abs=1e-9)


# ── TC-12 ──────────────────────────────────────────────────────────────────

def test_tc12_multiple_costs_accumulate():
    """TC-12: Three sequential costs accumulate in total_spent correctly."""
    _fresh_db(starting_balance=10.0)
    task_id = _unique_task()
    costs = [0.01, 0.02, 0.005]
    for i, c in enumerate(costs):
        record_cognitive_cost(
            amount=c,
            provider="openai",
            model="gpt-4o",
            usage_metadata={},
            task_id=task_id,
            operation_id=f"op_tc12_{i}",
        )
    state = get_agent(DEFAULT_AGENT_ID)
    expected_spent = sum(costs)
    assert float(state["total_spent"]) == pytest.approx(expected_spent, rel=1e-5)
    assert float(state["usdc_balance"]) == pytest.approx(10.0 - expected_spent, rel=1e-5)


# ── TC-13 ──────────────────────────────────────────────────────────────────

def test_tc13_concurrent_inserts_consistent():
    """TC-13: Concurrent threads inserting costs remain consistent (WAL)."""
    _fresh_db(starting_balance=100.0)
    errors: List[Exception] = []
    n_threads = 10
    cost_per_thread = 0.1

    def _insert(thread_id: int) -> None:
        try:
            record_cognitive_cost(
                amount=cost_per_thread,
                provider="openai",
                model="gpt-4o",
                usage_metadata={"thread": thread_id},
                task_id=f"task_conc_{thread_id}",
                operation_id=f"op_thread_{thread_id}",
            )
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_insert, args=(i,)) for i in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == [], f"Concurrent errors: {errors}"
    assert _row_count() >= n_threads  # each thread its own task_id
    state = get_agent(DEFAULT_AGENT_ID)
    expected = n_threads * cost_per_thread
    assert float(state["total_spent"]) == pytest.approx(expected, rel=1e-4)


# ── TC-14 ──────────────────────────────────────────────────────────────────

def test_tc14_no_solana_interaction(monkeypatch):
    """TC-14: No Solana signing or on-chain broadcast occurs."""
    calls: List[str] = []

    def _forbidden(*args, **kwargs):
        calls.append("FORBIDDEN")
        raise AssertionError("Solana interaction attempted during cognitive cost recording!")

    monkeypatch.setattr("chain.broadcast.confirm_transfer", _forbidden, raising=False)

    _fresh_db()
    record_cognitive_cost(
        amount=0.0001,
        provider="openai",
        model="gpt-4o",
        usage_metadata={},
        task_id=_unique_task(),
        operation_id="op_tc14",
    )
    assert calls == [], "No Solana calls should have been made."


# ── TC-15 ──────────────────────────────────────────────────────────────────

def test_tc15_total_cost_sum():
    """TC-15: get_total_cognitive_cost sums all entries correctly."""
    _fresh_db()
    amounts = [0.001, 0.002, 0.003]
    for i, a in enumerate(amounts):
        record_cognitive_cost(
            amount=a,
            provider="openai",
            model="gpt-4o",
            usage_metadata={},
            task_id=_unique_task(),
            operation_id=f"op_tc15_{i}",
        )
    total = get_total_cognitive_cost()
    assert total == pytest.approx(sum(amounts), rel=1e-6)


# ── TC-16 ──────────────────────────────────────────────────────────────────

def test_tc16_summary_shape():
    """TC-16: get_cognitive_cost_summary returns expected keys."""
    _fresh_db()
    record_cognitive_cost(
        amount=0.0007,
        provider="openai",
        model="gpt-4o",
        usage_metadata={},
        task_id=_unique_task(),
        operation_id="op_tc16",
    )
    summary = get_cognitive_cost_summary()
    assert "total_cognitive_cost_usd" in summary
    assert "last_24h_usd" in summary
    assert "entry_count" in summary
    assert summary["entry_count"] >= 1
    assert summary["total_cognitive_cost_usd"] > 0


# ── TC-17 ──────────────────────────────────────────────────────────────────

def test_tc17_get_costs_for_task():
    """TC-17: get_cognitive_costs_for_task returns only entries for that task."""
    _fresh_db()
    task_a = _unique_task()
    task_b = _unique_task()
    record_cognitive_cost(amount=0.001, provider="openai", model="gpt-4o",
                          usage_metadata={}, task_id=task_a, operation_id="op_ta_1")
    record_cognitive_cost(amount=0.002, provider="openai", model="gpt-4o",
                          usage_metadata={}, task_id=task_a, operation_id="op_ta_2")
    record_cognitive_cost(amount=0.003, provider="openai", model="gpt-4o",
                          usage_metadata={}, task_id=task_b, operation_id="op_tb_1")

    entries_a = get_cognitive_costs_for_task(task_a)
    entries_b = get_cognitive_costs_for_task(task_b)

    assert len(entries_a) == 2
    assert len(entries_b) == 1
    assert all(e.task_id == task_a for e in entries_a)
    assert entries_b[0].task_id == task_b
