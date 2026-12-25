"""
tests/test_colony_governance.py
===============================
Sprint R-OPS — colony governance (fail-closed gates + autonomy-loop hook).

Covers:
  - can_parent_afford_child: post-spawn reserve floor, post-funding runway,
    SOL gas reserve, and seed-vs-colony-liquidity fraction gates.
  - colony_financial_state: family-wide liquidity (parent + active children).
  - run_colony_governance_cycle: NO-OP unless double-gated; when enabled and
    affordable it spawns a logical child and STAGES funding (FUND_CHILD stays
    PENDING_APPROVAL — never auto-approved); cooldown blocks repeat spawns.
All hermetic: MockLedger, isolated test DB, no network, no key material.
"""
from __future__ import annotations

import pytest

from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from database import autonomy_kv_set, get_db


@pytest.fixture(autouse=True)
def _reset_colony(monkeypatch):
    from agents_store import ensure_agents_schema, seed_default_agent_if_needed
    from database import init_db
    from finance.mock_ledger import MockLedger
    import agents_store
    import replication

    init_db()
    monkeypatch.setattr(agents_store, "get_finance_adapter", lambda: MockLedger())
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        seed_default_agent_if_needed(cursor)
        replication.ensure_replication_schema(cursor)
        for table in (
            "replication_children",
            "child_lifecycle_events",
            "transactions",
            "whitelisted_addresses",
            "economy_ledger",
        ):
            cursor.execute(f"DELETE FROM {table}")
        conn.commit()
    for key in (f"colony_spawn_last_{DEFAULT_AGENT_ID}", "colony_reserves"):
        try:
            autonomy_kv_set(key, "")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    update_agent(
        DEFAULT_AGENT_ID,
        {
            "usdc_balance": 100.0,
            "sol_balance": 2.5,
            "bucket_reserve": 0.0,
            "bucket_agent_profit": 60.0,
            "budget_per_tx_usd": 20.0,
            "budget_hourly_usd": 30.0,
            "budget_daily_usd": 100.0,
            "is_paused": 0,
            "is_killed": 0,
            "status": "ALIVE",
        },
    )
    # MED-3: the global caps also bound the wallet-wide sum.
    from config import config
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 30.0)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 100.0)
    yield


def _growth_parent() -> None:
    """Parent in GROWTH mode (sufficient funds + profit, zero burn)."""
    update_agent(
        DEFAULT_AGENT_ID,
        {"usdc_balance": 100.0, "bucket_reserve": 0.0, "bucket_agent_profit": 60.0},
    )


# ── colony_financial_state ───────────────────────────────────────────────


def test_colony_state_sums_family():
    from economic_core.business import colony_financial_state
    from replication import prune_child, spawn_child

    c1 = spawn_child("col1", "mision 1", parent_id=DEFAULT_AGENT_ID, initial_usd=5.0)
    c2 = spawn_child("col2", "mision 2", parent_id=DEFAULT_AGENT_ID, initial_usd=7.0)
    state = colony_financial_state(DEFAULT_AGENT_ID)
    assert state["active_children"] == 2
    assert state["liquid_usdc"] == pytest.approx(100.0 + 5.0 + 7.0)
    assert state["parent_liquid_usdc"] == pytest.approx(100.0)
    prune_child(c1["agent_id"], "cleanup")
    prune_child(c2["agent_id"], "cleanup")


# ── affordability gates ──────────────────────────────────────────────────


def test_affordability_blocks_below_reserve_floor():
    from economic_core.business import can_parent_afford_child

    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 12.0, "bucket_reserve": 0.0})
    ok, reason = can_parent_afford_child(DEFAULT_AGENT_ID)
    assert ok is False
    assert "reserve floor" in reason


def test_affordability_blocks_below_post_funding_runway():
    from economic_core.business import can_parent_afford_child
    from economy import add_ledger_entry

    # $60 COST over 30 days → $2/day burn. Post-spawn liquid 90 / 2 = 45d < 60 → blocked.
    add_ledger_entry("COST", 60.0, "OPERATIONAL", "t", "burn test", DEFAULT_AGENT_ID)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 100.0, "bucket_reserve": 0.0})
    ok, reason = can_parent_afford_child(DEFAULT_AGENT_ID)
    assert ok is False
    assert "runway" in reason


def test_affordability_blocks_low_sol_gas(monkeypatch):
    from config import config
    from economic_core.business import can_parent_afford_child

    monkeypatch.setattr(config, "COLONY_MIN_SOL_GAS_RESERVE", 1.0)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 100.0, "sol_balance": 0.5})
    ok, reason = can_parent_afford_child(DEFAULT_AGENT_ID)
    assert ok is False
    assert "SOL gas" in reason


