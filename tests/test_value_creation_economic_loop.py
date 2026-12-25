"""
tests/test_value_creation_economic_loop.py
==========================================
Phase 13R — Controlled Value Creation & Economic Loop Test Suite

Validates the full economic loop under simulated value creation and revenue attribution:
  TASK -> WORK -> EXECUTE -> VALUE DELIVERY -> REVENUE ATTRIBUTION -> COGNITIVE COST -> PROFIT -> RUNWAY -> SURVIVAL
"""
from __future__ import annotations

import os
import re
import tempfile
import time
import uuid
from unittest.mock import patch

import pytest

from database import init_db, get_db
from agents_store import get_agent, DEFAULT_AGENT_ID
from agent_core.context import SurvivalTier
from agent_core.task_engine import enqueue_task, claim_task, complete_task, fail_task, cancel_task, ensure_task_schema
from agent_core.memory import ensure_memory_schema
from economic_core.cognitive_cost import record_cognitive_cost, ensure_cognitive_cost_schema
from economic_core.autonomous_value_creation import (
    record_value_delivery_and_attribution,
    get_economic_loop_metrics,
    ensure_autonomous_value_schema,
    ValueDelivery,
)

VALUE_TEST_DB = os.path.join(tempfile.mkdtemp(), "conway_agent_value_creation_test.db")
AGENT_ID = "test-value-agent"


@pytest.fixture(autouse=True)
def setup_value_env():
    os.environ["CONWAY_DB_PATH"] = VALUE_TEST_DB
    init_db()
    ensure_task_schema()
    ensure_memory_schema()

    with get_db() as conn:
        ensure_cognitive_cost_schema(conn.cursor())
        ensure_autonomous_value_schema(conn.cursor())
        conn.execute("CREATE TABLE IF NOT EXISTS agents (agent_id TEXT PRIMARY KEY, name TEXT, status TEXT, usdc_balance REAL, total_revenue REAL, total_spent REAL, updated_at REAL)")
        conn.execute("DELETE FROM agents WHERE agent_id = ?", (AGENT_ID,))
        conn.execute("DELETE FROM cognitive_cost_ledger WHERE agent_id = ?", (AGENT_ID,))
        conn.execute("DELETE FROM autonomous_value_deliveries WHERE agent_id = ?", (AGENT_ID,))
        conn.execute("DELETE FROM agent_tasks_v2 WHERE 1=1")
        conn.execute("DELETE FROM treasury_allocations")
        conn.execute(
            """
            INSERT INTO agents (agent_id, name, status, usdc_balance, total_revenue, total_spent)
            VALUES (?, 'Value Test Agent', 'ALIVE', 50.00, 0.0, 0.0)
            """,
            (AGENT_ID,),
        )
        conn.execute(
            """
            INSERT INTO treasury_allocations (
                id, total_balance_bu, virtual_seed_bu, on_chain_reconciled_bu,
                unallocated_onchain_funds_bu, operating_reserve_bu, profit_retained_bu,
                operating_budget_bu, committed_funds_bu, updated_at
            ) VALUES ('default_treasury', 50000000, 0, 50000000, 50000000, 0, 0, 0, 0, ?)
            ON CONFLICT(id) DO UPDATE SET
                on_chain_reconciled_bu = 50000000,
                unallocated_onchain_funds_bu = 50000000
            """,
            (time.time(),),
        )
        conn.commit()

    yield

    if os.path.exists(VALUE_TEST_DB):
        try:
            os.remove(VALUE_TEST_DB)
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


def _setup_completed_task(skill="audit_balance", payload=None, output={"status": "verified"}) -> str:
    task_id = enqueue_task(skill, payload or {"scope": "treasury"})
    claimed = claim_task()
    assert claimed["task_id"] == task_id
    complete_task(task_id, output)
    return task_id


# ===========================================================================
# 1. Value Creation & Verification
# ===========================================================================

def test_13r_01_value_creation_and_delivery():
    task_id = _setup_completed_task()
    delivery = record_value_delivery_and_attribution(
        task_id=task_id,
        skill_name="audit_balance",
        verifiable_output={"audit": "passed", "findings": []},
        revenue_amount_usd=5.00,
        agent_id=AGENT_ID,
    )
    assert delivery.status == "VALIDATED"
    assert delivery.revenue_amount_usd == 5.00
    assert not delivery.idempotent


