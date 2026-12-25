import pytest
import time
import uuid
import threading
from database import get_db, init_db
from policy.models import AuthorizationStatus, AuthErrorCode
from policy.engine import authorize_and_lock_task, release_task_budget
from policy.sweeper import recover_orphaned_commitments

def _reset_policy_and_treasury():
    init_db()
    # Policy-engine checks now use the primary agent row inside the reservation
    # transaction, so reset that source of truth as well as the legacy mirror.
    from agents_store import DEFAULT_AGENT_ID
    from database import get_agent_state
    get_agent_state()
    with get_db() as conn:
        conn.execute("DELETE FROM economic_policies")
        conn.execute("DELETE FROM treasury_allocations")
        conn.execute("DELETE FROM task_authorizations")
        
        conn.execute("""
        INSERT INTO economic_policies (
            policy_id, autonomy_level, min_margin_percent, 
            max_task_budget_base_units, daily_spending_limit_base_units, 
            min_operating_reserve_base_units, updated_at
        ) VALUES ('default_policy', 2, 0.10, 50000000, 100000000, 100000000, ?)
        """, (time.time(),))

        conn.execute("""
        INSERT INTO treasury_allocations (
            id, total_balance_bu, virtual_seed_bu, on_chain_reconciled_bu,
            unallocated_onchain_funds_bu, operating_reserve_bu,
            profit_retained_bu, operating_budget_bu, committed_funds_bu, updated_at
        ) VALUES ('default_treasury', 500000000, 500000000, 0, 0, 100000000, 0, 400000000, 0, ?)
        """, (time.time(),))
        
        # Ensure the legacy mirror and primary multi-agent row are alive.
        conn.execute("UPDATE agent_state SET status = 'ALIVE', is_paused = 0")
        conn.execute(
            "UPDATE agents SET status = 'ALIVE', is_paused = 0, is_killed = 0 WHERE agent_id = ?",
            (DEFAULT_AGENT_ID,),
        )
        conn.commit()

def _seed_liquidated_revenue(task_id: str, usdc: float):
    """Phase 2A-C02c: profit may only count LIQUIDATED revenue — seed the
    settlement chain (PAID invoice linked to the task + realized_revenues row).
    """
    invoice_id = f"inv_{task_id}"
    now = time.time()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO invoices (invoice_id, task_id, amount, status, created_at, paid_at) "
            "VALUES (?, ?, ?, 'PAID', ?, ?)",
            (invoice_id, task_id, usdc, now, now),
        )
        conn.execute(
            "INSERT INTO realized_revenues (id, invoice_id, signature, amount_base_units, amount_usdc) "
            "VALUES (?, ?, ?, ?, ?)",
            (f"rr_{task_id}", invoice_id, f"sig_{task_id}",
             int(round(usdc * 1_000_000)), usdc),
        )
        conn.commit()

def _seed_liquidated_revenue(task_id: str, usdc: float):
    """Phase 2A-C02c: profit may only count LIQUIDATED revenue — seed the
    settlement chain (PAID invoice linked to the task + realized_revenues row).
    """
    invoice_id = f"inv_{task_id}"
    now = time.time()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO invoices (invoice_id, task_id, amount, status, created_at, paid_at) "
            "VALUES (?, ?, ?, 'PAID', ?, ?)",
            (invoice_id, task_id, usdc, now, now),
        )
        conn.execute(
            "INSERT INTO realized_revenues (id, invoice_id, signature, amount_base_units, amount_usdc) "
            "VALUES (?, ?, ?, ?, ?)",
            (f"rr_{task_id}", invoice_id, f"sig_{task_id}",
             int(round(usdc * 1_000_000)), usdc),
        )
        conn.commit()

@pytest.fixture(autouse=True)
def setup_teardown():
    _reset_policy_and_treasury()
    yield

def test_happy_path_authorization():
    task_id = f"test_{uuid.uuid4().hex}"
    # $10 cost, $15 revenue
    res = authorize_and_lock_task(task_id, None, 10.0, 15.0)
    assert res.status == AuthorizationStatus.AUTHORIZED
    assert res.budget_locked_bu == 10000000
    
    with get_db() as conn:
        t = conn.execute("SELECT * FROM treasury_allocations").fetchone()
        assert t["operating_budget_bu"] == 390000000
        assert t["committed_funds_bu"] == 10000000

