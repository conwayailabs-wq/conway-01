import math
import sqlite3
import time
import uuid
from typing import Dict, Any, Optional
import database

_MAX_INVOICE_AMOUNT = 1_000_000.0


class BillingEngine:

    @classmethod
    def create_invoice(cls, task_id: str, amount: float, currency: str = "USD", customer_id: Optional[str] = None, idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        if not isinstance(task_id, str) or not task_id.strip() or len(task_id.strip()) > 128:
            raise ValueError("task_id must be 1..128 chars")
        if isinstance(amount, bool):
            raise ValueError(f"amount must be finite and in (0, {_MAX_INVOICE_AMOUNT}]")
        amt = float(amount)
        if not math.isfinite(amt) or amt <= 0.0 or amt > _MAX_INVOICE_AMOUNT:
            raise ValueError(f"amount must be finite and in (0, {_MAX_INVOICE_AMOUNT}]")
        clean_currency = str(currency or "USD").strip().upper()
        if not clean_currency or len(clean_currency) > 16:
            raise ValueError("currency must be 1..16 chars")

        invoice_id = f"inv_{uuid.uuid4().hex[:12]}"
        created_at = time.time()
        status = "DRAFT"

        with database.get_db() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as _exc:
                import logging; logging.getLogger(__name__).debug('suppressed: %s', _exc)
            if idempotency_key:
                row = conn.execute("SELECT * FROM invoices WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
                if row:
                    conn.rollback()
                    return dict(row)
            try:
                conn.execute("""
                INSERT INTO invoices (invoice_id, task_id, customer_id, amount, currency, status, created_at, idempotency_key)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (invoice_id, task_id.strip(), customer_id, amt, clean_currency, status, created_at, idempotency_key))
                conn.commit()
            except sqlite3.IntegrityError:
                conn.rollback()
                if idempotency_key:
                    existing = conn.execute("SELECT * FROM invoices WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
                    if existing:
                        return dict(existing)
                raise

            row = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
            return dict(row)

    @classmethod
    def update_invoice_status(cls, invoice_id: str, new_status: str) -> Optional[Dict[str, Any]]:
        if not isinstance(invoice_id, str) or not invoice_id.strip():
            return None
        valid_statuses = ["DRAFT", "OPEN", "PAID", "VOID", "FAILED"]
        if new_status not in valid_statuses:
            raise ValueError(f"Invalid invoice status: {new_status}")

        paid_at = time.time() if new_status == "PAID" else None

        with database.get_db() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as _exc:
                import logging; logging.getLogger(__name__).debug('suppressed: %s', _exc)
            if paid_at:
                conn.execute("UPDATE invoices SET status = ?, paid_at = ? WHERE invoice_id = ?", (new_status, paid_at, invoice_id))
            else:
                conn.execute("UPDATE invoices SET status = ? WHERE invoice_id = ?", (new_status, invoice_id))
            conn.commit()

            row = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
            return dict(row) if row else None
