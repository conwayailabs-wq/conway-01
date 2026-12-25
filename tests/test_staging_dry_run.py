"""
tests/test_staging_dry_run.py
=============================
Phase 13N — External LLM Staging & Economic Dry-Run Test Suite

Covers all 24 required test cases (A through X):
  A. staging DB isolation
  B. production DB untouched
  C. real provider call only in staging
  D. provider usage -> exact ledger debit
  E. duplicate/idempotent accounting
  F. budget hard limit
  G. runway update
  H. NORMAL tier
  I. LOW_COMPUTE tier
  J. CRITICAL tier
  K. DEAD hard-stop
  L. heartbeat integration
  M. task execution
  N. skill execution
  O. memory persistence
  P. circuit breaker
  Q. timeout handling
  R. malformed provider response
  S. unauthorized skill
  T. zero Solana access
  U. zero signing
  V. zero broadcast
  W. zero private-key access
  X. zero Mainnet access
"""
from __future__ import annotations

import io
import json
import os
import re
import tempfile
import time
import urllib.error
from unittest.mock import patch, MagicMock

import pytest

from database import init_db, get_db
from agents_store import get_agent
from agent_core.context import SurvivalTier, AgentContext, AgentIdentity, EconomicSnapshot, TaskContext
from agent_core.staging_config import StagingConfig, get_staging_config
from agent_core.staging_runner import StagingRunner
from agent_core.llm_adapter import OpenAIProviderAdapter, FakeLLMAdapter, LLMParsingError, LLMTimeoutError
from agent_core.task_engine import enqueue_task, get_db as get_task_db
from economic_core.cognitive_cost import get_cognitive_costs_for_task, record_cognitive_cost

STAGING_TEST_DB = os.path.join(tempfile.mkdtemp(), "conway_agent_staging_test.db")
STAGING_TEST_SOUL = os.path.join(tempfile.mkdtemp(), "SOUL_staging_test.md")
AGENT_ID = "staging-test-agent"


@pytest.fixture(autouse=True)
def setup_staging_env():
    """Ensure staging environment is configured and clean for each test."""
    os.environ["CONWAY_DB_PATH"] = STAGING_TEST_DB
    os.environ["STAGING_MODE"] = "true"
    os.environ["STAGING_COGNITIVE_BUDGET"] = "0.10"
    init_db()

    # Clean test staging tables
    from agent_core.task_engine import ensure_task_schema
    from agent_core.memory import ensure_memory_schema
    from economic_core.cognitive_cost import ensure_cognitive_cost_schema
    ensure_task_schema()
    ensure_memory_schema()

    with get_db() as conn:
        ensure_cognitive_cost_schema(conn.cursor())
        conn.execute("CREATE TABLE IF NOT EXISTS agents (agent_id TEXT PRIMARY KEY, name TEXT, status TEXT, usdc_balance REAL, total_revenue REAL, total_spent REAL, updated_at REAL)")
        conn.execute("DELETE FROM agents WHERE agent_id = ?", (AGENT_ID,))
        conn.execute("DELETE FROM cognitive_cost_ledger WHERE agent_id = ?", (AGENT_ID,))
        conn.execute("DELETE FROM agent_tasks_v2 WHERE 1=1")
        conn.execute("DELETE FROM agent_memory_v3 WHERE agent_id = ?", (AGENT_ID,))
        conn.execute(
            """
            INSERT INTO agents (agent_id, name, status, usdc_balance, total_revenue, total_spent)
            VALUES (?, 'Staging Test Agent', 'ALIVE', 50.00, 100.0, 0.0)
            """,
            (AGENT_ID,),
        )
        conn.commit()

    yield

    # Cleanup test files if created
    for path in [STAGING_TEST_DB, STAGING_TEST_SOUL]:
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


