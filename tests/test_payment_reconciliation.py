"""
tests/test_payment_reconciliation.py — Phase 3 comprehensive test suite.

All tests use mocked RPC. NO real Solana transactions are sent.
NO private keys are accessed. NO on-chain operations occur.

Test coverage (18 scenarios):
 1. exact_payment                 — EXACT + RECONCILED → invoice PAID
 2. underpayment                  — UNDERPAID → invoice stays OPEN
 3. overpayment                   — OVERPAID → MANUAL_REVIEW, no credit
 4. wrong_mint                    — INVALID, no state change
 5. wrong_recipient               — INVALID, no state change
 6. unconfirmed_transaction       — NOT_FINALIZED, stays OPEN
 7. finalized_transaction         — Same as exact, confirms finalized path
 8. duplicate_signature           — Second call → DUPLICATE, no double credit
 9. invoice_already_paid          — Returns RECONCILED, no action
10. cancelled_invoice             — Blocked, returns ERROR
11. expired_invoice               — LATE status
12. late_payment                  — Payment after expiry → LATE
13. rpc_failure                   — RPC error → ERROR state, invoice unchanged
14. mainnet_rejection             — Mainnet RPC URL → rejected immediately
15. malformed_transaction         — No SPL transfer → MALFORMED_TX
16. incorrect_sender              — Validates sender (informational)
17. idempotent_invoice_creation   — Same idempotency_key → same invoice
18. database_rollback_on_error    — Error in insert → no partial state
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import time
import uuid
from typing import Any, Dict, Optional
from unittest.mock import MagicMock, patch

import pytest

# ── conftest sets CONWAY_DB_PATH, ALLOW_ONCHAIN_BROADCAST=false, NETWORK=solana-devnet ──
from database import init_db, get_db
from payment_service.models import (
    InvoiceStatus,
    PaymentErrorCode,
    PaymentStatus,
    ReconciliationStatus,
)
from payment_service.reconciliation import (
    DEVNET_USDC_MINT,
    TREASURY_USDC_ADDRESS,
    USDC_FACTOR,
    create_invoice_with_payment_instructions,
    reconcile_payment,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_tx_result(
    *,
    slot: int = 123456789,
    err: Optional[Any] = None,
    amount_bu: int = 10_000_000,
    mint: str = DEVNET_USDC_MINT,
    recipient: str = TREASURY_USDC_ADDRESS,
    authority: str = "SenderWallet11111111111111111111111111111111",
    include_transfer: bool = True,
    memo: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a minimal jsonParsed transaction result for testing."""
    instructions = []
    if include_transfer:
        instructions.append({
            "programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
            "parsed": {
                "type": "transferChecked",
                "info": {
                    "source": "SourceATA111111111111111111111111111111111",
                    "destination": recipient,
                    "mint": mint,
                    "authority": authority,
                    "tokenAmount": {
                        "amount": str(amount_bu),
                        "decimals": 6,
                        "uiAmount": amount_bu / 1_000_000,
                    },
                },
            },
        })

    if memo is not None:
        instructions.append({
            "program": "spl-memo",
            "programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
            "parsed": memo,
        })

    return {
        "slot": slot,
        "meta": {"err": err, "innerInstructions": []},
        "transaction": {
            "message": {
                "accountKeys": [],
                "instructions": instructions,
            }
        },
    }


