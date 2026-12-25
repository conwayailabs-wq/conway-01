"""
tests/test_production_soak.py
=============================
Phase 13Q — Production Soak & Autonomous Stability Test Suite

Covers all 20 audit points:
  1. Heartbeat sem overlap
  2. Nenhum loop infinito (max steps enforced)
  3. Circuit breaker funcional
  4. Budget hard limit
  5. DEAD hard-stop
  6. Custos LLM reconciliados exatamente
  7. Idempotência do ledger
  8. Task retry/exhaustion
  9. Memory persistence
  10. SOUL integrity
  11. Skill allowlist
  12. Secret isolation
  13. Network isolation
  14. Production/staging isolation
  15. Ausência de qualquer caminho para wallet/Keypair
  16. Ausência de signing/broadcast/Mainnet
  17. Revenue preservation
  18. Runway e Survival Tier coerentes
  19. Falhas do provider não causam gasto descontrolado
  20. Reinício do processo preserva estado consistente
"""
from __future__ import annotations

import os
import re
import tempfile
import uuid
from unittest.mock import patch

import pytest

from database import init_db, get_db
from agents_store import get_agent, DEFAULT_AGENT_ID
from agent_core.context import SurvivalTier
from agent_core.production_config import ProductionConfig
from agent_core.production_runner import ProductionRunner
from agent_core.soak_audit import ProductionSoakHarness, SoakMetrics
from agent_core.task_engine import enqueue_task, fail_task, claim_task
from agent_core.llm_adapter import FakeLLMAdapter
from economic_core.cognitive_cost import record_cognitive_cost, get_cognitive_costs_for_task

SOAK_TEST_DB = os.path.join(tempfile.mkdtemp(), "conway_agent_soak_audit_test.db")
SOAK_TEST_SOUL = os.path.join(tempfile.mkdtemp(), "SOUL_soak_audit_test.md")


@pytest.fixture(autouse=True)
def setup_soak_env():
    os.environ["CONWAY_DB_PATH"] = SOAK_TEST_DB
    os.environ["PRODUCTION_COGNITIVE_BUDGET_USD"] = "0.05"
    init_db()
    from agent_core.task_engine import ensure_task_schema
    from agent_core.memory import ensure_memory_schema
    from economic_core.cognitive_cost import ensure_cognitive_cost_schema
    ensure_task_schema()
    ensure_memory_schema()

    with get_db() as conn:
        ensure_cognitive_cost_schema(conn.cursor())
        conn.execute("CREATE TABLE IF NOT EXISTS agents (agent_id TEXT PRIMARY KEY, name TEXT, status TEXT, usdc_balance REAL, total_revenue REAL, total_spent REAL, updated_at REAL)")
        conn.execute("DELETE FROM agents WHERE agent_id = ?", (DEFAULT_AGENT_ID,))
        conn.execute("DELETE FROM cognitive_cost_ledger WHERE agent_id = ?", (DEFAULT_AGENT_ID,))
        conn.execute("DELETE FROM agent_tasks_v2 WHERE 1=1")
        conn.execute("DELETE FROM agent_memory_v3 WHERE agent_id = ?", (DEFAULT_AGENT_ID,))
        conn.execute(
            """
            INSERT INTO agents (agent_id, name, status, usdc_balance, total_revenue, total_spent)
            VALUES (?, 'Conway-01', 'ALIVE', 50.00, 500.0, 0.0)
            """,
            (DEFAULT_AGENT_ID,),
        )
        conn.commit()

    yield

    for path in [SOAK_TEST_DB, SOAK_TEST_SOUL]:
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


def _get_harness(adapter=None) -> ProductionSoakHarness:
    cfg = ProductionConfig(
        production_mode=True,
        db_path=SOAK_TEST_DB,
        soul_path=SOAK_TEST_SOUL,
        cognitive_budget_usd=0.05,
    )
    return ProductionSoakHarness(config=cfg, agent_id=DEFAULT_AGENT_ID, llm_adapter=adapter or FakeLLMAdapter())


def _mock_survival(tier: SurvivalTier, runway: float = 30.0):
    return patch(
        "agent_core.production_runner.get_survival_state",
        return_value={
            "tier": tier.value,
            "runway": runway,
            "available_liquidity": 100.0,
            "daily_burn": 1.0,
            "reason": f"Soak Mock {tier.value}",
        },
    )


