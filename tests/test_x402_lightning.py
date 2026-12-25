"""
tests/test_x402_lightning.py
============================
Tests for the Bitcoin Lightning (SAT) payment rail in x402 V2 (SEC-01 hardened).
Verifies:
  - 402 PaymentRequired includes Lightning rail when LIGHTNING_ADDRESS is configured.
  - SAT conversion math (USD to satoshis).
  - Cryptographic verification of Lightning preimage (SHA-256 + constant-time compare).
  - verify_lightning_preimage returns False when expected_payment_hash is None (SEC-01).
  - Persisted invoice validation: existing, settled, non-expired, and sufficient SAT amount.
  - Replay protection across different X-Order-Key clients (409 Conflict) vs idempotent retry (202).
"""
import base64
import hashlib
import json
import secrets
import pytest
from starlette.datastructures import Headers

from config import config
from api.routes_x402 import request_work
from payment_service.lightning_receipts import (
    is_valid_preimage_hex,
    register_lightning_invoice,
    required_sats_for_usd,
    verify_lightning_preimage,
    verify_lightning_receipt,
)


class _DummyRequest:
    """Hermetic in-memory request object for direct handler testing (zero sockets)."""

    def __init__(self, json_body: dict | None = None, headers: dict | None = None):
        base_headers = {"X-Order-Key": "k" * 43}
        if headers:
            base_headers.update(headers)
        self.headers = Headers(base_headers)
        self._json_body = json_body
        self.url = "http://testserver/api/x402/work"

    async def json(self):
        if self._json_body is None:
            raise ValueError("No JSON body")
        return self._json_body


def _call_request_work(json_body: dict | None = None, headers: dict | None = None):
    """Drive the async handler coroutine synchronously without opening OS sockets."""
    req = _DummyRequest(json_body=json_body, headers=headers)
    coro = request_work(req)
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        resp = exc.value
        body = json.loads(bytes(resp.body).decode("utf-8"))
        return resp.status_code, body, resp.headers


@pytest.fixture(autouse=True)
def _isolate_runtime(monkeypatch):
    """Pin all flags that would open network/background workers."""
    monkeypatch.setattr(config, "AUTONOMY_ENABLED", False)
    monkeypatch.setattr(config, "TREASURY_LISTENER_ENABLED", False)
    monkeypatch.setattr(config, "X402_FACILITATOR_URL", "")
    monkeypatch.setattr(config, "LIGHTNING_ADDRESS", "conwayailabs@coinos.io")
    monkeypatch.setattr(config, "BTC_USD_PRICE_APPROX", 100_000.0)

    from database import get_db, init_db
    init_db()
    with get_db() as conn:
        for table in ["work_orders", "funding_requests", "invoices",
                      "invoice_payments", "work_deliveries", "lightning_invoices"]:
            try:
                conn.execute(f"DELETE FROM {table}")
            except Exception:
                pass
        conn.commit()


