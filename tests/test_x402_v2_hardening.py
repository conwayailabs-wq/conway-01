"""Tests for x402 V2 payload network/scheme pre-validation and polling Retry-After."""

import base64
import json
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.routes_x402 import _extract_signature
from main import app


class _DummyRequest:
    def __init__(self, headers: dict):
        self.headers = headers


def test_extract_signature_rejects_devnet_payload_on_mainnet():
    payload = {
        "x402Version": 2,
        "scheme": "exact",
        "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",  # devnet CAIP-2
        "payload": {"signature": "5" * 88},
    }
    b64 = base64.b64encode(json.dumps(payload).encode()).decode()
    with patch("api.routes_x402._x402_network", return_value="solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"):
        assert _extract_signature(_DummyRequest({"PAYMENT-SIGNATURE": b64})) == "__invalid_x402_network_mismatch__"


def test_extract_signature_rejects_unknown_scheme():
    payload = {
        "x402Version": 2,
        "scheme": "arbitrary-untrusted-scheme",
        "network": "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
        "payload": {"signature": "5" * 88},
    }
    b64 = base64.b64encode(json.dumps(payload).encode()).decode()
    with patch("api.routes_x402._x402_network", return_value="solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"):
        assert _extract_signature(_DummyRequest({"PAYMENT-SIGNATURE": b64})) == "__invalid_x402_scheme__"


def test_work_status_sets_retry_after_while_pending():
    from payment_service.work_receipts import key_digest

    raw_key = "a" * 40
    fake_order = {
        "id": "ord_test_retry_after",
        "status": "PENDING",
        "price_usd": 0.05,
        "order_key_hash": key_digest(raw_key),
        "result": None,
    }
    client = TestClient(app)
    with patch("payment_service.work_orders.get_order", return_value=fake_order):
        resp = client.get("/api/x402/work/ord_test_retry_after", headers={"X-Order-Key": raw_key})
    assert resp.status_code == 200
    assert resp.headers.get("Retry-After") == "2"

