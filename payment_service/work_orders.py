"""
payment_service/work_orders.py
==============================
Sprint A — x402-style paid work orders (devnet).

The agent SELLS cognitive work over HTTP:
  1. Client POSTs a request            -> 402 Payment Required (price + payTo)
  2. Client pays USDC on devnet        -> re-POSTs with X-Payment: <signature>
  3. Server verifies signature on-chain -> work order becomes PAID_PENDING
  4. Agent loop claims + delivers it   -> DELIVERED + invoice (listener rail
                                          reconciles the payment -> revenue)

Idempotency: one on-chain signature == exactly one work order.
"""
from __future__ import annotations

import sqlite3
import time
import uuid
from typing import Any, Dict, List, Optional

from database import get_db, log_audit
from security.db_crypto import decrypt_field, encrypt_field


def decrypt_work_order_row(row: Any) -> Dict[str, Any]:
    """Return a dict copy of a ``work_orders`` row with encrypted fields decrypted transparently."""
    d = dict(row)
    oid = str(d.get("id") or "")
    if d.get("request"):
        d["request"] = decrypt_field(str(d["request"]), aad=f"work_orders:request:{oid}")
    if d.get("result"):
        d["result"] = decrypt_field(str(d["result"]), aad=f"work_orders:result:{oid}")
    return d


