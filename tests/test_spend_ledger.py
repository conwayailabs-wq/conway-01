"""
tests/test_spend_ledger.py
==========================
Automaton alignment, Fase A — unified spend tracker.

  - record_spend appends; rejects non-positive amounts.
  - spend_since/total_since/spend_by_category aggregate correctly.
  - Fail-closed paths never raise.
"""
from __future__ import annotations

import pytest

from database import get_db, init_db
from economic_core.spend import (
    CATEGORY_INFERENCE,
    CATEGORY_ONCHAIN_FEE,
    CATEGORY_TOOL,
    ensure_spend_schema,
    record_spend,
    recent_spends,
    spend_by_category,
    spend_since,
    total_since,
)


def _fresh():
    init_db()
    with get_db() as conn:
        ensure_spend_schema(conn.cursor())
        conn.execute("DELETE FROM unified_spend_ledger")
        conn.commit()


def test_record_and_aggregate():
    _fresh()
    e1 = record_spend(CATEGORY_INFERENCE, 0.01, task_id="t1")
    e2 = record_spend(CATEGORY_TOOL, 0.02, task_id="t1")
    e3 = record_spend(CATEGORY_INFERENCE, 0.03, task_id="t2")
    assert e1.recorded and e2.recorded and e3.recorded
    assert spend_since(CATEGORY_INFERENCE, 3600) == pytest.approx(0.04)
    assert spend_since(CATEGORY_TOOL, 3600) == pytest.approx(0.02)
    assert spend_since(CATEGORY_ONCHAIN_FEE, 3600) == pytest.approx(0.0)
    assert total_since(3600) == pytest.approx(0.06)
    by_cat = spend_by_category(3600)
    assert by_cat[CATEGORY_INFERENCE] == pytest.approx(0.04)
    assert by_cat[CATEGORY_TOOL] == pytest.approx(0.02)
    recent = recent_spends(limit=10)
    assert len(recent) == 3


def test_rejects_non_positive():
    _fresh()
    with pytest.raises(ValueError):
        record_spend(CATEGORY_TOOL, 0.0)
    with pytest.raises(ValueError):
        record_spend(CATEGORY_TOOL, -1.0)
    with pytest.raises(ValueError):
        record_spend("", 1.0)


def test_cognitive_cost_mirror():
    """record_cognitive_cost mirrors into the unified ledger (same txn)."""
    _fresh()
    from economic_core.cognitive_cost import (
        ensure_cognitive_cost_schema,
        record_cognitive_cost,
    )

    with get_db() as conn:
        ensure_cognitive_cost_schema(conn.cursor())
        conn.commit()
    record_cognitive_cost(
        0.05, "openai", "gpt-4o-mini", {}, task_id="mirror-t1",
        operation_id="op1",
    )
    assert spend_since(CATEGORY_INFERENCE, 3600) == pytest.approx(0.05)
