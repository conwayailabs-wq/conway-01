"""
economic_core/value_delivery.py — Phase 7B Autonomous Value Delivery & Invoicing Pipeline.

CORE ECONOMIC INVARIANTS:
1. AGREED REVENUE IS NOT REALIZED REVENUE.
2. INVOICE IS NOT CASH.
3. DELIVERY IS NOT PAYMENT.
4. REALIZED REVENUE IS NOT PROFIT.
5. TREASURY BALANCE IS NOT PROFIT.
6. VIRTUAL SEED IS NEVER REVENUE OR REAL LIQUIDITY.
7. UNALLOCATED FUNDS ARE NEVER AUTOMATICALLY PROFIT.
8. ONLY REAL RECONCILED PAYMENTS MAY BECOME REALIZED REVENUE.
9. NO SIMULATED PAYMENTS.
10. NO AUTONOMOUS SPENDING.
11. NO MAINNET.
12. ZERO NEW SIGNING/BROADCAST CAPABILITY.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import time
import uuid
from dataclasses import dataclass, asdict
from typing import Any, Dict, Optional, Tuple

from database import get_db
from accounting import aggregate_task_costs, CostBreakdown
from payment_service.reconciliation import (
    create_invoice_with_payment_instructions,
    TREASURY_USDC_ADDRESS,
    USDC_FACTOR,
)
from payment_service.models import InvoiceStatus, ReconciliationStatus, PaymentStatus

logger = logging.getLogger(__name__)


@dataclass
class DeliveryRecord:
    task_id: str
    work_product_id: str
    client_id: str
    agreed_price_usd: float
    invoice_id: str
    delivery_status: str
    delivered_at: float
    payment_instructions: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ProfitabilityRecord:
    task_id: str
    invoice_id: str
    client_id: Optional[str]
    # USD values are None when the invoice asset has no verified USD valuation.
    agreed_revenue_usd: Optional[float]
    realized_revenue_usd: Optional[float]
    measured_cost_usd: float
    profit_usd: Optional[float]
    is_settled: bool
    unmeasured_costs: list[str]
    revenue_asset: str = "USDC"
    agreed_revenue_base_units: int = 0
    realized_revenue_base_units: int = 0
    valuation_status: str = "USDC_USD_PARITY_ASSUMED"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def deliver_work_product(
    task_id: str,
    client_id: str,
    agreed_price_usd: float,
    *,
    idempotency_key: Optional[str] = None
) -> Dict[str, Any]:
    """
    Deliver a completed work product to a client and issue a formal invoice.
    
    CRITICAL RULES:
    - Does NOT modify treasury liquidity (neither total_balance_bu nor on_chain_reconciled_bu).
    - Does NOT record realized revenue.
    - Accounts receivable / Invoices do NOT count as cash.
    - Idempotent: Repeated delivery returns existing delivery & invoice record.
    """
    if not isinstance(task_id, str) or not task_id.strip():
        return {"status": "FAILED", "reason": "INVALID_TASK_ID"}
    if isinstance(agreed_price_usd, bool):
        raise ValueError("Agreed price must be finite and non-negative.")
    raw_price = float(agreed_price_usd)
    if not math.isfinite(raw_price) or raw_price < 0:
        raise ValueError("Agreed price must be finite and non-negative.")

    now = time.time()
    with get_db() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as _exc:
            import logging; logging.getLogger(__name__).debug('suppressed: %s', _exc)
        cursor = conn.cursor()
        
        # 1. Verify task exists and is COMPLETED
        cursor.execute("SELECT id, status, agreed_asset, agreed_amount_base_units FROM tasks WHERE id = ?", (task_id,))
        task_row = cursor.fetchone()
        if not task_row:
            return {"status": "FAILED", "reason": "TASK_NOT_FOUND"}
        if task_row["status"] != "COMPLETED":
            return {"status": "FAILED", "reason": f"TASK_NOT_COMPLETED (status: {task_row['status']})"}

        # 2. Verify work product exists and is COMPLETED
        cursor.execute("SELECT id, status, delivery_status, acceptance_status, client_id, agreed_price_usd, delivery_timestamp FROM work_products WHERE task_id = ?", (task_id,))
        wp_row = cursor.fetchone()
        if not wp_row:
            return {"status": "FAILED", "reason": "WORK_PRODUCT_NOT_FOUND"}
        if wp_row["status"] != "COMPLETED":
            return {"status": "FAILED", "reason": f"WORK_PRODUCT_NOT_COMPLETED (status: {wp_row['status']})"}
        if wp_row["acceptance_status"] == "EXPIRED":
            return {"status": "FAILED", "reason": "WORK_PRODUCT_EXPIRED"}
        if wp_row["acceptance_status"] != "ACCEPTED":
            return {"status": "FAILED", "reason": f"WORK_PRODUCT_NOT_ACCEPTED (status: {wp_row['acceptance_status']})"}

        wp_id = wp_row["id"]

        # 3. Check for existing delivery (Idempotency)
        cursor.execute("SELECT invoice_id, status FROM invoices WHERE task_id = ?", (task_id,))
        inv_row = cursor.fetchone()
        if wp_row["delivery_status"] == "DELIVERED" and inv_row:
            inv_id = inv_row["invoice_id"]
            cursor.execute("SELECT * FROM invoices WHERE invoice_id = ?", (inv_id,))
            full_inv = dict(cursor.fetchone())
            amount_bu = full_inv.get("expected_amount_base_units") or int(round(agreed_price_usd * USDC_FACTOR))
            from payment_service.reconciliation import _build_payment_instructions
            return {
                "status": "SUCCESS",
                "delivery_status": "DELIVERED",
                "already_delivered": True,
                "task_id": task_id,
                "work_product_id": wp_id,
                "client_id": wp_row["client_id"] or client_id,
                "agreed_price_usd": wp_row["agreed_price_usd"] or agreed_price_usd,
                "invoice_id": inv_id,
                "delivered_at": wp_row["delivery_timestamp"],
                "payment_instructions": _build_payment_instructions(full_inv, amount_bu)
            }

        # 4. Create formal Invoice (Accounts Receivable) natively with base units
        invoice_idemp = idempotency_key or f"inv_task_{task_id}"
        
        # Check idempotency first
        cursor.execute("SELECT invoice_id FROM invoices WHERE idempotency_key = ?", (invoice_idemp,))
        existing_inv = cursor.fetchone()
        if existing_inv:
            invoice_id = existing_inv["invoice_id"]
        else:
            invoice_id = f"inv_{uuid.uuid4().hex[:12]}"
            
            # Use task's native asset — fall back to USDC + agreed_price_usd for legacy tasks
            asset = task_row["agreed_asset"] or "USDC"
            base_units = task_row["agreed_amount_base_units"] or 0
            
            # Legacy fallback: if base_units not set, compute from agreed_price_usd
            if base_units == 0 and agreed_price_usd and agreed_price_usd > 0:
                factor = 1_000_000 if asset == "USDC" else 1_000_000_000
                base_units = int(round(agreed_price_usd * factor))
            
            # amount_display for human-readable column
            amount_display = base_units / (1e6 if asset == "USDC" else 1e9)
            
            # Persist network and asset verification metadata on the invoice.
            # Legacy invoices without these fields are not eligible for automatic
            # UNALLOCATED rematching because the original chain context is unknown.
            from payment_service.reconciliation import (
                _effective_usdc_mint,
                _network_label,
                get_treasury_usdc_address,
            )
            payment_network = _network_label()
            payment_address = get_treasury_usdc_address() if asset == "USDC" else None
            expected_mint = _effective_usdc_mint() if asset == "USDC" else None
            cursor.execute(
                """
                INSERT INTO invoices (
                    invoice_id, task_id, customer_id, amount, currency, status,
                    created_at, idempotency_key, payment_asset, expected_amount_base_units,
                    payment_network, payment_address, expected_mint, payment_status,
                    reconciliation_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', 'PENDING')
                """,
                (
                    invoice_id, task_id, client_id, amount_display, asset,
                    InvoiceStatus.OPEN.value, now, invoice_idemp, asset, base_units,
                    payment_network, payment_address, expected_mint,
                )
            )
            conn.commit()

        # 5. Update work product delivery state
        cursor.execute(
            """
            UPDATE work_products
            SET client_id = ?,
                agreed_price_usd = ?,
                delivery_status = 'DELIVERED',
                delivery_timestamp = ?
            WHERE task_id = ?
            """,
            (client_id, agreed_price_usd, now, task_id)
        )
        
        # Ensure task client_fee_usd is updated
        cursor.execute(
            "UPDATE tasks SET client_fee_usd = ? WHERE id = ?",
            (agreed_price_usd, task_id)
        )
        conn.commit()

    from database import log_workflow_event
    log_workflow_event(
        event_type="DELIVERED",
        task_id=task_id,
        client_id=client_id,
        previous_state="ACCEPTED",
        new_state="DELIVERED",
        actor="delivery_engine",
        details={"work_product_id": wp_id, "invoice_id": invoice_id}
    )
    log_workflow_event(
        event_type="INVOICE_CREATED",
        task_id=task_id,
        client_id=client_id,
        previous_state="DRAFT",
        new_state="OPEN",
        actor="invoicing_engine",
        details={"invoice_id": invoice_id, "amount_base_units": base_units, "currency": asset}
    )

    return {
        "status": "SUCCESS",
        "delivery_status": "DELIVERED",
        "already_delivered": False,
        "task_id": task_id,
        "work_product_id": wp_id,
        "client_id": client_id,
        "agreed_price_usd": agreed_price_usd,
        "invoice_id": invoice_id,
        "delivered_at": now,
        "payment_instructions": {
            "note": "Invoice issued. Payment tracked via reconciliation.",
            "invoice_id": invoice_id
        }
    }


def get_task_profitability(task_id: str) -> ProfitabilityRecord:
    """
    Calculate task profitability without mixing native asset units with USD.

    USDC revenue is reported in nominal USD under the project's parity
    assumption. SOL revenue remains in lamports and USD profitability is None
    until a trustworthy historical USD valuation is available.
    """
    breakdown = aggregate_task_costs(task_id)
    measured_cost = breakdown.accounting_cost_usd

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM invoices WHERE task_id = ?", (task_id,))
        inv_row = cursor.fetchone()

        cursor.execute("SELECT * FROM work_products WHERE task_id = ?", (task_id,))
        wp_row = cursor.fetchone()

        cursor.execute(
            "SELECT agreed_asset, agreed_amount_base_units FROM tasks WHERE id = ?",
            (task_id,),
        )
        task_row = cursor.fetchone()

        invoice = dict(inv_row) if inv_row else {}
        work_product = dict(wp_row) if wp_row else {}
        task = dict(task_row) if task_row else {}

        client_id = work_product.get("client_id") or invoice.get("customer_id")
        invoice_id = str(invoice.get("invoice_id") or "")
        payment_asset = str(invoice.get("payment_asset") or "").upper()
        invoice_currency = str(invoice.get("currency") or "").upper()
        supported_assets = {"USDC", "SOL"}
        if (
            payment_asset in supported_assets
            and invoice_currency in supported_assets
            and payment_asset != invoice_currency
        ):
            # Column migrations can populate payment_asset='USDC' on an old
            # SOL invoice. Conflicting fields are unknown, never silently USD.
            asset = "UNKNOWN_ASSET"
        elif invoice_currency in supported_assets:
            asset = invoice_currency
        elif payment_asset in supported_assets:
            asset = payment_asset
        else:
            asset = str(
                invoice.get("payment_asset")
                or invoice.get("currency")
                or task.get("agreed_asset")
                or "UNKNOWN_ASSET"
            ).upper()

        agreed_bu = int(
            task.get("agreed_amount_base_units")
            or invoice.get("expected_amount_base_units")
            or 0
        )
        if agreed_bu <= 0 and invoice.get("amount") is not None:
            decimals = 6 if asset == "USDC" else 9 if asset == "SOL" else None
            if decimals is not None:
                agreed_bu = int(round(float(invoice["amount"]) * (10 ** decimals)))

        # A PAID label alone is not sufficient accounting evidence. Require the
        # reconciled payment row and derive realized revenue from its native units.
        payment = None
        if invoice.get("status") == "PAID" and invoice.get("payment_signature"):
            payment = cursor.execute(
                "SELECT amount_base_units, reconciliation_status, status "
                "FROM invoice_payments WHERE signature = ? AND invoice_id = ?",
                (invoice["payment_signature"], invoice_id),
            ).fetchone()
        recorded_payment_bu = int(payment["amount_base_units"] or 0) if payment else 0
        payment_verified = bool(
            payment
            and recorded_payment_bu > 0
            and str(payment["reconciliation_status"] or "").upper() == "RECONCILED"
        )
        is_paid = invoice.get("status") == "PAID" and payment_verified
        realized_bu = recorded_payment_bu if is_paid else 0

        if asset == "USDC":
            agreed_revenue_usd: Optional[float] = (
                float(work_product["agreed_price_usd"])
                if work_product.get("agreed_price_usd")
                else float(invoice["amount"]) if invoice.get("amount") is not None else 0.0
            )
            realized_revenue_usd: Optional[float] = (
                realized_bu / USDC_FACTOR if is_paid else 0.0
            )
            profit_usd: Optional[float] = round(realized_revenue_usd - measured_cost, 6)
            valuation_status = "USDC_USD_PARITY_ASSUMED"
        elif asset == "SOL":
            # Never reinterpret SOL (or lamports) as dollars. Keep native units
            # visible and explicitly mark USD revenue/profit as unmeasured.
            agreed_revenue_usd = None
            realized_revenue_usd = None
            profit_usd = None
            valuation_status = "UNMEASURED_NO_USD_ORACLE"
        else:
            agreed_revenue_usd = None
            realized_revenue_usd = None
            profit_usd = None
            valuation_status = "UNKNOWN_ASSET"

    return ProfitabilityRecord(
        task_id=task_id,
        invoice_id=invoice_id,
        client_id=client_id,
        agreed_revenue_usd=agreed_revenue_usd,
        realized_revenue_usd=realized_revenue_usd,
        measured_cost_usd=measured_cost,
        profit_usd=profit_usd,
        is_settled=is_paid,
        unmeasured_costs=breakdown.unmeasured_costs,
        revenue_asset=asset,
        agreed_revenue_base_units=agreed_bu,
        realized_revenue_base_units=realized_bu,
        valuation_status=valuation_status,
    )


def match_unallocated_payment_to_invoice(
    signature: str,
    invoice_id: str,
    *,
    db_conn=None
) -> Dict[str, Any]:
    """Remap an unallocated payment only when persisted on-chain evidence proves
    the exact invoice memo, asset/mint, destination, and amount.

    Matching is a ledger reclassification, not payment verification: the payment
    must already have been validated by reconciliation and explicitly remain
    UNALLOCATED. An amount match alone must never turn a transfer into revenue.
    """
    from database import get_db

    conn_ctx = db_conn if db_conn is not None else get_db()
    with (conn_ctx if db_conn is None else _noop_conn(db_conn)) as conn:
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM invoice_payments WHERE signature = ?", (signature,))
        pay_row = cursor.fetchone()
        if not pay_row:
            return {"status": "FAILED", "reason": "PAYMENT_NOT_FOUND"}
        payment = dict(pay_row)

        cursor.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,))
        inv_row = cursor.fetchone()
        if not inv_row:
            return {"status": "FAILED", "reason": "INVOICE_NOT_FOUND"}
        invoice = dict(inv_row)

        # Idempotency is valid only when both records already agree that this
        # exact signature settled this exact invoice.
        if (
            str(invoice.get("status") or "").upper() == "PAID"
            and invoice.get("payment_signature") == signature
            and payment.get("invoice_id") == invoice_id
            and str(payment.get("reconciliation_status") or "").upper() == "RECONCILED"
        ):
            return {
                "status": "SUCCESS",
                "already_matched": True,
                "invoice_id": invoice_id,
                "signature": signature,
                "amount_base_units": int(payment.get("amount_base_units") or 0),
            }
        if str(invoice.get("status") or "").upper() == "PAID":
            return {"status": "FAILED", "reason": "INVOICE_ALREADY_PAID_BY_ANOTHER_TRANSACTION"}
        if str(invoice.get("status") or "").upper() != "OPEN":
            return {"status": "FAILED", "reason": "INVOICE_NOT_OPEN"}

        if str(payment.get("reconciliation_status") or "").upper() != "UNALLOCATED":
            return {"status": "FAILED", "reason": "PAYMENT_NOT_UNALLOCATED"}
        if payment.get("slot") is None:
            return {"status": "FAILED", "reason": "PAYMENT_NOT_FINALIZED"}

        # The observer persisted the normalized invoice ID read from the actual
        # Solana memo. Missing or conflicting evidence requires manual review;
        # it cannot be replaced by caller-supplied IDs or matching amounts.
        observed_memo = str(payment.get("observed_memo") or "").strip()
        if not observed_memo:
            return {"status": "FAILED", "reason": "ONCHAIN_INVOICE_MEMO_NOT_VERIFIED"}
        if observed_memo != str(invoice_id).strip():
            return {"status": "FAILED", "reason": "ONCHAIN_INVOICE_MEMO_MISMATCH"}

        invoice_asset = str(invoice.get("payment_asset") or "").upper()
        invoice_currency = str(invoice.get("currency") or "").upper()
        if invoice_asset != "USDC" or invoice_currency not in {"USDC", "USD"}:
            return {"status": "FAILED", "reason": "INVOICE_ASSET_NOT_VERIFIED_USDC"}

        expected_bu = int(invoice.get("expected_amount_base_units") or 0)
        amount_bu = int(payment.get("amount_base_units") or 0)
        if expected_bu <= 0:
            return {"status": "FAILED", "reason": "INVOICE_AMOUNT_NOT_CONFIGURED"}
        if amount_bu <= 0:
            return {"status": "FAILED", "reason": "INVALID_PAYMENT_AMOUNT"}
        if amount_bu != expected_bu:
            return {
                "status": "FAILED",
                "reason": f"AMOUNT_MISMATCH (expected {expected_bu}, got {amount_bu})",
            }

        expected_mint = str(invoice.get("expected_mint") or "").strip()
        actual_mint = str(payment.get("mint") or "").strip()
        if not expected_mint:
            return {"status": "FAILED", "reason": "INVOICE_MINT_NOT_CONFIGURED"}
        if not actual_mint or actual_mint != expected_mint:
            return {"status": "FAILED", "reason": "PAYMENT_MINT_MISMATCH"}

        expected_recipient = str(invoice.get("payment_address") or "").strip()
        actual_recipient = str(payment.get("recipient") or "").strip()
        if not expected_recipient:
            return {"status": "FAILED", "reason": "INVOICE_RECIPIENT_NOT_CONFIGURED"}
        if not actual_recipient or actual_recipient != expected_recipient:
            return {"status": "FAILED", "reason": "PAYMENT_RECIPIENT_MISMATCH"}

        now = time.time()

        # Guard each transition in SQL as well as validating the snapshot above.
        # If any guarded update loses a race, roll back the whole reclassification.
        cursor.execute(
            """
            UPDATE treasury_allocations
            SET unallocated_onchain_funds_bu = unallocated_onchain_funds_bu - ?,
                on_chain_reconciled_bu = on_chain_reconciled_bu + ?,
                updated_at = ?
            WHERE id = 'default_treasury'
              AND unallocated_onchain_funds_bu >= ?
            """,
            (amount_bu, amount_bu, now, amount_bu),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return {"status": "FAILED", "reason": "UNALLOCATED_TREASURY_BALANCE_INSUFFICIENT"}

        cursor.execute(
            """
            UPDATE invoice_payments
            SET invoice_id = ?, reconciliation_status = 'RECONCILED',
                status = 'EXACT', finalized_at = ?
            WHERE signature = ? AND reconciliation_status = 'UNALLOCATED'
              AND observed_memo = ? AND slot IS NOT NULL
              AND amount_base_units = ? AND mint = ? AND recipient = ?
            """,
            (
                invoice_id, now, signature, observed_memo,
                amount_bu, actual_mint, actual_recipient,
            ),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return {"status": "FAILED", "reason": "PAYMENT_STATE_CHANGED"}

        cursor.execute(
            """
            UPDATE invoices
            SET status = 'PAID', payment_status = 'EXACT',
                payment_signature = ?, confirmed_at = ?,
                reconciliation_status = 'RECONCILED', paid_at = ?
            WHERE invoice_id = ? AND status = 'OPEN'
              AND expected_amount_base_units = ? AND expected_mint = ?
              AND payment_address = ?
              AND UPPER(COALESCE(payment_asset, '')) = 'USDC'
              AND UPPER(COALESCE(currency, '')) IN ('USDC', 'USD')
            """,
            (signature, now, now, invoice_id, expected_bu, expected_mint, expected_recipient),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return {"status": "FAILED", "reason": "INVOICE_STATE_CHANGED"}

        # Keep the manual remapping path consistent with normal reconciliation:
        # the payment row, invoice, canonical realized-revenue row, and derived
        # revenue ledgers must commit together or not at all.
        try:
            from economy import record_realized_revenue_from_reconciled_payment

            recognized = record_realized_revenue_from_reconciled_payment(
                invoice_id, signature, cursor=cursor
            )
        except Exception as exc:  # noqa: BLE001 - accounting failure blocks rematch
            conn.rollback()
            return {
                "status": "FAILED",
                "reason": f"REVENUE_RECOGNITION_FAILED ({type(exc).__name__})",
            }
        if not recognized:
            conn.rollback()
            return {"status": "FAILED", "reason": "REVENUE_RECOGNITION_FAILED"}

        conn.commit()

    return {
        "status": "SUCCESS",
        "already_matched": False,
        "invoice_id": invoice_id,
        "signature": signature,
        "amount_base_units": amount_bu,
        "realized_at": now,
    }

class _noop_conn:
    def __init__(self, conn):
        self._conn = conn
    def __enter__(self):
        return self._conn
    def __exit__(self, *_):
        pass