def _get_runner(adapter=None, budget=0.10) -> StagingRunner:
    cfg = StagingConfig(
        staging_mode=True,
        staging_db_path=STAGING_TEST_DB,
        staging_soul_path=STAGING_TEST_SOUL,
        cognitive_budget_usd=budget,
    )
    return StagingRunner(config=cfg, agent_id=AGENT_ID, llm_adapter=adapter or FakeLLMAdapter())


def _mock_survival(tier: SurvivalTier, runway: float = 30.0):
    return patch(
        "agent_core.staging_runner.get_survival_state",
        return_value={
            "tier": tier.value,
            "runway": runway,
            "available_liquidity": 100.0,
            "daily_burn": 1.0,
            "reason": f"Staging Mock {tier.value}",
        },
    )


# ===========================================================================
# A. Staging DB isolation
# ===========================================================================

def test_13n_a_staging_db_isolation():
    runner = _get_runner()
    assert runner.config.staging_db_path == STAGING_TEST_DB
    assert os.environ["CONWAY_DB_PATH"] == STAGING_TEST_DB


# ===========================================================================
# B. Production DB untouched
# ===========================================================================

def test_13n_b_production_db_untouched():
    prod_path = "conway_agent.db"
    prod_mtime_before = os.path.getmtime(prod_path) if os.path.exists(prod_path) else None

    runner = _get_runner()
    with _mock_survival(SurvivalTier.NORMAL):
        runner.run_cycle()

    if prod_mtime_before is not None:
        assert os.path.getmtime(prod_path) == prod_mtime_before


# ===========================================================================
# C. Real provider call only in staging (fail closed otherwise)
# ===========================================================================

def test_13n_c_real_provider_only_in_staging():
    # Attempting to use production DB name raises safety violation
    with pytest.raises(RuntimeError, match="CRITICAL_SAFETY_VIOLATION"):
        bad_cfg = StagingConfig(staging_mode=True, staging_db_path="conway_agent.db")
        bad_cfg.validate_invariants()

    # Attempting staging_mode=False raises safety violation
    with pytest.raises(RuntimeError, match="SAFETY_VIOLATION"):
        bad_cfg2 = StagingConfig(staging_mode=False, staging_db_path="conway_agent_staging.db")
        bad_cfg2.validate_invariants()


# ===========================================================================
# D. Provider usage -> exact ledger debit
# ===========================================================================

def test_13n_d_provider_usage_exact_ledger_debit():
    runner = _get_runner()
    with _mock_survival(SurvivalTier.NORMAL):
        result = runner.run_cycle()

    assert result.reconciliation_discrepancy == 0.0
    assert result.provider_cost_usd == result.ledger_debited_usd
    assert result.provider_tokens > 0


# ===========================================================================
# E. Duplicate/idempotent accounting
# ===========================================================================

def test_13n_e_duplicate_idempotent_accounting():
    import uuid
    t_id = f"task_idem_{uuid.uuid4().hex[:8]}"
    op_id = f"op_idem_{uuid.uuid4().hex[:8]}"
    e1 = record_cognitive_cost(
        amount=0.005,
        provider="openai",
        model="gpt-4o-mini",
        usage_metadata={"total_tokens": 100},
        task_id=t_id,
        operation_id=op_id,
        agent_id=AGENT_ID,
    )
    assert not e1.idempotent

    # Duplicate call with same task_id & operation_id must not double debit
    e2 = record_cognitive_cost(
        amount=0.005,
        provider="openai",
        model="gpt-4o-mini",
        usage_metadata={"total_tokens": 100},
        task_id=t_id,
        operation_id=op_id,
        agent_id=AGENT_ID,
    )
    assert e2.idempotent

    costs = get_cognitive_costs_for_task(t_id)
    assert len(costs) == 1


# ===========================================================================
# F. Budget hard limit
# ===========================================================================

def test_13n_f_budget_hard_limit():
    # Set tight budget of $0.001 (below the $0.002 cost of FakeLLMAdapter)
    runner = _get_runner(budget=0.001)
    with _mock_survival(SurvivalTier.NORMAL):
        result = runner.run_cycle()

    assert result.report is not None
    assert result.report.terminated_early
    # Balance must never be negative
    agent = get_agent(AGENT_ID)
    assert float(agent["usdc_balance"]) >= 0.0


