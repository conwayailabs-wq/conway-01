"""Tests for B2: deliver_work_result populates real network & payment metadata on invoices."""
from __future__ import annotations

from config import config
from database import get_db, init_db
from payment_service.work_orders import create_paid_work_order, deliver_work_result


def test_deliver_work_result_sets_mainnet_invoice_payment_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "b2.db"))
    init_db()
    monkeypatch.setattr(config, "NETWORK", "solana-mainnet", raising=False)

    sig = "2xAeVQVcSirwmKGbtir8rVaztwuun4C1oCV297uexrbmkPLVBB7F4MUEfR1EDXVVYasazM6qTmBsEK1CpYUUuHps"
    order = create_paid_work_order("Analyze Token-2022", 0.10, sig)
    delivered = deliver_work_result(order["id"], '{"kind":"llm_analysis","analysis":"ok"}')

    with get_db() as conn:
        inv = conn.execute(
            "SELECT status, payment_network, payment_asset, expected_amount_base_units, "
            "expected_mint, payment_signature, reconciliation_status "
            "FROM invoices WHERE invoice_id = ?",
            (delivered["invoice_id"],),
        ).fetchone()

    assert inv is not None
    assert inv["status"] == "OPEN"
    assert inv["payment_network"] == "solana-mainnet"
    assert inv["payment_asset"] == "USDC"
    assert inv["expected_amount_base_units"] == 100_000
    assert inv["expected_mint"] == "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    assert inv["payment_signature"] == sig
    # Must NOT forge PAID/RECONCILED without on-chain listener verification
    assert inv["reconciliation_status"] == "PENDING"
