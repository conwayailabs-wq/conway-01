"""
Phase 7B: Autonomous Value Delivery & Invoicing Adversarial Test Suite (A through T).

Tests:
A. delivery without payment (Invoice created, work delivered, treasury unchanged)
B. invoice without payment (Accounts receivable recorded, no cash credited)
C. payment without invoice (Classified as UNALLOCATED or rejected, no matching invoice)
D. payment before delivery (Prepayment stays UNALLOCATED or open until delivery/matching)
E. payment after delivery (Payment reconciles invoice, marks PAID, credits on_chain_reconciled)
F. duplicate invoice (Idempotent: returns existing invoice, no double billing)
G. duplicate delivery (Idempotent: returns existing delivery record, no double invoice)
H. duplicate payment (Idempotent: second payment signature rejected/no double credit)
I. duplicate revenue recognition (Realized revenue counted once per invoice)
J. wrong payment amount (Underpaid/overpaid does not mark invoice PAID)
K. wrong recipient (Rejected on-chain, not credited to treasury)
L. wrong mint (Rejected on-chain, not credited to treasury)
M. wrong memo (Mismatched memo leaves payment UNALLOCATED)
N. unallocated payment (Keeps funds separate from realized revenue)
O. later matching of unallocated payment (UNALLOCATED -> MATCHED -> REALIZED REVENUE without changing total treasury liquidity)
P. virtual seed contamination (Virtual seed never becomes revenue, profit, or invoice cash)
Q. revenue != treasury (Realized revenue is not equal to treasury balance)
R. revenue != profit (Profit = Revenue - Measured Cost, distinct from Revenue)
S. treasury != profit (Treasury liquidity is distinct from profit)
T. zero broadcast / zero autonomous spending (No signing, broadcast, keypair, or spending capability)
"""

import time
import json
import uuid
from typing import Any, Dict, Optional
import pytest
from unittest.mock import patch, MagicMock

from database import get_db, init_db
from agent import ConwayAutomatonAgent
from economic_core.value_delivery import (
    deliver_work_product,
    get_task_profitability,
    match_unallocated_payment_to_invoice
)
from payment_service.reconciliation import (
    create_invoice_with_payment_instructions,
    reconcile_payment,
    DEVNET_USDC_MINT,
    TREASURY_USDC_ADDRESS,
    USDC_FACTOR
)
from payment_service.models import InvoiceStatus, ReconciliationStatus, PaymentStatus, PaymentErrorCode
from economic_core.persistence import _ensure_schema as _ensure_runway_schema
from metering.persistence import _ensure_schema as _ensure_metering
from economic_core.forecast_persistence import _ensure_schema as _ensure_forecast_schema


