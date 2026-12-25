"""
tests/test_property_invariants.py — Property-based tests for critical economic invariants.

Uses Hypothesis to generate thousands of edge-case inputs and verify that the
reconciliation system maintains its security invariants under all conditions.

INVARIANTS TESTED:
  1. Idempotency: same signature reconciled N times -> treasury credited exactly once.
  2. Amount boundary: any underpayment/overpayment -> invoice stays OPEN (never PAID).
  3. Memo mismatch: any memo != invoice_id -> UNALLOCATED (never RECONCILED).
  4. USDC integer precision: float->base_units->float round-trip preserves value within 1 unit.
  5. Fail-closed: wrong mint / failed tx / zero amount -> ERROR or INVALID (never PAID).

PRODUCTION CODE MODIFIED: ZERO — this file only adds tests.
"""

from __future__ import annotations

import time
import uuid
from unittest.mock import patch

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

# --- DB / schema bootstrapping (mirrors test_e2e_economic_validation.py) ---
from database import init_db, get_db
from economic_core.persistence import _ensure_schema as _ensure_runway_schema
from metering.persistence import _ensure_schema as _ensure_metering_schema
from economic_core.forecast_persistence import _ensure_schema as _ensure_forecast_schema

from payment_service.reconciliation import (
    reconcile_payment,
    DEVNET_USDC_MINT,
    TREASURY_USDC_ADDRESS,
    USDC_FACTOR,
)
from payment_service.models import (
    InvoiceStatus,
    PaymentStatus,
    ReconciliationStatus,
)
from economic_core.value_delivery import deliver_work_product


# Establish all auxiliary schemas exactly like the E2E suite does.
init_db()
_ensure_runway_schema()
_ensure_metering_schema()
_ensure_forecast_schema()

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _reset_db() -> None:
    """Reset all payment/revenue tables to a known baseline."""
    init_db()
    _ensure_runway_schema()
    _ensure_metering_schema()
    _ensure_forecast_schema()
    with get_db() as conn:
        for table in (
            "work_products", "invoice_payments", "invoices",
            "task_steps", "tasks", "task_authorizations",
            "revenues", "expenses", "task_costs", "task_resource_usage",
        ):
            conn.execute(f"DELETE FROM {table}")
        conn.execute(
            """
            UPDATE treasury_allocations
            SET total_balance_bu = 0,
                virtual_seed_bu = 1000000000,
                on_chain_reconciled_bu = 0,
                unallocated_onchain_funds_bu = 0,
                operating_reserve_bu = 100000000,
                committed_funds_bu = 0,
                updated_at = ?
            WHERE id = 'default_treasury'
            """,
            (time.time(),),
        )
        conn.commit()


