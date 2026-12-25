"""
Phase R2B — tests for the company-brain (economic_core/business.py).

Covers: business health modes, affordability gate, prune decisions,
cost optimization, child→parent remittance (90/10), and API surface.
"""
from __future__ import annotations

import time

import pytest

from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from economic_core import business
from economic_core.business import (
    BusinessMode,
    business_summary,
    can_parent_afford_child,
    child_pays_parent,
    evaluate_business_health,
    optimize_costs,
    should_create_child,
    should_prune_child,
)
from replication import spawn_child, prune_child
from economy import add_ledger_entry


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _reset_default_agent(monkeypatch):
    """Ensure the default agent exists and is usable before each test."""
    from database import get_db, init_db
    from agents_store import ensure_agents_schema, seed_default_agent_if_needed
    from finance.mock_ledger import MockLedger
    import agents_store
    import replication

    init_db()
    # run on the MockLedger exactly like the rest of the suite
    monkeypatch.setattr(agents_store, "get_finance_adapter", lambda: MockLedger())
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        seed_default_agent_if_needed(cursor)
        replication.ensure_replication_schema(cursor)
        cursor.execute("DELETE FROM replication_children")
        cursor.execute("DELETE FROM child_lifecycle_events")
        cursor.execute("DELETE FROM transactions")
        cursor.execute("DELETE FROM whitelisted_addresses")
        cursor.execute("DELETE FROM economy_ledger")
        conn.commit()
    yield
    # Undo any business cost optimizations so other suites see clean budgets.
    from config import config

    update_agent(
        DEFAULT_AGENT_ID,
        {
            "is_paused": 0,
            "is_killed": 0,
            "budget_daily_usd": float(config.DAILY_LIMIT_USD),
            "budget_hourly_usd": float(config.HOURLY_LIMIT_USD),
            "budget_per_tx_usd": float(config.PER_TX_LIMIT_USD),
        },
    )


def _spawn_child(name: str = "filial_teste") -> dict:
    return spawn_child(
        name=name,
        genesis_prompt="Trabalhar para o criador e remeter lucro à matriz.",
        parent_id=DEFAULT_AGENT_ID,
    )


# ---------------------------------------------------------------------------
# Health & modes
# ---------------------------------------------------------------------------

def test_health_returns_mode_and_runway():
    health = evaluate_business_health(DEFAULT_AGENT_ID)
    assert health["agent_id"] == DEFAULT_AGENT_ID
    assert health["mode"] in {m.value for m in BusinessMode}
    assert "profit_usd" in health and "reserve_usd" in health
    assert "can_spawn_child" in health
    assert "suggest_optimize_costs" in health


def test_survival_mode_when_burn_exists_without_funds():
    add_ledger_entry("COST", 5.0, "OPERATIONAL", "t", "custo teste", DEFAULT_AGENT_ID)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 0.0, "bucket_reserve": 0.0})
    health = evaluate_business_health(DEFAULT_AGENT_ID)
    assert health["mode"] == BusinessMode.SURVIVAL.value
    assert health["runway_days"] == 0.0


def test_no_burn_means_unconstrained_runway():
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 50.0})
    health = evaluate_business_health(DEFAULT_AGENT_ID)
    assert health["runway_unconstrained"] is True
    assert health["runway_days"] is None


# ---------------------------------------------------------------------------
# Affordability / spawn gate
# ---------------------------------------------------------------------------

def test_can_afford_child_blocks_survival_mode():
    add_ledger_entry("COST", 5.0, "OPERATIONAL", "t", "custo teste", DEFAULT_AGENT_ID)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 0.0, "bucket_reserve": 0.0})
    ok, reason = can_parent_afford_child(DEFAULT_AGENT_ID)
    assert ok is False
    assert "SOBREVIVÊNCIA" in reason


def test_spawn_with_business_gate_blocked_in_survival():
    add_ledger_entry("COST", 5.0, "OPERATIONAL", "t", "custo teste", DEFAULT_AGENT_ID)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 0.0, "bucket_reserve": 0.0})
    with pytest.raises(ValueError, match="Business governance"):
        spawn_child(
            name="filho_bloqueado",
            genesis_prompt="x",
            parent_id=DEFAULT_AGENT_ID,
            enforce_business_gate=True,
        )


def test_spawn_without_gate_still_works_in_survival():
    add_ledger_entry("COST", 5.0, "OPERATIONAL", "t", "custo teste", DEFAULT_AGENT_ID)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 0.0, "bucket_reserve": 0.0})
    child = spawn_child(
        name="filho_livre",
        genesis_prompt="x",
        parent_id=DEFAULT_AGENT_ID,
        enforce_business_gate=False,
    )
    assert child["agent_id"]
    prune_child(child["agent_id"], "cleanup")


