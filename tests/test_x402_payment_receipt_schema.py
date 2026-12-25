"""Regression tests for the 9-field x402 `payment_receipt` schema across rails and states."""
from __future__ import annotations

import base64
import json
import time

import pytest
from fastapi.testclient import TestClient
from solders.compute_budget import set_compute_unit_limit, set_compute_unit_price
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import MessageV0, to_bytes_versioned
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.transaction import VersionedTransaction

import api.routes_x402 as rx
from config import config
from database import get_db, init_db
from payment_service import work_receipts as wr
from payment_service import x402_exact as xe
from payment_service.reconciliation import _derive_treasury_usdc_ata
from payment_service.work_orders import ensure_work_orders_schema

PAY_TO = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"
FEE_PAYER = Keypair().pubkey()
TOKEN = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
MEMO = Pubkey.from_string("MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr")
ATA_PROGRAM = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")
FACILITATOR = "https://facilitator.payai.network"
SETTLED_SIG = str(Signature.new_unique())

REQUIRED_RECEIPT_KEYS = {
    "endpoint",
    "network",
    "asset",
    "max_amount",
    "payer",
    "facilitator_verdict",
    "verification_status",
    "settlement_status",
    "settlement_id",
    "authorization_nonce",
    "refusal_reason",
    "retry_status",
}


def _ata(owner: Pubkey, mint: Pubkey) -> Pubkey:
    return Pubkey.find_program_address([bytes(owner), bytes(TOKEN), bytes(mint)], ATA_PROGRAM)[0]


def _make_exact_tx(amount: int = 50_000) -> tuple[str, str]:
    client_kp = Keypair()
    mint_pk = Pubkey.from_string(config.USDC_MINT)
    transfer = Instruction(
        TOKEN,
        bytes([12]) + amount.to_bytes(8, "little") + bytes([6]),
        [
            AccountMeta(_ata(client_kp.pubkey(), mint_pk), False, True),
            AccountMeta(mint_pk, False, False),
            AccountMeta(_ata(Pubkey.from_string(PAY_TO), mint_pk), False, True),
            AccountMeta(client_kp.pubkey(), True, False),
        ],
    )
    ixs = [set_compute_unit_limit(20_000), set_compute_unit_price(5), transfer]
    msg = MessageV0.try_compile(FEE_PAYER, ixs, [], Hash.default())
    sigs = [Signature.default()] * msg.header.num_required_signatures
    keys = list(msg.account_keys)
    sigs[keys.index(client_kp.pubkey())] = client_kp.sign_message(to_bytes_versioned(msg))
    tx_b64 = base64.b64encode(bytes(VersionedTransaction.populate(msg, sigs))).decode()
    return tx_b64, str(client_kp.pubkey())


@pytest.fixture()
def exact_client(monkeypatch):
    """Hermetic TestClient configured for ExactSVM tests with cleared work_orders."""
    init_db()
    with get_db() as conn:
        ensure_work_orders_schema(conn.cursor())
        conn.execute("DELETE FROM work_orders")
        conn.commit()
    xe._SETTLED.clear()
    monkeypatch.setattr(config, "X402_FACILITATOR_URL", FACILITATOR, raising=False)
    monkeypatch.setattr(xe, "fee_payer", lambda: str(FEE_PAYER))
    monkeypatch.setattr(rx, "_payment_address", lambda: PAY_TO)
    monkeypatch.setattr(xe, "CONFIRM_POLL_S", 0.01)
    monkeypatch.setattr(xe, "CONFIRM_TIMEOUT_S", 0.04)
    return TestClient(
        __import__("main", fromlist=["app"]).app,
        headers={"X-Order-Key": "k" * 44},
    )


def _post_exact(client: TestClient, tx_b64: str, req: dict) -> object:
    payload = {"x402Version": 2, "accepted": req, "payload": {"transaction": tx_b64}}
    header = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    return client.post(
        "/api/x402/work",
        json={"request": "analyze SOL", "kind": "analysis"},
        headers={"PAYMENT-SIGNATURE": header},
    )


def test_exact_settled_receipt_has_all_9_fields_and_payer(exact_client, monkeypatch):
    """Settled ExactSVM 202 response and PAYMENT-RESPONSE header include all 9 fields + payer."""
    tx_b64, expected_payer = _make_exact_tx()
    req = xe.exact_requirements("analyze SOL", 0.05, PAY_TO, str(FEE_PAYER))

    def _stub_post(path: str, _body: dict) -> dict:
        if path == "/verify":
            return {"isValid": True, "payer": expected_payer}
        return {"success": True, "transaction": SETTLED_SIG, "payer": expected_payer}

    monkeypatch.setattr(xe, "_post", _stub_post)
    monkeypatch.setattr(wr, "verify_receipt", lambda *a: True)

    resp = _post_exact(exact_client, tx_b64, req)
    assert resp.status_code == 202
    body = resp.json()
    receipt = body["payment_receipt"]
    assert set(receipt.keys()) == REQUIRED_RECEIPT_KEYS
    assert receipt["endpoint"] == "/api/x402/work"
    assert receipt["network"] == xe.caip2()
    assert receipt["asset"] == config.USDC_MINT
    assert receipt["max_amount"] == "0.050000"
    assert receipt["payer"] == expected_payer
    assert receipt["facilitator_verdict"] == "VERIFIED_AND_SETTLED"
    assert receipt["settlement_id"] == SETTLED_SIG
    assert receipt["refusal_reason"] is None
    assert receipt["retry_status"] == "SETTLED"

    header_doc = json.loads(base64.b64decode(resp.headers["PAYMENT-RESPONSE"]))
    assert header_doc["payer"] == expected_payer
    assert header_doc["receipt"] == receipt