def ensure_work_orders_schema(cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS work_orders (
            id                TEXT PRIMARY KEY,
            request           TEXT NOT NULL,
            price_usd         REAL NOT NULL,
            status            TEXT NOT NULL DEFAULT 'PAID_PENDING',
            payment_signature TEXT NOT NULL UNIQUE,
            result            TEXT NOT NULL DEFAULT '',
            created_at        REAL NOT NULL,
            delivered_at      REAL
        );
        """
    )
    columns = {row[1] for row in cursor.execute("PRAGMA table_info(work_orders)")}
    if "order_key_hash" not in columns:
        cursor.execute("ALTER TABLE work_orders ADD COLUMN order_key_hash TEXT NOT NULL DEFAULT ''")
    if "last_try_at" not in columns:
        cursor.execute("ALTER TABLE work_orders ADD COLUMN last_try_at REAL NOT NULL DEFAULT 0")
    if "attempts" not in columns:
        cursor.execute("ALTER TABLE work_orders ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0")
    if "payer_wallet" not in columns:
        cursor.execute("ALTER TABLE work_orders ADD COLUMN payer_wallet TEXT NOT NULL DEFAULT ''")


def _validate_existing_binding(row: Any, request: str, price_usd: float, order_key_hash: str) -> Dict[str, Any]:
    dec = decrypt_work_order_row(row)
    if (dec["order_key_hash"] or order_key_hash) and (
        dec["order_key_hash"] != order_key_hash
        or dec["request"] != request
        or dec["price_usd"] != float(price_usd)
    ):
        raise ValueError("payment already bound to another order")
    return dec


def create_paid_work_order(request: str, price_usd: float,
                           payment_signature: str, order_key_hash: str = "", payer_wallet: str = "") -> Dict[str, Any]:
    """Create an order from a verified on-chain payment. Idempotent by sig."""
    request = str(request)[:4000].strip()
    if not request:
        raise ValueError("request must be a non-empty string.")
    if not 0 < float(price_usd) <= 1000:
        raise ValueError("price_usd must be in (0, 1000].")
    payment_signature = str(payment_signature).strip()
    if len(payment_signature) == 64 and all(c in "0123456789abcdefABCDEF" for c in payment_signature):
        payment_signature = payment_signature.lower()
    if not payment_signature:
        raise ValueError("payment_signature is required.")

    from payment_service.replay_guard import find_reused_payment_signature_table

    with get_db() as conn:
        cursor = conn.cursor()
        ensure_work_orders_schema(cursor)
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as _exc:
            import logging; logging.getLogger(__name__).debug('suppressed: %s', _exc)
        row = cursor.execute(
            "SELECT * FROM work_orders WHERE payment_signature = ?",
            (payment_signature,),
        ).fetchone()
        if row:
            if payer_wallet and not (row["payer_wallet"] or ""):
                cursor.execute("UPDATE work_orders SET payer_wallet = ? WHERE id = ?", (payer_wallet, row["id"]))
                conn.commit()
                row = cursor.execute("SELECT * FROM work_orders WHERE id = ?", (row["id"],)).fetchone()
            return _validate_existing_binding(row, request, price_usd, order_key_hash)
        reused_tbl = find_reused_payment_signature_table(
            conn, payment_signature, exclude_tables=("work_orders",)
        )
        if reused_tbl:
            conn.rollback()
            raise ValueError(f"payment signature already used in {reused_tbl}")
        order_id = f"wo_{uuid.uuid4().hex[:12]}"
        stored_request = encrypt_field(request, aad=f"work_orders:request:{order_id}")
        try:
            cursor.execute(
                """
                INSERT INTO work_orders (id, request, price_usd, status,
                                         payment_signature, created_at, order_key_hash, payer_wallet)
                VALUES (?, ?, ?, 'PAID_PENDING', ?, ?, ?, ?)
                """,
                (order_id, stored_request, float(price_usd), payment_signature, time.time(), order_key_hash, payer_wallet),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            existing = cursor.execute(
                "SELECT * FROM work_orders WHERE payment_signature = ?",
                (payment_signature,),
            ).fetchone()
            if existing:
                return _validate_existing_binding(existing, request, price_usd, order_key_hash)
            raise
        row = cursor.execute(
            "SELECT * FROM work_orders WHERE id = ?", (order_id,)
        ).fetchone()
    log_audit("X402_ORDER_CREATED", "INFO",
              f"[x402] paid work order {order_id} ({price_usd} USD)",
              details={"order_id": order_id, "price_usd": price_usd})
    return decrypt_work_order_row(row)

def list_orders_by_status(status: str, limit: int = 10) -> List[Dict[str, Any]]:
    bounded_limit = max(1, min(int(limit), 200))
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_work_orders_schema(cursor)
        rows = cursor.execute(
            "SELECT * FROM work_orders WHERE status = ? ORDER BY created_at ASC LIMIT ?",
            (status, bounded_limit),
        ).fetchall()
    return [decrypt_work_order_row(r) for r in rows]


def get_order(order_id: str) -> Optional[Dict[str, Any]]:
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_work_orders_schema(cursor)
        row = cursor.execute(
            "SELECT * FROM work_orders WHERE id = ?", (order_id,)
        ).fetchone()
    return decrypt_work_order_row(row) if row else None


def claim_next_order() -> Optional[Dict[str, Any]]:
    """Atomically claim the oldest PAID_PENDING order (PAID_PENDING -> PROCESSING)."""
    for _ in range(3):
        with get_db() as conn:
            cursor = conn.cursor()
            ensure_work_orders_schema(cursor)
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as _exc:
                import logging; logging.getLogger(__name__).debug('suppressed: %s', _exc)
            row = cursor.execute(
                "SELECT * FROM work_orders WHERE status = 'PAID_PENDING' "
                "ORDER BY COALESCE(NULLIF(last_try_at, 0), created_at) ASC LIMIT 1"
            ).fetchone()
            if not row:
                conn.rollback()
                return None
            cursor.execute(
                "UPDATE work_orders SET status = 'PROCESSING' WHERE id = ? "
                "AND status = 'PAID_PENDING'",
                (row["id"],),
            )
            if cursor.rowcount == 0:
                conn.rollback()
                continue
            conn.commit()
            claimed = cursor.execute(
                "SELECT * FROM work_orders WHERE id = ?", (row["id"],)
            ).fetchone()
            return decrypt_work_order_row(claimed) if claimed else None
    return None


SPL_MEMO_PROGRAM_ID = "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"


def compute_delivery_attestation(
    order_id: str,
    payment_signature: str,
    price_usd: float,
    result: str,
) -> Dict[str, str]:
    """Compute a deterministic, source-recomputable Proof-of-Delivery attestation."""
    import hashlib
    import json

    result_sha256 = hashlib.sha256(str(result).encode("utf-8")).hexdigest()
    canonical = json.dumps(
        {
            "order_id": str(order_id),
            "payment_signature": str(payment_signature or ""),
            "price_usd": round(float(price_usd), 6),
            "result_sha256": result_sha256,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    attestation_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return {
        "schema": "conway-pod-v1",
        "result_sha256": result_sha256,
        "attestation_hash": attestation_hash,
        "spl_memo": f"conway:pod:v1:{order_id}:{attestation_hash[:32]}",
        "memo_program": SPL_MEMO_PROGRAM_ID,
    }


def build_spl_memo_instruction(memo: str, signer_pubkey: str):
    """Build an unsigned Solana SPL Memo instruction for on-chain Proof-of-Delivery."""
    from solders.instruction import AccountMeta, Instruction
    from solders.pubkey import Pubkey

    memo_bytes = str(memo).encode("utf-8")
    if not memo_bytes or len(memo_bytes) > 566:
        raise ValueError("SPL Memo must be 1..566 UTF-8 bytes")
    return Instruction(
        program_id=Pubkey.from_string(SPL_MEMO_PROGRAM_ID),
        data=memo_bytes,
        accounts=[AccountMeta(pubkey=Pubkey.from_string(signer_pubkey), is_signer=True, is_writable=False)],
    )


def deliver_work_result(order_id: str, result: str) -> Dict[str, Any]:
    """Mark an order DELIVERED and issue its (already-paid) invoice.

    The invoice is created with idempotency key x402_<signature>; the
    treasury listener reconciles the observed on-chain payment against it,
    which is what actually credits realized revenue.
    """
    from economic_core.billing import BillingEngine

    result = str(result)[:20000]
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_work_orders_schema(cursor)
        row = cursor.execute(
            "SELECT * FROM work_orders WHERE id = ?", (order_id,)
        ).fetchone()
        if not row:
            raise ValueError(f"Work order {order_id} not found.")
        if row["status"] not in ("PROCESSING", "PAID_PENDING"):
            raise ValueError(
                f"Work order {order_id} is '{row['status']}', cannot deliver."
            )
    invoice = BillingEngine.create_invoice(
        task_id=order_id,
        amount=float(row["price_usd"]),
        currency="USD",
        customer_id="x402",
        idempotency_key=f"x402_{row['payment_signature']}",
    )
    from config import config as _cfg

    _net = str(getattr(_cfg, "NETWORK", None) or "solana-devnet").strip()
    _is_mainnet = "mainnet" in _net.lower()
    _expected_mint = (
        "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
        if _is_mainnet
        else "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
    )
    _expected_bu = int(round(float(row["price_usd"]) * 1_000_000))
    _pay_sig = str(row["payment_signature"] or "") or None
    attestation = compute_delivery_attestation(
        order_id=order_id,
        payment_signature=str(row["payment_signature"] or ""),
        price_usd=float(row["price_usd"]),
        result=result,
    )
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE invoices
            SET status = 'OPEN',
                payment_network = ?,
                payment_asset = 'USDC',
                expected_amount_base_units = ?,
                expected_mint = ?,
                payment_signature = COALESCE(payment_signature, ?)
            WHERE invoice_id = ? AND status = 'DRAFT'
            """,
            (_net, _expected_bu, _expected_mint, _pay_sig, invoice["invoice_id"]),
        )
        stored_result = encrypt_field(result, aad=f"work_orders:result:{order_id}")
        cursor.execute(
            "UPDATE work_orders SET status = 'DELIVERED', result = ?, "
            "delivered_at = ? WHERE id = ?",
            (stored_result, time.time(), order_id),
        )
        conn.commit()
    log_audit("X402_ORDER_DELIVERED", "INFO",
              f"[x402] order {order_id} delivered (invoice {invoice['invoice_id']})",
              details={
                  "order_id": order_id,
                  "invoice_id": invoice["invoice_id"],
                  "attestation_hash": attestation["attestation_hash"],
                  "result_sha256": attestation["result_sha256"],
              })
    return {"order_id": order_id, "status": "DELIVERED",
            "invoice_id": invoice["invoice_id"],
            "delivery_attestation": attestation}


