"""
Sprint A — x402 paid API, agent card, funding ladder, loop detector.
"""
import uuid

import pytest

from database import get_db, init_db


@pytest.fixture(autouse=True)
def _reset_db():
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


def _sig() -> str:
    return f"mock_ledger_sig_{uuid.uuid4().hex[:20]}"


# ---------------------------------------------------------------------------
# Work orders
# ---------------------------------------------------------------------------

def test_paid_order_creation_and_idempotency():
    from payment_service.work_orders import create_paid_work_order, get_order
    sig = _sig()
    a = create_paid_work_order("analyze SOL market", 0.05, sig)
    b = create_paid_work_order("different text", 0.05, sig)  # same signature
    assert a["id"] == b["id"], "one signature must equal one order"
    assert a["status"] == "PAID_PENDING"
    assert get_order(a["id"])["status"] == "PAID_PENDING"


def test_claim_and_deliver_marks_delivered_with_invoice():
    from payment_service.work_orders import (claim_next_order,
                                             create_paid_work_order,
                                             deliver_work_result)
    sig = _sig()
    order = create_paid_work_order("write a devnet report", 0.10, sig)
    claimed = claim_next_order()
    assert claimed["id"] == order["id"]
    assert claimed["status"] == "PROCESSING"
    res = deliver_work_result(order["id"], "Here is your analysis...")
    assert res["status"] == "DELIVERED"
    assert res["invoice_id"].startswith("inv_")


def test_client_polls_delivered_result():
    from payment_service.work_orders import (create_paid_work_order,
                                             deliver_work_result)
    sig = _sig()
    from payment_service.work_receipts import key_digest
    order_key = "sprint-a-poll-" + "0" * 20
    order = create_paid_work_order("write a devnet report", 0.10, sig,
                                   order_key_hash=key_digest(order_key))
    deliver_work_result(order["id"], "REPORT: all good.")
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app)
    status = client.get(f"/api/x402/work/{order['id']}",
                        headers={"X-Order-Key": order_key})
    assert status.status_code == 200
    body = status.json()
    assert body["status"] == "DELIVERED"
    assert body["result"] == "REPORT: all good."

# ---------------------------------------------------------------------------
# x402 HTTP surface
# ---------------------------------------------------------------------------

def test_x402_endpoint_returns_402_handshake():
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app)
    resp = client.post("/api/x402/work", json={"request": "analyze market"},
                       headers={"X-Order-Key": "sprint-a-quote-" + "0" * 20})
    assert resp.status_code == 402
    body = resp.json()
    assert body["x402Version"] == 1
    req = body["accepts"][0]
    assert req["network"] == "solana:devnet"
    assert req["asset"] == "USDC"
    assert req["payToAddress"], "must expose the payment address"


def test_x402_rejects_unconfirmed_signature():
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app)
    with patch("payment_service.work_receipts.verify_receipt",
               return_value=False):
        resp = client.post("/api/x402/work",
                           json={"request": "work", "kind": "analysis"},
                           headers={"X-Payment": "sig_unconfirmed",
                                    "X-Order-Key": "sprint-a-rej-" + "0" * 20})
    assert resp.status_code == 402
    from payment_service.work_orders import list_orders_by_status
    assert list_orders_by_status("PAID_PENDING") == []


def test_agent_card_served_with_headers():
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app)
    resp = client.get("/.well-known/agent-card.json")
    assert resp.status_code == 200
    assert resp.headers["x-content-type-options"] == "nosniff"
    card = resp.json()
    assert card["x402Support"] is True
    assert card["active"] is True
    assert any(s["name"] == "agentWallet" for s in card["services"])
    raw = resp.text
    # never leak internals (S-P1-10 mirror)
    assert "operator" not in raw.lower()
    assert ".db" not in raw

# ---------------------------------------------------------------------------
# Funding ladder
# ---------------------------------------------------------------------------

def test_funding_ladder_cooldown_and_escalation(monkeypatch):
    from economic_core import funding

    tier_seen = []

    def _fake_webhook(payload):
        tier_seen.append(payload["tier"])
        return True

    monkeypatch.setattr(funding, "_send_webhook", _fake_webhook)

    assert funding.maybe_request_funding("NORMAL") is None
    a1 = funding.maybe_request_funding("LOW_COMPUTE")
    assert a1 is not None and a1["strategy"] == "polite_creator_notification"
    assert funding.maybe_request_funding("LOW_COMPUTE") is None  # cooldown

    b = funding.maybe_request_funding("CRITICAL")
    assert b is not None and b["strategy"] == "urgent_local_notice"
    assert funding.maybe_request_funding("CRITICAL") is None

    c = funding.maybe_request_funding("DEAD")
    assert c is not None and "DEAD" in tier_seen
    assert funding.maybe_request_funding("DEAD") is None


def test_funding_escalation_messages_differ():
    from economic_core.funding import _MESSAGES
    assert _MESSAGES["LOW_COMPUTE"][1] != _MESSAGES["CRITICAL"][1]
    assert "DEAD" in _MESSAGES["DEAD"][1].upper()


# ---------------------------------------------------------------------------
# Loop detector
# ---------------------------------------------------------------------------

def test_loop_detector_blocks_third_identical_attempt():
    from agent_core.loop_detector import LoopDetector
    det = LoopDetector(max_repeats=3)
    assert det.record("audit_balance", {"x": 1}) is False
    assert det.record("audit_balance", {"x": 1}) is False
    assert det.record("audit_balance", {"x": 1}) is True  # 3rd identical


def test_loop_detector_resets_on_change():
    from agent_core.loop_detector import LoopDetector
    det = LoopDetector(max_repeats=3)
    assert det.record("noop", {"a": 1}) is False
    assert det.record("audit_balance", {}) is False      # different action
    assert det.record("audit_balance", {"x": 1}) is False  # different args
    assert det.record("audit_balance", {"x": 1}) is False
    assert det.record("audit_balance", {"x": 1}) is True
    det.reset()
    assert det.record("audit_balance", {"x": 1}) is False  # reset works


def test_act_phase_blocks_looping_agent(monkeypatch):
    """ACT permits idle noops but still blocks the third identical work action."""
    from agent_core.core import AgentCore
    from agent_core.context import AgentContext, AgentDecision, AgentIdentity, EconomicSnapshot
    from agent_core.context import SurvivalTier

    core = object.__new__(AgentCore)  # bypass heavy __init__
    ctx = AgentContext(
        identity=AgentIdentity(name="test-agent"),
        economy=EconomicSnapshot(survival_tier=SurvivalTier.NORMAL),
    )
    decision = AgentDecision(action="noop", arguments={"a": 1})
    # act(self, decision, ctx, step_index=0, turn_id="")
    r1 = core.act(decision, ctx, step_index=0)
    r2 = core.act(decision, ctx)
    r3 = core.act(decision, ctx)
    assert r1.status.value == "SUCCESS"
    assert r2.status.value == "SUCCESS"
    assert r3.status.value == "SUCCESS"

    # Repeated real work must still hit the loop guard. Stub only the tool
    # body so the actual ACT gate and detector are exercised offline.
    from agent_core.tools import ALLOWED_TOOLS
    monkeypatch.setitem(ALLOWED_TOOLS, "audit_balance", lambda args: {"ok": True})
    work = AgentDecision(action="audit_balance", arguments={})
    assert core.act(work, ctx).status.value == "SUCCESS"
    assert core.act(work, ctx).status.value == "SUCCESS"
    blocked = core.act(work, ctx)
    assert blocked.status.value == "TOOL_BLOCKED"
    assert str(blocked.error).startswith("Loop detected")

