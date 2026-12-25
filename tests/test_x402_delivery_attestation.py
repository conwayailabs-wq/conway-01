"""Tests for x402 Proof-of-Delivery cryptographic attestation and SPL Memo builder."""

import hashlib
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app
from payment_service.work_orders import (
    SPL_MEMO_PROGRAM_ID,
    build_spl_memo_instruction,
    compute_delivery_attestation,
)
from payment_service.work_receipts import key_digest


def test_delivery_attestation_is_deterministic_and_source_recomputable():
    att1 = compute_delivery_attestation("ord_1", "sig_abc", 0.05, "hello world")
    att2 = compute_delivery_attestation("ord_1", "sig_abc", 0.05, "hello world")
    att_diff = compute_delivery_attestation("ord_1", "sig_abc", 0.05, "hello world!")

    assert att1 == att2
    assert att1["result_sha256"] == hashlib.sha256(b"hello world").hexdigest()
    assert att1["attestation_hash"] != att_diff["attestation_hash"]
    assert att1["spl_memo"].startswith("conway:pod:v1:ord_1:")
    assert att1["memo_program"] == SPL_MEMO_PROGRAM_ID


def test_build_spl_memo_instruction():
    signer = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
    att = compute_delivery_attestation("ord_2", "sig_xyz", 0.10, "report body")
    ix = build_spl_memo_instruction(att["spl_memo"], signer)
    assert str(ix.program_id) == SPL_MEMO_PROGRAM_ID
    assert bytes(ix.data) == att["spl_memo"].encode("utf-8")
    assert len(ix.accounts) == 1
    assert str(ix.accounts[0].pubkey) == signer
    assert ix.accounts[0].is_signer is True


def test_work_status_delivered_exposes_recomputable_attestation():
    raw_key = "k" * 40
    fake_order = {
        "id": "ord_delivered_pod",
        "status": "DELIVERED",
        "price_usd": 0.05,
        "payment_signature": "sig_mainnet_123",
        "order_key_hash": key_digest(raw_key),
        "result": "Solana analysis output",
    }
    client = TestClient(app)
    with patch("payment_service.work_orders.get_order", return_value=fake_order):
        resp = client.get("/api/x402/work/ord_delivered_pod", headers={"X-Order-Key": raw_key})
    assert resp.status_code == 200
    body = resp.json()
    expected = compute_delivery_attestation("ord_delivered_pod", "sig_mainnet_123", 0.05, "Solana analysis output")
    assert body["delivery_attestation"] == expected