def test_policy_tightened_before_reservation_lock_is_enforced(monkeypatch):
    import policy.engine as engine

    original_get_policy = engine.get_current_policy

    def snapshot_then_tighten():
        # Simulate a policy update between the initial snapshot and the
        # exclusive budget transaction.
        snapshot = original_get_policy()
        with get_db() as conn:
            conn.execute(
                "UPDATE economic_policies SET max_task_budget_base_units = 1, updated_at = ?",
                (time.time() + 1.0,),
            )
            conn.commit()
        return snapshot

    monkeypatch.setattr(engine, "get_current_policy", snapshot_then_tighten)
    task_id = f"policy_race_{uuid.uuid4().hex}"
    with get_db() as conn:
        before = dict(conn.execute(
            "SELECT operating_budget_bu, committed_funds_bu FROM treasury_allocations LIMIT 1"
        ).fetchone())

    result = authorize_and_lock_task(task_id, None, 10.0, 20.0)
    assert result.status == AuthorizationStatus.DENIED
    assert result.error_code == AuthErrorCode.EXCEEDS_TASK_LIMIT

    with get_db() as conn:
        after = dict(conn.execute(
            "SELECT operating_budget_bu, committed_funds_bu FROM treasury_allocations LIMIT 1"
        ).fetchone())
        assert conn.execute(
            """SELECT COUNT(*) FROM task_authorizations
               WHERE task_id = ? AND budget_locked_bu > 0
                 AND (status = 'AUTHORIZED' OR authorization_status = 'AUTHORIZED')""", (task_id,)
        ).fetchone()[0] == 0
    assert after == before


def test_pause_changed_after_precheck_blocks_atomic_reservation(monkeypatch):
    import policy.engine as engine
    from agents_store import DEFAULT_AGENT_ID

    # Materialize the primary agent row, then capture only its non-sensitive
    # pause/status flags so this test can restore its isolated DB state.
    from database import get_agent_state
    get_agent_state()
    with get_db() as conn:
        original = conn.execute(
            "SELECT status, is_paused, is_killed FROM agents WHERE agent_id = ?",
            (DEFAULT_AGENT_ID,),
        ).fetchone()
        original = dict(original)
        before = dict(conn.execute(
            "SELECT operating_budget_bu, committed_funds_bu FROM treasury_allocations LIMIT 1"
        ).fetchone())
        conn.execute("UPDATE agents SET is_paused = 1 WHERE agent_id = ?", (DEFAULT_AGENT_ID,))
        conn.commit()

    # Simulate the first, pre-lock state read observing ALIVE before the pause
    # arrives. The transaction must re-read the persisted state after locking.
    monkeypatch.setattr(
        engine,
        "get_agent_state",
        lambda: {"status": "ALIVE", "is_paused": 0, "is_killed": 0},
    )
    task_id = f"pause_race_{uuid.uuid4().hex}"
    try:
        result = authorize_and_lock_task(task_id, None, 1.0, 2.0)
        assert result.status == AuthorizationStatus.DENIED
        assert result.error_code == AuthErrorCode.AGENT_DISABLED
        with get_db() as conn:
            after = dict(conn.execute(
                "SELECT operating_budget_bu, committed_funds_bu FROM treasury_allocations LIMIT 1"
            ).fetchone())
            assert conn.execute(
                """SELECT COUNT(*) FROM task_authorizations
                   WHERE task_id = ? AND budget_locked_bu > 0
                     AND (status = 'AUTHORIZED' OR authorization_status = 'AUTHORIZED')""",
                (task_id,)
            ).fetchone()[0] == 0
        assert after == before
    finally:
        with get_db() as conn:
            conn.execute(
                "UPDATE agents SET status = ?, is_paused = ?, is_killed = ? WHERE agent_id = ?",
                (
                    original["status"],
                    original["is_paused"],
                    original["is_killed"],
                    DEFAULT_AGENT_ID,
                ),
            )
            conn.commit()