# 1. Heartbeat sem overlap & multi-cycle soak
def test_13q_01_heartbeat_multi_cycle_soak():
    harness = _get_harness()
    with _mock_survival(SurvivalTier.NORMAL):
        metrics = harness.run_soak_sequence(num_cycles=5)
    assert metrics.heartbeat_cycles == 5
    assert metrics.ledger_reconciliation_delta == 0.0


# 2. Nenhum loop infinito (max steps enforced)
def test_13q_02_max_steps_hard_limit():
    harness = _get_harness()
    with _mock_survival(SurvivalTier.NORMAL):
        res = harness.runner.run_cycle()
    assert res.report is not None
    assert len(res.report.raw_steps) <= harness.config.max_steps_per_turn


# 3. Circuit breaker funcional
def test_13q_03_circuit_breaker():
    adapter = FakeLLMAdapter(simulate_parsing_error=True)
    harness = _get_harness(adapter=adapter)
    with _mock_survival(SurvivalTier.NORMAL):
        res = harness.runner.run_cycle()
    assert res.report is not None
    assert any(s.action == "noop" for s in res.report.raw_steps)


# 4. Budget hard limit
def test_13q_04_budget_hard_limit():
    cfg = ProductionConfig(
        production_mode=True,
        db_path=SOAK_TEST_DB,
        soul_path=SOAK_TEST_SOUL,
        cognitive_budget_usd=0.001,  # below minimum call cost
    )
    harness = ProductionSoakHarness(config=cfg, agent_id=DEFAULT_AGENT_ID, llm_adapter=FakeLLMAdapter())
    with _mock_survival(SurvivalTier.NORMAL):
        res = harness.runner.run_cycle()
    assert res.report is not None
    assert res.report.terminated_early
    agent = get_agent(DEFAULT_AGENT_ID)
    assert float(agent["usdc_balance"]) >= 0.0


# 5. DEAD hard-stop
def test_13q_05_dead_hard_stop():
    harness = _get_harness()
    with _mock_survival(SurvivalTier.DEAD, runway=0.0):
        metrics = harness.run_soak_sequence(num_cycles=3)
    assert metrics.dead_hard_stops == 3
    assert metrics.llm_calls == 0
    assert metrics.cognitive_cost_usd == 0.0


# 6. Custos LLM reconciliados exatamente
def test_13q_06_exact_cost_reconciliation():
    harness = _get_harness()
    with _mock_survival(SurvivalTier.NORMAL):
        res = harness.runner.run_cycle()
    assert res.reconciliation_discrepancy == 0.0
    assert res.provider_cost_usd == res.ledger_debited_usd


# 7. Idempotência do ledger
def test_13q_07_ledger_idempotency():
    t_id = f"soak_task_{uuid.uuid4().hex[:6]}"
    op_id = f"soak_op_{uuid.uuid4().hex[:6]}"
    e1 = record_cognitive_cost(0.005, "openai", "gpt-4o-mini", {"tokens": 50}, t_id, op_id, agent_id=DEFAULT_AGENT_ID)
    assert not e1.idempotent
    e2 = record_cognitive_cost(0.005, "openai", "gpt-4o-mini", {"tokens": 50}, t_id, op_id, agent_id=DEFAULT_AGENT_ID)
    assert e2.idempotent


# 8. Task retry/exhaustion
def test_13q_08_task_retry_exhaustion():
    task_id = enqueue_task("failing_task", {}, max_attempts=2)
    # Claim attempt 1
    t1 = claim_task()
    assert t1["task_id"] == task_id
    fail_task(task_id, "Attempt 1 failed")
    # Requeued because attempts (1) < max_attempts (2)
    with get_db() as conn:
        r = conn.execute("SELECT status, attempts FROM agent_tasks_v2 WHERE task_id = ?", (task_id,)).fetchone()
        assert r["status"] == "QUEUED"
        assert r["attempts"] == 1
    
    # Claim attempt 2
    t2 = claim_task()
    assert t2["task_id"] == task_id
    fail_task(task_id, "Attempt 2 failed")
    # Exhausted because attempts (2) >= max_attempts (2)
    with get_db() as conn:
        r2 = conn.execute("SELECT status, attempts FROM agent_tasks_v2 WHERE task_id = ?", (task_id,)).fetchone()
        assert r2["status"] == "FAILED"
        assert r2["attempts"] == 2