def _make_tx_mock(
    *,
    amount_bu: int = 10_000_000,
    mint: str = DEVNET_USDC_MINT,
    recipient: str = TREASURY_USDC_ADDRESS,
    memo: Optional[str] = None,
    err: Optional[Any] = None,
) -> Dict[str, Any]:
    instructions = [
        {
            "programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
            "parsed": {
                "type": "transferChecked",
                "info": {
                    "source": "SourceATA111111111111111111111111111111111",
                    "destination": recipient,
                    "mint": mint,
                    "authority": "SenderWallet11111111111111111111111111111111",
                    "tokenAmount": {
                        "amount": str(amount_bu),
                        "decimals": 6,
                        "uiAmount": amount_bu / 1_000_000,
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
        "slot": 123456789,
        "meta": {"err": err, "innerInstructions": []},
        "transaction": {
            "message": {
                "accountKeys": ["SenderWallet11111111111111111111111111111111", recipient],
                "instructions": instructions,
            }
        },
    }


def _reset_test_db():
    init_db()
    _ensure_runway_schema()
    _ensure_metering()
    _ensure_forecast_schema()
    with get_db() as conn:
        conn.execute("DELETE FROM work_products")
        conn.execute("DELETE FROM invoice_payments")
        conn.execute("DELETE FROM realized_revenues")
        conn.execute("DELETE FROM economy_ledger")
        conn.execute("DELETE FROM invoices")
        conn.execute("DELETE FROM task_steps")
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM task_authorizations")
        conn.execute("DELETE FROM revenues")
        conn.execute("DELETE FROM expenses")
        conn.execute("DELETE FROM task_costs")
        now = time.time()
        conn.execute(
            """
            UPDATE treasury_allocations 
            SET total_balance_bu = 500000000,
                virtual_seed_bu = 500000000,
                on_chain_reconciled_bu = 0,
                unallocated_onchain_funds_bu = 0,
                operating_reserve_bu = 100000000,
                committed_funds_bu = 0,
                updated_at = ?
            WHERE id = 'default_treasury'
            """,
            (now,)
        )
        conn.execute(
            """UPDATE agents
               SET is_killed = 0, is_paused = 0, total_revenue = 0,
                   usdc_balance = 0, bucket_reserve = 0,
                   bucket_agent_profit = 0, total_margin = 0, updated_at = ?""",
            (now,),
        )
        conn.execute("UPDATE agent_state SET is_killed = 0, is_paused = 0")
        conn.execute(
            """UPDATE platform_treasury
               SET usdc_balance = 0, total_earned = 0, total_withdrawn = 0, updated_at = ?
               WHERE id = 1""",
            (now,),
        )
        conn.execute("DELETE FROM economic_policies")
        conn.execute("""
            INSERT INTO economic_policies (
                policy_id, autonomy_level, min_margin_percent, 
                max_task_budget_base_units, daily_spending_limit_base_units, 
                min_operating_reserve_base_units, updated_at
            ) VALUES ('default_policy', 2, 0.10, 50000000, 100000000, 100000000, ?)
        """, (now,))
        conn.commit()


@pytest.fixture(autouse=True)
def reset_db_fixture():
    _reset_test_db()
    yield


def _create_mock_completed_task_and_work_product(task_id: str, objective: str = "Test Research", agreed_usd: float = 25.0):
    with get_db() as conn:
        now = time.time()
        conn.execute(
            "INSERT INTO tasks (id, title, status, created_at, completed_at, client_fee_usd, planning_cost_usd) VALUES (?, ?, 'COMPLETED', ?, ?, ?, 0.00005)",
            (task_id, "Completed Research Task", now - 10, now, agreed_usd)
        )
        conn.execute(
            """
            INSERT INTO task_steps (id, task_id, tool_name, description, status, prompt_tokens, completion_tokens, model_name, llm_cost_usd, output)
            VALUES (?, ?, 'ReadonlyResearchTool', 'Fetch public data', 'COMPLETED', 100, 50, 'mock-model', 0.0001, '{"status": "SUCCESS", "data": "Sample data"}')
            """,
            (f"{task_id}_s1", task_id)
        )
        conn.execute(
            """
            INSERT INTO work_products (
                id, task_id, status, objective, work_steps, sources, 
                output_json, model_name, input_tokens, output_tokens, 
                llm_cost_usd, resource_usage, created_at, completed_at,
                client_id, agreed_price_usd, delivery_status, delivery_timestamp
            ) VALUES (?, ?, 'COMPLETED', ?, '[]', '["https://example.com"]', '{"summary": "Real findings"}', 'mock-model', 150, 100, 0.00015, 'measured', ?, ?, NULL, ?, 'PENDING', NULL)
            """,
            (f"wp_{task_id}", task_id, objective, now - 10, now, agreed_usd)
        )
        conn.commit()


# ===========================================================================
# ADVERSARIAL TESTS A - T
# ===========================================================================

def test_A_delivery_without_payment():
    """Delivering work creates an invoice and marks delivery, but does NOT create treasury cash."""
    task_id = "task_del_no_pay_1"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=50.0)
    
    with get_db() as conn:
        row_before = conn.execute("SELECT on_chain_reconciled_bu, total_balance_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        reconciled_before = row_before["on_chain_reconciled_bu"]
        balance_before = row_before["total_balance_bu"]

    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    res = deliver_work_product(task_id, client_id="client_corp_1", agreed_price_usd=50.0)
    assert res["status"] == "SUCCESS"
    assert res["delivery_status"] == "DELIVERED"
    assert "invoice_id" in res
    assert res["agreed_price_usd"] == 50.0

    # Treasury MUST NOT change upon delivery
    with get_db() as conn:
        row_after = conn.execute("SELECT on_chain_reconciled_bu, total_balance_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        assert row_after["on_chain_reconciled_bu"] == reconciled_before
        assert row_after["total_balance_bu"] == balance_before

        inv = conn.execute("SELECT status, payment_status FROM invoices WHERE invoice_id = ?", (res["invoice_id"],)).fetchone()
        assert inv["status"] == "OPEN"
        assert inv["payment_status"] == "PENDING"


def test_B_invoice_without_payment():
    """Accounts receivable is tracked, but realized revenue is 0 until paid."""
    task_id = "task_inv_no_pay_2"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=75.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliver_work_product(task_id, client_id="client_corp_2", agreed_price_usd=75.0)

    profitability = get_task_profitability(task_id)
    assert profitability.agreed_revenue_usd == 75.0
    assert profitability.realized_revenue_usd == 0.0
    assert profitability.is_settled is False
    assert profitability.profit_usd < 0  # 0.0 - measured_cost = negative profit until paid


def test_C_payment_without_invoice():
    """Reconciling against a non-existent invoice returns INVOICE_NOT_FOUND error without credit."""
    sig = "mock_sig_no_inv_" + uuid.uuid4().hex[:12]
    res = reconcile_payment("inv_nonexistent_999", sig)
    assert res.reconciliation_status == ReconciliationStatus.ERROR
    assert res.error_code == PaymentErrorCode.INVOICE_NOT_FOUND

    with get_db() as conn:
        row = conn.execute("SELECT on_chain_reconciled_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        assert row["on_chain_reconciled_bu"] == 0


def test_D_payment_before_delivery():
    """Payment can be generated and matched, but until work is delivered, work_product delivery_status remains PENDING."""
    task_id = "task_prepay_1"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=40.0)
    
    # Create invoice manually before formal delivery
    inv_data = create_invoice_with_payment_instructions(task_id, "client_early", 40.0)
    inv_id = inv_data["invoice_id"]

    mock_tx = _make_tx_mock(amount_bu=int(40 * USDC_FACTOR), memo=inv_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        rec_res = reconcile_payment(inv_id, "sig_early_pay_1")
        assert rec_res.reconciliation_status == ReconciliationStatus.RECONCILED
        assert rec_res.invoice_status == InvoiceStatus.PAID

    # Work product is not yet marked DELIVERED
    with get_db() as conn:
        wp = conn.execute("SELECT delivery_status FROM work_products WHERE task_id = ?", (task_id,)).fetchone()
        assert wp["delivery_status"] == "PENDING"


def test_E_payment_after_delivery():
    """Normal full cycle: Deliver -> Invoice -> Reconciled Payment -> Realized Revenue -> Profit."""
    task_id = "task_full_cycle_1"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=100.0)
    
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliv = deliver_work_product(task_id, client_id="client_enterprise", agreed_price_usd=100.0)
    inv_id = deliv["invoice_id"]

    mock_tx = _make_tx_mock(amount_bu=int(100 * USDC_FACTOR), memo=inv_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        rec_res = reconcile_payment(inv_id, "sig_normal_payment_100")
        assert rec_res.reconciliation_status == ReconciliationStatus.RECONCILED
        assert rec_res.invoice_status == InvoiceStatus.PAID

    # Check Treasury updated with real on-chain payment
    with get_db() as conn:
        treasury = conn.execute("SELECT on_chain_reconciled_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        assert treasury["on_chain_reconciled_bu"] == 100 * USDC_FACTOR

    # Check Profitability
    profitability = get_task_profitability(task_id)
    assert profitability.realized_revenue_usd == 100.0
    assert profitability.is_settled is True
    assert profitability.profit_usd > 99.0  # 100 - ~0.00015 measured cost


def test_F_duplicate_invoice():
    """Attempting to create duplicate invoice with same idempotency key returns existing invoice."""
    inv1 = create_invoice_with_payment_instructions("task_idemp_1", "cust1", 30.0, idempotency_key="idemp_key_123")
    inv2 = create_invoice_with_payment_instructions("task_idemp_1", "cust1", 30.0, idempotency_key="idemp_key_123")
    assert inv1["invoice_id"] == inv2["invoice_id"]
    assert inv2["already_existed"] is True


def test_G_duplicate_delivery():
    """Delivering a task twice returns the existing delivery record and existing invoice."""
    task_id = "task_dup_deliv_1"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=60.0)

    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    d1 = deliver_work_product(task_id, "client_dup", 60.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    d2 = deliver_work_product(task_id, "client_dup", 60.0)

    assert d1["status"] == "SUCCESS"
    assert d2["status"] == "SUCCESS"
    assert d2["already_delivered"] is True
    assert d1["invoice_id"] == d2["invoice_id"]


def test_H_duplicate_payment():
    """Submitting payment signature twice for an invoice is blocked idempotently and does not double credit."""
    task_id = "task_dup_pay_1"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=20.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliv = deliver_work_product(task_id, "client_dup_pay", 20.0)
    inv_id = deliv["invoice_id"]

    mock_tx = _make_tx_mock(amount_bu=int(20 * USDC_FACTOR), memo=inv_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        res1 = reconcile_payment(inv_id, "sig_dup_1")
        assert res1.reconciliation_status == ReconciliationStatus.RECONCILED

        res2 = reconcile_payment(inv_id, "sig_dup_1")
        assert res2.error_code in (PaymentErrorCode.DUPLICATE_SIGNATURE, PaymentErrorCode.INVOICE_ALREADY_PAID)

    with get_db() as conn:
        row = conn.execute("SELECT on_chain_reconciled_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        assert row["on_chain_reconciled_bu"] == 20 * USDC_FACTOR  # Credited exactly once



def test_I_duplicate_revenue_recognition():
    """Realized revenue from get_task_profitability is idempotent and does not compound."""
    task_id = "task_dup_rev_1"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=45.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliv = deliver_work_product(task_id, "client_rev", 45.0)
    inv_id = deliv["invoice_id"]

    mock_tx = _make_tx_mock(amount_bu=int(45 * USDC_FACTOR), memo=inv_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        reconcile_payment(inv_id, "sig_rev_45")

    p1 = get_task_profitability(task_id)
    p2 = get_task_profitability(task_id)
    assert p1.realized_revenue_usd == 45.0
    assert p2.realized_revenue_usd == 45.0
    assert p1.profit_usd == p2.profit_usd


def test_J_wrong_payment_amount():
    """Underpayment leaves invoice OPEN and does not realize revenue or credit on_chain_reconciled_bu."""
    task_id = "task_underpay_1"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=50.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliv = deliver_work_product(task_id, "client_under", 50.0)
    inv_id = deliv["invoice_id"]

    mock_tx = _make_tx_mock(amount_bu=int(25 * USDC_FACTOR), memo=inv_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        res = reconcile_payment(inv_id, "sig_underpay_25")
        assert res.reconciliation_status == ReconciliationStatus.ERROR
        assert res.payment_status == PaymentStatus.UNDERPAID

    with get_db() as conn:
        inv = conn.execute("SELECT status FROM invoices WHERE invoice_id = ?", (inv_id,)).fetchone()
        assert inv["status"] == "OPEN"
        treasury = conn.execute(
            "SELECT on_chain_reconciled_bu, unallocated_onchain_funds_bu "
            "FROM treasury_allocations WHERE id = 'default_treasury'"
        ).fetchone()
        assert treasury["on_chain_reconciled_bu"] == 0
        assert treasury["unallocated_onchain_funds_bu"] == 25 * USDC_FACTOR
        payment = conn.execute(
            "SELECT reconciliation_status, error_code FROM invoice_payments WHERE signature = ?",
            ("sig_underpay_25",),
        ).fetchone()
        assert payment["reconciliation_status"] == "ERROR"
        assert payment["error_code"] == "UNDERPAID"


def test_overpayment_is_held_unallocated_without_realized_revenue():
    """An overpayment is real treasury liquidity but cannot settle or inflate revenue."""
    task_id = "task_overpay_1"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=20.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = 'ACCEPTED' WHERE task_id = ?", (task_id,))
        conn.commit()
    delivery = deliver_work_product(task_id, "client_overpay", 20.0)
    invoice_id = delivery["invoice_id"]
    mock_tx = _make_tx_mock(amount_bu=25 * USDC_FACTOR, memo=invoice_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        result = reconcile_payment(invoice_id, "sig_overpay_25")
    assert result.reconciliation_status == ReconciliationStatus.ERROR
    assert result.payment_status == PaymentStatus.OVERPAID

    with get_db() as conn:
        invoice = conn.execute(
            "SELECT status FROM invoices WHERE invoice_id = ?", (invoice_id,)
        ).fetchone()
        treasury = conn.execute(
            "SELECT on_chain_reconciled_bu, unallocated_onchain_funds_bu "
            "FROM treasury_allocations WHERE id = 'default_treasury'"
        ).fetchone()
        payment = conn.execute(
            "SELECT reconciliation_status, error_code FROM invoice_payments WHERE signature = ?",
            ("sig_overpay_25",),
        ).fetchone()
        revenue_count = conn.execute(
            "SELECT COUNT(*) FROM realized_revenues WHERE signature = ?", ("sig_overpay_25",)
        ).fetchone()[0]
    assert invoice["status"] == "OPEN"
    assert treasury["on_chain_reconciled_bu"] == 0
    assert treasury["unallocated_onchain_funds_bu"] == 25 * USDC_FACTOR
    assert payment["reconciliation_status"] == "ERROR"
    assert payment["error_code"] == "OVERPAID"
    assert revenue_count == 0


def test_K_wrong_recipient():
    """Payment to an address other than treasury USDC ATA is rejected."""
    task_id = "task_wrong_recip"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=10.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliv = deliver_work_product(task_id, "client_wrong_recip", 10.0)
    inv_id = deliv["invoice_id"]

    mock_tx = _make_tx_mock(amount_bu=int(10 * USDC_FACTOR), recipient="WrongRecipientAddress1111111111111111111111111", memo=inv_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        res = reconcile_payment(inv_id, "sig_wrong_dest")
        assert res.error_code == PaymentErrorCode.WRONG_RECIPIENT


def test_L_wrong_mint():
    """Payment using non-USDC mint is rejected."""
    task_id = "task_wrong_mint"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=10.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliv = deliver_work_product(task_id, "client_wrong_mint", 10.0)
    inv_id = deliv["invoice_id"]

    mock_tx = _make_tx_mock(amount_bu=int(10 * USDC_FACTOR), mint="FakeTokenMintAddress111111111111111111111111", memo=inv_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        res = reconcile_payment(inv_id, "sig_wrong_mint")
        assert res.error_code == PaymentErrorCode.WRONG_MINT


def test_documented_invoice_memo_prefix_normalizes_to_invoice_id():
    from payment_service.reconciliation import _normalize_invoice_memo

    assert _normalize_invoice_memo("invoice:inv_123") == "inv_123"
    assert _normalize_invoice_memo(" invoice:inv_123 ") == "inv_123"
    assert _normalize_invoice_memo("inv_123") == "inv_123"
    assert _normalize_invoice_memo(None) is None
    assert _normalize_invoice_memo("invoice:") is None


def test_M_wrong_memo():
    """Transaction with mismatched SPL memo is classified as UNALLOCATED rather than matching invoice."""
    task_id = "task_mismatch_memo"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=10.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliv = deliver_work_product(task_id, "client_memo", 10.0)
    inv_id = deliv["invoice_id"]

    # The user-facing payment instructions document the invoice:<id> prefix.
    mock_tx = _make_tx_mock(amount_bu=int(10 * USDC_FACTOR), memo=f"invoice:inv_different_random_123")

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        res = reconcile_payment(inv_id, "sig_wrong_memo")
        assert res.reconciliation_status == ReconciliationStatus.UNALLOCATED
        retry = reconcile_payment(inv_id, "sig_wrong_memo")
        # The normal invoice endpoint rejects reused signatures; it must not
        # pretend the duplicate is a fresh successful rematch or credit it twice.
        assert retry.reconciliation_status == ReconciliationStatus.ERROR
        assert retry.error_code == PaymentErrorCode.DUPLICATE_SIGNATURE

    # The valid transfer remains unallocated, with the on-chain memo retained as
    # evidence so it can only be mapped later to the invoice it actually names.
    with get_db() as conn:
        payment = conn.execute(
            "SELECT reconciliation_status, observed_memo FROM invoice_payments WHERE signature = ?",
            ("sig_wrong_memo",),
        ).fetchone()
        treasury = conn.execute(
            "SELECT unallocated_onchain_funds_bu FROM treasury_allocations WHERE id = 'default_treasury'"
        ).fetchone()
    assert payment["reconciliation_status"] == "UNALLOCATED"
    assert payment["observed_memo"] == "inv_different_random_123"
    # Reprocessing the same finalized signature cannot double-credit the ledger.
    assert treasury["unallocated_onchain_funds_bu"] == int(10 * USDC_FACTOR)


@pytest.mark.parametrize(
    ("memo", "expected_code", "expected_observed_memo"),
    [
        (None, "NO_INVOICE_MEMO", None),
        ("invoice:inv_does_not_exist", "INVOICE_NOT_FOUND", "inv_does_not_exist"),
    ],
)
def test_observer_mode_persists_verified_unallocated_treasury_transfer(
    memo, expected_code, expected_observed_memo, monkeypatch
):
    """A real treasury deposit without a usable invoice must remain visible but unspendable."""
    import payment_service.reconciliation as reconciliation

    recipient = "SyntheticTreasuryTokenAccount1111111111111111111111111"
    mint = DEVNET_USDC_MINT
    tx = _make_tx_mock(
        amount_bu=10 * USDC_FACTOR,
        mint=mint,
        recipient=recipient,
        memo=memo,
    )
    monkeypatch.setattr(reconciliation, "get_treasury_usdc_address", lambda: recipient)
    monkeypatch.setattr(reconciliation, "_effective_usdc_mint", lambda: mint)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(None, f"sig_observer_unallocated_{expected_code}")

    assert result.reconciliation_status == ReconciliationStatus.UNALLOCATED
    assert result.error_code == expected_code
    with get_db() as conn:
        payment = conn.execute(
            """SELECT invoice_id, amount_base_units, mint, recipient, slot,
                      reconciliation_status, observed_memo
               FROM invoice_payments WHERE signature = ?""",
            (f"sig_observer_unallocated_{expected_code}",),
        ).fetchone()
        treasury = conn.execute(
            "SELECT unallocated_onchain_funds_bu, on_chain_reconciled_bu "
            "FROM treasury_allocations WHERE id = 'default_treasury'"
        ).fetchone()
        placeholder = conn.execute(
            "SELECT status FROM invoices WHERE invoice_id = ?", (payment["invoice_id"],)
        ).fetchone()

    assert payment["reconciliation_status"] == "UNALLOCATED"
    assert payment["amount_base_units"] == 10 * USDC_FACTOR
    assert payment["mint"] == mint
    assert payment["recipient"] == recipient
    assert payment["slot"] == tx["slot"]
    assert payment["observed_memo"] == expected_observed_memo
    assert placeholder["status"] == "UNALLOCATED"
    assert treasury["unallocated_onchain_funds_bu"] == 10 * USDC_FACTOR
    assert treasury["on_chain_reconciled_bu"] == 0

    # Re-observing the exact same signature is idempotent and cannot double-credit.
    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        repeat = reconcile_payment(None, f"sig_observer_unallocated_{expected_code}")
    assert repeat.reconciliation_status == ReconciliationStatus.UNALLOCATED
    with get_db() as conn:
        balance = conn.execute(
            "SELECT unallocated_onchain_funds_bu FROM treasury_allocations WHERE id = 'default_treasury'"
        ).fetchone()[0]
    assert balance == 10 * USDC_FACTOR


def test_confirmed_payment_rolls_back_when_revenue_ledger_refuses(monkeypatch):
    """A paid label or treasury increment must never survive a failed revenue write."""
    import economy

    task_id = "task_revenue_refused"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=10.0)
    with get_db() as conn:
        conn.execute(
            "UPDATE work_products SET acceptance_status = 'ACCEPTED' WHERE task_id = ?",
            (task_id,),
        )
        conn.commit()
    delivery = deliver_work_product(task_id, "client_revenue_refused", 10.0)
    invoice_id = delivery["invoice_id"]

    monkeypatch.setattr(
        economy,
        "record_realized_revenue_from_reconciled_payment",
        lambda *_args, **_kwargs: False,
    )
    tx = _make_tx_mock(amount_bu=10 * USDC_FACTOR, memo=f"invoice:{invoice_id}")
    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=tx):
        result = reconcile_payment(invoice_id, "sig_revenue_recognition_refused")

    assert result.reconciliation_status == ReconciliationStatus.ERROR
    assert result.error_code == PaymentErrorCode.ACCOUNTING_LEDGER_UNAVAILABLE
    with get_db() as conn:
        invoice = conn.execute(
            "SELECT status, payment_signature FROM invoices WHERE invoice_id = ?",
            (invoice_id,),
        ).fetchone()
        payment = conn.execute(
            "SELECT 1 FROM invoice_payments WHERE signature = ?",
            ("sig_revenue_recognition_refused",),
        ).fetchone()
        treasury = conn.execute(
            """SELECT on_chain_reconciled_bu, unallocated_onchain_funds_bu
               FROM treasury_allocations WHERE id = 'default_treasury'"""
        ).fetchone()
        revenue = conn.execute(
            "SELECT 1 FROM realized_revenues WHERE signature = ?",
            ("sig_revenue_recognition_refused",),
        ).fetchone()
    assert invoice["status"] == "OPEN"
    assert invoice["payment_signature"] is None
    assert payment is None
    assert treasury["on_chain_reconciled_bu"] == 0
    assert treasury["unallocated_onchain_funds_bu"] == 0
    assert revenue is None


def test_N_unallocated_payment():
    """An unallocated payment is recorded in invoice_payments but does NOT count as realized revenue."""
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO invoice_payments (
                payment_id, invoice_id, signature, amount_base_units, mint,
                status, detected_at, reconciliation_status
            ) VALUES ('pay_unalloc_1', 'unallocated', 'sig_unalloc_1', 50000000, ?, 'EXACT', ?, 'UNALLOCATED')
            """,
            (DEVNET_USDC_MINT, time.time())
        )
        conn.execute(
            "UPDATE treasury_allocations SET unallocated_onchain_funds_bu = 50000000 WHERE id = 'default_treasury'"
        )
        conn.commit()

    with get_db() as conn:
        treasury = conn.execute("SELECT on_chain_reconciled_bu, unallocated_onchain_funds_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        assert treasury["on_chain_reconciled_bu"] == 0
        assert treasury["unallocated_onchain_funds_bu"] == 50000000


def _prepare_unallocated_match_case(
    *,
    stored_status="UNALLOCATED",
    observed_memo="target",
    payment_mint=None,
    payment_recipient="test-treasury-ata",
    payment_slot=123456789,
    amount_bu=50_000_000,
    expected_bu=50_000_000,
    treasury_unallocated_bu=50_000_000,
):
    task_id = f"task_match_{uuid.uuid4().hex[:12]}"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=50.0)
    with get_db() as conn:
        conn.execute(
            "UPDATE work_products SET acceptance_status = 'ACCEPTED' WHERE task_id = ?",
            (task_id,),
        )
        conn.commit()
    delivery = deliver_work_product(task_id, "client_match", 50.0)
    invoice_id = delivery["invoice_id"]
    signature = f"sig_match_{uuid.uuid4().hex[:12]}"
    memo = invoice_id if observed_memo == "target" else observed_memo
    mint = payment_mint or DEVNET_USDC_MINT

    # Use explicit synthetic chain metadata. Tests never contact an RPC or move funds.
    with get_db() as conn:
        conn.execute(
            """UPDATE invoices
               SET currency = 'USDC', payment_asset = 'USDC',
                   expected_amount_base_units = ?, expected_mint = ?,
                   payment_address = ?
               WHERE invoice_id = ?""",
            (expected_bu, DEVNET_USDC_MINT, "test-treasury-ata", invoice_id),
        )
        conn.execute(
            """INSERT INTO invoice_payments (
                   payment_id, invoice_id, signature, amount_base_units, mint, slot,
                   recipient, status, detected_at, reconciliation_status, observed_memo
               ) VALUES (?, 'unallocated', ?, ?, ?, ?, ?, 'EXACT', ?, ?, ?)""",
            (
                f"pay_{uuid.uuid4().hex[:12]}",
                signature,
                amount_bu,
                mint,
                payment_slot,
                payment_recipient,
                time.time(),
                stored_status,
                memo,
            ),
        )
        conn.execute(
            """UPDATE treasury_allocations
               SET unallocated_onchain_funds_bu = ?, on_chain_reconciled_bu = 0
               WHERE id = 'default_treasury'""",
            (treasury_unallocated_bu,),
        )
        conn.commit()
    return task_id, invoice_id, signature


def test_O_later_matching_of_unallocated_payment():
    """Only a memo-proven, exact USDC payment can be reclassified to an invoice."""
    task_id, inv_id, sig = _prepare_unallocated_match_case()

    match_res = match_unallocated_payment_to_invoice(sig, inv_id)
    assert match_res["status"] == "SUCCESS"
    assert match_res["already_matched"] is False

    duplicate = match_unallocated_payment_to_invoice(sig, inv_id)
    assert duplicate["status"] == "SUCCESS"
    assert duplicate["already_matched"] is True

    with get_db() as conn:
        treasury = conn.execute(
            "SELECT on_chain_reconciled_bu, unallocated_onchain_funds_bu "
            "FROM treasury_allocations WHERE id = 'default_treasury'"
        ).fetchone()
        assert treasury["unallocated_onchain_funds_bu"] == 0
        assert treasury["on_chain_reconciled_bu"] == 50_000_000

        inv = conn.execute(
            "SELECT status, payment_signature FROM invoices WHERE invoice_id = ?",
            (inv_id,),
        ).fetchone()
        assert inv["status"] == "PAID"
        assert inv["payment_signature"] == sig

        payment = conn.execute(
            "SELECT invoice_id, reconciliation_status, observed_memo "
            "FROM invoice_payments WHERE signature = ?",
            (sig,),
        ).fetchone()
        assert payment["invoice_id"] == inv_id
        assert payment["reconciliation_status"] == "RECONCILED"
        assert payment["observed_memo"] == inv_id
        realized = conn.execute(
            "SELECT COUNT(*) FROM realized_revenues WHERE signature = ?", (sig,)
        ).fetchone()[0]
        assert realized == 1

    # Verify task profitability now recognizes only the proven reconciled payment.
    prof = get_task_profitability(task_id)
    assert prof.realized_revenue_usd == 50.0
    assert prof.is_settled is True


@pytest.mark.parametrize(
    ("kwargs", "expected_reason"),
    [
        ({"observed_memo": None}, "ONCHAIN_INVOICE_MEMO_NOT_VERIFIED"),
        ({"observed_memo": "different-invoice"}, "ONCHAIN_INVOICE_MEMO_MISMATCH"),
        ({"stored_status": "ERROR"}, "PAYMENT_NOT_UNALLOCATED"),
        ({"payment_slot": None}, "PAYMENT_NOT_FINALIZED"),
        ({"payment_mint": "wrong-mint"}, "PAYMENT_MINT_MISMATCH"),
        ({"payment_recipient": "wrong-recipient"}, "PAYMENT_RECIPIENT_MISMATCH"),
        ({"amount_bu": 49_000_000}, "AMOUNT_MISMATCH"),
        ({"treasury_unallocated_bu": 1}, "UNALLOCATED_TREASURY_BALANCE_INSUFFICIENT"),
    ],
)
def test_unallocated_match_rejects_unproven_or_inconsistent_payment(kwargs, expected_reason):
    _task_id, inv_id, sig = _prepare_unallocated_match_case(**kwargs)

    with get_db() as conn:
        before = dict(conn.execute(
            """SELECT unallocated_onchain_funds_bu, on_chain_reconciled_bu
               FROM treasury_allocations WHERE id = 'default_treasury'"""
        ).fetchone())

    result = match_unallocated_payment_to_invoice(sig, inv_id)
    assert result["status"] == "FAILED"
    assert result["reason"].startswith(expected_reason)

    with get_db() as conn:
        after = dict(conn.execute(
            """SELECT unallocated_onchain_funds_bu, on_chain_reconciled_bu
               FROM treasury_allocations WHERE id = 'default_treasury'"""
        ).fetchone())
        invoice = conn.execute(
            "SELECT status FROM invoices WHERE invoice_id = ?", (inv_id,)
        ).fetchone()
        payment = conn.execute(
            "SELECT reconciliation_status FROM invoice_payments WHERE signature = ?", (sig,)
        ).fetchone()
    assert after == before
    assert invoice["status"] == "OPEN"
    assert payment["reconciliation_status"] == kwargs.get("stored_status", "UNALLOCATED")


def test_P_virtual_seed_contamination():
    """Virtual seed is never added to realized revenue or counted towards paid invoice amount."""
    task_id = "task_seed_test_1"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=100.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliv = deliver_work_product(task_id, "client_seed", 100.0)
    
    with get_db() as conn:
        conn.execute("UPDATE treasury_allocations SET virtual_seed_bu = 999999999999 WHERE id = 'default_treasury'")
        conn.commit()

    profitability = get_task_profitability(task_id)
    assert profitability.realized_revenue_usd == 0.0
    assert profitability.is_settled is False


def test_Q_revenue_not_equal_treasury():
    """Realized revenue from an invoice does not equal total treasury balance."""
    task_id = "task_rev_vs_treasury"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=30.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliv = deliver_work_product(task_id, "client_q", 30.0)
    inv_id = deliv["invoice_id"]

    mock_tx = _make_tx_mock(amount_bu=int(30 * USDC_FACTOR), memo=inv_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        reconcile_payment(inv_id, "sig_q_30")

    prof = get_task_profitability(task_id)
    assert prof.realized_revenue_usd == 30.0

    with get_db() as conn:
        treasury = conn.execute("SELECT total_balance_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        # Treasury has 500 USDC seed / operating budget; revenue is 30 USDC
        assert treasury["total_balance_bu"] != 30 * USDC_FACTOR


def test_R_revenue_not_equal_profit():
    """Profit is explicitly Revenue minus Measured Cost."""
    task_id = "task_rev_vs_profit"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=50.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliv = deliver_work_product(task_id, "client_r", 50.0)
    inv_id = deliv["invoice_id"]

    mock_tx = _make_tx_mock(amount_bu=int(50 * USDC_FACTOR), memo=inv_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        reconcile_payment(inv_id, "sig_r_50")

    prof = get_task_profitability(task_id)
    assert prof.realized_revenue_usd == 50.0
    assert prof.measured_cost_usd > 0.0
    assert prof.profit_usd == round(50.0 - prof.measured_cost_usd, 6)
    assert prof.profit_usd != prof.realized_revenue_usd


def test_S_treasury_not_equal_profit():
    """Treasury on_chain_reconciled liquidity increases by full payment, distinct from profit."""
    task_id = "task_treasury_vs_profit"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=100.0)
    with get_db() as conn:
        conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
        conn.commit()
    deliv = deliver_work_product(task_id, "client_s", 100.0)
    inv_id = deliv["invoice_id"]

    mock_tx = _make_tx_mock(amount_bu=int(100 * USDC_FACTOR), memo=inv_id)

    with patch("payment_service.reconciliation._rpc_get_transaction", return_value=mock_tx):
        reconcile_payment(inv_id, "sig_s_100")

    prof = get_task_profitability(task_id)
    with get_db() as conn:
        treasury = conn.execute("SELECT on_chain_reconciled_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        reconciled_liquidity_usd = treasury["on_chain_reconciled_bu"] / USDC_FACTOR
        assert reconciled_liquidity_usd == 100.0
        assert prof.profit_usd < 100.0  # Profit is reduced by measured cost


def test_T_zero_broadcast_and_zero_spending_capability():
    """Phase 7B maintains zero autonomous spending, signing, keypair loading, or broadcasting capability."""
    import inspect
    import economic_core.value_delivery as vd_mod
    import agent as agent_mod

    for mod in [vd_mod, agent_mod]:
        src = inspect.getsource(mod)
        for banned in [
            "sendTransaction",
            "sendRawTransaction",
            "Keypair(",
            "private_key",
            "secret_key"
        ]:
            assert banned not in src

def test_sol_profitability_does_not_treat_native_amount_as_usd():
    """SOL invoices preserve lamports and report USD profitability as unmeasured."""
    task_id = "task_sol_profitability_units"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=0.0)
    with get_db() as conn:
        conn.execute(
            "UPDATE tasks SET agreed_asset = 'SOL', agreed_amount_base_units = ?, client_fee_usd = 0 WHERE id = ?",
            (1_500_000_000, task_id),
        )
        conn.execute(
            "UPDATE work_products SET agreed_price_usd = 0, acceptance_status = 'ACCEPTED' WHERE task_id = ?",
            (task_id,),
        )
        conn.commit()

    delivery = deliver_work_product(task_id, client_id="client_sol", agreed_price_usd=0.0)
    assert delivery["status"] == "SUCCESS"

    profitability = get_task_profitability(task_id)
    assert profitability.revenue_asset == "SOL"
    assert profitability.agreed_revenue_base_units == 1_500_000_000
    assert profitability.realized_revenue_base_units == 0
    assert profitability.agreed_revenue_usd is None
    assert profitability.realized_revenue_usd is None
    assert profitability.profit_usd is None
    assert profitability.valuation_status == "UNMEASURED_NO_USD_ORACLE"

def test_legacy_sol_invoice_with_default_usdc_asset_stays_unvalued():
    """An old SOL currency row may inherit payment_asset='USDC' during migration.
    Conflicting metadata must not create USD revenue/profit."""
    task_id = "task_legacy_sol_asset_conflict"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=0.0)
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """UPDATE tasks
               SET agreed_asset = 'SOL', agreed_amount_base_units = ?, client_fee_usd = 0
               WHERE id = ?""",
            (1_000_000_000, task_id),
        )
        conn.execute(
            """INSERT INTO invoices (
                   invoice_id, task_id, amount, currency, status, created_at,
                   payment_signature, expected_amount_base_units
               ) VALUES (?, ?, 1.0, 'SOL', 'PAID', ?, ?, 1000000000)""",
            ("inv_legacy_sol_conflict", task_id, now, "sig_legacy_sol_conflict"),
        )
        # payment_asset is deliberately omitted: its migrated DB default is USDC.
        conn.execute(
            """INSERT INTO invoice_payments (
                   payment_id, invoice_id, signature, amount_base_units, mint,
                   status, detected_at, finalized_at, reconciliation_status
               ) VALUES (?, ?, ?, ?, 'SOL', 'EXACT', ?, ?, 'RECONCILED')""",
            ("pay_legacy_sol_conflict", "inv_legacy_sol_conflict",
             "sig_legacy_sol_conflict", 1_000_000_000, now, now),
        )
        conn.commit()

    profitability = get_task_profitability(task_id)
    assert profitability.revenue_asset == "UNKNOWN_ASSET"
    assert profitability.agreed_revenue_base_units == 1_000_000_000
    assert profitability.agreed_revenue_usd is None
    assert profitability.realized_revenue_usd is None
    assert profitability.profit_usd is None


def test_paid_invoice_without_reconciled_payment_is_not_realized_revenue():
    task_id = "task_unverified_paid_label"
    _create_mock_completed_task_and_work_product(task_id, agreed_usd=42.0)
    with get_db() as conn:
        conn.execute(
            "UPDATE work_products SET acceptance_status = 'ACCEPTED' WHERE task_id = ?",
            (task_id,),
        )
        conn.commit()

    delivery = deliver_work_product(task_id, client_id="client_unverified", agreed_price_usd=42.0)
    assert delivery["status"] == "SUCCESS"
    with get_db() as conn:
        conn.execute(
            "UPDATE invoices SET status = 'PAID', payment_signature = ? WHERE invoice_id = ?",
            ("orphaned-signature-without-payment-row", delivery["invoice_id"]),
        )
        conn.commit()

    profitability = get_task_profitability(task_id)
    assert profitability.realized_revenue_usd == 0.0
    assert profitability.is_settled is False

