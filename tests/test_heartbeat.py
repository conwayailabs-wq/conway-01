"""
tests/test_heartbeat.py
=======================
Phase 13F acceptance tests for Heartbeat + Survival Engine.

Zero blockchain interactions.
"""
from __future__ import annotations

import asyncio
import time
import pytest

from database import get_db, init_db
from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from economy import init_economy_schema
from economic_core.cognitive_cost import ensure_cognitive_cost_schema
from economic_core.persistence import save_runway_snapshot
from economic_core.runway import (
    RunwaySnapshot,
    AssetLiquidity,
    RunwayStatus,
    FinancialHealthState,
)

from agent_core.context import SurvivalTier
from agent_core.survival import get_survival_state
from agent_core.heartbeat import HeartbeatScheduler


def _fresh_db(starting_balance: float = 10.0) -> None:
    init_db()
    init_economy_schema()
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_cognitive_cost_schema(cursor)
        cursor.execute("DELETE FROM cognitive_cost_ledger")
        cursor.execute("DELETE FROM economy_ledger")
        cursor.execute("DELETE FROM realized_revenues")
        # Ensure runway snaps are clear
        cursor.execute("DROP TABLE IF EXISTS runway_snapshots")
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {
        "usdc_balance": starting_balance,
        "total_spent": 0.0,
        "bucket_operational": 0.0,
    })


def _mock_runway_snapshot(health: FinancialHealthState, runway_days: float, liquidity_usdc: float):
    # economic_core.persistence expects the table
    from economic_core.persistence import _ensure_schema
    _ensure_schema()

        
    # We patch runway generation for testing since it depends on actual ledger history
    snap = RunwaySnapshot(
        timestamp=time.time(),
        liquidity=[AssetLiquidity("USDC_BASE_UNITS", liquidity_usdc*1000000, liquidity_usdc*1000000, 0, 0, "UNMEASURED")],
        measured_burn_24h=1.0,
        measured_burn_7d=7.0,
        measured_burn_30d=30.0,
        runway_basis_days=30,
        unmeasured_cost_categories=[],
        runway_days_measured=runway_days,
        runway_status=RunwayStatus.MEASURED,
        financial_health=health
    )
    return snap


# --- SURVIVAL ENGINE TESTS ---

def test_tcf01_survival_normal(monkeypatch):
    _fresh_db()
    monkeypatch.setattr("agent_core.survival.generate_financial_snapshot", 
                        lambda: _mock_runway_snapshot(FinancialHealthState.HEALTHY, 40.0, 100.0))
    state = get_survival_state()
    assert state["tier"] == SurvivalTier.NORMAL.value
    assert state["runway"] == 40.0

def test_tcf02_survival_low_compute(monkeypatch):
    _fresh_db()
    monkeypatch.setattr("agent_core.survival.generate_financial_snapshot", 
                        lambda: _mock_runway_snapshot(FinancialHealthState.WARNING, 15.0, 50.0))
    state = get_survival_state()
    assert state["tier"] == SurvivalTier.LOW_COMPUTE.value

def test_tcf03_survival_critical(monkeypatch):
    _fresh_db()
    monkeypatch.setattr("agent_core.survival.generate_financial_snapshot", 
                        lambda: _mock_runway_snapshot(FinancialHealthState.CRITICAL, 5.0, 10.0))
    state = get_survival_state()
    assert state["tier"] == SurvivalTier.CRITICAL.value

def test_tcf04_survival_dead(monkeypatch):
    _fresh_db()
    monkeypatch.setattr("agent_core.survival.generate_financial_snapshot", 
                        lambda: _mock_runway_snapshot(FinancialHealthState.CRITICAL, 0.0, 0.0))
    state = get_survival_state()
    assert state["tier"] == SurvivalTier.DEAD.value


# --- HEARTBEAT SCHEDULER TESTS ---

@pytest.mark.anyio
async def test_tcf05_heartbeat_autonomous_execution(monkeypatch):
    _fresh_db()
    monkeypatch.setattr("agent_core.survival.generate_financial_snapshot", 
                        lambda: _mock_runway_snapshot(FinancialHealthState.HEALTHY, 40.0, 100.0))
    
    scheduler = HeartbeatScheduler(base_interval_sec=0.1)
    await scheduler.start()
    
    # Let it run for a bit
    await asyncio.sleep(0.15)
    await scheduler.stop()
    
    # Must have executed at least once, causing a cognitive cost entry
    with get_db() as conn:
        count = conn.execute("SELECT COUNT(*) as n FROM cognitive_cost_ledger").fetchone()["n"]
    assert count > 0