def test_exact_verify_rejected_receipt(exact_client, monkeypatch):
    """Facilitator /verify rejection exposes verdict, reason, payer, and NEW_PAYMENT_REQUIRED."""
    tx_b64, expected_payer = _make_exact_tx()
    req = xe.exact_requirements("analyze SOL", 0.05, PAY_TO, str(FEE_PAYER))
    monkeypatch.setattr(
        xe,
        "_post",
        lambda path, _b: {"isValid": False, "invalidReason": "insufficient_funds", "payer": expected_payer},
    )

    resp = _post_exact(exact_client, tx_b64, req)
    assert resp.status_code == 402
    receipt = resp.json()["payment_receipt"]
    assert set(receipt.keys()) == REQUIRED_RECEIPT_KEYS
    assert receipt["payer"] == expected_payer
    assert receipt["facilitator_verdict"] == "VERIFY_REJECTED"
    assert receipt["settlement_id"] is None
    assert receipt["refusal_reason"] == "insufficient_funds"
    assert receipt["retry_status"] == "NEW_PAYMENT_REQUIRED"


def test_exact_settle_failed_is_safe_retryable(exact_client, monkeypatch):
    """Facilitator /settle failure marks SAFE_RETRY_SAME_PROOF with exact errorReason."""
    tx_b64, expected_payer = _make_exact_tx()
    req = xe.exact_requirements("analyze SOL", 0.05, PAY_TO, str(FEE_PAYER))

    def _stub_post(path: str, _body: dict) -> dict:
        if path == "/verify":
            return {"isValid": True}
        return {"success": False, "errorReason": "rpc_timeout"}

    monkeypatch.setattr(xe, "_post", _stub_post)

    resp = _post_exact(exact_client, tx_b64, req)
    assert resp.status_code == 402
    receipt = resp.json()["payment_receipt"]
    assert receipt["payer"] == expected_payer
    assert receipt["facilitator_verdict"] == "SETTLE_FAILED"
    assert receipt["refusal_reason"] == "rpc_timeout"
    assert receipt["retry_status"] == "SAFE_RETRY_SAME_PROOF"


def test_exact_settlement_pending_includes_sig_and_safe_retry(exact_client, monkeypatch):
    """202 settlement_pending returns settlement_id + SAFE_RETRY_SAME_PROOF without order_id."""
    tx_b64, expected_payer = _make_exact_tx()
    req = xe.exact_requirements("analyze SOL", 0.05, PAY_TO, str(FEE_PAYER))

    def _stub_post(path: str, _body: dict) -> dict:
        if path == "/verify":
            return {"isValid": True}
        return {"success": True, "transaction": SETTLED_SIG}

    monkeypatch.setattr(xe, "_post", _stub_post)
    monkeypatch.setattr(wr, "verify_receipt", lambda *a: False)

    resp = _post_exact(exact_client, tx_b64, req)
    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "settlement_pending"
    assert "order_id" not in body
    receipt = body["payment_receipt"]
    assert set(receipt.keys()) == REQUIRED_RECEIPT_KEYS
    assert receipt["payer"] == expected_payer
    assert receipt["facilitator_verdict"] == "VERIFIED_AND_SETTLED"
    assert receipt["settlement_id"] == SETTLED_SIG
    assert receipt["refusal_reason"] == "rpc_confirmation_timeout"
    assert receipt["retry_status"] == "SAFE_RETRY_SAME_PROOF"


