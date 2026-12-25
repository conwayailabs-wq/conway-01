"""
Phase 6D.1 — Liquidity Truth Validation (adversarial tests).

Proves that:
  - Virtual seed NEVER inflates real liquidity, runway, profit, or health.
  - On-chain reconciled funds are the ONLY source of real eligible liquidity.
  - Unallocated funds cannot become invoice revenue by appearing in the balance.
  - Operating reserve and committed funds are always excluded from spendable liquidity.
  - Negative liquidity is reported truthfully and never clamped.
  - Zero burn produces UNKNOWN/INSUFFICIENT_DATA not fabricated runway.
  - Receiving a real reconciled payment DOES increase eligible liquidity.
  - The invariant holds mathematically: available = on_chain_reconciled - reserve - committed.
"""
import time
import pytest
from database import get_db, init_db
from metering.persistence import _ensure_schema as _ensure_metering
from economic_core.persistence import _ensure_schema as _ensure_runway_schema
from economic_core.runway import (
    calculate_available_liquidity,
    generate_financial_snapshot,
    RunwayStatus,
    FinancialHealthState,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _reset_db():
    init_db()
    _ensure_runway_schema()
    _ensure_metering()
    with get_db() as conn:
        conn.execute("DELETE FROM runway_snapshots")
        conn.execute("DELETE FROM task_resource_usage")
        conn.execute("DELETE FROM task_steps")
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM treasury_allocations")
        # Phase E1: the unified spend ledger is now a burn source for the
        # runway; isolate it per-test too (table may not exist yet — guard).
        try:
            conn.execute("DELETE FROM unified_spend_ledger")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.commit()


def _setup_treasury(
    total_bu=0,
    seed_bu=0,
    onchain_bu=0,
    unalloc_bu=0,
    reserve_bu=0,
    committed_bu=0,
):
    with get_db() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO treasury_allocations (
                id, total_balance_bu, virtual_seed_bu, on_chain_reconciled_bu,
                unallocated_onchain_funds_bu, operating_reserve_bu,
                profit_retained_bu, operating_budget_bu, committed_funds_bu, updated_at
            ) VALUES ('default_treasury', ?, ?, ?, ?, ?, 0, 0, ?, ?)
            """,
            (total_bu, seed_bu, onchain_bu, unalloc_bu, reserve_bu, committed_bu, time.time()),
        )
        conn.commit()


def _setup_old_task():
    """Set up a task > 30d ago so burn window has sufficient history."""
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO tasks (id, title, status, planning_cost_usd, completed_at) VALUES ('t_hist', 'hist', 'COMPLETED', 0.0, ?)",
            (time.time() - 40 * 86400,),
        )
        conn.commit()


@pytest.fixture(autouse=True)
def reset():
    _reset_db()
    yield


# ---------------------------------------------------------------------------
# 1. Invariant: available = on_chain_reconciled - reserve - committed
# ---------------------------------------------------------------------------

def test_liquidity_invariant_base():
    """Mathematical invariant must hold for positive available amount."""
    _setup_treasury(onchain_bu=1_000_000_000, reserve_bu=100_000_000, committed_bu=50_000_000)
    liqs = calculate_available_liquidity()
    liq = liqs[0]
    expected = 1_000_000_000 - 100_000_000 - 50_000_000
    assert liq.available_amount == expected


def test_liquidity_invariant_negative_not_clamped():
    """Negative available must be reported truthfully — never clamped to 0."""
    _setup_treasury(onchain_bu=0, reserve_bu=100_000_000, committed_bu=0)
    liqs = calculate_available_liquidity()
    liq = liqs[0]
    assert liq.available_amount == -100_000_000  # reserve exceeds real funds


def test_liquidity_invariant_no_double_counting():
    """Reserve and committed are separate deductions, not additive inflation."""
    _setup_treasury(onchain_bu=300_000_000, reserve_bu=100_000_000, committed_bu=100_000_000)
    liqs = calculate_available_liquidity()
    assert liqs[0].available_amount == 100_000_000  # 300 - 100 - 100 = 100


# ---------------------------------------------------------------------------
# 2. Virtual seed — adversarial tests
# ---------------------------------------------------------------------------

def test_virtual_seed_excluded_from_total_real():
    """Virtual seed must NEVER appear in total_amount of real liquidity."""
    _setup_treasury(
        total_bu=1_000_000_000,
        seed_bu=1_000_000_000,   # entire balance is virtual
        onchain_bu=0,
        reserve_bu=0,
        committed_bu=0,
    )
    liqs = calculate_available_liquidity()
    liq = liqs[0]
    assert liq.total_amount == 0          # only on_chain counts
    assert liq.available_amount == 0


def test_virtual_seed_increase_does_not_improve_liquidity():
    """Doubling virtual seed must not change any real liquidity figure."""
    _setup_treasury(onchain_bu=0, seed_bu=500_000_000, reserve_bu=0, committed_bu=0)
    liqs_before = calculate_available_liquidity()
    avail_before = liqs_before[0].available_amount if liqs_before else None

    _setup_treasury(onchain_bu=0, seed_bu=999_999_999, reserve_bu=0, committed_bu=0)
    liqs_after = calculate_available_liquidity()
    avail_after = liqs_after[0].available_amount if liqs_after else None

    assert avail_before == avail_after  # seed increase had zero effect


def test_virtual_seed_does_not_improve_runway():
    """Increasing virtual seed must not improve runway_days_measured or health."""
    _setup_old_task()
    _setup_treasury(onchain_bu=0, seed_bu=500_000_000, reserve_bu=0, committed_bu=0)
    snap1 = generate_financial_snapshot()

    _setup_treasury(onchain_bu=0, seed_bu=999_999_999_999, reserve_bu=0, committed_bu=0)
    snap2 = generate_financial_snapshot()

    assert snap1.runway_days_measured == snap2.runway_days_measured
    assert snap1.financial_health == snap2.financial_health


def test_virtual_seed_cannot_satisfy_operating_reserve():
    """Virtual seed should NOT make the treasury appear liquid enough to cover its reserve."""
    _setup_treasury(onchain_bu=0, seed_bu=500_000_000, reserve_bu=100_000_000)
    liqs = calculate_available_liquidity()
    # available = 0 (onchain) - 100M (reserve) = -100M
    assert liqs[0].available_amount < 0


def test_virtual_seed_does_not_count_as_profit():
    """Virtual seed should never appear in revenue or profit calculations."""
    from economic_core.runway import RunwaySnapshot
    _setup_old_task()
    _setup_treasury(total_bu=500_000_000, seed_bu=500_000_000, onchain_bu=0)
    snap = generate_financial_snapshot()
    # With zero real on-chain liquidity and zero burn, status should be NO_MEASURED_BURN
    # (or INSUFFICIENT_DATA if not enough tasks). Either way it must NOT be HEALTHY.
    assert snap.financial_health != FinancialHealthState.HEALTHY


# ---------------------------------------------------------------------------
# 3. Real on-chain payment DOES improve eligible liquidity
# ---------------------------------------------------------------------------

def test_real_onchain_payment_increases_liquidity():
    """Simulates a reconciled on-chain payment arriving and improving available liquidity."""
    _setup_treasury(onchain_bu=0, seed_bu=0, reserve_bu=0, committed_bu=0)
    before = calculate_available_liquidity()[0].available_amount

    # Simulate reconciliation: on_chain_reconciled increases
    with get_db() as conn:
        conn.execute(
            "UPDATE treasury_allocations SET on_chain_reconciled_bu = ? WHERE id = 'default_treasury'",
            (500_000_000,),
        )
        conn.commit()

    after = calculate_available_liquidity()[0].available_amount
    assert after > before
    assert after == 500_000_000


def test_real_onchain_payment_can_turn_negative_liquidity_positive():
    """Treasury in deficit (reserve > onchain) becomes positive after real payment arrives."""
    _setup_treasury(onchain_bu=0, seed_bu=0, reserve_bu=100_000_000, committed_bu=0)
    before = calculate_available_liquidity()[0].available_amount
    assert before < 0

    with get_db() as conn:
        conn.execute(
            "UPDATE treasury_allocations SET on_chain_reconciled_bu = 200000000 WHERE id = 'default_treasury'"
        )
        conn.commit()

    after = calculate_available_liquidity()[0].available_amount
    assert after == 100_000_000  # 200 - 100 reserve


# ---------------------------------------------------------------------------
# 4. Unallocated funds cannot become invoice revenue unilaterally
# ---------------------------------------------------------------------------

def test_unallocated_funds_not_in_available_liquidity():
    """Unallocated on-chain funds should not be included in eligible liquidity pool."""
    _setup_treasury(
        onchain_bu=0,
        unalloc_bu=999_999_999,   # large unallocated balance
        seed_bu=0,
        reserve_bu=0,
        committed_bu=0,
    )
    liqs = calculate_available_liquidity()
    # total_amount should be 0 (only on_chain_reconciled counts)
    assert liqs[0].total_amount == 0
    assert liqs[0].available_amount == 0


def test_unallocated_funds_appearance_does_not_trigger_revenue():
    """Increasing unallocated_onchain_funds_bu alone doesn't change available liquidity."""
    _setup_treasury(onchain_bu=200_000_000, unalloc_bu=0, reserve_bu=0, committed_bu=0)
    avail_before = calculate_available_liquidity()[0].available_amount

    with get_db() as conn:
        conn.execute(
            "UPDATE treasury_allocations SET unallocated_onchain_funds_bu = 999999999 WHERE id = 'default_treasury'"
        )
        conn.commit()

    avail_after = calculate_available_liquidity()[0].available_amount
    assert avail_before == avail_after  # unallocated change had no effect


# ---------------------------------------------------------------------------
# 5. Operating reserve and committed funds excluded from spendable
# ---------------------------------------------------------------------------

def test_reserve_excluded_from_spendable():
    _setup_treasury(onchain_bu=500_000_000, reserve_bu=200_000_000, committed_bu=0)
    liq = calculate_available_liquidity()[0]
    assert liq.reserved_amount == 200_000_000
    assert liq.available_amount == 300_000_000  # 500 - 200


def test_committed_funds_excluded_from_spendable():
    _setup_treasury(onchain_bu=500_000_000, reserve_bu=0, committed_bu=150_000_000)
    liq = calculate_available_liquidity()[0]
    assert liq.committed_amount == 150_000_000
    assert liq.available_amount == 350_000_000  # 500 - 150


def test_reserve_and_committed_both_excluded():
    _setup_treasury(onchain_bu=500_000_000, reserve_bu=100_000_000, committed_bu=50_000_000)
    liq = calculate_available_liquidity()[0]
    assert liq.available_amount == 350_000_000


# ---------------------------------------------------------------------------
# 6. Zero burn -> NO_MEASURED_BURN, not fabricated runway
# ---------------------------------------------------------------------------

def test_zero_burn_yields_no_measured_burn():
    """With 30d of history but zero actual spend, runway must not be fabricated."""
    _setup_old_task()  # history exists
    _setup_treasury(onchain_bu=1_000_000_000, reserve_bu=0, committed_bu=0)
    snap = generate_financial_snapshot()
    assert snap.runway_status == RunwayStatus.NO_MEASURED_BURN
    # Runway days should be 0.0 (not Inf, not fabricated)
    assert snap.runway_days_measured == 0.0


def test_insufficient_history_yields_unknown():
    """No completed tasks -> INSUFFICIENT_DATA, not a number."""
    _setup_treasury(onchain_bu=1_000_000_000, reserve_bu=0, committed_bu=0)
    # No tasks at all
    snap = generate_financial_snapshot()
    assert snap.runway_status in (RunwayStatus.INSUFFICIENT_DATA, RunwayStatus.NO_MEASURED_BURN)
    assert snap.financial_health in (FinancialHealthState.UNKNOWN, FinancialHealthState.CRITICAL)


# ---------------------------------------------------------------------------
# 7. No mocked oracle — valuation stays UNMEASURED
# ---------------------------------------------------------------------------

def test_no_mocked_usd_oracle():
    """Asset liquidity must never carry a fabricated USD valuation."""
    _setup_treasury(onchain_bu=1_000_000_000, reserve_bu=0, committed_bu=0)
    liqs = calculate_available_liquidity()
    for liq in liqs:
        assert liq.valuation_status == "UNMEASURED"


# ---------------------------------------------------------------------------
# 8. Security — no signing or broadcast in economic_core
# ---------------------------------------------------------------------------

def test_no_signing_in_economic_core():
    import economic_core.runway as runway_mod
    import economic_core.persistence as persist_mod
    import inspect
    for mod in [runway_mod, persist_mod]:
        src = inspect.getsource(mod)
        for banned in ["sendTransaction", "sendRawTransaction", "sign_transaction", "Keypair", "private_key"]:
            assert banned not in src, f"Security violation: '{banned}' in {mod.__name__}"


def test_no_autonomous_spending_path():
    """generate_financial_snapshot must not authorize any task, payment, or wallet op."""
    import economic_core.runway as runway_mod
    import inspect
    src = inspect.getsource(runway_mod)
    for banned_call in ["authorize_task_execution", "stage_usdc_transfer", "approve_transaction", "wallet"]:
        assert banned_call not in src, f"Autonomous spending path found: '{banned_call}'"