def _ensure_card_ledger(cursor) -> None:
    cursor.execute(
        """CREATE TABLE IF NOT EXISTS agent_card_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            card_id TEXT NOT NULL DEFAULT '',
            wallet TEXT NOT NULL,
            delta_usdc REAL NOT NULL,
            reason TEXT NOT NULL,
            ref TEXT NOT NULL UNIQUE,
            created_at REAL NOT NULL
        )"""
    )


def card_balance_usdc(wallet: str) -> float:
    with get_db() as conn:
        cursor = conn.cursor()
        _ensure_card_ledger(cursor)
        row = cursor.execute(
            "SELECT COALESCE(SUM(delta_usdc), 0) FROM agent_card_ledger WHERE wallet = ?",
            (wallet,),
        ).fetchone()
        conn.commit()
        return round(float(row[0] or 0), 6)


def _card_id_for(cursor, wallet: str) -> str:
    try:
        row = cursor.execute(
            "SELECT card_id FROM sovereign_agent_passports WHERE solana_pubkey = ? AND UPPER(status) = 'ACTIVE' LIMIT 1",
            (wallet,),
        ).fetchone()
        return str(row[0] or "") if row else ""
    except Exception:
        return ""


def topup_card_balance(wallet: str, amount_usdc: float, ref: str) -> float:
    with get_db() as conn:
        cursor = conn.cursor()
        _ensure_card_ledger(cursor)
        cursor.execute(
            "INSERT OR IGNORE INTO agent_card_ledger (card_id, wallet, delta_usdc, reason, ref, created_at) VALUES (?, ?, ?, 'TOPUP', ?, ?)",
            (_card_id_for(cursor, wallet), wallet, float(amount_usdc), ref, time.time()),
        )
        conn.commit()
    return card_balance_usdc(wallet)