def test_direct_solana_receipt_extracts_payer_and_refusal_reasons(exact_client, monkeypatch):
    """Direct memo-bound Solana flow populates payer and structured refusal/retry fields."""
    monkeypatch.setattr(config, "X402_FACILITATOR_URL", "", raising=False)
    sender_owner = str(Keypair().pubkey())
    sig = str(Signature.new_unique())
    key = "k" * 44
    memo = wr.payment_memo("analyze SOL", 0.05, PAY_TO, key)
    dest_ata = _derive_treasury_usdc_ata(PAY_TO, config.USDC_MINT)

    # 1) Unfinalized / missing RPC response -> SAFE_RETRY_SAME_PROOF
    monkeypatch.setattr(wr, "_rpc_get_transaction", lambda *_: None)
    resp_pending = exact_client.post(
        "/api/x402/work",
        json={"request": "analyze SOL", "kind": "analysis"},
        headers={"X-Payment": sig, "X-Order-Key": key},
    )
    assert resp_pending.status_code == 402
    r_pending = resp_pending.json()["payment_receipt"]
    assert r_pending["settlement_id"] == sig
    assert r_pending["refusal_reason"] == "tx_not_found_or_unfinalized"
    assert r_pending["retry_status"] == "SAFE_RETRY_SAME_PROOF"

    # 2) Finalized tx with wrong amount -> extracts sender owner + NEW_PAYMENT_REQUIRED
    bad_tx = {
        "blockTime": int(time.time()),
        "transaction": {
            "signatures": [sig],
            "message": {
                "accountKeys": [sender_owner, dest_ata],
                "instructions": [
                    {"programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "parsed": memo}
                ],
            },
        },
        "meta": {
            "err": None,
            "preTokenBalances": [
                {
                    "accountIndex": 0,
                    "mint": config.USDC_MINT,
                    "owner": sender_owner,
                    "uiTokenAmount": {"amount": "100000", "decimals": 6},
                }
            ],
            "postTokenBalances": [
                {
                    "accountIndex": 1,
                    "mint": config.USDC_MINT,
                    "owner": PAY_TO,
                    "uiTokenAmount": {"amount": "49999", "decimals": 6},
                }
            ],
        },
    }
    monkeypatch.setattr(wr, "_rpc_get_transaction", lambda *_: bad_tx)
    resp_bad = exact_client.post(
        "/api/x402/work",
        json={"request": "analyze SOL", "kind": "analysis"},
        headers={"X-Payment": sig, "X-Order-Key": key},
    )
    assert resp_bad.status_code == 402
    r_bad = resp_bad.json()["payment_receipt"]
    assert r_bad["payer"] == sender_owner
    assert r_bad["refusal_reason"] == "amount_mismatch"
    assert r_bad["retry_status"] == "NEW_PAYMENT_REQUIRED"

    # 3) Exact payment amount -> 202 + payer + SETTLED
    bad_tx["meta"]["postTokenBalances"][0]["uiTokenAmount"]["amount"] = "50000"
    resp_ok = exact_client.post(
        "/api/x402/work",
        json={"request": "analyze SOL", "kind": "analysis"},
        headers={"X-Payment": sig, "X-Order-Key": key},
    )
    assert resp_ok.status_code == 202
    r_ok = resp_ok.json()["payment_receipt"]
    assert r_ok["payer"] == sender_owner
    assert r_ok["facilitator_verdict"] == "DIRECT_ONCHAIN_VERIFIED"
    assert r_ok["settlement_id"] == sig
    assert r_ok["refusal_reason"] is None
    assert r_ok["retry_status"] == "SETTLED"


def test_receipt_splits_verification_from_settlement_and_binds_nonce(exact_client, monkeypatch):
    r_unverified = rx._build_payment_receipt(
        endpoint="/api/x402/work",
        network="solana:mainnet",
        asset=config.USDC_MINT,
        max_amount="0.050000",
        facilitator_verdict="NOT_SUBMITTED",
        refusal_reason="payment_proof_required",
        retry_status="NEW_PAYMENT_REQUIRED",
    )
    assert r_unverified["verification_status"] == "UNVERIFIED"
    assert r_unverified["settlement_status"] == "UNSETTLED"
    assert r_unverified["authorization_nonce"] is None

    r_settle_failed = rx._build_payment_receipt(
        endpoint="/api/x402/work",
        network="solana:mainnet",
        asset=config.USDC_MINT,
        max_amount="0.050000",
        facilitator_verdict="SETTLE_FAILED",
        refusal_reason="settlement_failed",
        retry_status="SAFE_RETRY_SAME_PROOF",
    )
    assert r_settle_failed["verification_status"] == "VERIFIED"
    assert r_settle_failed["settlement_status"] == "FAILED"

    tx_b64, _ = _make_exact_tx()
    req = xe.exact_requirements("analyze SOL", 0.05, PAY_TO, str(FEE_PAYER))
    payload = base64.b64encode(
        json.dumps({"x402Version": 2, "accepted": req, "payload": {"transaction": tx_b64}}).encode("utf-8")
    ).decode("ascii")
    key = "x" * 40
    monkeypatch.setattr(xe, "check_transaction", lambda *_: True)
    monkeypatch.setattr(xe, "settle", lambda *_: SETTLED_SIG)
    monkeypatch.setattr(wr, "verify_receipt", lambda *_: True)

    resp = exact_client.post(
        "/api/x402/work",
        json={"request": "analyze SOL", "kind": "analysis"},
        headers={"PAYMENT-SIGNATURE": payload, "X-Order-Key": key},
    )
    assert resp.status_code == 202
    receipt = resp.json()["payment_receipt"]
    assert receipt["verification_status"] == "VERIFIED"
    assert receipt["settlement_status"] == "SETTLED"
    assert receipt["authorization_nonce"] == wr.key_digest(key)

    hdr_doc = json.loads(base64.b64decode(resp.headers["PAYMENT-RESPONSE"]).decode("utf-8"))
    assert hdr_doc["verification_status"] == "VERIFIED"
    assert hdr_doc["settlement_status"] == "SETTLED"
    assert hdr_doc["authorization_nonce"] == wr.key_digest(key)