def test_affordability_blocks_seed_fraction(monkeypatch):
    from config import config
    from economic_core.business import can_parent_afford_child

    monkeypatch.setattr(config, "COLONY_MIN_RESERVE_AFTER_SPAWN_USDC", 0.0)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 12.0, "bucket_reserve": 0.0})
    # seed 10 / colony 12 = 0.83 > default cap 0.80 → blocked
    ok, reason = can_parent_afford_child(DEFAULT_AGENT_ID)
    assert ok is False
    assert "colony liquidity" in reason


def test_affordability_allows_healthy_growth():
    from economic_core.business import can_parent_afford_child

    ok, reason = can_parent_afford_child(DEFAULT_AGENT_ID)
    assert ok is True, reason


# ── governance cycle ─────────────────────────────────────────────────────


def _enable_gates(monkeypatch):
    from config import config

    monkeypatch.setattr(config, "COLONY_GOVERNANCE_ENABLED", True)
    monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", True)


def test_governance_noop_when_disabled():
    from agent_core.colony_governance import run_colony_governance_cycle
    from replication import list_children

    outcome = run_colony_governance_cycle(DEFAULT_AGENT_ID)
    assert outcome["enabled"] is False
    assert outcome["actions"] == []
    assert list_children(parent_id=DEFAULT_AGENT_ID, only_active=True) == []


def test_governance_stages_funding_on_decision(monkeypatch):
    from agent_core.colony_governance import run_colony_governance_cycle
    from replication import list_children

    _enable_gates(monkeypatch)
    _growth_parent()

    outcome = run_colony_governance_cycle(DEFAULT_AGENT_ID)
    assert outcome["enabled"] is True
    staged = [a for a in outcome["actions"] if a["kind"] == "SPAWN_STAGED"]
    assert len(staged) == 1, f"outcome={outcome}"

    children = list_children(parent_id=DEFAULT_AGENT_ID, only_active=True)
    assert len(children) == 1
    cid = children[0]["child_id"]

    with get_db() as conn:
        rows = conn.execute(
            "SELECT tx_type, status, amount FROM transactions WHERE tx_type = 'FUND_CHILD'"
        ).fetchall()
    assert len(rows) == 1
    assert rows[0]["status"] == "PENDING_APPROVAL"  # NEVER auto-approved
    assert rows[0]["amount"] == pytest.approx(10.0)
    # funding not applied yet: the child still holds only its spawn seed
    assert float(get_agent(cid)["usdc_balance"]) == pytest.approx(10.0)
    # lifecycle: SPAWNED → FUNDING (staged); the same cycle's health check may
    # already promote FUNDING → ALIVE because the seed cleared its floor.
    assert children[0]["status"] in ("SPAWNED", "FUNDING", "ALIVE")


def test_governance_cooldown_prevents_repeat_spawn(monkeypatch):
    from agent_core.colony_governance import run_colony_governance_cycle
    from replication import list_children

    _enable_gates(monkeypatch)
    _growth_parent()

    run_colony_governance_cycle(DEFAULT_AGENT_ID)
    outcome2 = run_colony_governance_cycle(DEFAULT_AGENT_ID)
    assert any("cooldown" in s for s in outcome2["skipped"])
    assert len(list_children(parent_id=DEFAULT_AGENT_ID, only_active=True)) == 1


def test_governance_respects_parent_budgets(monkeypatch):
    """If the seed does not fit the parent's per-tx budget, funding is DENIED
    (the child is still spawned as a logical row for the operator)."""
    from agent_core.colony_governance import run_colony_governance_cycle
    from replication import list_children

    _enable_gates(monkeypatch)
    _growth_parent()
    update_agent(DEFAULT_AGENT_ID, {"budget_per_tx_usd": 1.0})

    outcome = run_colony_governance_cycle(DEFAULT_AGENT_ID)
    denied = [a for a in outcome["actions"] if a["kind"] == "FUND_STAGING_DENIED"]
    assert len(denied) == 1, f"outcome={outcome}"
    with get_db() as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM transactions WHERE tx_type = 'FUND_CHILD'"
        ).fetchone()
    assert n["c"] == 0
    assert len(list_children(parent_id=DEFAULT_AGENT_ID, only_active=True)) == 1


def test_governance_safe_never_raises():
    from agent_core.colony_governance import run_colony_governance_safe

    res = run_colony_governance_safe(DEFAULT_AGENT_ID)
    assert isinstance(res, dict)
    assert "enabled" in res