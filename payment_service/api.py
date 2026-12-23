"""
payment_service/api.py — FastAPI router for Solana-native USDC payment & reconciliation.

SECURITY INVARIANTS:
  - POST /invoice creates invoice only — no on-chain action
  - GET endpoints are read-only (DB + optional RPC read)
  - No broadcast endpoints
  - No signing endpoints
  - All endpoints respect existing operator auth
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException

from database import get_db
from security.auth import require_operator

from payment_service.models import (
    CreateInvoiceRequest,
    CreateInvoiceResponse,
    InvoicePaymentRecord,
    InvoicePaymentsResponse,
    InvoiceResponse,
    PaymentInstructions,
    ReconciliationResult,
    ReconcileRequest,
)
from payment_service.reconciliation import (
    TREASURY_USDC_ADDRESS,
    USDC_FACTOR,
    create_invoice_with_payment_instructions,
    reconcile_payment,
)
from config import config

router = APIRouter(prefix="/api/economy", tags=["payment"])


# ---------------------------------------------------------------------------
# Invoice creation
# ---------------------------------------------------------------------------

@router.post("/invoice", response_model=CreateInvoiceResponse)
def create_invoice(
    body: CreateInvoiceRequest,
    _: None = Depends(require_operator),
) -> CreateInvoiceResponse:
    """
    Create a new USDC Devnet invoice and return payment instructions.

    This endpoint does NOT:
      - send any transaction
      - sign anything
      - access private keys

    Idempotent: supply the same idempotency_key to retrieve an existing invoice.
    """
    try:
        result = create_invoice_with_payment_instructions(
            task_id=body.task_id,
            customer_id=body.customer_id,
            amount_usdc=body.amount_usdc,
            currency=body.currency.upper(),
            description=body.description,
            expires_in_seconds=body.expires_in_seconds or 3600,
            idempotency_key=body.idempotency_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception:
        raise HTTPException(status_code=500, detail="Invoice creation failed.")

    pi_dict = result["payment_instructions"]
    return CreateInvoiceResponse(
        invoice_id=result["invoice_id"],
        status=result["status"],
        already_existed=result.get("already_existed", False),
        payment_instructions=PaymentInstructions(
            payment_network=pi_dict["payment_network"],
            payment_asset=pi_dict["payment_asset"],
            payment_address=pi_dict["payment_address"],
            expected_amount_usdc=pi_dict["expected_amount_usdc"],
            expected_amount_base_units=pi_dict["expected_amount_base_units"],
            expected_mint=pi_dict["expected_mint"],
            expires_at=pi_dict.get("expires_at"),
            memo_hint=pi_dict["memo_hint"],
        ),
    )


# ---------------------------------------------------------------------------
# Invoice read endpoints
# ---------------------------------------------------------------------------

@router.get("/invoice/{invoice_id}", response_model=InvoiceResponse)
def get_invoice(
    invoice_id: str,
    _: None = Depends(require_operator),
) -> InvoiceResponse:
    """Return the full invoice record including Solana payment fields."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Invoice not found")

    inv = dict(row)
    expected_bu = inv.get("expected_amount_base_units")
    amount_usdc = inv.get("amount")

    pi = None
    if inv.get("payment_address"):
        pi = PaymentInstructions(
            payment_network=inv.get("payment_network", "solana-devnet"),
            payment_asset=inv.get("payment_asset", "USDC"),
            payment_address=inv["payment_address"],
            expected_amount_usdc=amount_usdc or (expected_bu / USDC_FACTOR if expected_bu else 0.0),
            expected_amount_base_units=expected_bu or 0,
            expected_mint=inv.get("expected_mint") or config.USDC_MINT,
            expires_at=inv.get("expires_at"),
            memo_hint=f"invoice:{invoice_id}",
        )

    return InvoiceResponse(
        invoice_id=inv["invoice_id"],
        task_id=inv.get("task_id"),
        customer_id=inv.get("customer_id"),
        amount=amount_usdc,
        currency=inv.get("currency", "USDC"),
        status=inv.get("status", "DRAFT"),
        created_at=inv.get("created_at"),
        paid_at=inv.get("paid_at"),
        idempotency_key=inv.get("idempotency_key"),
        payment_network=inv.get("payment_network"),
        payment_asset=inv.get("payment_asset"),
        payment_address=inv.get("payment_address"),
        expected_amount_base_units=expected_bu,
        expected_mint=inv.get("expected_mint"),
        payment_status=inv.get("payment_status"),
        payment_signature=inv.get("payment_signature"),
        confirmed_at=inv.get("confirmed_at"),
        expires_at=inv.get("expires_at"),
        reconciliation_status=inv.get("reconciliation_status"),
        payment_instructions=pi,
    )