def test_lightning_preimage_crypto_validation(monkeypatch):
    """Verify SHA256 preimage verification, SEC-01 None-hash rejection, and persisted invoice checks."""
    preimage_bytes = secrets.token_bytes(32)
    preimage_hex = preimage_bytes.hex()
    payment_hash = hashlib.sha256(preimage_bytes).hexdigest()

    assert is_valid_preimage_hex(preimage_hex) is True
    assert is_valid_preimage_hex("not_a_valid_hex") is False
    assert is_valid_preimage_hex("a" * 63) is False  # 31 bytes -> invalid
    assert is_valid_preimage_hex("0" * 64) is False  # zero-entropy rejected
    assert is_valid_preimage_hex("f" * 64) is False  # uniform bytes rejected

    # SEC-01: expected_payment_hash=None MUST return False
    assert verify_lightning_preimage(preimage_hex, None) is False
    assert verify_lightning_preimage(preimage_hex, payment_hash) is True
    assert verify_lightning_preimage(preimage_hex, "0" * 64) is False

    # Unpersisted invoice MUST return False
    assert verify_lightning_receipt(preimage_hex, 0.10) is False

    # Persist settled invoice for $0.10 (100 sats at $100k BTC)
    sats = required_sats_for_usd(0.10)
    register_lightning_invoice(payment_hash, amount_sats=sats, settled=True, ttl_seconds=600)

    # Underpaid (asking for $0.20 when invoice only paid $0.10) & invalid prices -> False (does not consume)
    assert verify_lightning_receipt(preimage_hex, 0.20) is False
    assert verify_lightning_receipt(preimage_hex, 0.0) is False
    assert verify_lightning_receipt(preimage_hex, -1.0) is False
    assert verify_lightning_receipt(preimage_hex, float("nan")) is False
    assert verify_lightning_receipt(preimage_hex, float("inf")) is False

    # Dict format consumes invoice once; replay must fail closed
    assert verify_lightning_receipt({"preimage": preimage_hex, "payment_hash": payment_hash}, 0.10) is True
    assert verify_lightning_receipt(preimage_hex, 0.10) is False

    # String format succeeds on a distinct settled invoice and consumes it
    preimage2_bytes = secrets.token_bytes(32)
    preimage2_hex = preimage2_bytes.hex()
    payment2_hash = hashlib.sha256(preimage2_bytes).hexdigest()
    register_lightning_invoice(payment2_hash, amount_sats=sats, settled=True, ttl_seconds=600)
    assert verify_lightning_receipt(preimage2_hex, 0.10) is True
    assert verify_lightning_receipt(preimage2_hex, 0.10) is False

    # Expired invoice -> False
    import payment_service.lightning_receipts as lr
    now = 1_700_000_000.0
    monkeypatch.setattr(lr.time, "time", lambda: now)
    exp_bytes = secrets.token_bytes(32)
    exp_hex = exp_bytes.hex()
    exp_hash = hashlib.sha256(exp_bytes).hexdigest()
    register_lightning_invoice(exp_hash, amount_sats=sats, settled=True, ttl_seconds=1)
    monkeypatch.setattr(lr.time, "time", lambda: now + 10.0)
    assert verify_lightning_receipt(exp_hex, 0.10) is False


def test_402_response_includes_lightning_rail_in_sats(monkeypatch):
    """When LIGHTNING_ADDRESS and LND_REST_URL are active, 402 must return both Solana USDC and Lightning SAT."""
    monkeypatch.setattr(config, "LND_REST_URL", "https://lnd.example.local:8080", raising=False)
    status, data, headers = _call_request_work({"request": "analyze btc lightning"})
    assert status == 402

    accepts = data["accepts"]
    sol_items = [item for item in accepts if item.get("asset") == "USDC"]
    ln_items = [item for item in accepts if item.get("scheme") == "lightning"]
    assert len(sol_items) >= 1, "Expected Solana USDC rail in accepts"
    assert len(ln_items) == 1, f"Expected 1 lightning rail, got: {ln_items}"

    ln = ln_items[0]
    assert ln["network"] == "bip122:000000000019d6689c085ae165831e93"
    assert ln["asset"] == "SAT"
    assert ln["amount"] == "50"
    assert ln["payTo"] == "conwayailabs@coinos.io"
    # Price 0.05 USDC at $100k BTC = 50 sats
    assert int(ln["maxAmountRequired"]) == 50
    assert ln["extra"]["name"] == "Bitcoin Lightning"

    # Verify PAYMENT-REQUIRED V2 header carries the Lightning rail
    pr_header = headers.get("payment-required")
    assert pr_header
    v2_doc = json.loads(base64.b64decode(pr_header))
    assert v2_doc["x402Version"] == 2
    assert any(i.get("scheme") == "lightning" for i in v2_doc["accepts"])


