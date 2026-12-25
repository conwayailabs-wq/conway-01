"""
tests/test_work_fulfillment.py
==============================
Phase WF-1 — Paid Work Fulfillment (offline, hermetic).

Verifies that the agent CLAIMS already-paid x402 orders and DELIVERS results,
closing the revenue chain (pay -> order -> fulfilled -> invoice). No network,
no signing, no broadcast: the tests stub the LLM entirely.
"""
import json

import pytest

from database import init_db
from payment_service.work_orders import (
    create_paid_work_order,
    get_order,
    list_orders_by_status,
)


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    init_db()
    # Fulfillment ON for these tests (config object is a plain attribute).
    from config import config

    monkeypatch.setattr(config, "WORK_FULFILLMENT_ENABLED", True, raising=False)
    monkeypatch.setattr(config, "WORK_FULFILLMENT_BATCH", 3, raising=False)
    # LLM is stubbed: no network, deterministic output.
    monkeypatch.setattr(
        "agent_core.work_fulfillment._run_ollama",
        lambda prompt: "STUB ANALYSIS: SOL looks constructive.",
    )
    yield


def _sig(i: int = 0) -> str:
    return f"test_sig_work_fulfillment_{i}_" + "a" * 20


def test_llm_stub_receives_client_request():
    """The LLM prompt must contain what the client actually paid to ask."""
    import agent_core.work_fulfillment as wf

    captured = {}
    create_paid_work_order("analyze RAY/SOL pool depth", 0.05, _sig(5))

    def fake_llm(prompt: str):
        captured["prompt"] = prompt
        return "ok"

    wf._run_ollama = fake_llm
    wf.process_pending_orders(limit=3)
    assert "analyze RAY/SOL pool depth" in captured["prompt"]


def monkeypatch_flag(config, value):
    config.WORK_FULFILLMENT_ENABLED = value


def test_claim_and_deliver_paid_order():
    """The core contract: paid order -> claimed -> delivered -> invoice."""
    sig = _sig(2)
    order = create_paid_work_order("analyze JUP market", 0.10, sig)
    order_id = order["id"]

    from agent_core.work_fulfillment import process_pending_orders

    counts = process_pending_orders(limit=3)
    assert counts["claimed"] >= 1
    assert counts["delivered"] >= 1
    assert counts["failed"] == 0

    delivered = get_order(order_id)
    assert delivered["status"] == "DELIVERED"
    payload = json.loads(delivered["result"])
    assert payload["kind"] == "llm_analysis"
    assert "STUB ANALYSIS" in payload["analysis"]


def test_empty_inbox_is_steady_state():
    """No paid orders -> zero claims, no crash (the good case)."""
    from agent_core.work_fulfillment import process_pending_orders

    counts = process_pending_orders(limit=3)
    assert counts == {"claimed": 0, "delivered": 0, "failed": 0}


def test_llm_failure_still_delivers_snapshot():
    """Fail-safe: LLM down with no deterministic domain_data releases order back to PAID_PENDING for retry."""
    import agent_core.work_fulfillment as wf

    order = create_paid_work_order("audit this mint", 0.02, _sig(3))
    wf._run_ollama = lambda prompt, **kw: None  # simulate dead LLM

    counts = wf.process_pending_orders(limit=3)
    assert counts["claimed"] >= 1
    assert counts["failed"] >= 1
    released = get_order(order["id"])
    assert released["status"] == "PAID_PENDING"


def test_disabled_flag_is_noop():
    """With WORK_FULFILLMENT_ENABLED=False nothing is claimed."""
    from config import config
    import agent_core.work_fulfillment as wf

    create_paid_work_order("no-op request", 0.01, _sig(4))
    old = config.WORK_FULFILLMENT_ENABLED
    config.WORK_FULFILLMENT_ENABLED = False
    try:
        out = wf.run_work_fulfillment_safe("agent")
    finally:
        config.WORK_FULFILLMENT_ENABLED = old
    assert out["skipped"] == "disabled"
    assert list_orders_by_status("PAID_PENDING"), "order untouched"


def test_batch_limit_respected():
    """process_pending_orders never claims more than `limit` orders."""
    import agent_core.work_fulfillment as wf

    for i in range(5):
        create_paid_work_order(f"batch {i}", 0.01, _sig(10 + i))
    counts = wf.process_pending_orders(limit=2)
    assert counts["claimed"] == 2
    remaining = list_orders_by_status("PAID_PENDING")
    assert len(remaining) == 3


def test_http_order_fulfillment_and_polling(monkeypatch):
    """HTTP -> queue -> worker -> HTTP; payment and model are mocked.

    This proves delivery integration, not settlement or model quality.
    """
    from fastapi.testclient import TestClient
    from main import app
    import agent_core.work_fulfillment as wf

    calls = []

    def analyze(prompt):
        calls.append(prompt)
        return "Fixture result: 2 + 2 = 4."

    monkeypatch.setattr(wf, "_run_ollama", analyze)
    # Hermetic payment verification: the on-chain receipt check is stubbed
    # (no RPC). Contract 2026-09-17: verification lives in
    # payment_service.work_receipts.verify_receipt, called by the route.
    monkeypatch.setattr(
        "payment_service.work_receipts.verify_receipt", lambda *a, **k: True
    )
    # No lifespan context: do not start background autonomy.
    client = TestClient(app)
    body = {"request": "Calculate 2 + 2", "kind": "analysis"}
    order_key = "test-order-key-" + "0" * 24
    headers = {"X-Payment": _sig(100), "X-Order-Key": order_key}

    # Without payment (but with the required order key) -> 402 quote.
    assert client.post(
        "/api/x402/work", json=body, headers={"X-Order-Key": order_key}
    ).status_code == 402
    assert list_orders_by_status("PAID_PENDING") == []
    accepted = client.post("/api/x402/work", json=body, headers=headers)
    assert accepted.status_code == 202
    order = accepted.json()
    pending = client.get(order["poll"], headers=headers)
    assert pending.status_code == 200
    assert pending.json()["status"] == "PAID_PENDING"
    assert "result" not in pending.json()

    cycle = wf.run_work_fulfillment_safe("agent")
    assert cycle["counts"] == {"claimed": 1, "delivered": 1, "failed": 0}
    delivered = client.get(order["poll"], headers=headers)
    assert delivered.status_code == 200
    assert delivered.json()["status"] == "DELIVERED"
    assert json.loads(delivered.json()["result"]) == {
        "kind": "llm_analysis", "analysis": "Fixture result: 2 + 2 = 4.",
    }
    assert body["request"] in calls[0]

    repeated = client.post("/api/x402/work", json=body, headers=headers)
    assert repeated.status_code == 202
    assert repeated.json()["order_id"] == order["order_id"]
    assert repeated.json()["status"] == "DELIVERED"
    assert wf.run_work_fulfillment_safe("agent")["counts"] == {
        "claimed": 0, "delivered": 0, "failed": 0,
    }
    assert len(calls) == 1
