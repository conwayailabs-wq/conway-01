"""P-2: a TRANSIENT failure while reconciling (RPC error/timeout, tx not yet
found) must leave the signature retryable: no terminal row in invoice_payments
and the listener must not advance its checkpoint past it. Terminal outcomes
(real duplicate, failed tx) keep today's behaviour; never double-credit.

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
from database import get_db, init_db
from payment_service import listener
from payment_service.models import InvoiceStatus, PaymentErrorCode, PaymentStatus
from payment_service.reconciliation import (
    DEVNET_USDC_MINT,
    TREASURY_USDC_ADDRESS,
    USDC_FACTOR,
    ReconciliationError,
    ReconciliationStatus,
    reconcile_payment,
)

AMOUNT = 10_000_000
RPC = "payment_service.reconciliation._rpc_get_transaction"


def _tx(invoice_id, amount_bu=AMOUNT, err=None, memo=True):
    instructions = [{
        "programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
        "parsed": {"type": "transferChecked", "info": {
            "source": "SourceATA111111111111111111111111111111111",
            "destination": TREASURY_USDC_ADDRESS,
            "mint": DEVNET_USDC_MINT,
            "authority": "SenderWallet11111111111111111111111111111111",
            "tokenAmount": {"amount": str(amount_bu), "decimals": 6,
                            "uiAmount": amount_bu / 1_000_000},
        }},
    }]
    if memo:
        instructions.append({"program": "spl-memo",
                             "programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
                             "parsed": invoice_id})
    return {"slot": 123, "meta": {"err": err, "innerInstructions": []},
            "transaction": {"message": {"accountKeys": [], "instructions": instructions}}}


@pytest.fixture(autouse=True)
def fresh_db():
    fd, path = tempfile.mkstemp(prefix="conway_p2_test_", suffix=".db")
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
    invoice_id = f"inv_p2_{uuid.uuid4().hex[:8]}"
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
        "SELECT reconciliation_status FROM invoice_payments WHERE signature = ?", (sig,)
    ).fetchall()


def _status(conn, invoice_id):
    return conn.execute(
        "SELECT status FROM invoices WHERE invoice_id = ?", (invoice_id,)
    ).fetchone()["status"]


@pytest.mark.parametrize("transient", ["rpc_error", "not_found", "not_finalized"])
def test_transient_failure_then_valid_tx_credits_exactly_once(db_conn, transient):
    invoice_id = _open_invoice(db_conn)
    sig = f"P2Sig_{transient}_" + "1" * 70
    if transient == "rpc_error":
        first = patch(RPC, side_effect=ReconciliationError("RPC_FAILURE: timeout"))
    elif transient == "not_found":
        first = patch(RPC, return_value=None)
    else:
        unfinalized = _tx(invoice_id)
        unfinalized["slot"] = None
        first = patch(RPC, return_value=unfinalized)

    with first:
        r1 = reconcile_payment(invoice_id, sig, db_conn=db_conn)
    assert r1.reconciliation_status == ReconciliationStatus.ERROR
    assert _rows(db_conn, sig) == []  # not poisoned
    assert _status(db_conn, invoice_id) == InvoiceStatus.OPEN

    with patch(RPC, return_value=_tx(invoice_id)):
        r2 = reconcile_payment(invoice_id, sig, db_conn=db_conn)
        r3 = reconcile_payment(invoice_id, sig, db_conn=db_conn)
    assert r2.reconciliation_status == ReconciliationStatus.RECONCILED
    assert r2.payment_status == PaymentStatus.EXACT
    assert _status(db_conn, invoice_id) == InvoiceStatus.PAID
    assert r3.error_code == PaymentErrorCode.INVOICE_ALREADY_PAID
    assert len(_rows(db_conn, sig)) == 1  # exactly one credit


def test_real_duplicate_still_no_second_credit(db_conn):
    invoice_id = _open_invoice(db_conn)
    sig = "P2DupSig" + "1" * 70
    with patch(RPC, return_value=_tx(invoice_id, amount_bu=AMOUNT // 2)):
        r1 = reconcile_payment(invoice_id, sig, db_conn=db_conn)
        r2 = reconcile_payment(invoice_id, sig, db_conn=db_conn)
    assert r1.payment_status == PaymentStatus.UNDERPAID
    assert r2.error_code == PaymentErrorCode.DUPLICATE_SIGNATURE
    assert len(_rows(db_conn, sig)) == 1


def test_failed_tx_stays_terminal(db_conn):
    invoice_id = _open_invoice(db_conn)
    sig = "P2FailedTx" + "1" * 70
    with patch(RPC, return_value=_tx(invoice_id, err={"InstructionError": [0, "x"]})):
        reconcile_payment(invoice_id, sig, db_conn=db_conn)
    with patch(RPC, return_value=_tx(invoice_id)):
        r2 = reconcile_payment(invoice_id, sig, db_conn=db_conn)
    assert r2.error_code == PaymentErrorCode.DUPLICATE_SIGNATURE
    assert _status(db_conn, invoice_id) == InvoiceStatus.OPEN


def _get_checkpoint():
    with get_db() as conn:
        row = conn.execute(
            "SELECT last_signature FROM listener_checkpoints WHERE id = ?",
            (listener.LISTENER_CHECKPOINT_ID,),
        ).fetchone()
    return row["last_signature"] if row else None


@pytest.mark.parametrize("transient", ["rpc_error", "not_found", "not_finalized"])
def test_listener_does_not_advance_past_transient_failure(db_conn, monkeypatch, transient):
    monkeypatch.setattr(config, "TREASURY_OWNER_WALLET", "owner123")
    invoice_id = _open_invoice(db_conn)
    unalloc_sig = "P2Unalloc" + "1" * 70
    pay_sig = f"P2Pay_{transient}_" + "1" * 70
    page = [{"signature": pay_sig, "err": None}, {"signature": unalloc_sig, "err": None}]

    def flaky(sig, _rpc):
        if sig == unalloc_sig:
            return _tx(invoice_id, memo=False)
        if transient == "rpc_error":
            raise ReconciliationError("RPC_FAILURE: timeout")
        if transient == "not_found":
            return None
        unfinalized = _tx(invoice_id)
        unfinalized["slot"] = None
        return unfinalized

    with patch("payment_service.listener.get_treasury_identity",
               return_value={"treasury_usdc_ata": "ata123"}), \
         patch("payment_service.listener._rpc_get_signatures_for_address",
               side_effect=lambda **kw: page if kw.get("before") is None else []):
        with patch(RPC, side_effect=flaky):
            try:
                listener.process_batch()
            except Exception:  # noqa: BLE001 - a raise (backoff) is acceptable
                pass
        assert _get_checkpoint() == unalloc_sig  # not past the transient one
        assert _rows(db_conn, pay_sig) == []
        assert _status(db_conn, invoice_id) == InvoiceStatus.OPEN

        def healthy(sig, _rpc):
            return _tx(invoice_id, memo=(sig != unalloc_sig))

        with patch(RPC, side_effect=healthy):
            listener.process_batch()
    assert _get_checkpoint() == pay_sig
    assert _status(db_conn, invoice_id) == InvoiceStatus.PAID
    assert len(_rows(db_conn, pay_sig)) == 1



def test_legacy_spl_transfer_uses_verified_token_balance_delta():
    """A parsed Transfer instruction may omit mint; token balances prove USDC and recipient."""
    from payment_service.reconciliation import _extract_usdc_transfer

    destination = "SyntheticTreasuryTokenAccount1111111111111111111111111"
    tx = _tx("inv_legacy_transfer")
    tx["transaction"]["message"]["accountKeys"] = ["SyntheticSender111111111111111111111111111", destination]
    tx["transaction"]["message"]["instructions"] = [{
        "program": "spl-token",
        "programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
        "parsed": {
            "type": "transfer",
            "info": {
                "source": "SyntheticSourceTokenAccount111111111111111111111",
                "destination": destination,
                "authority": "SyntheticSender111111111111111111111111111",
                "amount": str(AMOUNT),
            },
        },
    }]
    tx["meta"]["preTokenBalances"] = [{
        "accountIndex": 1,
        "mint": DEVNET_USDC_MINT,
        "owner": "SyntheticTreasuryOwner111111111111111111111111",
        "uiTokenAmount": {"amount": "0", "decimals": 6},
    }]
    tx["meta"]["postTokenBalances"] = [{
        "accountIndex": 1,
        "mint": DEVNET_USDC_MINT,
        "owner": "SyntheticTreasuryOwner111111111111111111111111",
        "uiTokenAmount": {"amount": str(AMOUNT), "decimals": 6},
    }]

    amount, mint, sender, recipient = _extract_usdc_transfer(
        tx, destination, DEVNET_USDC_MINT
    )
    assert amount == AMOUNT
    assert mint == DEVNET_USDC_MINT
    assert recipient == destination
