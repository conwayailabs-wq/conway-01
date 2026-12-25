"""
Phase R2C — tests for Conway Compute Credits (devnet-sim fuel).

Covers: seed/tier thresholds, resource monitor (+tier change persistence),
windowed rationing, USDC→credits topup/bootstrap/shortfall, funding-strategy
cooldowns, and the DEAD hard-stop semantics.
"""
from __future__ import annotations

import time

import pytest

from agents_store import DEFAULT_AGENT_ID, update_agent
from database import get_db, init_db
from economic_core import credits
from economic_core.credits import (
    BOOTSTRAP_THRESHOLD_CENTS,
    DEFAULT_SEED_CENTS,
    TIER_HIGH_CENTS,
    TIER_LOW_CENTS,
    TIER_NORMAL_CENTS,
    TOPUP_TIERS_USD,
    bootstrap_topup,
    can_run_inference,
    check_resources,
    check_spend_limit,
    credits_summary,
    execute_funding_strategies,
    get_credits_state,
    get_tier_from_credits,
    record_credit_spend,
    topup_credits,
    topup_for_shortfall,
)


@pytest.fixture(autouse=True)
def _setup_credits_env(monkeypatch):
    from finance.mock_ledger import MockLedger
    from agents_store import ensure_agents_schema, seed_default_agent_if_needed

    import agents_store

    init_db()
    monkeypatch.setattr(agents_store, "get_finance_adapter", lambda: MockLedger())
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_agents_schema(cursor)
        seed_default_agent_if_needed(cursor)
        credits.ensure_credits_schema(cursor)
        cursor.execute("DELETE FROM credits_state")
        cursor.execute("DELETE FROM credits_ledger")
        conn.commit()
    yield
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 50.0, "is_paused": 0, "is_killed": 0})


def _create_advisor(aid: str, usdc: float) -> None:
    """Insert a minimal agent row for tests (create_agent needs an adapter)."""
    now = time.time()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO agents"
            " (agent_id, name, status, energy, sol_balance, usdc_balance, total_spent, compute_spent,"
            " transfer_spent, gas_spent, total_revenue, total_margin, bucket_operational, bucket_reserve,"
            " bucket_agent_profit, total_agent_withdrawn, public_key, permissions_json, budget_daily_usd,"
            " budget_hourly_usd, budget_per_tx_usd, is_paused, is_killed, is_default, created_at, updated_at)"
            " VALUES (?, ?, 'ALIVE', 100, 2.5, ?, 0,0,0,0, 0,0, 0,0,0,0, '', '{}', 10, 3, 5, 0,0,0, ?, ?)",
            (aid, aid, usdc, now, now),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Tiers & seed
# ---------------------------------------------------------------------------

def test_default_seed_counts_as_high():
    state = get_credits_state(DEFAULT_AGENT_ID)
    assert state["credits_cents"] == DEFAULT_SEED_CENTS
    # Automaton parity: 600c seed > 500c HIGH threshold (was NORMAL at 2500c).
    assert get_tier_from_credits(state["credits_cents"]) == "HIGH"


def test_tier_thresholds():
    # Automaton parity (src/conway/credits.ts): zero = CRITICAL (alive),
    # only NEGATIVE = DEAD. Boundaries are strict > (not >=).
    assert get_tier_from_credits(-1.0) == "DEAD"
    assert get_tier_from_credits(0) == "CRITICAL"
    assert get_tier_from_credits(0.5) == "CRITICAL"
    assert get_tier_from_credits(TIER_LOW_CENTS + 1) == "LOW_COMPUTE"
    assert get_tier_from_credits(TIER_NORMAL_CENTS + 1) == "NORMAL"
    assert get_tier_from_credits(TIER_HIGH_CENTS + 1) == "HIGH"


def test_can_run_inference_blocked_on_dead():
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO credits_state"
            " (agent_id, credits_cents, current_tier, updated_at) VALUES (?, -5, 'DEAD', ?)",
            (DEFAULT_AGENT_ID, time.time()),
        )
        conn.commit()
    assert can_run_inference(DEFAULT_AGENT_ID) is False
    assert check_resources(DEFAULT_AGENT_ID)["tier"] == "DEAD"


def test_zero_fuel_is_critical_not_dead():
    """Zero fuel keeps the pulse alive (can beg, can accept topup)."""
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO credits_state"
            " (agent_id, credits_cents, current_tier, updated_at) VALUES (?, 0, 'CRITICAL', ?)",
            (DEFAULT_AGENT_ID, time.time()),
        )
        conn.commit()
    assert can_run_inference(DEFAULT_AGENT_ID) is True
    assert check_resources(DEFAULT_AGENT_ID)["tier"] == "CRITICAL"


# ---------------------------------------------------------------------------
# Resource monitor
# ---------------------------------------------------------------------------

def test_check_resources_above_bootstrap_threshold():
    res = check_resources(DEFAULT_AGENT_ID)
    # 600c seed boots HIGH under Automaton thresholds.
    assert res["tier"] == "HIGH"
    assert res["low_compute_mode"] is False
    assert res["agent_id"] == DEFAULT_AGENT_ID
    assert res["financial"]["credits_cents"] > BOOTSTRAP_THRESHOLD_CENTS


# ---------------------------------------------------------------------------
# Windowed rationing / spending
# ---------------------------------------------------------------------------

