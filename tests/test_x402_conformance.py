"""
tests/test_x402_conformance.py
==============================
Gap audit vs. the official solana-foundation/x402 wire spec.

Verifies DUAL-MODE conformance of POST /api/x402/work:
  - Conway-automaton client contract (existing, must not break):
      X-Payment: <raw signature>  ·  payToAddress/maxAmountRequired  ·  202
  - Official V1 aliases: payTo / maxTimeoutSeconds
  - Official V2 transport: PAYMENT-REQUIRED header (base64 PaymentRequired),
      PAYMENT-SIGNATURE header (base64 PaymentPayload),
      PAYMENT-RESPONSE header (base64 SettlementResponse).
"""
import base64
import json
import uuid

import pytest


def _b64(obj: dict) -> str:
    return base64.b64encode(json.dumps(obj).encode("utf-8")).decode("ascii")


def _sig() -> str:
    return f"mock_ledger_sig_{uuid.uuid4().hex[:20]}"


@pytest.fixture(autouse=True)
def _reset_db():
    from database import get_db, init_db
    init_db()
    with get_db() as conn:
        for table in ["work_orders", "funding_requests", "invoices",
                      "invoice_payments", "work_deliveries",
                      "realized_revenues"]:
            try:
                conn.execute(f"DELETE FROM {table}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.commit()


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from main import app
    return TestClient(app, headers={"X-Order-Key": "k" * 43})


# ---------------------------------------------------------------------------
# 402 handshake — body (Conway contract + V1 spec aliases)
# ---------------------------------------------------------------------------

def test_402_body_has_conway_fields_and_v1_aliases(client):
    resp = client.post("/api/x402/work", json={"request": "analyze market"})
    assert resp.status_code == 402
    req = resp.json()["accepts"][0]
    # Conway-automaton contract (unchanged):
    assert req["network"] == "solana:devnet"
    assert req["asset"] == "USDC"
    assert req["payToAddress"]
    assert req["maxAmountRequired"]
    # Official V1 spec aliases:
    assert req["payTo"] == req["payToAddress"]
    assert int(req["maxTimeoutSeconds"]) > 0


def test_402_payment_required_header_is_valid_v2(client):
    """PAYMENT-REQUIRED header: base64 JSON PaymentRequired (V2 transport)."""
    resp = client.post("/api/x402/work",
                       json={"request": "analyze", "kind": "report"})
    assert resp.status_code == 402
    raw = resp.headers.get("payment-required")
    assert raw, "V2 spec clients expect the PAYMENT-REQUIRED header"
    payload = json.loads(base64.b64decode(raw))
    assert payload["x402Version"] == 2
    assert payload["resource"]["url"].endswith("/api/x402/work")
    acc = payload["accepts"][0]
    assert acc["payTo"]
    assert acc["amount"] == str(int(round(0.05 * 1_000_000)))  # canonical fixed x402/work price, 6 dec
    assert int(acc["maxTimeoutSeconds"]) > 0


def test_payto_endpoint_has_spec_alias(client):
    resp = client.get("/api/x402/payto")
    body = resp.json()
    assert body["payToAddress"] == body["payTo"]
    assert body["network"] == "solana:devnet"


# ---------------------------------------------------------------------------
# Payment proof — all transports accepted
# ---------------------------------------------------------------------------

def _post_paid(client, headers: dict):
    with __import__("unittest.mock", fromlist=["patch"]).patch(
        "payment_service.work_receipts.verify_receipt", return_value=True
    ):
        return client.post("/api/x402/work",
                           json={"request": "paid work", "kind": "analysis"},
                           headers=headers)


def test_conway_raw_x_payment_still_works(client):
    """REGRESSION GUARD: the original Conway client contract is intact."""
    resp = _post_paid(client, {"X-Payment": _sig()})
    assert resp.status_code == 202
    assert resp.json()["order_id"].startswith("ord_") or resp.json()["order_id"]


def test_v1_base64_payment_payload_in_x_payment_accepted(client):
    """V1 transport: X-Payment carries a base64 PaymentPayload."""
    sig = _sig()
    payload = _b64({"x402Version": 1, "scheme": "solana-transfer",
                    "payload": {"signature": sig}})
    resp = _post_paid(client, {"X-Payment": payload})
    assert resp.status_code == 202
    from payment_service.work_orders import list_orders_by_status
    orders = list_orders_by_status("PAID_PENDING")
    assert any(o["payment_signature"] == sig for o in orders)


def test_v2_payment_signature_header_accepted(client):
    """V2 transport: dedicated PAYMENT-SIGNATURE header."""
    sig = _sig()
    payload = _b64({"x402Version": 2, "payload": {"signature": sig}})
    resp = _post_paid(client, {"PAYMENT-SIGNATURE": payload})
    assert resp.status_code == 202


def test_202_settlement_header_v2(client):
    """V2 settlement: PAYMENT-RESPONSE header on success."""
    resp = _post_paid(client, {"X-Payment": _sig()})
    assert resp.status_code == 202
    raw = resp.headers.get("payment-response")
    assert raw, "V2 spec clients expect the PAYMENT-RESPONSE header"
    settlement = json.loads(base64.b64decode(raw))
    assert settlement["success"] is True
    assert settlement["transaction"]
    assert settlement["network"] == "solana:devnet"


def test_unconfirmed_signature_still_rejected_fail_closed(client):
    """No transport change may weaken the fail-closed guarantee."""
    from unittest.mock import patch
    with patch("payment_service.work_receipts.verify_receipt", return_value=False):
        payload = _b64({"x402Version": 2,
                        "payload": {"signature": _sig()}})
        resp = client.post("/api/x402/work",
                           json={"request": "work"},
                           headers={"PAYMENT-SIGNATURE": payload})
    assert resp.status_code == 402
    from payment_service.work_orders import list_orders_by_status
    assert list_orders_by_status("PAID_PENDING") == []


# ---------------------------------------------------------------------------
# First contact — a client with no order key must still learn HOW to buy
# ---------------------------------------------------------------------------

def test_missing_order_key_gets_402_quote_not_a_dead_end():
    """REGRESSION (2026-09-18): the paid route required X-Order-Key but answered
    a bare 400 to a client that had none — no price, no payTo, no protocol
    detail — so a machine client that discovered the agent could never get past
    first contact, and the storefront probe read the dead end as "not buyable".
    It must answer the standard 402 quote and name the header to generate."""
    from fastapi.testclient import TestClient
    from main import app

    resp = TestClient(app).post("/api/x402/work", json={"request": "first contact"})
    assert resp.status_code == 402, resp.text
    body = resp.json()
    assert "X-Order-Key" in body["orderKeyRequired"]
    assert body["accepts"][0]["payToAddress"]
    assert resp.headers.get("payment-required")
    # Enforcement unchanged: no key -> no order, ever.
    from payment_service.work_orders import list_orders_by_status
    assert list_orders_by_status("PAID_PENDING") == []


def test_invalid_order_key_gets_402_and_creates_nothing():
    """A too-short key is treated like a missing one: quote, never an order."""
    from fastapi.testclient import TestClient
    from main import app

    resp = TestClient(app, headers={"X-Order-Key": "short"}).post(
        "/api/x402/work", json={"request": "bad key"}, headers={"X-Payment": _sig()})
    assert resp.status_code == 402
    from payment_service.work_orders import list_orders_by_status
    assert list_orders_by_status("PAID_PENDING") == []


def test_agent_card_advertises_order_key_and_tariffs():
    """Discoverability: the card must state the required header AND the price
    list, otherwise machine clients cannot self-serve."""
    from fastapi.testclient import TestClient
    from main import app

    from api.routes_x402 import TARIFFS

    card = TestClient(app).get("/.well-known/agent-card.json").json()
    paid = [s for s in card["services"] if s["name"] == "paidWork"][0]
    assert "X-Order-Key" in paid["requestHeaders"]
    assert paid["pricing"]["kinds"] == TARIFFS
    assert paid["pricing"]["asset"] == "USDC"
    assert paid["polling"].endswith("{order_id}")