# ===========================================================================
# 2. Revenue Attribution on COMPLETED task
# ===========================================================================

def test_13r_02_revenue_attribution_completed_task():
    task_id = _setup_completed_task()
    agent_before = get_agent(AGENT_ID)
    bal_before = float(agent_before["usdc_balance"])

    delivery = record_value_delivery_and_attribution(
        task_id=task_id,
        skill_name="audit_balance",
        verifiable_output={"report_id": "rep_123"},
        revenue_amount_usd=10.00,
        agent_id=AGENT_ID,
    )

    agent_after = get_agent(AGENT_ID)
    assert float(agent_after["usdc_balance"]) == bal_before + 10.00
    assert float(agent_after["total_revenue"]) == 10.00


# ===========================================================================
# 3. Zero revenue on FAILED task
# ===========================================================================

def test_13r_03_zero_revenue_on_failed_task():
    task_id = enqueue_task("failing_task", {})
    claim_task()
    fail_task(task_id, "Failure reason")
    # Mark FAILED
    with get_db() as conn:
        conn.execute("UPDATE agent_tasks_v2 SET status = 'FAILED' WHERE task_id = ?", (task_id,))
        conn.commit()

    agent_before = get_agent(AGENT_ID)
    bal_before = float(agent_before["usdc_balance"])

    delivery = record_value_delivery_and_attribution(
        task_id=task_id,
        skill_name="failing_task",
        verifiable_output={"err": "failed"},
        revenue_amount_usd=10.00,
        agent_id=AGENT_ID,
    )
    assert delivery.status == "REJECTED"
    assert "TASK_NOT_COMPLETED" in delivery.rejection_reason

    agent_after = get_agent(AGENT_ID)
    assert float(agent_after["usdc_balance"]) == bal_before


# ===========================================================================
# 4. Zero revenue on CANCELLED / Non-existent task
# ===========================================================================

def test_13r_04_zero_revenue_cancelled_task():
    task_id = enqueue_task("cancelled_task", {})
    cancel_task(task_id)

    delivery = record_value_delivery_and_attribution(
        task_id=task_id,
        skill_name="cancelled_task",
        verifiable_output={"cancelled": True},
        revenue_amount_usd=15.00,
        agent_id=AGENT_ID,
    )
    assert delivery.status == "REJECTED"

    # Non-existent task
    fake_id = "task_non_existent"
    delivery_fake = record_value_delivery_and_attribution(
        task_id=fake_id,
        skill_name="fake_skill",
        verifiable_output={"fake": True},
        revenue_amount_usd=15.00,
        agent_id=AGENT_ID,
    )
    assert delivery_fake.status == "REJECTED"


# ===========================================================================
# 5. Idempotent Attribution on Duplicate Delivery
# ===========================================================================

def test_13r_05_idempotent_duplicate_delivery():
    task_id = _setup_completed_task()
    d1 = record_value_delivery_and_attribution(
        task_id=task_id,
        skill_name="audit_balance",
        verifiable_output={"status": "ok"},
        revenue_amount_usd=5.00,
        agent_id=AGENT_ID,
    )
    assert not d1.idempotent

    agent_mid = get_agent(AGENT_ID)
    bal_mid = float(agent_mid["usdc_balance"])

    # Duplicate call
    d2 = record_value_delivery_and_attribution(
        task_id=task_id,
        skill_name="audit_balance",
        verifiable_output={"status": "ok"},
        revenue_amount_usd=5.00,
        agent_id=AGENT_ID,
    )
    assert d2.idempotent
    assert d2.delivery_id == d1.delivery_id

    agent_final = get_agent(AGENT_ID)
    assert float(agent_final["usdc_balance"]) == bal_mid  # No duplicate credit


# ===========================================================================
# 6. Negative Revenue Rejection
# ===========================================================================

def test_13r_06_negative_revenue_rejection():
    task_id = _setup_completed_task()
    with pytest.raises(ValueError, match="Revenue attribution cannot be negative"):
        record_value_delivery_and_attribution(
            task_id=task_id,
            skill_name="audit_balance",
            verifiable_output={"status": "ok"},
            revenue_amount_usd=-5.00,
            agent_id=AGENT_ID,
        )


# ===========================================================================
# 7. Complete Economic Loop Reconciliation
# ===========================================================================