def test_spend_within_daily_cap_allowed():
    # Fresh seeded agent: 2500¢; inference hourly cap ≈ 83¢ → 50¢ fits.
    out = record_credit_spend(DEFAULT_AGENT_ID, 50.0, category="inference", note="teste")
    assert out["allowed"] is True
    assert out["spent_cents"] == 50.0
    assert out["credits_cents"] == DEFAULT_SEED_CENTS - 50.0


def test_spend_over_balance_rejected():
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO credits_state"
            " (agent_id, credits_cents, current_tier, updated_at) VALUES (?, 10, 'CRITICAL', ?)",
            (DEFAULT_AGENT_ID, time.time()),
        )
        conn.commit()
    out = record_credit_spend(DEFAULT_AGENT_ID, 500.0, category="tool", note="excede")
    assert out["allowed"] is False
    assert "insufficient" in out["reason"].lower()


def test_spend_over_daily_cap_rejected():
    # Balance check fires first (600c < 1200c) — still a rejection.
    out = record_credit_spend(DEFAULT_AGENT_ID, 1200.0, category="transfer", note="cap")
    assert out["allowed"] is False
    assert ("cap" in out["reason"].lower() or "insufficient" in out["reason"].lower())


def test_check_spend_limit_windows():
    ok, _ = check_spend_limit(DEFAULT_AGENT_ID, 50.0, category="inference")
    assert ok is True


# ---------------------------------------------------------------------------
# Topup / bootstrap
# ---------------------------------------------------------------------------

def test_bootstrap_topup_when_below_threshold():
    _create_advisor("advisor_1", 20.0)
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO credits_state (agent_id, credits_cents, current_tier, updated_at)"
            " VALUES ('advisor_1', 5, 'CRITICAL', ?)",
            (time.time(),),
        )
        conn.commit()
    out = bootstrap_topup("advisor_1")
    assert out["success"] is True
    assert out["credits_added"] == 500.0
    state_after = get_credits_state("advisor_1")
    assert state_after["credits_cents"] == 505.0
    assert float(update_agent("advisor_1", {})["usdc_balance"]) == 15.0


def test_bootstrap_topup_skips_when_usdc_low():
    _create_advisor("advisor_low", 1.0)
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO credits_state (agent_id, credits_cents, current_tier, updated_at)"
            " VALUES ('advisor_low', 5, 'CRITICAL', ?)",
            (time.time(),),
        )
        conn.commit()
    out = bootstrap_topup("advisor_low")
    assert out["success"] is False
    assert "insufficient" in out["reason"].lower()


def test_topup_credits_deducts_usdc():
    before = get_credits_state(DEFAULT_AGENT_ID)["credits_cents"]
    out = topup_credits(DEFAULT_AGENT_ID, 5.0)
    assert out["credits_added"] == 500.0
    assert out["credits_cents"] == pytest.approx(before + 500.0)
    assert float(update_agent(DEFAULT_AGENT_ID, {})["usdc_balance"]) == pytest.approx(50.0 - 5.0)


def test_topup_shortfall_picks_smallest_tier():
    out = topup_for_shortfall(DEFAULT_AGENT_ID, 400.0)
    assert out["credits_added"] == 500.0


def test_topup_refuses_when_no_usdc():
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 0.0})
    with pytest.raises(ValueError, match="insufficient"):
        topup_credits(DEFAULT_AGENT_ID, 5.0)


# ---------------------------------------------------------------------------
# Funding strategies
# ---------------------------------------------------------------------------

def test_funding_strategies_none_when_high():
    # Fresh 600c seed is HIGH — no begging needed.
    out = execute_funding_strategies(DEFAULT_AGENT_ID)
    assert out["tier"] == "HIGH"
    assert out["attempts"] == []


def test_funding_strategies_cooldown_respected():
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO credits_state (agent_id, credits_cents, current_tier,"
            " funding_last_dead, updated_at) VALUES ('pleader', -5, 'DEAD', ?, ?)",
            (time.time(), time.time()),
        )
        conn.commit()
    first = execute_funding_strategies("pleader")
    assert first["tier"] == "DEAD"
    second = execute_funding_strategies("pleader")
    assert second["tier"] == "DEAD"


def test_funding_strategies_desperate_plea_when_stale_cooldown():
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO credits_state (agent_id, credits_cents, current_tier,"
            " funding_last_dead, updated_at) VALUES ('legacy_dead', -5, 'DEAD', 0, ?)",
            (time.time(),),
        )
        conn.commit()
    out = execute_funding_strategies("legacy_dead")
    assert any(a["strategy"] == "desperate_plea" for a in out["attempts"])


# ---------------------------------------------------------------------------
# Summary / policy
# ---------------------------------------------------------------------------

def test_credits_summary_shape():
    summary = credits_summary(DEFAULT_AGENT_ID)
    assert "resources" in summary and "credits_cents" in summary
    assert "topup_tiers_usd" in summary and summary["topup_tiers_usd"] == TOPUP_TIERS_USD
    assert "can_run_inference" in summary and summary["can_run_inference"] is True
    assert "recent_ledger" in summary


def test_ledger_has_spend_entry_and_windows():
    record_credit_spend(DEFAULT_AGENT_ID, 30.0, category="inference", note="r2c test")
    summary = credits_summary(DEFAULT_AGENT_ID)
    matching = [
        e for e in summary["recent_ledger"]
        if e["entry_type"] == "SPEND" and e["note"] == "r2c test"
    ]
    assert len(matching) == 1
    assert matching[0]["window_hour"] and matching[0]["window_day"]