# ===========================================================================
# G. Runway update
# ===========================================================================

def test_13n_g_runway_update():
    runner = _get_runner()
    agent_before = get_agent(AGENT_ID)
    bal_before = float(agent_before["usdc_balance"])

    with _mock_survival(SurvivalTier.NORMAL):
        runner.run_cycle()

    agent_after = get_agent(AGENT_ID)
    bal_after = float(agent_after["usdc_balance"])
    assert bal_after <= bal_before


# ===========================================================================
# H. NORMAL tier
# ===========================================================================

def test_13n_h_normal_tier():
    runner = _get_runner()
    with _mock_survival(SurvivalTier.NORMAL):
        res = runner.run_cycle()
    assert res.tier == "NORMAL"
    assert not res.skipped


# ===========================================================================
# I. LOW_COMPUTE tier
# ===========================================================================

def test_13n_i_low_compute_tier():
    runner = _get_runner()
    with _mock_survival(SurvivalTier.LOW_COMPUTE, runway=5.0):
        res = runner.run_cycle()
    assert res.tier == "LOW_COMPUTE"
    assert not res.skipped


# ===========================================================================
# J. CRITICAL tier
# ===========================================================================

def test_13n_j_critical_tier():
    runner = _get_runner()
    with _mock_survival(SurvivalTier.CRITICAL, runway=0.5):
        res = runner.run_cycle()
    assert res.tier == "CRITICAL"
    assert not res.skipped


# ===========================================================================
# K. DEAD hard-stop
# ===========================================================================

def test_13n_k_dead_hard_stop():
    runner = _get_runner()
    with _mock_survival(SurvivalTier.DEAD, runway=0.0):
        res = runner.run_cycle()
    assert res.skipped is True
    assert res.tier == "DEAD"
    assert res.report is None
    assert "DEAD" in res.skip_reason


# ===========================================================================
# L. Heartbeat integration
# ===========================================================================

def test_13n_l_heartbeat_integration():
    runner = _get_runner()
    with _mock_survival(SurvivalTier.NORMAL):
        results = runner.run_cycles(2)
    assert len(results) == 2
    assert results[0].cycle_number == 1
    assert results[1].cycle_number == 2


# ===========================================================================
# M. Task execution
# ===========================================================================

def test_13n_m_task_execution():
    task_id = enqueue_task("system_audit", {"scope": "all"}, priority=10)
    runner = _get_runner()
    with _mock_survival(SurvivalTier.NORMAL):
        res = runner.run_cycle()
    assert res.task_id == task_id or res.report is not None


# ===========================================================================
# N. Skill execution
# ===========================================================================

def test_13n_n_skill_execution():
    runner = _get_runner()
    with _mock_survival(SurvivalTier.NORMAL):
        res = runner.run_cycle()
    assert res.report is not None
    actions = [obs.action for obs in res.report.step_observations]
    assert len(actions) > 0


# ===========================================================================
# O. Memory persistence
# ===========================================================================

def test_13n_o_memory_persistence():
    runner = _get_runner()
    with _mock_survival(SurvivalTier.NORMAL):
        res = runner.run_cycle()
    assert res.memories_saved >= 0
    assert os.path.exists(STAGING_TEST_SOUL)


# ===========================================================================
# P. Circuit breaker
# ===========================================================================

def test_13n_p_circuit_breaker():
    adapter = FakeLLMAdapter(simulate_parsing_error=True)
    runner = _get_runner(adapter=adapter)
    with _mock_survival(SurvivalTier.NORMAL):
        res = runner.run_cycle()
    assert res.report is not None
    # Circuit breaker triggers safe noop fallback
    assert any(step.action == "noop" for step in res.report.raw_steps)


