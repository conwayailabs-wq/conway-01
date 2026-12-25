"""Regression tests for procedural skill hygiene and zero-burn runway health state."""

from __future__ import annotations

import hashlib
import json
import time

from agent_core.cognitive.consolidator import (
    CognitiveConsolidator,
    _is_promotable_procedural_memory,
)
from database import get_db, init_db
from economic_core.persistence import _ensure_schema as ensure_runway_schema
from economic_core.runway import (
    FinancialHealthState,
    RunwayStatus,
    generate_financial_snapshot,
)


def test_is_promotable_procedural_memory_rejects_failures():
    assert _is_promotable_procedural_memory("task_type:INCOME_TASK outcome:BUDGET_EXHAUSTED", None, 10) == (False, 0)
    assert _is_promotable_procedural_memory("task_type:KNOWLEDGE_WORK outcome:CIRCUIT_BREAKER", None, 10) == (False, 0)
    assert _is_promotable_procedural_memory("task_type:KNOWLEDGE_WORK last_action:none", None, 10) == (False, 0)
    assert _is_promotable_procedural_memory(
        "task_type:INCOME_TASK last_action:deliver outcome:COMPLETED",
        {"success_count": 2, "failure_count": 2, "occurrences": 4},
        4,
    ) == (False, 0)
    assert _is_promotable_procedural_memory(
        "task_type:INCOME_TASK last_action:deliver outcome:COMPLETED",
        {"success_count": 4, "failure_count": 1, "occurrences": 5},
        1,
    ) == (True, 5)


def test_consolidator_blocks_failed_patterns_and_stays_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "test_hygiene.db"))
    init_db()

    now = time.time()
    good_content = "task_type:INCOME_TASK last_action:deliver_report outcome:COMPLETED"
    patterns = [
        ("task_type:INCOME_TASK last_action:none outcome:BUDGET_EXHAUSTED", 5),
        ("task_type:KNOWLEDGE_WORK last_action:none outcome:CIRCUIT_BREAKER", 5),
        ("task_type:KNOWLEDGE_WORK last_action:none outcome:UNKNOWN", 5),
        (good_content, 4),
    ]

    with get_db() as conn:
        idx = 0
        for content, count in patterns:
            for _ in range(count):
                idx += 1
                conn.execute(
                    "INSERT INTO agent_memory_v3 (id, agent_id, tier, task_id, content, confidence, created_at, last_used_at, metadata_json) "
                    "VALUES (?, 'conway-01', 'PROCEDURAL', ?, ?, 0.9, ?, ?, ?)",
                    (f"mem_hyg_{idx}", f"task_{idx}", content, now, now, json.dumps({"occurrences": count})),
                )
        conn.commit()

    consolidator = CognitiveConsolidator()
    rep1 = consolidator.run_consolidation_cycle()
    rep2 = consolidator.run_consolidation_cycle()

    assert rep1.procedural_skills_updated == 1
    assert rep2.procedural_skills_updated == 1

    with get_db() as conn:
        rows = conn.execute("SELECT name, description FROM learned_skills").fetchall()

    expected_digest = hashlib.sha256(good_content[:120].encode("utf-8")).hexdigest()[:6]
    assert len(rows) == 1
    assert rows[0]["name"] == f"skill_proc_autonomous_ops_{expected_digest}"
    assert "deliver_report" in rows[0]["description"]


def test_zero_burn_runway_reports_unknown_health_never_healthy(tmp_path, monkeypatch):
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "test_runway_zero_burn.db"))
    init_db()
    ensure_runway_schema()

    now = time.time()
    with get_db() as conn:
        conn.execute("DELETE FROM treasury_allocations")
        conn.execute(
            """
            INSERT INTO treasury_allocations (
                id, total_balance_bu, virtual_seed_bu, on_chain_reconciled_bu,
                unallocated_onchain_funds_bu, operating_reserve_bu,
                profit_retained_bu, operating_budget_bu, committed_funds_bu, updated_at
            ) VALUES ('default_treasury', 1000000000, 0, 1000000000, 0, 0, 0, 0, 0, ?)
            """,
            (now,),
        )
        conn.execute(
            "INSERT INTO tasks (id, title, status, planning_cost_usd, completed_at) VALUES ('t_old_31d', 'Old', 'COMPLETED', 0.0, ?)",
            (now - (31 * 86400),),
        )
        conn.commit()

    snap = generate_financial_snapshot()
    assert snap.runway_status == RunwayStatus.NO_MEASURED_BURN
    assert snap.runway_days_measured == 0.0
    assert snap.financial_health == FinancialHealthState.UNKNOWN