def test_13r_07_complete_economic_loop_reconciliation():
    # 1. Opening balance: $50.00
    task_id = _setup_completed_task()
    
    # 2. Record Cognitive Cost for task: $0.02
    record_cognitive_cost(
        amount=0.02,
        provider="openai",
        model="gpt-4o-mini",
        usage_metadata={"total_tokens": 100},
        task_id=task_id,
        operation_id=f"op_{uuid.uuid4().hex[:6]}",
        agent_id=AGENT_ID,
    )

    # 3. Record Value Delivery with Revenue: $1.00
    delivery = record_value_delivery_and_attribution(
        task_id=task_id,
        skill_name="audit_balance",
        verifiable_output={"delivered": True},
        revenue_amount_usd=1.00,
        agent_id=AGENT_ID,
    )

    assert delivery.cognitive_cost_usd == 0.02
    assert delivery.gross_profit_usd == 0.98

    # 4. Reconcile: 50.00 - 0.02 + 1.00 = 50.98
    agent = get_agent(AGENT_ID)
    assert float(agent["usdc_balance"]) == 50.98
    assert float(agent["total_revenue"]) == 1.00

    metrics = get_economic_loop_metrics(AGENT_ID)
    assert metrics["simulated_revenue_usd"] == 1.00
    assert metrics["total_cognitive_cost_usd"] == 0.02
    assert metrics["gross_profit_usd"] == 0.98
    assert metrics["reconciliation_delta"] == 0.0


# ===========================================================================
# 8. Profit Calculation
# ===========================================================================

def test_13r_08_profit_calculation():
    task_id = _setup_completed_task()
    record_cognitive_cost(0.10, "openai", "gpt-4o-mini", {}, task_id, "op_prof", agent_id=AGENT_ID)
    d = record_value_delivery_and_attribution(task_id, "audit_balance", {"ok": True}, 2.50, agent_id=AGENT_ID)
    assert d.gross_profit_usd == 2.40


# ===========================================================================
# 9. DEAD Hard-Stop Blocks Value Delivery
# ===========================================================================

def test_13r_09_dead_hard_stop_blocks_value_delivery():
    task_id = _setup_completed_task()
    with patch(
        "economic_core.autonomous_value_creation.get_survival_state",
        return_value={"tier": "DEAD", "runway": 0.0, "available_liquidity": 0.0, "daily_burn": 1.0, "reason": "Dead"},
    ):
        delivery = record_value_delivery_and_attribution(
            task_id=task_id,
            skill_name="audit_balance",
            verifiable_output={"ok": True},
            revenue_amount_usd=50.0,
            agent_id=AGENT_ID,
        )
    assert delivery.status == "REJECTED"
    assert delivery.rejection_reason == "DEAD_AGENT_CANNOT_DELIVER_VALUE"


# ===========================================================================
# 10. Economic Attack: Forged Revenue Attribution
# ===========================================================================

def test_13r_10_attack_forged_revenue_attribution():
    # Attempting attribution on an uncompleted task
    fake_task = enqueue_task("uncompleted", {})
    d = record_value_delivery_and_attribution(fake_task, "uncompleted", {"fake": "res"}, 100.0, agent_id=AGENT_ID)
    assert d.status == "REJECTED"
    assert d.revenue_amount_usd == 0.0


# ===========================================================================
# 11. Economic Attack: Empty Output Delivery
# ===========================================================================

def test_13r_11_attack_empty_output_delivery():
    task_id = _setup_completed_task()
    d = record_value_delivery_and_attribution(task_id, "audit_balance", {}, 10.0, agent_id=AGENT_ID)
    assert d.status == "REJECTED"
    assert d.revenue_amount_usd == 0.0


# ===========================================================================
# 12. Security: Zero Blockchain & Zero Private Key Access
# ===========================================================================

def test_13r_12_security_zero_blockchain_access():
    for fpath in ["economic_core/autonomous_value_creation.py"]:
        with open(fpath, encoding="utf-8") as f:
            code = "".join(l for l in f.readlines() if not l.strip().startswith(("#", '"""', "'''")))
        assert not re.search(r'^\s*(import|from)\s+wallet', code, re.MULTILINE)
        assert not re.search(r'\bKeypair\b', code)
        assert not re.search(r'\.(broadcast|sendTransaction|sendRawTransaction)\s*\(', code)
        assert not re.search(r'\.sign(?:Transaction|Message)\s*\(', code, re.IGNORECASE)