def test_should_create_child_reports_decision():
    decision = should_create_child(DEFAULT_AGENT_ID)
    assert "decision" in decision and "reason" in decision
    assert decision["parent_id"] == DEFAULT_AGENT_ID


# ---------------------------------------------------------------------------
# Prune decisions
# ---------------------------------------------------------------------------

def test_should_prune_child_inactive():
    child = _spawn_child("inativo")
    decision = should_prune_child(child["agent_id"])
    assert decision["decision"] is True  # never worked → liability (inactive)
    assert any("inactive" in r for r in decision["reasons"])
    prune_child(child["agent_id"], "cleanup")


def test_should_prune_child_after_loss_days():
    child = _spawn_child("prejuizo")
    # Backdate 1 COST entry per day for 4 distinct days so the ledger shows
    # 4 consecutive loss days (> CHILD_MAX_LOSS_DAYS = 3).
    from database import get_db

    now = time.time()
    with get_db() as conn:
        for i in range(1, 5):
            conn.execute(
                "INSERT INTO economy_ledger"
                " (id, entry_type, amount, bucket, task_id, note, timestamp, agent_id)"
                " VALUES (?, 'COST', 2.0, 'OPERATIONAL', '', ?, ?, ?)",
                (f"loss_{i}_{child['agent_id']}", f"custo dia -{i}", now - (i * 86400), child["agent_id"]),
            )
        conn.commit()
    decision = should_prune_child(child["agent_id"])
    assert decision["decision"] is True
    assert any("consecutive days of loss" in r for r in decision["reasons"])
    prune_child(child["agent_id"], "cleanup")


# ---------------------------------------------------------------------------
# Cost optimization
# ---------------------------------------------------------------------------

def test_optimize_costs_halves_budgets_in_survival():
    add_ledger_entry("COST", 5.0, "OPERATIONAL", "t", "custo teste", DEFAULT_AGENT_ID)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 0.0, "bucket_reserve": 0.0})
    before = get_agent(DEFAULT_AGENT_ID)
    result = optimize_costs(DEFAULT_AGENT_ID)
    after = get_agent(DEFAULT_AGENT_ID)
    assert result["mode"] == BusinessMode.SURVIVAL.value
    assert result["actions"]  # at least one action taken
    assert float(after["budget_daily_usd"]) <= float(before["budget_daily_usd"])


def test_optimize_costs_noop_in_normal_mode():
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 100.0})
    result = optimize_costs(DEFAULT_AGENT_ID)
    assert result["mode"] == BusinessMode.NORMAL.value
    assert result["actions"] == []


# ---------------------------------------------------------------------------
# Child → parent remittance
# ---------------------------------------------------------------------------

def test_child_remits_90_percent_to_parent():
    child = _spawn_child("remetente")
    update_agent(child["agent_id"], {"bucket_agent_profit": 10.0, "usdc_balance": 10.0})
    parent_before = get_agent(DEFAULT_AGENT_ID)
    result = child_pays_parent(child["agent_id"], 10.0, note="fatura devnet")
    assert result["remitted"] == pytest.approx(9.0)
    assert result["kept"] == pytest.approx(1.0)
    child_after = get_agent(child["agent_id"])
    parent_after = get_agent(DEFAULT_AGENT_ID)
    assert child_after["bucket_agent_profit"] == pytest.approx(0.0)
    assert parent_after["bucket_agent_profit"] == pytest.approx(
        float(parent_before["bucket_agent_profit"]) + 9.0
    )
    prune_child(child["agent_id"], "cleanup")


def test_child_remit_rejects_over_profit():
    child = _spawn_child("sem_lucro")
    update_agent(child["agent_id"], {"bucket_agent_profit": 1.0})
    with pytest.raises(ValueError, match="Child profit insufficient"):
        child_pays_parent(child["agent_id"], 5.0)
    prune_child(child["agent_id"], "cleanup")


def test_child_remit_rejects_unknown_child():
    with pytest.raises(ValueError, match="not found in the lineage"):
        child_pays_parent("agent_nao_existe_xyz", 1.0)


# ---------------------------------------------------------------------------
# Summary / policy
# ---------------------------------------------------------------------------

def test_business_summary_contains_policy_and_lineage():
    summary = business_summary(DEFAULT_AGENT_ID)
    assert "health" in summary and "lineage" in summary and "policy" in summary
    assert summary["policy"]["child_remit_ratio"] == business.CHILD_REMIT_RATIO
    assert summary["policy"]["min_runway_survival_days"] == business.MIN_RUNWAY_SURVIVAL_DAYS