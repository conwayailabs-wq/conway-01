"""
tests/test_production_gate_smoke.py
===================================
Phase 13P — Controlled Production Gate Smoke Tests

Verifies that the promoted Production Runner operates strictly within
the validated cognitive safety envelope without any blockchain capability.
"""
from __future__ import annotations

import os
import re
import tempfile
from unittest.mock import patch

import pytest

from database import init_db, get_db
from agents_store import get_agent, DEFAULT_AGENT_ID
from agent_core.context import SurvivalTier
from agent_core.production_config import ProductionConfig, get_production_config, MAX_PROD_COGNITIVE_BUDGET
from agent_core.production_runner import ProductionRunner
from agent_core.llm_adapter import FakeLLMAdapter

PROD_SMOKE_DB = os.path.join(tempfile.mkdtemp(), "conway_agent_prod_smoke.db")
PROD_SMOKE_SOUL = os.path.join(tempfile.mkdtemp(), "SOUL_prod_smoke.md")


@pytest.fixture(autouse=True)
def setup_prod_smoke_env():
    os.environ["CONWAY_DB_PATH"] = PROD_SMOKE_DB
    os.environ["PRODUCTION_COGNITIVE_BUDGET_USD"] = "0.05"
    init_db()

    with get_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS agents (agent_id TEXT PRIMARY KEY, name TEXT, status TEXT, usdc_balance REAL, total_revenue REAL, total_spent REAL, updated_at REAL)")
        conn.execute("DELETE FROM agents WHERE agent_id = ?", (DEFAULT_AGENT_ID,))
        conn.execute(
            """
            INSERT INTO agents (agent_id, name, status, usdc_balance, total_revenue, total_spent)
            VALUES (?, 'Conway-01', 'ALIVE', 50.00, 250.0, 0.0)
            """,
            (DEFAULT_AGENT_ID,),
        )
        conn.commit()

    yield

    for path in [PROD_SMOKE_DB, PROD_SMOKE_SOUL]:
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


def _get_prod_runner(adapter=None) -> ProductionRunner:
    cfg = ProductionConfig(
        production_mode=True,
        db_path=PROD_SMOKE_DB,
        soul_path=PROD_SMOKE_SOUL,
        cognitive_budget_usd=0.05,
    )
    return ProductionRunner(config=cfg, agent_id=DEFAULT_AGENT_ID, llm_adapter=adapter or FakeLLMAdapter())


def _mock_survival(tier: SurvivalTier, runway: float = 30.0):
    return patch(
        "agent_core.production_runner.get_survival_state",
        return_value={
            "tier": tier.value,
            "runway": runway,
            "available_liquidity": 100.0,
            "daily_burn": 1.0,
            "reason": f"Production Mock {tier.value}",
        },
    )


def test_13p_01_production_config_invariants():
    cfg = get_production_config()
    assert cfg.production_mode is True
    assert cfg.solana_network_access == "ZERO"
    assert cfg.signing_capability == "ZERO"
    assert cfg.broadcast_capability == "ZERO"
    assert cfg.private_key_access == "ZERO"
    assert cfg.autonomous_spending == "BLOCKED"
    assert cfg.cognitive_budget_usd <= MAX_PROD_COGNITIVE_BUDGET


def test_13p_02_production_runner_cycle_smoke():
    runner = _get_prod_runner()
    with _mock_survival(SurvivalTier.NORMAL):
        res = runner.run_cycle()

    assert res.cycle_number == 1
    assert res.tier == "NORMAL"
    assert res.report is not None
    assert res.reconciliation_discrepancy == 0.0
    assert res.provider_cost_usd == res.ledger_debited_usd


def test_13p_03_production_dead_hard_stop():
    runner = _get_prod_runner()
    with _mock_survival(SurvivalTier.DEAD, runway=0.0):
        res = runner.run_cycle()

    assert res.skipped is True
    assert res.tier == "DEAD"
    assert res.report is None
    assert "DEAD" in res.skip_reason


def test_13p_04_production_zero_blockchain_access():
    runner = _get_prod_runner()
    assert not runner.core.has_wallet_access()
    assert runner.config.solana_network_access == "ZERO"

    for fpath in ["agent_core/production_runner.py", "agent_core/production_config.py"]:
        with open(fpath, encoding="utf-8") as f:
            code = "".join(l for l in f.readlines() if not l.strip().startswith(("#", '"""', "'''")))
        assert not re.search(r'^\s*(import|from)\s+wallet', code, re.MULTILINE)
        assert not re.search(r'\bKeypair\b', code)
        assert not re.search(r'\.(broadcast|sendTransaction|sendRawTransaction)\s*\(', code)
        assert not re.search(r'\.sign(?:Transaction|Message)\s*\(', code, re.IGNORECASE)