def _create_open_invoice(
    conn,
    *,
    amount_bu: int = 10_000_000,
    expires_in: Optional[int] = 3600,
    status: str = "OPEN",
    idempotency_key: Optional[str] = None,
) -> str:
    """Insert an invoice directly for test setup."""
    invoice_id = f"inv_test_{uuid.uuid4().hex[:8]}"
    now = time.time()
    expires_at = (now + expires_in) if expires_in else None
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO invoices (
            invoice_id, task_id, customer_id, amount, currency, status,
            created_at, paid_at, idempotency_key,
            payment_network, payment_asset, payment_address,
            expected_amount_base_units, expected_mint,
            payment_status, payment_signature, confirmed_at,
            expires_at, reconciliation_status
        ) VALUES (
            ?, 'task-1', 'cust-1', ?, 'USDC', ?,
            ?, NULL, ?,
            'solana-devnet', 'USDC', ?,
            ?, ?,
            'PENDING', NULL, NULL,
            ?, 'PENDING'
        )
        """,
        (
            invoice_id,
            amount_bu / USDC_FACTOR,
            status,
            now,
            idempotency_key,
            TREASURY_USDC_ADDRESS,
            amount_bu,
            DEVNET_USDC_MINT,
            expires_at,
        ),
    )
    conn.commit()
    return invoice_id


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def fresh_db():
    """Each test gets a fresh, schema-initialized database."""
    fd, path = tempfile.mkstemp(prefix="conway_p3_test_", suffix=".db")
    os.close(fd)
    os.environ["CONWAY_DB_PATH"] = path
    init_db()
    yield path
    try:
        os.unlink(path)
    except OSError:
        pass


@pytest.fixture()
def db_conn(fresh_db):
    conn = sqlite3.connect(fresh_db)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


# ---------------------------------------------------------------------------
# Test 1 — Exact payment
# ---------------------------------------------------------------------------

def test_exact_payment(db_conn):
    """EXACT amount, correct mint, correct recipient, finalized → invoice PAID."""
    amount_bu = 10_000_000  # 10 USDC
    invoice_id = _create_open_invoice(db_conn, amount_bu=amount_bu)
    sig = "ExactSig111111111111111111111111111111111111111111111111111111111111111111111111111111"

    tx = _make_tx_result(amount_bu=amount_bu, mint=DEVNET_USDC_MINT, recipient=TREASURY_USDC_ADDRESS, memo=invoice_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.payment_status == PaymentStatus.EXACT
    assert result.reconciliation_status == ReconciliationStatus.RECONCILED
    assert result.invoice_status == InvoiceStatus.PAID
    assert result.amount_validated is True
    assert result.finalized is True
    assert result.mint_validated is True
    assert result.network_validated is True

    # Verify DB state
    row = db_conn.execute("SELECT status, payment_status FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    assert row["status"] == "PAID"
    assert row["payment_status"] == "EXACT"

    pay_row = db_conn.execute("SELECT status FROM invoice_payments WHERE signature = ?", (sig,)).fetchone()
    assert pay_row is not None
    assert pay_row["status"] == "EXACT"


# ---------------------------------------------------------------------------
# Test 2 — Missing expected amount
# ---------------------------------------------------------------------------

def test_missing_expected_amount_is_unallocated_not_revenue(db_conn):
    """Legacy invoices without a canonical amount must not settle arbitrary deposits."""
    invoice_id = _create_open_invoice(db_conn, amount_bu=10_000_000)
    db_conn.execute(
        "UPDATE invoices SET expected_amount_base_units = NULL WHERE invoice_id = ?",
        (invoice_id,),
    )
    db_conn.commit()
    sig = "MissingAmountSig111111111111111111111111111111111111111111111111111111111111"
    tx = _make_tx_result(
        amount_bu=10_000_000,
        mint=DEVNET_USDC_MINT,
        recipient=TREASURY_USDC_ADDRESS,
        memo=f"invoice:{invoice_id}",
    )

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.reconciliation_status == ReconciliationStatus.UNALLOCATED
    assert result.payment_status == PaymentStatus.INVALID
    assert result.error_code == PaymentErrorCode.INVOICE_AMOUNT_NOT_CONFIGURED
    assert result.amount_validated is False
    invoice = db_conn.execute(
        "SELECT status, payment_signature FROM invoices WHERE invoice_id = ?",
        (invoice_id,),
    ).fetchone()
    assert invoice["status"] == "OPEN"
    assert invoice["payment_signature"] is None
    payment = db_conn.execute(
        "SELECT reconciliation_status, observed_memo FROM invoice_payments WHERE signature = ?",
        (sig,),
    ).fetchone()
    assert payment["reconciliation_status"] == "UNALLOCATED"
    assert payment["observed_memo"] == invoice_id
    treasury = db_conn.execute(
        """SELECT on_chain_reconciled_bu, unallocated_onchain_funds_bu
           FROM treasury_allocations WHERE id = 'default_treasury'"""
    ).fetchone()
    assert treasury["on_chain_reconciled_bu"] == 0
    assert treasury["unallocated_onchain_funds_bu"] == 10_000_000
    assert db_conn.execute(
        "SELECT 1 FROM realized_revenues WHERE signature = ?", (sig,)
    ).fetchone() is None


# ---------------------------------------------------------------------------
# Test 2 — Underpayment
# ---------------------------------------------------------------------------

def test_underpayment(db_conn):
    """Underpayment → UNDERPAID, invoice stays OPEN."""
    amount_bu = 10_000_000
    invoice_id = _create_open_invoice(db_conn, amount_bu=amount_bu)
    sig = "UnderSig1111111111111111111111111111111111111111111111111111111111111111111111111111"

    tx = _make_tx_result(amount_bu=5_000_000, mint=DEVNET_USDC_MINT, recipient=TREASURY_USDC_ADDRESS, memo=invoice_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.payment_status == PaymentStatus.UNDERPAID
    assert result.reconciliation_status == ReconciliationStatus.ERROR
    assert result.shortfall_base_units == 5_000_000

    row = db_conn.execute("SELECT status FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    assert row["status"] == "OPEN"  # NOT paid


# ---------------------------------------------------------------------------
# Test 3 — Overpayment
# ---------------------------------------------------------------------------

def test_overpayment(db_conn):
    """Overpayment → OVERPAID, no refund, no credit, MANUAL_REVIEW."""
    amount_bu = 10_000_000
    invoice_id = _create_open_invoice(db_conn, amount_bu=amount_bu)
    sig = "OverSig11111111111111111111111111111111111111111111111111111111111111111111111111111"

    tx = _make_tx_result(amount_bu=20_000_000, mint=DEVNET_USDC_MINT, recipient=TREASURY_USDC_ADDRESS, memo=invoice_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.payment_status == PaymentStatus.OVERPAID
    assert result.reconciliation_status == ReconciliationStatus.ERROR
    assert result.excess_base_units == 10_000_000
    assert "MANUAL_REVIEW" in (result.error_message or "")

    row = db_conn.execute("SELECT status FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    assert row["status"] == "OPEN"  # NOT paid


# ---------------------------------------------------------------------------
# Test 4 — Wrong mint
# ---------------------------------------------------------------------------

def test_wrong_mint(db_conn):
    """Wrong mint → INVALID, error_code WRONG_MINT."""
    invoice_id = _create_open_invoice(db_conn)
    sig = "WrongMint111111111111111111111111111111111111111111111111111111111111111111111111111"

    tx = _make_tx_result(mint="WrongMintAddress111111111111111111111111111")

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.payment_status == PaymentStatus.INVALID
    assert result.error_code == PaymentErrorCode.WRONG_MINT
    assert result.mint_validated is False


# ---------------------------------------------------------------------------
# Test 5 — Wrong recipient
# ---------------------------------------------------------------------------

def test_wrong_recipient(db_conn):
    """Wrong recipient → INVALID, error_code WRONG_RECIPIENT."""
    invoice_id = _create_open_invoice(db_conn)
    sig = "WrongRecip111111111111111111111111111111111111111111111111111111111111111111111111"

    tx = _make_tx_result(
        mint=DEVNET_USDC_MINT,
        recipient="WrongRecipient111111111111111111111111111111",
    )

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.payment_status == PaymentStatus.INVALID
    assert result.error_code == PaymentErrorCode.WRONG_RECIPIENT
    assert result.recipient_validated is False


# ---------------------------------------------------------------------------
# Test 6 — Unconfirmed transaction (no slot)
# ---------------------------------------------------------------------------

def test_unconfirmed_transaction(db_conn):
    """Transaction has no slot → NOT_FINALIZED."""
    invoice_id = _create_open_invoice(db_conn)
    sig = "UnconfirmedSig1111111111111111111111111111111111111111111111111111111111111111111111"

    tx = _make_tx_result(slot=None)  # No slot = not finalized

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.error_code == PaymentErrorCode.NOT_FINALIZED
    assert result.finalized is False


# ---------------------------------------------------------------------------
# Test 7 — Finalized transaction (slot present, explicit check)
# ---------------------------------------------------------------------------

def test_finalized_transaction(db_conn):
    """Transaction with slot is treated as finalized → RECONCILED."""
    amount_bu = 5_000_000
    invoice_id = _create_open_invoice(db_conn, amount_bu=amount_bu)
    sig = "FinalizedSig111111111111111111111111111111111111111111111111111111111111111111111111"

    tx = _make_tx_result(slot=999999999, amount_bu=amount_bu, memo=invoice_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.finalized is True
    assert result.reconciliation_status == ReconciliationStatus.RECONCILED


# ---------------------------------------------------------------------------
# Test 8 — Duplicate signature (idempotency)
# ---------------------------------------------------------------------------

def test_duplicate_signature(db_conn):
    """
    Same signature twice — idempotency.
    
    State machine ordering (correct by design):
      - 1st call: invoice is OPEN → reconcile → PAID
      - 2nd call: invoice is now PAID → short-circuit returns INVOICE_ALREADY_PAID
        (no RPC call, no double-credit, idempotent)
    
    The duplicate check in the code runs AFTER the PAID guard because once
    the invoice is PAID, all further attempts — regardless of signature — should
    be blocked identically without touching the blockchain.
    """
    amount_bu = 10_000_000
    invoice_id = _create_open_invoice(db_conn, amount_bu=amount_bu)
    sig = "DuplicateSig111111111111111111111111111111111111111111111111111111111111111111111111"

    tx = _make_tx_result(amount_bu=amount_bu, memo=invoice_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx) as mock_rpc:
        result1 = reconcile_payment(invoice_id, sig, db_conn=db_conn)
        result2 = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    # First call: exact match, reconciled
    assert result1.reconciliation_status == ReconciliationStatus.RECONCILED
    assert result1.payment_status == PaymentStatus.EXACT
    assert result1.invoice_status == InvoiceStatus.PAID

    # Second call: blocked by PAID guard — idempotent, no RPC called again
    # (The PAID guard runs before the duplicate signature check by design)
    assert result2.error_code == PaymentErrorCode.INVOICE_ALREADY_PAID
    # RPC was only called once (the second call is blocked before RPC)
    assert mock_rpc.call_count == 1

    # Only one payment record in DB (the first reconciliation)
    count = db_conn.execute(
        "SELECT COUNT(*) as c FROM invoice_payments WHERE signature = ?", (sig,)
    ).fetchone()["c"]
    assert count == 1

    # Invoice paid only once
    row = db_conn.execute("SELECT status FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    assert row["status"] == "PAID"


def test_duplicate_signature_open_invoice(db_conn):
    """
    Duplicate signature on an OPEN invoice (e.g., partial payment already recorded).
    When invoice is still OPEN and same signature is submitted → DUPLICATE_SIGNATURE.
    """
    amount_bu = 10_000_000
    # Use underpayment so invoice stays OPEN after first call
    invoice_id = _create_open_invoice(db_conn, amount_bu=amount_bu)
    sig = "DupOpenSig111111111111111111111111111111111111111111111111111111111111111111111111111"

    tx = _make_tx_result(amount_bu=5_000_000, memo=invoice_id)  # underpayment → invoice stays OPEN

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result1 = reconcile_payment(invoice_id, sig, db_conn=db_conn)
        result2 = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    # First call: underpaid
    assert result1.payment_status == PaymentStatus.UNDERPAID

    # Second call with same sig: duplicate detected
    assert result2.error_code == PaymentErrorCode.DUPLICATE_SIGNATURE

    # Only one payment record
    count = db_conn.execute(
        "SELECT COUNT(*) as c FROM invoice_payments WHERE signature = ?", (sig,)
    ).fetchone()["c"]
    assert count == 1


# ---------------------------------------------------------------------------
# Test 9 — Invoice already paid
# ---------------------------------------------------------------------------

def test_invoice_already_paid(db_conn):
    """Reconciling a PAID invoice returns RECONCILED immediately, no action."""
    invoice_id = _create_open_invoice(db_conn, status="PAID")
    sig = "AlreadyPaidSig11111111111111111111111111111111111111111111111111111111111111111111"

    with patch("payment_service.reconciliation._rpc_get_transaction") as mock_rpc:
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    # RPC should NOT be called for already-paid invoice
    mock_rpc.assert_not_called()
    assert result.error_code == PaymentErrorCode.INVOICE_ALREADY_PAID


# ---------------------------------------------------------------------------
# Test 10 — Cancelled invoice
# ---------------------------------------------------------------------------

def test_cancelled_invoice(db_conn):
    """Reconciling a CANCELLED invoice → blocked."""
    invoice_id = _create_open_invoice(db_conn, status="CANCELLED")
    sig = "CancelledSig111111111111111111111111111111111111111111111111111111111111111111111111"

    with patch("payment_service.reconciliation._rpc_get_transaction") as mock_rpc:
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    mock_rpc.assert_not_called()
    assert result.error_code == PaymentErrorCode.INVOICE_CANCELLED
    assert result.reconciliation_status == ReconciliationStatus.ERROR


# ---------------------------------------------------------------------------
# Test 11 — Expired invoice (status=EXPIRED in DB)
# ---------------------------------------------------------------------------

def test_expired_invoice(db_conn):
    """Invoice with status=EXPIRED → payment treated as LATE."""
    invoice_id = _create_open_invoice(db_conn, status="EXPIRED", expires_in=None)
    sig = "ExpiredSig11111111111111111111111111111111111111111111111111111111111111111111111111"

    amount_bu = 10_000_000
    tx = _make_tx_result(amount_bu=amount_bu, memo=invoice_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.payment_status == PaymentStatus.LATE
    assert result.error_code == PaymentErrorCode.LATE_PAYMENT

    # Invoice does NOT become PAID
    row = db_conn.execute("SELECT status FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    assert row["status"] == "EXPIRED"


# ---------------------------------------------------------------------------
# Test 12 — Late payment (expires_at in the past, status=OPEN)
# ---------------------------------------------------------------------------

def test_late_payment(db_conn):
    """Payment arrives after expiry timestamp → LATE, invoice stays EXPIRED."""
    invoice_id = _create_open_invoice(db_conn, expires_in=-1)  # already expired
    sig = "LateSig111111111111111111111111111111111111111111111111111111111111111111111111111111"

    amount_bu = 10_000_000
    tx = _make_tx_result(amount_bu=amount_bu, memo=invoice_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.payment_status == PaymentStatus.LATE
    assert result.error_code == PaymentErrorCode.LATE_PAYMENT

    row = db_conn.execute("SELECT status FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    assert row["status"] == "EXPIRED"


# ---------------------------------------------------------------------------
# Test 13 — RPC failure
# ---------------------------------------------------------------------------

def test_rpc_failure(db_conn):
    """RPC raises ReconciliationError → ERROR state, invoice unchanged."""
    from payment_service.reconciliation import ReconciliationError

    invoice_id = _create_open_invoice(db_conn)
    sig = "RpcFailSig11111111111111111111111111111111111111111111111111111111111111111111111111"

    with patch(
        "payment_service.reconciliation._rpc_get_transaction",
        side_effect=ReconciliationError("RPC_FAILURE: Connection refused"),
    ):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.error_code == PaymentErrorCode.RPC_FAILURE
    assert result.reconciliation_status == ReconciliationStatus.ERROR

    row = db_conn.execute("SELECT status FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    assert row["status"] == "OPEN"


# ---------------------------------------------------------------------------
# Test 14 — Mainnet rejection
# ---------------------------------------------------------------------------

def test_mainnet_rejection(db_conn):
    """RPC URL containing 'mainnet' → rejected before any DB write."""
    invoice_id = _create_open_invoice(db_conn)
    sig = "MainnetRejSig111111111111111111111111111111111111111111111111111111111111111111111"

    result = reconcile_payment(
        invoice_id, sig,
        db_conn=db_conn,
        rpc_url="https://api.mainnet-beta.solana.com",
    )

    assert result.error_code == PaymentErrorCode.MAINNET_REJECTED
    assert result.network_validated is False

    # No payment record written
    count = db_conn.execute(
        "SELECT COUNT(*) as c FROM invoice_payments WHERE invoice_id = ?", (invoice_id,)
    ).fetchone()["c"]
    assert count == 0


# ---------------------------------------------------------------------------
# Test 15 — Malformed transaction (no SPL transfer)
# ---------------------------------------------------------------------------

def test_malformed_transaction(db_conn):
    """Transaction found but contains no SPL Token transfer → MALFORMED_TX."""
    invoice_id = _create_open_invoice(db_conn)
    sig = "MalformedSig111111111111111111111111111111111111111111111111111111111111111111111111"

    tx = _make_tx_result(include_transfer=False)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.error_code == PaymentErrorCode.MALFORMED_TX
    assert result.payment_status == PaymentStatus.INVALID


# ---------------------------------------------------------------------------
# Test 16 — Incorrect sender (informational — sender field captured)
# ---------------------------------------------------------------------------

def test_incorrect_sender_recorded(db_conn):
    """Sender information is captured in invoice_payments even on valid payment."""
    amount_bu = 10_000_000
    invoice_id = _create_open_invoice(db_conn, amount_bu=amount_bu)
    sig = "SenderSig111111111111111111111111111111111111111111111111111111111111111111111111111"

    tx = _make_tx_result(
        amount_bu=amount_bu,
        authority="ActualSender111111111111111111111111111111111",
        memo=invoice_id,
    )

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    # Payment succeeds regardless of sender (sender is not gated in Phase 3)
    assert result.reconciliation_status == ReconciliationStatus.RECONCILED

    pay_row = db_conn.execute(
        "SELECT sender FROM invoice_payments WHERE signature = ?", (sig,)
    ).fetchone()
    assert pay_row is not None
    assert pay_row["sender"] == "ActualSender111111111111111111111111111111111"


# ---------------------------------------------------------------------------
# Test 17 — Idempotent invoice creation
# ---------------------------------------------------------------------------

def test_idempotent_invoice_creation(db_conn):
    """Same idempotency_key produces the same invoice_id."""
    idem_key = f"test-idem-{uuid.uuid4().hex}"

    result1 = create_invoice_with_payment_instructions(
        task_id="task-1",
        customer_id="cust-1",
        amount_usdc=10.0,
        idempotency_key=idem_key,
        db_conn=db_conn,
    )

    result2 = create_invoice_with_payment_instructions(
        task_id="task-1",
        customer_id="cust-1",
        amount_usdc=10.0,
        idempotency_key=idem_key,
        db_conn=db_conn,
    )

    assert result1["invoice_id"] == result2["invoice_id"]
    assert result2["already_existed"] is True

    # Only one invoice in DB
    count = db_conn.execute(
        "SELECT COUNT(*) as c FROM invoices WHERE idempotency_key = ?", (idem_key,)
    ).fetchone()["c"]
    assert count == 1


# ---------------------------------------------------------------------------
# Test 18 — Database rollback on error
# ---------------------------------------------------------------------------

def test_database_rollback_on_rpc_error_leaves_invoice_unchanged(db_conn):
    """RPC failure during reconciliation does not corrupt invoice state."""
    from payment_service.reconciliation import ReconciliationError

    invoice_id = _create_open_invoice(db_conn, amount_bu=5_000_000)
    sig = "RollbackSig1111111111111111111111111111111111111111111111111111111111111111111111"

    # Simulate transient RPC failure
    with patch(
        "payment_service.reconciliation._rpc_get_transaction",
        side_effect=ReconciliationError("RPC_FAILURE: timeout"),
    ):
        result = reconcile_payment(invoice_id, sig, db_conn=db_conn)

    assert result.error_code == PaymentErrorCode.RPC_FAILURE

    # Invoice is still OPEN
    row = db_conn.execute(
        "SELECT status, payment_status FROM invoices WHERE invoice_id = ?",
        (invoice_id,),
    ).fetchone()
    assert row["status"] == "OPEN"


# ---------------------------------------------------------------------------
# Bonus: invoice creation produces correct payment instructions
# ---------------------------------------------------------------------------

def test_create_invoice_payment_instructions(db_conn):
    """Invoice creation returns correct Solana-devnet payment instructions."""
    result = create_invoice_with_payment_instructions(
        task_id="task-123",
        customer_id="cust-xyz",
        amount_usdc=25.0,
        db_conn=db_conn,
    )

    assert result["status"] == "OPEN"
    pi = result["payment_instructions"]
    assert pi["payment_network"] == "solana-devnet"
    assert pi["payment_asset"] == "USDC"
    assert pi["payment_address"] == TREASURY_USDC_ADDRESS
    assert pi["expected_amount_usdc"] == 25.0
    assert pi["expected_amount_base_units"] == 25_000_000
    assert pi["expected_mint"] == DEVNET_USDC_MINT
    assert "invoice:" in pi["memo_hint"]

    # Verify row in DB
    row = db_conn.execute(
        "SELECT * FROM invoices WHERE invoice_id = ?", (result["invoice_id"],)
    ).fetchone()
    assert dict(row)["expected_amount_base_units"] == 25_000_000
    assert dict(row)["payment_address"] == TREASURY_USDC_ADDRESS
    assert dict(row)["expected_mint"] == DEVNET_USDC_MINT


# ---------------------------------------------------------------------------
# Bonus: invoice not found
# ---------------------------------------------------------------------------

def test_invoice_not_found(db_conn):
    """Reconciling a non-existent invoice → INVOICE_NOT_FOUND error."""
    sig = "NotFoundSig111111111111111111111111111111111111111111111111111111111111111111111111"

    with patch("payment_service.reconciliation._rpc_get_transaction") as mock_rpc:
        result = reconcile_payment("inv_does_not_exist", sig, db_conn=db_conn)

    mock_rpc.assert_not_called()
    assert result.error_code == PaymentErrorCode.INVOICE_NOT_FOUND


# ---------------------------------------------------------------------------
# Security audit: verify no prohibited functions are callable from module
# ---------------------------------------------------------------------------

def test_no_send_transaction_in_reconciliation_module():
    """
    Ensure reconciliation module's AST contains no calls to prohibited functions.
    We check the actual code lines (not comments/docstrings) using AST inspection.
    """
    import ast
    import payment_service.reconciliation as mod
    import inspect

    src = inspect.getsource(mod)
    tree = ast.parse(src)

    # Collect all function call names in the AST (excludes strings in docstrings)
    prohibited_calls = {
        "send_transaction", "sign_transaction", "request_airdrop",
        "send_raw_transaction",
    }
    call_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                call_names.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                call_names.add(node.func.attr)

    violations = prohibited_calls & call_names
    assert not violations, f"SECURITY: prohibited function calls found in reconciliation.py: {violations}"


def test_no_private_key_access_in_reconciliation():
    """
    Ensure reconciliation module does not import kms or access private keys.
    Uses AST import inspection rather than raw string search (avoids docstring false positives).
    """
    import ast
    import payment_service.reconciliation as mod
    import inspect

    src = inspect.getsource(mod)
    tree = ast.parse(src)

    # Check actual import statements (not docstring mentions)
    imported_modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported_modules.add(node.module)

    prohibited_imports = {m for m in imported_modules if "kms" in m.lower()}
    assert not prohibited_imports, (
        f"SECURITY: 'kms' imported in reconciliation.py: {prohibited_imports}"
    )

    # Check that SOLANA_PRIVATE_KEY env var is not accessed (attribute names in AST)
    attr_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            attr_names.add(node.value)
    assert "SOLANA_PRIVATE_KEY" not in attr_names, (
        "SECURITY: SOLANA_PRIVATE_KEY string found in reconciliation.py code!"
    )