def spend_card_balance(wallet: str, amount_usdc: float, ref: str) -> bool:
    with get_db() as conn:
        cursor = conn.cursor()
        _ensure_card_ledger(cursor)
        row = cursor.execute(
            "SELECT COALESCE(SUM(delta_usdc), 0) FROM agent_card_ledger WHERE wallet = ?",
            (wallet,),
        ).fetchone()
        if float(row[0] or 0) + 1e-9 < float(amount_usdc):
            return False
        cursor.execute(
            "INSERT OR IGNORE INTO agent_card_ledger (card_id, wallet, delta_usdc, reason, ref, created_at) VALUES (?, ?, ?, 'SPEND', ?, ?)",
            (_card_id_for(cursor, wallet), wallet, -float(amount_usdc), ref, time.time()),
        )
        conn.commit()
        return cursor.rowcount > 0

def _credit_failed_order(cursor, order_id: str) -> None:
    _ensure_card_ledger(cursor)
    row = cursor.execute(
        "SELECT price_usd, payer_wallet FROM work_orders WHERE id = ?",
        (order_id,),
    ).fetchone()
    if not row:
        return
    price = float(row[0] or 0)
    wallet = str(row[1] or "")
    if price <= 0 or not wallet:
        return
    card_id = ""
    try:
        card = cursor.execute(
            "SELECT card_id FROM sovereign_agent_passports WHERE solana_pubkey = ? AND UPPER(status) = 'ACTIVE' LIMIT 1",
            (wallet,),
        ).fetchone()
        card_id = str(card[0] or "") if card else ""
    except Exception:
        card_id = ""
    cursor.execute(
        "INSERT OR IGNORE INTO agent_card_ledger (card_id, wallet, delta_usdc, reason, ref, created_at) VALUES (?, ?, ?, 'FAILED_ORDER_CREDIT', ?, ?)",
        (card_id, wallet, price, f"failed:{order_id}", time.time()),
    )

def release_order(order_id: str) -> None:
    """Reset a PROCESSING order back to PAID_PENDING without delivering or invoicing."""
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_work_orders_schema(cursor)
        row = cursor.execute("SELECT attempts FROM work_orders WHERE id = ? AND status = 'PROCESSING'", (order_id,)).fetchone()
        cursor.execute(
            "UPDATE work_orders SET status = CASE WHEN attempts + 1 >= 3 THEN 'FAILED' ELSE 'PAID_PENDING' END, attempts = attempts + 1, last_try_at = ? WHERE id = ? AND status = 'PROCESSING'",
            (time.time(), order_id),
        )
        if row and int(row[0] or 0) + 1 >= 3:
            _credit_failed_order(cursor, order_id)
        conn.commit()


def mark_order_failed(order_id: str, reason: str = "") -> None:
    """Mark a PROCESSING order as terminal FAILED to prevent infinite retry loops."""
    stored_reason = encrypt_field(str(reason or "fulfillment_failed")[:500], aad=f"work_orders:result:{order_id}")
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_work_orders_schema(cursor)
        cursor.execute(
            "UPDATE work_orders SET status = 'FAILED', result = ?, delivered_at = ? "
            "WHERE id = ? AND status IN ('PROCESSING', 'PAID_PENDING')",
            (stored_reason, time.time(), order_id),
        )
        if cursor.rowcount:
            _credit_failed_order(cursor, order_id)
        conn.commit()
    log_audit(
        "X402_ORDER_FAILED",
        "WARN",
        f"[x402] order {order_id} marked terminal FAILED",
        details={"order_id": order_id, "reason": str(reason or "")[:200]},
    )



def requeue_interrupted_orders() -> int:
    """Put orders left in PROCESSING by a crash or restart back in the queue."""
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_work_orders_schema(cursor)
        cursor.execute("UPDATE work_orders SET status = 'PAID_PENDING' WHERE status = 'PROCESSING'")
        count = cursor.rowcount
        conn.commit()
    return count