def test_authorization_rejects_client_id_that_conflicts_with_task_owner():
    task_id = f"owner_mismatch_{uuid.uuid4().hex}"
    owner = "persisted_owner"
    with get_db() as conn:
        conn.execute(
            "INSERT INTO tasks (id, status, created_at, client_id) VALUES (?, 'PENDING', ?, ?)",
            (task_id, time.time(), owner),
        )
        before = dict(conn.execute(
            "SELECT operating_budget_bu, committed_funds_bu FROM treasury_allocations LIMIT 1"
        ).fetchone())
        conn.commit()

    result = authorize_and_lock_task(
        task_id, None, 1.0, 2.0, client_id="different_client"
    )
    assert result.status == AuthorizationStatus.DENIED
    assert result.error_code == AuthErrorCode.DATABASE_ERROR

    with get_db() as conn:
        after = dict(conn.execute(
            "SELECT operating_budget_bu, committed_funds_bu FROM treasury_allocations LIMIT 1"
        ).fetchone())
        assert conn.execute(
            """SELECT COUNT(*) FROM task_authorizations
                   WHERE task_id = ? AND budget_locked_bu > 0
                     AND (status = 'AUTHORIZED' OR authorization_status = 'AUTHORIZED')""",
                (task_id,)
        ).fetchone()[0] == 0
    assert after == before


def test_internal_authorization_derives_client_identity_from_task():
    task_id = f"owned_{uuid.uuid4().hex}"
    owner = "client_owner_from_task"
    with get_db() as conn:
        conn.execute(
            "INSERT INTO tasks (id, status, created_at, client_id) VALUES (?, 'PENDING', ?, ?)",
            (task_id, time.time(), owner),
        )
        conn.commit()

    # Internal callers that omit client_id still need the authorization record
    # to carry the persisted task owner.
    result = authorize_and_lock_task(task_id, None, 1.0, 2.0)
    assert result.status == AuthorizationStatus.AUTHORIZED
    with get_db() as conn:
        row = conn.execute(
            "SELECT client_id FROM task_authorizations WHERE task_id = ?", (task_id,)
        ).fetchone()
    assert row["client_id"] == owner


def test_low_margin():
    task_id = f"test_{uuid.uuid4().hex}"
    # Cost $10, revenue $10.5 -> 5% margin (below 10%)
    res = authorize_and_lock_task(task_id, None, 10.0, 10.5)
    assert res.status == AuthorizationStatus.DENIED
    assert res.error_code == AuthErrorCode.LOW_MARGIN

def test_exceeds_task_limit():
    task_id = f"test_{uuid.uuid4().hex}"
    # Policy limit is 50,000,000 BU ($50). 
    res = authorize_and_lock_task(task_id, None, 60.0, 100.0)
    assert res.status == AuthorizationStatus.DENIED
    assert res.error_code == AuthErrorCode.EXCEEDS_TASK_LIMIT

def test_insufficient_budget():
    with get_db() as conn:
        conn.execute("UPDATE treasury_allocations SET operating_budget_bu = 5000000") # $5 available
        conn.commit()
    
    task_id = f"test_{uuid.uuid4().hex}"
    res = authorize_and_lock_task(task_id, None, 10.0, 20.0)
    assert res.status == AuthorizationStatus.DENIED
    assert res.error_code == AuthErrorCode.INSUFFICIENT_BUDGET

def test_stale_treasury():
    with get_db() as conn:
        # Set updated_at to 10 mins ago
        conn.execute("UPDATE treasury_allocations SET updated_at = ?", (time.time() - 600,))
        conn.commit()
    
    task_id = f"test_{uuid.uuid4().hex}"
    res = authorize_and_lock_task(task_id, None, 10.0, 20.0)
    assert res.status == AuthorizationStatus.DENIED
    assert res.error_code == AuthErrorCode.STALE_TREASURY_DATA