def test_lightning_payment_acceptance_and_settlement():
    """Submitting a valid 32-byte Lightning preimage with a settled invoice must yield 202 + settlement headers."""
    preimage_bytes = secrets.token_bytes(32)
    preimage = preimage_bytes.hex()
    payment_hash = hashlib.sha256(preimage_bytes).hexdigest()
    register_lightning_invoice(payment_hash, amount_sats=50, settled=True, ttl_seconds=600)

    status, body, headers = _call_request_work(
        json_body={"request": "analyze bitcoin lightning work", "kind": "analysis"},
        headers={"X-Payment": preimage},
    )
    assert status == 202
    assert body["status"] == "PAID_PENDING"
    assert body["order_id"]

    # Verify PAYMENT-RESPONSE settlement header
    raw_resp = headers.get("payment-response")
    assert raw_resp, "Missing PAYMENT-RESPONSE header"
    settlement = json.loads(base64.b64decode(raw_resp))
    assert settlement["success"] is True
    assert settlement["network"] == "bip122:000000000019d6689c085ae165831e93"
    assert settlement["transaction"] == preimage


def test_v2_payment_signature_header_with_preimage_and_hash():
    """Official V2 PAYMENT-SIGNATURE header with JSON {preimage, payment_hash} must verify HTLC hash and persisted invoice."""
    preimage_bytes = secrets.token_bytes(32)
    preimage_hex = preimage_bytes.hex()
    valid_hash = hashlib.sha256(preimage_bytes).hexdigest()
    wrong_hash = hashlib.sha256(b"wrong_secret").hexdigest()
    register_lightning_invoice(valid_hash, amount_sats=50, settled=True, ttl_seconds=600)

    # 1. Valid preimage + matching settled payment_hash -> 202 Accepted
    v2_valid = base64.b64encode(
        json.dumps({"x402Version": 2, "scheme": "lightning", "payload": {"preimage": preimage_hex, "payment_hash": valid_hash}}).encode()
    ).decode("ascii")
    status_ok, body_ok, _ = _call_request_work(
        json_body={"request": "v2 lightning htlc verified", "kind": "analysis"},
        headers={"PAYMENT-SIGNATURE": v2_valid},
    )
    assert status_ok == 202
    assert body_ok["status"] == "PAID_PENDING"

    # 2. Valid preimage + MISMATCHED payment_hash -> 402 Rejected fail-closed
    preimage2 = secrets.token_bytes(32).hex()
    v2_bad = base64.b64encode(
        json.dumps({"x402Version": 2, "scheme": "lightning", "payload": {"preimage": preimage2, "payment_hash": wrong_hash}}).encode()
    ).decode("ascii")
    status_bad, body_bad, _ = _call_request_work(
        json_body={"request": "v2 lightning bad hash", "kind": "analysis"},
        headers={"PAYMENT-SIGNATURE": v2_bad},
    )
    assert status_bad == 402
    assert "payment not verified" in body_bad["error"]


def test_lightning_replay_protection_across_orders():
    """A Lightning preimage cannot be replayed by a second client with a different X-Order-Key."""
    preimage_bytes = secrets.token_bytes(32)
    preimage = preimage_bytes.hex()
    payment_hash = hashlib.sha256(preimage_bytes).hexdigest()
    register_lightning_invoice(payment_hash, amount_sats=50, settled=True, ttl_seconds=600)

    key_client_a = "a" * 43
    key_client_b = "b" * 43

    # First submission by Client A -> 202
    s1, b1, _ = _call_request_work(
        json_body={"request": "first order", "kind": "analysis"},
        headers={"X-Payment": preimage, "X-Order-Key": key_client_a},
    )
    assert s1 == 202

    # Idempotent retry by Client A with SAME key -> 202 (same order_id)
    s_idem, b_idem, _ = _call_request_work(
        json_body={"request": "first order", "kind": "analysis"},
        headers={"X-Payment": preimage, "X-Order-Key": key_client_a},
    )
    assert s_idem == 202
    assert b_idem["order_id"] == b1["order_id"]

    # Replay attempt by Client B with DIFFERENT key -> 409 Conflict
    s2, b2, _ = _call_request_work(
        json_body={"request": "second order", "kind": "analysis"},
        headers={"X-Payment": preimage, "X-Order-Key": key_client_b},
    )
    assert s2 == 409