@router.get("/invoice/{invoice_id}/payments", response_model=InvoicePaymentsResponse)
def get_invoice_payments(
    invoice_id: str,
    _: None = Depends(require_operator),
) -> InvoicePaymentsResponse:
    """Return all payment records associated with this invoice."""
    with get_db() as conn:
        inv = conn.execute(
            "SELECT invoice_id FROM invoices WHERE invoice_id = ?", (invoice_id,)
        ).fetchone()
        if inv is None:
            raise HTTPException(status_code=404, detail="Invoice not found")

        rows = conn.execute(
            "SELECT * FROM invoice_payments WHERE invoice_id = ? ORDER BY detected_at DESC",
            (invoice_id,),
        ).fetchall()

    payments = [
        InvoicePaymentRecord(
            payment_id=d["payment_id"],
            invoice_id=d["invoice_id"],
            signature=d["signature"],
            amount_base_units=d["amount_base_units"] or 0,
            mint=d["mint"] or "",
            sender=d.get("sender"),
            recipient=d.get("recipient"),
            slot=d.get("slot"),
            status=d["status"],
            detected_at=d.get("detected_at"),
            finalized_at=d.get("finalized_at"),
            reconciliation_status=d["reconciliation_status"],
            error_code=d.get("error_code"),
            error_message=d.get("error_message"),
        )
        for d in (dict(r) for r in rows)
    ]

    return InvoicePaymentsResponse(
        invoice_id=invoice_id,
        payments=payments,
        count=len(payments),
    )


# ---------------------------------------------------------------------------
# Payment alias endpoint
# ---------------------------------------------------------------------------

@router.get("/payment/{invoice_id}", response_model=InvoicePaymentsResponse)
def get_payment_for_invoice(
    invoice_id: str,
    _: None = Depends(require_operator),
) -> InvoicePaymentsResponse:
    """Alias: return payment records for an invoice (same as /invoice/{id}/payments)."""
    return get_invoice_payments(invoice_id, _)


# ---------------------------------------------------------------------------
# Reconciliation endpoints (on-demand, read-only RPC)
# ---------------------------------------------------------------------------

@router.get("/reconciliation/{invoice_id}", response_model=ReconciliationResult)
def get_reconciliation(
    invoice_id: str,
    signature: Optional[str] = None,
    _: None = Depends(require_operator),
) -> ReconciliationResult:
    """
    Perform or retrieve reconciliation for an invoice.

    If `signature` query param is provided, reconcile that specific transaction.
    Otherwise, return the current reconciliation state from DB.
    """
    if signature:
        # On-demand reconciliation via READ-ONLY RPC
        return reconcile_payment(invoice_id, signature)

    # Return stored reconciliation state
    with get_db() as conn:
        inv = conn.execute(
            "SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)
        ).fetchone()
        if inv is None:
            raise HTTPException(status_code=404, detail="Invoice not found")
        inv = dict(inv)

        pay_row = conn.execute(
            "SELECT * FROM invoice_payments WHERE invoice_id = ? ORDER BY detected_at DESC LIMIT 1",
            (invoice_id,),
        ).fetchone()
        pay = dict(pay_row) if pay_row else {}

    return ReconciliationResult(
        invoice_id=invoice_id,
        invoice_status=inv.get("status", "UNKNOWN"),
        reconciliation_status=inv.get("reconciliation_status", "PENDING"),
        payment_status=inv.get("payment_status"),
        payment_signature=inv.get("payment_signature") or pay.get("signature"),
        amount_expected_base_units=inv.get("expected_amount_base_units"),
        amount_received_base_units=pay.get("amount_base_units"),
        shortfall_base_units=None,
        excess_base_units=None,
        error_code=pay.get("error_code"),
        error_message=pay.get("error_message"),
        network_validated=bool(inv.get("payment_network")),
        recipient_validated=bool(inv.get("payment_address")),
        mint_validated=bool(inv.get("expected_mint")),
        amount_validated=inv.get("status") == "PAID",
        finalized=bool(inv.get("confirmed_at")),
    )


@router.get("/reconciliation/{invoice_id}/status")
def get_reconciliation_status(
    invoice_id: str,
    _: None = Depends(require_operator),
) -> Dict[str, Any]:
    """
    Return a lightweight reconciliation status summary.
    Does NOT call RPC — only reads from DB.
    """
    with get_db() as conn:
        inv = conn.execute(
            "SELECT invoice_id, status, payment_status, reconciliation_status, payment_signature, confirmed_at, expires_at "
            "FROM invoices WHERE invoice_id = ?",
            (invoice_id,),
        ).fetchone()
        if inv is None:
            raise HTTPException(status_code=404, detail="Invoice not found")
        inv = dict(inv)

    now = time.time()
    is_expired = (
        inv.get("expires_at") is not None
        and inv["expires_at"] < now
        and inv.get("status") not in ("PAID", "CANCELLED")
    )

    return {
        "invoice_id": invoice_id,
        "invoice_status": inv.get("status"),
        "payment_status": inv.get("payment_status"),
        "reconciliation_status": inv.get("reconciliation_status"),
        "payment_signature": inv.get("payment_signature"),
        "confirmed_at": inv.get("confirmed_at"),
        "is_expired": is_expired,
        "expires_at": inv.get("expires_at"),
        "checked_at": now,
    }


# ---------------------------------------------------------------------------
# On-demand reconcile POST (submit signature for reconciliation)
# ---------------------------------------------------------------------------

@router.post("/reconciliation/{invoice_id}", response_model=ReconciliationResult)
def submit_reconciliation(
    invoice_id: str,
    body: ReconcileRequest,
    _: None = Depends(require_operator),
) -> ReconciliationResult:
    """
    Submit a Solana transaction signature for reconciliation against an invoice.

    This is READ-ONLY w.r.t. the blockchain — it fetches and validates the tx
    but never signs or sends anything.
    """
    return reconcile_payment(invoice_id, body.signature)