def _setup_completed_task(task_id: str, agreed_usd: float) -> None:
    """Insert a COMPLETED + ACCEPTED task so deliver_work_product can invoice it."""
    amount_bu = int(round(agreed_usd * USDC_FACTOR))
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO tasks (id, title, status, created_at, completed_at,
                               agreed_asset, agreed_amount_base_units, client_id)
            VALUES (?, ?, 'COMPLETED', ?, ?, 'USDC', ?, ?)
            """,
            (task_id, f"Property task {task_id}", now, now, amount_bu, "prop_client"),
        )
        conn.execute(
            """
            INSERT INTO work_products (id, task_id, status, objective,
                                       agreed_price_usd, agreed_asset,
                                       agreed_amount_base_units, client_id,
                                       acceptance_status, delivery_status,
                                       created_at, completed_at)
            VALUES (?, ?, 'COMPLETED', 'Property deliverable', ?, 'USDC', ?, ?,
                    'ACCEPTED', 'READY', ?, ?)
            """,
            (f"wp_{task_id}", task_id, agreed_usd, amount_bu,
             "prop_client", now, now),
        )
        conn.commit()
def _fresh_invoice(agreed_usd: float) -> tuple[str, int]:
    """Create completed task + invoice. Returns (invoice_id, expected_base_units)."""
    task_id = f"prop_task_{uuid.uuid4().hex[:12]}"
    _setup_completed_task(task_id, agreed_usd=agreed_usd)
    delivery = deliver_work_product(task_id, client_id="prop_client", agreed_price_usd=agreed_usd)
    assert "invoice_id" in delivery, f"delivery failed: {delivery}"
    return delivery["invoice_id"], int(round(agreed_usd * USDC_FACTOR))


def _make_tx(
    amount_bu: int,
    memo: str | None,
    *,
    mint: str = DEVNET_USDC_MINT,
    recipient: str | None = None,
    err: dict | None = None,
) -> dict:
    """Build a mock Solana getTransaction response (same shape as test_client_acceptance)."""
    if recipient is None:
        recipient = TREASURY_USDC_ADDRESS or "TREASURY11111111111111111111111111111111"
    instructions = [
        {
            "programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
            "parsed": {
                "type": "transferChecked",
                "info": {
                    "source": "SourceATA111111111111111111111111111111111111",
                    "destination": recipient,
                    "mint": mint,
                    "authority": "SenderWallet111111111111111111111111111111111",
                    "tokenAmount": {
                        "amount": str(amount_bu),
                        "decimals": 6,
                        "uiAmount": amount_bu / USDC_FACTOR,
                    },
                },
            },
        }
    ]
    if memo is not None:
        instructions.append({
            "program": "spl-memo",
            "programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
            "parsed": memo,
        })
    return {
        "meta": {"err": err},
        "transaction": {"message": {"instructions": instructions}},
        "slot": 1234567,
    }


def _read_treasury_onchain() -> int:
    with get_db() as conn:
        row = conn.execute(
            "SELECT on_chain_reconciled_bu FROM treasury_allocations WHERE id = 'default_treasury'"
        ).fetchone()
        return int(row[0]) if row else 0


def _invoice_status(invoice_id: str) -> str | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT status FROM invoices WHERE invoice_id = ?", (invoice_id,)
        ).fetchone()
        return row[0] if row else None


_SLOW_SETTINGS = settings(
    max_examples=25, deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
# ---------------------------------------------------------------------------
# INVARIANT 1: Idempotency — same signature N times -> single treasury credit
# ---------------------------------------------------------------------------

class TestPropertyIdempotency:
    @given(
        agreed_usd=st.floats(min_value=0.01, max_value=1000.0, allow_nan=False, allow_infinity=False),
        dup_count=st.integers(min_value=2, max_value=5),
    )
    @_SLOW_SETTINGS
    def test_same_signature_credits_once(self, agreed_usd: float, dup_count: int):
        _reset_db()
        invoice_id, expected_bu = _fresh_invoice(agreed_usd)
        signature = f"sig_{uuid.uuid4().hex[:16]}"
        tx = _make_tx(amount_bu=expected_bu, memo=invoice_id)

        for _ in range(dup_count):
            with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
                result = reconcile_payment(invoice_id, signature)
            assert result.reconciliation_status in (
                ReconciliationStatus.RECONCILED,
                ReconciliationStatus.ERROR,
            )

        assert _read_treasury_onchain() == expected_bu, (
            f"Expected {expected_bu} base units credited exactly once, "
            f"got {_read_treasury_onchain()}"
        )


# ---------------------------------------------------------------------------
# INVARIANT 2: Under/overpayment -> invoice stays OPEN (never PAID)
# ---------------------------------------------------------------------------

class TestPropertyAmountBoundary:
    @given(
        agreed_usd=st.floats(min_value=1.0, max_value=500.0, allow_nan=False, allow_infinity=False),
        shortfall_bu=st.integers(min_value=1, max_value=1_000_000),
    )
    @_SLOW_SETTINGS
    def test_underpayment_never_paid(self, agreed_usd: float, shortfall_bu: int):
        _reset_db()
        invoice_id, expected_bu = _fresh_invoice(agreed_usd)
        under_bu = expected_bu - shortfall_bu
        if under_bu <= 0:
            return  # zero/negative payments are covered by fail-closed tests

        signature = f"sig_{uuid.uuid4().hex[:16]}"
        tx = _make_tx(amount_bu=under_bu, memo=invoice_id)
        with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
            result = reconcile_payment(invoice_id, signature)

        assert result.reconciliation_status != ReconciliationStatus.RECONCILED
        assert result.payment_status in (
            PaymentStatus.UNDERPAID,
            PaymentStatus.INVALID,
        )
        assert _invoice_status(invoice_id) == InvoiceStatus.OPEN

    @given(
        agreed_usd=st.floats(min_value=1.0, max_value=500.0, allow_nan=False, allow_infinity=False),
        excess_bu=st.integers(min_value=1, max_value=1_000_000),
    )
    @_SLOW_SETTINGS
    def test_overpayment_never_paid(self, agreed_usd: float, excess_bu: int):
        _reset_db()
        invoice_id, expected_bu = _fresh_invoice(agreed_usd)
        over_bu = expected_bu + excess_bu

        signature = f"sig_{uuid.uuid4().hex[:16]}"
        tx = _make_tx(amount_bu=over_bu, memo=invoice_id)
        with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
            result = reconcile_payment(invoice_id, signature)

        assert result.reconciliation_status != ReconciliationStatus.RECONCILED
        assert result.payment_status in (
            PaymentStatus.OVERPAID,
            PaymentStatus.INVALID,
        )
        assert _invoice_status(invoice_id) == InvoiceStatus.OPEN
# ---------------------------------------------------------------------------
# INVARIANT 3: Wrong memo -> UNALLOCATED (never RECONCILED)
# ---------------------------------------------------------------------------

class TestPropertyMemoMismatch:
    @given(
        agreed_usd=st.floats(min_value=1.0, max_value=100.0, allow_nan=False, allow_infinity=False),
        wrong_memo=st.text(
            alphabet=st.characters(blacklist_categories=("Cs",)),
            min_size=1, max_size=50,
        ),
    )
    @_SLOW_SETTINGS
    def test_wrong_memo_unallocated(self, agreed_usd: float, wrong_memo: str):
        _reset_db()
        invoice_id, expected_bu = _fresh_invoice(agreed_usd)
        if wrong_memo == invoice_id:
            return  # needs a genuinely different memo

        signature = f"sig_{uuid.uuid4().hex[:16]}"
        tx = _make_tx(amount_bu=expected_bu, memo=wrong_memo)
        with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
            result = reconcile_payment(invoice_id, signature)

        assert result.reconciliation_status == ReconciliationStatus.UNALLOCATED
        assert result.payment_status != PaymentStatus.EXACT


# ---------------------------------------------------------------------------
# INVARIANT 4: USDC amount parsing preserves integer precision
# ---------------------------------------------------------------------------

class TestPropertyUSDCPrecision:
    @given(
        usd_float=st.floats(
            min_value=0.000001, max_value=10000.0,
            allow_nan=False, allow_infinity=False,
        )
    )
    def test_base_units_roundtrip(self, usd_float: float):
        base_units = int(round(usd_float * USDC_FACTOR))
        recovered = base_units / USDC_FACTOR
        assert abs(usd_float - recovered) < 1.0 / USDC_FACTOR + 1e-10

    @given(
        base_units=st.integers(min_value=1, max_value=1_000_000_000),
    )
    def test_integer_base_units_parity(self, base_units: int):
        usd_float = base_units / USDC_FACTOR
        recovered_bu = int(round(usd_float * USDC_FACTOR))
        assert recovered_bu == base_units


# ---------------------------------------------------------------------------
# INVARIANT 5: Fail-closed on wrong mint / failed tx / zero amount
# ---------------------------------------------------------------------------

class TestPropertyFailClosed:
    @given(
        agreed_usd=st.floats(min_value=1.0, max_value=100.0, allow_nan=False, allow_infinity=False),
    )
    @_SLOW_SETTINGS
    def test_wrong_mint_rejected(self, agreed_usd: float):
        _reset_db()
        invoice_id, expected_bu = _fresh_invoice(agreed_usd)
        wrong_mint = "WRONGMint1111111111111111111111111111111111"

        signature = f"sig_{uuid.uuid4().hex[:16]}"
        tx = _make_tx(amount_bu=expected_bu, memo=invoice_id, mint=wrong_mint)
        with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
            result = reconcile_payment(invoice_id, signature)

        assert result.reconciliation_status != ReconciliationStatus.RECONCILED
        assert result.payment_status in (PaymentStatus.INVALID, PaymentStatus.UNDERPAID)

    @given(
        agreed_usd=st.floats(min_value=1.0, max_value=100.0, allow_nan=False, allow_infinity=False),
    )
    @_SLOW_SETTINGS
    def test_failed_tx_rejected(self, agreed_usd: float):
        _reset_db()
        invoice_id, expected_bu = _fresh_invoice(agreed_usd)
        error_obj = {"InstructionError": [0, {"Custom": 1}]}

        signature = f"sig_{uuid.uuid4().hex[:16]}"
        tx = _make_tx(amount_bu=expected_bu, memo=invoice_id, err=error_obj)
        with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
            result = reconcile_payment(invoice_id, signature)

        assert result.reconciliation_status != ReconciliationStatus.RECONCILED
        assert result.payment_status in (PaymentStatus.INVALID, PaymentStatus.UNDERPAID)

    @given(
        agreed_usd=st.floats(min_value=0.01, max_value=100.0, allow_nan=False, allow_infinity=False),
    )
    @_SLOW_SETTINGS
    def test_zero_amount_rejected(self, agreed_usd: float):
        _reset_db()
        invoice_id, _expected_bu = _fresh_invoice(agreed_usd)

        signature = f"sig_{uuid.uuid4().hex[:16]}"
        tx = _make_tx(amount_bu=0, memo=invoice_id)
        with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
            result = reconcile_payment(invoice_id, signature)

        assert result.reconciliation_status != ReconciliationStatus.RECONCILED
        assert result.payment_status in (PaymentStatus.UNDERPAID, PaymentStatus.INVALID)
        assert _invoice_status(invoice_id) == InvoiceStatus.OPEN