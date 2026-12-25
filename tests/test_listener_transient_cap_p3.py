"""P-3: a signature that stays transient forever (pruned history, permanent
JSON-RPC error) must not block every later payment behind it. After
TREASURY_LISTENER_MAX_TRANSIENT_RETRIES consecutive transient failures the
listener records it as pending review (NOT credited, NOT in invoice_payments)
and advances, so later payments are credited. An explicit reconcile of the
stuck signature still credits it exactly once.

Hermetic: _rpc_get_transaction and getSignaturesForAddress are mocked.
"""
import os
import sqlite3
import tempfile
import time
import uuid
from unittest.mock import patch

import pytest

from config import config
from database import init_db
from payment_service import listener
from payment_service.models import InvoiceStatus, PaymentErrorCode
from payment_service.reconciliation import (
    DEVNET_USDC_MINT,
    TREASURY_USDC_ADDRESS,
    USDC_FACTOR,
    ReconciliationStatus,
    reconcile_payment,
)

AMOUNT = 10_000_000
RPC = "payment_service.reconciliation._rpc_get_transaction"


def _tx(invoice_id):
    return {"slot": 123, "meta": {"err": None, "innerInstructions": []},
            "transaction": {"message": {"accountKeys": [], "instructions": [
                {"programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
                 "parsed": {"type": "transferChecked", "info": {
                     "source": "SourceATA111111111111111111111111111111111",
                     "destination": TREASURY_USDC_ADDRESS,
                     "mint": DEVNET_USDC_MINT,
                     "authority": "SenderWallet11111111111111111111111111111111",
                     "tokenAmount": {"amount": str(AMOUNT), "decimals": 6,
                                     "uiAmount": AMOUNT / 1_000_000}}}},
                {"program": "spl-memo",
                 "programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
                 "parsed": invoice_id},
            ]}}}


@pytest.fixture(autouse=True)
def fresh_db():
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


def _open_invoice(conn):
    invoice_id = f"inv_p3_{uuid.uuid4().hex[:8]}"
    now = time.time()
    conn.execute(
        """
        INSERT INTO invoices (
            invoice_id, task_id, customer_id, amount, currency, status,
            created_at, payment_network, payment_asset, payment_address,
            expected_amount_base_units, expected_mint, payment_status,
            expires_at, reconciliation_status
        ) VALUES (?, 'task-1', 'cust-1', ?, 'USDC', 'OPEN', ?, 'solana-devnet',
                  'USDC', ?, ?, ?, 'PENDING', ?, 'PENDING')
        """,
        (invoice_id, AMOUNT / USDC_FACTOR, now, TREASURY_USDC_ADDRESS,
         AMOUNT, DEVNET_USDC_MINT, now + 3600),
    )
    conn.commit()
    return invoice_id


def _rows(conn, sig):
    return conn.execute(
        "SELECT 1 FROM invoice_payments WHERE signature = ?", (sig,)
    ).fetchall()


def _status(conn, invoice_id):
    return conn.execute(
        "SELECT status FROM invoices WHERE invoice_id = ?", (invoice_id,)
    ).fetchone()["status"]


def test_stuck_signature_does_not_block_later_payment(db_conn, monkeypatch):
    monkeypatch.setattr(config, "TREASURY_OWNER_WALLET", "owner123")
    monkeypatch.setenv("TREASURY_LISTENER_MAX_TRANSIENT_RETRIES", "3")
    stuck_inv = _open_invoice(db_conn)
    later_inv = _open_invoice(db_conn)
    stuck_sig = "P3Stuck" + "1" * 70
    later_sig = "P3Later" + "1" * 70
    newest_first = [{"signature": later_sig, "err": None},
                    {"signature": stuck_sig, "err": None}]

    def sigs(**kw):
        if kw.get("before"):
            return []
        until = kw.get("until")
        out = []
        for s in newest_first:
            if s["signature"] == until:
                break
            out.append(s)
        return out

    def node(sig, _rpc):
        return None if sig == stuck_sig else _tx(later_inv)  # stuck: never found

    with patch("payment_service.listener.get_treasury_identity",
               return_value={"treasury_usdc_ata": "ata123"}), \
         patch("payment_service.listener._rpc_get_signatures_for_address",
               side_effect=sigs), patch(RPC, side_effect=node):
        for _ in range(10):
            try:
                listener.process_batch()
            except Exception:  # noqa: BLE001 - transient raise -> backoff
                pass

    assert _status(db_conn, later_inv) == InvoiceStatus.PAID
    assert len(_rows(db_conn, later_sig)) == 1
    # stuck one: not credited, not poisoned, recorded for review
    assert _rows(db_conn, stuck_sig) == []
    assert _status(db_conn, stuck_inv) == InvoiceStatus.OPEN
    review = db_conn.execute(
        "SELECT attempts, pending_review FROM listener_transient_failures WHERE signature = ?",
        (stuck_sig,),
    ).fetchone()
    assert review is not None and review["pending_review"] == 1 and review["attempts"] == 3

    # explicit reconcile later credits it exactly once
    with patch(RPC, return_value=_tx(stuck_inv)):
        r1 = reconcile_payment(stuck_inv, stuck_sig, db_conn=db_conn)
        r2 = reconcile_payment(stuck_inv, stuck_sig, db_conn=db_conn)
    assert r1.reconciliation_status == ReconciliationStatus.RECONCILED
    assert _status(db_conn, stuck_inv) == InvoiceStatus.PAID
    assert r2.error_code == PaymentErrorCode.INVOICE_ALREADY_PAID
    assert len(_rows(db_conn, stuck_sig)) == 1


def test_below_cap_still_raises_and_holds_checkpoint(db_conn, monkeypatch):
    monkeypatch.setattr(config, "TREASURY_OWNER_WALLET", "owner123")
    monkeypatch.setenv("TREASURY_LISTENER_MAX_TRANSIENT_RETRIES", "3")
    stuck_sig = "P3Hold" + "1" * 70
    with patch("payment_service.listener.get_treasury_identity",
               return_value={"treasury_usdc_ata": "ata123"}), \
         patch("payment_service.listener._rpc_get_signatures_for_address",
               side_effect=lambda **kw: [] if kw.get("before") else
               [{"signature": stuck_sig, "err": None}]), \
         patch(RPC, return_value=None):
        for _ in range(2):
            with pytest.raises(RuntimeError):
                listener.process_batch()
    assert listener.get_checkpoint() is None