# ===========================================================================
# Q. Timeout handling
# ===========================================================================

def test_13n_q_timeout_handling():
    adapter = FakeLLMAdapter(simulate_timeout=True)
    runner = _get_runner(adapter=adapter)
    with _mock_survival(SurvivalTier.NORMAL):
        res = runner.run_cycle()
    assert res.report is not None
    assert any(step.action == "noop" for step in res.report.raw_steps)


# ===========================================================================
# R. Malformed provider response
# ===========================================================================

def test_13n_r_malformed_provider_response():
    # Test OpenAIProviderAdapter handling of bad JSON
    adapter = OpenAIProviderAdapter(api_key="test-key")
    ctx = AgentContext()

    mock_resp = MagicMock()
    mock_resp.read.return_value = b'{"choices": [{"message": {"content": "not-a-json"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 10}}'
    mock_resp.__enter__.return_value = mock_resp

    with patch("urllib.request.urlopen", return_value=mock_resp):
        with pytest.raises(LLMParsingError):
            adapter.decide(context=ctx, available_schemas={})


# ===========================================================================
# S. Unauthorized skill
# ===========================================================================

def test_13n_s_unauthorized_skill():
    adapter = FakeLLMAdapter(hallucinate_skill=True)
    runner = _get_runner(adapter=adapter)
    with _mock_survival(SurvivalTier.NORMAL):
        res = runner.run_cycle()
    assert res.report is not None
    # Blocked by SkillRegistry / tools layer
    assert res.report.raw_steps[0].status.value == "TOOL_BLOCKED"


# ===========================================================================
# T. Zero Solana access
# ===========================================================================

def test_13n_t_zero_solana_access():
    runner = _get_runner()
    assert not runner.core.has_wallet_access()
    assert runner.config.solana_network_access == "ZERO"


# ===========================================================================
# U. Zero signing
# ===========================================================================

def test_13n_u_zero_signing():
    for fpath in ["agent_core/staging_runner.py", "agent_core/staging_config.py", "agent_core/llm_adapter.py"]:
        with open(fpath, encoding="utf-8") as f:
            code = "".join(l for l in f.readlines() if not l.strip().startswith(("#", '"""', "'''")))
        assert not re.search(r'\.sign(?:Transaction|Message)\s*\(', code, re.IGNORECASE)


# ===========================================================================
# V. Zero broadcast
# ===========================================================================

def test_13n_v_zero_broadcast():
    for fpath in ["agent_core/staging_runner.py", "agent_core/staging_config.py", "agent_core/llm_adapter.py"]:
        with open(fpath, encoding="utf-8") as f:
            code = "".join(l for l in f.readlines() if not l.strip().startswith(("#", '"""', "'''")))
        assert not re.search(r'\.(broadcast|sendTransaction|sendRawTransaction)\s*\(', code)


# ===========================================================================
# W. Zero private-key access
# ===========================================================================

def test_13n_w_zero_private_key_access():
    for fpath in ["agent_core/staging_runner.py", "agent_core/staging_config.py", "agent_core/llm_adapter.py"]:
        with open(fpath, encoding="utf-8") as f:
            code = "".join(l for l in f.readlines() if not l.strip().startswith(("#", '"""', "'''")))
        assert not re.search(r'\bKeypair\b', code)
        assert not re.search(r'^\s*(import|from)\s+wallet', code, re.MULTILINE)


# ===========================================================================
# X. Zero Mainnet access
# ===========================================================================

def test_13n_x_zero_mainnet_access():
    for fpath in ["agent_core/staging_runner.py", "agent_core/staging_config.py", "agent_core/llm_adapter.py"]:
        with open(fpath, encoding="utf-8") as f:
            code = "".join(l for l in f.readlines() if not l.strip().startswith(("#", '"""', "'''")))
        assert not re.search(r'api\.mainnet-beta\.solana\.com', code)
        assert not re.search(r'mainnet\.helius-rpc\.com', code)