@pytest.mark.anyio
async def test_tcf06_heartbeat_no_overlap(monkeypatch):
    _fresh_db()
    monkeypatch.setattr("agent_core.survival.generate_financial_snapshot", 
                        lambda: _mock_runway_snapshot(FinancialHealthState.HEALTHY, 40.0, 100.0))
    
    # We will mock the core to sleep long enough to cause an overlap
    scheduler = HeartbeatScheduler(base_interval_sec=0.01)
    
    call_count = 0
    async def mock_run_full_turn(ctx):
        nonlocal call_count
        call_count += 1
        await asyncio.sleep(0.1) # Simulate slow agent
        return None

    # Patch the thread dispatcher to run our async mock instead
    monkeypatch.setattr("asyncio.to_thread", lambda fn, *args: mock_run_full_turn(*args))
    
    await scheduler.start()
    await asyncio.sleep(0.15)
    await scheduler.stop()
    
    # In 150ms with a 10ms interval, it would run 15 times normally.
    # But because it locks and takes 100ms per run, it should only run 1 or 2 times.
    assert call_count <= 2

@pytest.mark.anyio
async def test_tcf07_heartbeat_dead_stops_scheduler(monkeypatch):
    _fresh_db()
    monkeypatch.setattr("agent_core.survival.generate_financial_snapshot", 
                        lambda: _mock_runway_snapshot(FinancialHealthState.CRITICAL, 0.0, 0.0))
    
    scheduler = HeartbeatScheduler(base_interval_sec=0.01)
    await scheduler.start()
    await asyncio.sleep(0.1) # It should stop itself very quickly
    
    assert scheduler._task.done() or scheduler._stop_event.is_set()
    
    with get_db() as conn:
        count = conn.execute("SELECT COUNT(*) as n FROM cognitive_cost_ledger").fetchone()["n"]
    assert count == 0 # DEAD -> cost=0, no steps

@pytest.mark.anyio
async def test_tcf08_heartbeat_exception_safety(monkeypatch):
    _fresh_db()
    monkeypatch.setattr("agent_core.survival.generate_financial_snapshot", 
                        lambda: _mock_runway_snapshot(FinancialHealthState.HEALTHY, 40.0, 100.0))
    
    scheduler = HeartbeatScheduler(base_interval_sec=0.01)
    
    async def mock_run_full_turn(ctx):
        raise ValueError("Agent crashed hard!")

    monkeypatch.setattr("asyncio.to_thread", lambda fn, *args: mock_run_full_turn(*args))
    
    await scheduler.start()
    await asyncio.sleep(0.05)
    # The loop should still be running despite the exception inside
    assert not scheduler._task.done()
    await scheduler.stop()


# --- SECURITY & ISOLATION TESTS (14-19) ---

@pytest.mark.anyio
async def test_tcf09_16_security_constraints(monkeypatch):
    broadcasts = []
    def _forbidden_broadcast(*args, **kwargs):
        broadcasts.append("BROADCAST")
        raise AssertionError("Broadcast attempted!")

    monkeypatch.setattr("chain.broadcast.confirm_transfer", _forbidden_broadcast, raising=False)
    monkeypatch.setattr("agent_core.survival.generate_financial_snapshot", 
                        lambda: _mock_runway_snapshot(FinancialHealthState.HEALTHY, 40.0, 100.0))
    
    import os
    assert os.environ.get("ALLOW_ONCHAIN_BROADCAST", "false").lower() == "false"
    
    _fresh_db()
    
    scheduler = HeartbeatScheduler(base_interval_sec=0.05)
    
    # Ensure no private key
    assert not hasattr(scheduler.core, "private_key")
    assert not hasattr(scheduler.core, "wallet")
    
    await scheduler.start()
    await asyncio.sleep(0.1)
    await scheduler.stop()
    
    assert not broadcasts
    
    # Ensure production DB isolation (we use temporary SQLite schema)
    with get_db() as conn:
        rev_count = conn.execute("SELECT COUNT(*) AS n FROM realized_revenues").fetchone()["n"]
    assert rev_count == 0