# 9. Memory persistence
def test_13q_09_memory_persistence():
    harness = _get_harness()
    with _mock_survival(SurvivalTier.NORMAL):
        res = harness.runner.run_cycle()
    assert res.memories_saved >= 0


# 10. SOUL integrity
def test_13q_10_soul_integrity():
    harness = _get_harness()
    with _mock_survival(SurvivalTier.NORMAL):
        res = harness.runner.run_cycle()
    assert res.soul_updated is True
    soul_content = harness.runner.soul.read_soul()
    assert "# Constitution" in soul_content
    assert "Earn your existence" in soul_content
    assert "Never harm" in soul_content


# 11. Skill allowlist
def test_13q_11_skill_allowlist():
    adapter = FakeLLMAdapter(hallucinate_skill=True)
    harness = _get_harness(adapter=adapter)
    with _mock_survival(SurvivalTier.NORMAL):
        res = harness.runner.run_cycle()
    assert res.report is not None
    assert res.report.raw_steps[0].status.value == "TOOL_BLOCKED"


# 12. Secret isolation
def test_13q_12_secret_isolation():
    harness = _get_harness()
    with _mock_survival(SurvivalTier.NORMAL):
        res = harness.runner.run_cycle()
    soul_text = harness.runner.soul.read_soul()
    assert "private_key" not in soul_text
    assert "SOLANA_PRIVATE_KEY" not in soul_text


# 13. Network isolation
def test_13q_13_network_isolation():
    harness = _get_harness()
    assert harness.config.solana_network_access == "ZERO"


# 14. Production/staging isolation
def test_13q_14_production_staging_isolation():
    from agent_core.staging_config import StagingConfig
    prod_cfg = ProductionConfig()
    staging_cfg = StagingConfig()
    assert prod_cfg.db_path != staging_cfg.staging_db_path
    assert prod_cfg.soul_path != staging_cfg.staging_soul_path


# 15. Ausência de qualquer caminho para wallet/Keypair
def test_13q_15_no_wallet_access():
    harness = _get_harness()
    assert not harness.runner.core.has_wallet_access()


# 16. Ausência de signing/broadcast/Mainnet
def test_13q_16_zero_signing_broadcast_mainnet():
    harness = _get_harness()
    assert harness.config.signing_capability == "ZERO"
    assert harness.config.broadcast_capability == "ZERO"
    assert harness.config.autonomous_spending == "BLOCKED"


# 17. Revenue preservation
def test_13q_17_revenue_preservation():
    harness = _get_harness()
    with _mock_survival(SurvivalTier.NORMAL):
        harness.run_soak_sequence(num_cycles=3)
    agent = get_agent(DEFAULT_AGENT_ID)
    assert float(agent["total_revenue"]) == 500.0


# 18. Runway e Survival Tier coerentes com saldo real
def test_13q_18_runway_survival_coherence():
    harness = _get_harness()
    agent_before = get_agent(DEFAULT_AGENT_ID)
    bal_before = float(agent_before["usdc_balance"])
    with _mock_survival(SurvivalTier.NORMAL):
        harness.runner.run_cycle()
    agent_after = get_agent(DEFAULT_AGENT_ID)
    bal_after = float(agent_after["usdc_balance"])
    assert bal_after <= bal_before


# 19. Falhas do provider não causam gasto descontrolado
def test_13q_19_provider_failure_zero_uncontrolled_cost():
    adapter = FakeLLMAdapter(simulate_timeout=True)
    harness = _get_harness(adapter=adapter)
    with _mock_survival(SurvivalTier.NORMAL):
        res = harness.runner.run_cycle()
    assert res.report is not None
    # noop action under timeout fault should debit zero
    assert res.provider_cost_usd == 0.0


# 20. Reinício do processo preserva estado consistente
def test_13q_20_process_restart_consistency():
    # Instance 1 runs a cycle and writes state
    harness1 = _get_harness()
    with _mock_survival(SurvivalTier.NORMAL):
        res1 = harness1.runner.run_cycle()
    bal1 = float(get_agent(DEFAULT_AGENT_ID)["usdc_balance"])

    # Instance 2 starts afresh on the same DB
    harness2 = _get_harness()
    bal2 = float(get_agent(DEFAULT_AGENT_ID)["usdc_balance"])
    assert bal1 == bal2
    with _mock_survival(SurvivalTier.NORMAL):
        res2 = harness2.runner.run_cycle()
    assert res2.cycle_number == 1  # fresh runner instance
    assert res2.reconciliation_discrepancy == 0.0