def test_concurrency_double_spend():
    # Treasury has $400 budget. We launch 50 threads trying to lock $10 each.
    # Total requested = $500. Only 40 should succeed.
    with get_db() as conn:
        conn.execute("PRAGMA journal_mode=WAL") # Enable concurrency

    results = []
    
    def worker():
        task_id = f"task_{uuid.uuid4().hex}"
        res = authorize_and_lock_task(task_id, None, 10.0, 20.0)
        results.append(res)
        
    threads = [threading.Thread(target=worker) for _ in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
        
    authorized = [r for r in results if r.status == AuthorizationStatus.AUTHORIZED]
    denied = [r for r in results if r.status == AuthorizationStatus.DENIED]
    
    # Due to SQLite limits on concurrent writes in some setups, we might get DATABASE_ERROR
    # on contention, but we must never OVERSPEND.
    assert len(authorized) <= 40
    
    with get_db() as conn:
        t = conn.execute("SELECT * FROM treasury_allocations").fetchone()
        assert t["committed_funds_bu"] == len(authorized) * 10000000
        assert t["operating_budget_bu"] == 400000000 - (len(authorized) * 10000000)

def test_release_task_budget():
    task_id = f"test_{uuid.uuid4().hex}"
    # $10 cost estimated, $20 rev -> budget locked
    authorize_and_lock_task(task_id, None, 10.0, 20.0)
    
    # Actual cost was $8, revenue $20 — but profit only counts LIQUIDATED
    # revenue (Phase 2A-C02c): seed the settlement chain first.
    _seed_liquidated_revenue(task_id, 20.0)
    release_task_budget(task_id, 8.0, 20.0)
    
    with get_db() as conn:
        t = conn.execute("SELECT * FROM treasury_allocations").fetchone()
        # $10 was locked. $8 used. $2 unused.
        # Initial budget was $400. After lock: $390. 
        # After release of $2 unused: $392 (392000000 BU)
        assert t["operating_budget_bu"] == 392000000
        assert t["committed_funds_bu"] == 0
        # Profit = 20 - 8 = 12 (12000000 BU)
        assert t["profit_retained_bu"] == 12000000

def test_sweeper_idempotency():
    task_id = f"test_{uuid.uuid4().hex}"
    with get_db() as conn:
        conn.execute("INSERT INTO tasks (id, status, created_at, completed_at) VALUES (?, 'RUNNING', 0, 0)", (task_id,))
        conn.commit()
    
    # Lock budget
    authorize_and_lock_task(task_id, None, 10.0, 20.0)
    
    # Initial state
    with get_db() as conn:
        t1 = conn.execute("SELECT * FROM treasury_allocations").fetchone()
        assert t1["committed_funds_bu"] == 10000000
        
    # Sweep
    recover_orphaned_commitments()
    
    with get_db() as conn:
        t2 = conn.execute("SELECT * FROM treasury_allocations").fetchone()
        # Funds should be recovered
        assert t2["committed_funds_bu"] == 0
        assert t2["operating_budget_bu"] == 400000000
        
        task = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
        assert task["status"] == "FAILED_ABORTED"
        
    # Sweep again (idempotent, shouldn't change anything)
    recover_orphaned_commitments()
    
    with get_db() as conn:
        t3 = conn.execute("SELECT * FROM treasury_allocations").fetchone()
        assert t3["committed_funds_bu"] == 0
        assert t3["operating_budget_bu"] == 400000000

# ─── ACCOUNTING INVARIANT TESTS (required by Phase 4 Final Audit) ───────────

def test_invariant_conservation_of_funds():
    """A) Conservation of funds: total = reserve + budget + committed + profit"""
    task_id = f"test_{uuid.uuid4().hex}"
    authorize_and_lock_task(task_id, None, 10.0, 20.0)
    
    with get_db() as conn:
        t = conn.execute("SELECT * FROM treasury_allocations").fetchone()
        total = t["total_balance_bu"]
        parts = t["operating_reserve_bu"] + t["operating_budget_bu"] + t["committed_funds_bu"] + t["profit_retained_bu"]
        # After lock: total=500M, reserve=100M, budget=390M, committed=10M, profit=0 → 500M=500M
        assert total == parts, f"Conservation violated: total={total}, parts={parts}"

def test_invariant_reserve_protection():
    """B) Reserve protection: total_balance never used below reserve"""
    with get_db() as conn:
        # Set balance to exactly reserve amount (100M)
        conn.execute("UPDATE treasury_allocations SET total_balance_bu = 100000000, operating_budget_bu = 0")
        conn.commit()
    
    task_id = f"test_{uuid.uuid4().hex}"
    res = authorize_and_lock_task(task_id, None, 1.0, 10.0)
    # Should be denied because total_balance == reserve (no room)
    assert res.status == AuthorizationStatus.DENIED

def test_invariant_no_negative_budget():
    """C) Available budget never goes negative"""
    from policy.engine import get_available_operating_budget
    with get_db() as conn:
        conn.execute("UPDATE treasury_allocations SET operating_budget_bu = 0")
        conn.commit()
    
    available = get_available_operating_budget()
    assert available >= 0

def test_invariant_no_double_commitment():
    """D) Same budget cannot be double-committed"""
    task_id_1 = f"test_{uuid.uuid4().hex}"
    task_id_2 = f"test_{uuid.uuid4().hex}"
    # Budget = 400 USDC. Each task requests $30. Both fit individually but together exceed if budget is drained.
    # Test: drain budget to $35, then try two $30 tasks simultaneously (only one fits).
    with get_db() as conn:
        conn.execute("UPDATE treasury_allocations SET operating_budget_bu = 35000000")
        conn.commit()
    res1 = authorize_and_lock_task(task_id_1, None, 30.0, 50.0)  # $30 cost, $50 revenue = 40% margin > 10%
    res2 = authorize_and_lock_task(task_id_2, None, 30.0, 50.0)
    # Only one should succeed — the other must be INSUFFICIENT_BUDGET
    authorized = [r for r in [res1, res2] if r.status == AuthorizationStatus.AUTHORIZED]
    denied = [r for r in [res1, res2] if r.status == AuthorizationStatus.DENIED]
    assert len(authorized) == 1, f"Expected exactly 1 authorized, got {len(authorized)}"
    assert len(denied) == 1, f"Expected exactly 1 denied, got {len(denied)}"
    assert denied[0].error_code == AuthErrorCode.INSUFFICIENT_BUDGET

def test_invariant_retained_profit_separation():
    """E) Retained profit is separate from operating budget"""
    task_id = f"test_{uuid.uuid4().hex}"
    authorize_and_lock_task(task_id, None, 10.0, 20.0)
    _seed_liquidated_revenue(task_id, 20.0)  # C-02c: profit needs liquidated revenue
    release_task_budget(task_id, 8.0, 20.0)  # profit = $12
    
    with get_db() as conn:
        t = conn.execute("SELECT * FROM treasury_allocations").fetchone()
        # Profit should be in retained_profit_bu, NOT added back to operating_budget_bu
        assert t["profit_retained_bu"] == 12000000
        # Operating budget should only have unused commitment returned ($2), not profit
        assert t["operating_budget_bu"] == 392000000

def test_invariant_no_automatic_reinvestment():
    """F) Retained profit is never automatically converted to operating budget"""
    task_id = f"test_{uuid.uuid4().hex}"
    authorize_and_lock_task(task_id, None, 10.0, 20.0)
    _seed_liquidated_revenue(task_id, 20.0)  # C-02c: profit needs liquidated revenue
    release_task_budget(task_id, 5.0, 20.0)  # actual_cost=$5, revenue=$20, profit=$15, unused=$5
    
    with get_db() as conn:
        t = conn.execute("SELECT * FROM treasury_allocations").fetchone()
        # Budget: 400 - 10 (locked) + 5 (unused returned) = 395
        assert t["operating_budget_bu"] == 395000000
        # Profit accumulated: $20 - $5 = $15 (stays in retained, NOT moved to operating_budget)
        assert t["profit_retained_bu"] == 15000000
        # Critically: operating_budget did NOT increase by profit amount
        # (if it had auto-reinvested, budget would be 395 + 15 = 410)
        assert t["operating_budget_bu"] != 410000000, "Profit was auto-reinvested — violation!"

def test_invariant_stale_treasury_fail_closed():
    """G) Stale treasury blocks all new authorizations"""
    with get_db() as conn:
        conn.execute("UPDATE treasury_allocations SET updated_at = ?", (time.time() - 700,))
        conn.commit()
    
    task_id = f"test_{uuid.uuid4().hex}"
    res = authorize_and_lock_task(task_id, None, 1.0, 10.0)
    assert res.status == AuthorizationStatus.DENIED
    assert res.error_code == AuthErrorCode.STALE_TREASURY_DATA

def _seed_paid_invoice_with_payment_proof(
    *,
    task_id: str,
    include_payment: bool = True,
    payment_amount_bu: int = 20_000_000,
    payment_mint: str = "TestUsdcMint111111111111111111111111111111111",
    payment_recipient: str | None = None,
    observed_memo: str | None = None,
    payment_slot: int | None = 123456,
    payment_finalized: bool = True,
    payment_status: str = "EXACT",
    payment_reconciliation_status: str = "RECONCILED",
):
    invoice_id = f"inv_{uuid.uuid4().hex}"
    signature = f"sig_{uuid.uuid4().hex}"
    now = time.time()
    recipient = "TestTreasuryAta111111111111111111111111111111111"
    stored_recipient = payment_recipient or recipient
    stored_memo = invoice_id if observed_memo is None else observed_memo
    expected_mint = "TestUsdcMint111111111111111111111111111111111"
    expected_amount_bu = 20_000_000
    with get_db() as conn:
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, task_id, customer_id, amount, currency, status,
                   created_at, paid_at, payment_network, payment_asset,
                   payment_address, expected_amount_base_units, expected_mint,
                   payment_status, payment_signature, confirmed_at, expires_at,
                   reconciliation_status
               ) VALUES (?, NULL, 'test-client', 20.0, 'USDC', 'PAID',
                         ?, ?, 'solana-devnet', 'USDC', ?, ?, ?, 'EXACT', ?, ?, NULL, 'RECONCILED')""",
            (invoice_id, now, now, recipient, expected_amount_bu, expected_mint, signature, now),
        )
        if include_payment:
            conn.execute(
                """INSERT INTO invoice_payments (
                       payment_id, invoice_id, signature, amount_base_units, mint,
                       recipient, observed_memo, slot, status, detected_at, finalized_at,
                       reconciliation_status, error_code
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)""",
                (
                    f"pay_{uuid.uuid4().hex}",
                    invoice_id,
                    signature,
                    payment_amount_bu,
                    payment_mint,
                    stored_recipient,
                    stored_memo,
                    payment_slot,
                    payment_status,
                    now,
                    now if payment_finalized else None,
                    payment_reconciliation_status,
                ),
            )
        conn.commit()
    return invoice_id


def test_invariant_payment_required_before_authorization():
    """A nonexistent invoice must not authorize work when payment is required."""
    task_id = f"test_{uuid.uuid4().hex}"
    res = authorize_and_lock_task(task_id, "nonexistent_invoice_xyz", 10.0, 20.0)
    assert res.status == AuthorizationStatus.DENIED
    assert res.error_code == AuthErrorCode.PAYMENT_REQUIRED


def test_paid_invoice_marker_without_payment_row_is_not_payment_proof():
    task_id = f"test_{uuid.uuid4().hex}"
    invoice_id = _seed_paid_invoice_with_payment_proof(task_id=task_id, include_payment=False)
    result = authorize_and_lock_task(task_id, invoice_id, 10.0, 20.0)
    assert result.status == AuthorizationStatus.DENIED
    assert result.error_code == AuthErrorCode.PAYMENT_REQUIRED
    with get_db() as conn:
        treasury = conn.execute("SELECT committed_funds_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        assert treasury["committed_funds_bu"] == 0


def test_finalized_reconciled_usdc_payment_proof_allows_authorization():
    task_id = f"test_{uuid.uuid4().hex}"
    invoice_id = _seed_paid_invoice_with_payment_proof(task_id=task_id)
    result = authorize_and_lock_task(task_id, invoice_id, 10.0, 20.0)
    assert result.status == AuthorizationStatus.AUTHORIZED
    assert result.budget_locked_bu == 10_000_000


@pytest.mark.parametrize(
    ("overrides",),
    [
        ({"payment_amount_bu": 19_000_000},),
        ({"payment_mint": "DifferentUsdcMint111111111111111111111111111"},),
        ({"payment_recipient": "DifferentTreasuryAta1111111111111111111111111"},),
        ({"observed_memo": "another-invoice"},),
        ({"payment_slot": None},),
        ({"payment_finalized": False},),
        ({"payment_status": "UNDERPAID"},),
        ({"payment_reconciliation_status": "ERROR"},),
    ],
)
def test_incomplete_or_mismatched_invoice_payment_proof_fails_closed(overrides):
    task_id = f"test_{uuid.uuid4().hex}"
    invoice_id = _seed_paid_invoice_with_payment_proof(task_id=task_id, **overrides)
    result = authorize_and_lock_task(task_id, invoice_id, 10.0, 20.0)
    assert result.status == AuthorizationStatus.DENIED
    assert result.error_code == AuthErrorCode.PAYMENT_REQUIRED
    with get_db() as conn:
        treasury = conn.execute("SELECT committed_funds_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        assert treasury["committed_funds_bu"] == 0


def test_inflated_budget_mirror_cannot_override_funding_equation():
    with get_db() as conn:
        conn.execute(
            """UPDATE treasury_allocations
               SET virtual_seed_bu = 105000000, on_chain_reconciled_bu = 0,
                   operating_reserve_bu = 100000000, committed_funds_bu = 0,
                   operating_budget_bu = 400000000, updated_at = ?""",
            (time.time(),),
        )
        conn.commit()

    task_id = f"test_{uuid.uuid4().hex}"
    result = authorize_and_lock_task(task_id, None, 10.0, 20.0)
    assert result.status == AuthorizationStatus.DENIED
    assert result.error_code == AuthErrorCode.INSUFFICIENT_BUDGET
    with get_db() as conn:
        treasury = conn.execute("SELECT committed_funds_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        assert treasury["committed_funds_bu"] == 0

def test_invariant_budget_lock_required_before_execution():
    """I) No lock = no execution: authorization must be recorded with budget_locked_bu > 0"""
    task_id = f"test_{uuid.uuid4().hex}"
    res = authorize_and_lock_task(task_id, None, 10.0, 20.0)
    assert res.status == AuthorizationStatus.AUTHORIZED
    assert res.budget_locked_bu > 0
    
    with get_db() as conn:
        auth = conn.execute(
            "SELECT * FROM task_authorizations WHERE task_id = ? AND status = 'AUTHORIZED'",
            (task_id,)
        ).fetchone()
        assert auth is not None
        assert auth["budget_locked_bu"] > 0

def test_profitable_task_accounting():
    """Full profitable task: revenue > cost → profit is positive, goes to retained"""
    task_id = f"test_{uuid.uuid4().hex}"
    authorize_and_lock_task(task_id, None, 10.0, 50.0)  # $10 cost, $50 revenue
    _seed_liquidated_revenue(task_id, 50.0)  # C-02c: profit needs liquidated revenue
    release_task_budget(task_id, 10.0, 50.0)  # Actual = estimated
    
    with get_db() as conn:
        t = conn.execute("SELECT * FROM treasury_allocations").fetchone()
        assert t["profit_retained_bu"] == 40000000  # $40 profit
        assert t["committed_funds_bu"] == 0

def test_loss_task_accounting():
    """Loss task: cost > revenue → profit is negative, retained decreases"""
    task_id = f"test_{uuid.uuid4().hex}"
    authorize_and_lock_task(task_id, None, 10.0, 5.0)  # NOTE: 5/10 = 50% margin > 10% min, passes policy
    # Wait — $10 cost, $5 revenue: margin = (5-10)/5 = -100%, will fail LOW_MARGIN
    # Use zero revenue (internal task) and simulate a loss on release:
    task_id2 = f"test_{uuid.uuid4().hex}"
    authorize_and_lock_task(task_id2, None, 10.0, 0.0)  # zero revenue internal task
    release_task_budget(task_id2, 10.0, 0.0)  # Actual = estimated; no liquidated revenue (C-02c) → profit = -10
    
    with get_db() as conn:
        t = conn.execute("SELECT * FROM treasury_allocations").fetchone()
        # profit_retained = 0 + (-10M) = -10M
        # This is an acceptable accounting outcome for internal tasks
        assert t["committed_funds_bu"] == 0
        # profit_retained can go negative for loss tasks (reflects true P&L)
        assert t["profit_retained_bu"] == -10000000

