"""Phase R4 — Work Inbox + Opportunity Scan tests (hermetic, no chain)."""
import pytest
from unittest.mock import patch

from config import config
from database import autonomy_kv_delete, get_db
from agents_store import DEFAULT_AGENT_ID, update_agent
from agent_core.work_inbox import (
    poll_inbox,
    process_customer_request,
    run_inbox_safe,
    submit_message,
    ensure_inbox_schema,
)
from agent_core.opportunity_scan import scan_opportunities, run_opportunity_scan_safe

T0 = 1_700_000_000.0


@pytest.fixture(autouse=True)
def _clean():
    autonomy_kv_delete("opportunity_scan_last_at")
    with get_db() as conn:
        try:
            conn.execute("DROP TABLE IF EXISTS work_inbox")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    yield
    autonomy_kv_delete("opportunity_scan_last_at")
    with get_db() as conn:
        try:
            conn.execute("DROP TABLE IF EXISTS work_inbox")
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


# ---- work_inbox ----

def test_submit_and_poll_roundtrip():
    ensure_inbox_schema()
    msg = submit_message(
        "CUSTOMER_REQUEST",
        {"service": "on-chain research", "max_price_usd": 2.0},
        agent_id=DEFAULT_AGENT_ID, priority=1,
    )
    assert msg["status"] == "PENDING"
    pending = poll_inbox(DEFAULT_AGENT_ID)
    assert len(pending) == 1
    assert pending[0]["id"] == msg["id"]
    # consumed after poll
    assert poll_inbox(DEFAULT_AGENT_ID) == []


def test_new_customer_request_is_priority_ordered():
    ensure_inbox_schema()
    submit_message("CUSTOMER_REQUEST", {"service": "a"}, priority=5)
    lo = submit_message("CUSTOMER_REQUEST", {"service": "b"}, priority=1)
    hi = submit_message("CUSTOMER_REQUEST", {"service": "c"}, priority=1)
    pending = poll_inbox(DEFAULT_AGENT_ID, limit=10, consume=False)
    assert pending[0]["id"] in (lo["id"], hi["id"])  # older high-priority first


def test_process_customer_request_maps():
    msg = {"id": "m1", "payload": {"service": "research", "max_price_usd": 3.0}}
    r = process_customer_request(msg)
    assert r["suggested_service"] == "research"
    assert r["suggested_budget_usd"] == 3.0
    assert r["message_id"] == "m1"


def test_run_inbox_safe_returns_results_and_consumes():
    ensure_inbox_schema()
    submit_message("CUSTOMER_REQUEST", {"service": "x", "max_price_usd": 1.0})
    submit_message("TASK_ASSIGNMENT", {"task_label": "audit"})
    results = run_inbox_safe(DEFAULT_AGENT_ID)
    assert len(results) == 2
    assert any(r["type"] == "customer_request" for r in results)
    assert any(r["type"] == "task_assignment" for r in results)


# ---- opportunity_scan ----

def test_scan_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "OP_SCAN_ENABLED", False)
    res = scan_opportunities(DEFAULT_AGENT_ID)
    assert res == {"ticket_created": False, "reason": "disabled"}


def test_scan_creates_ticket_when_solvent(monkeypatch):
    monkeypatch.setattr(config, "OP_SCAN_ENABLED", True)
    monkeypatch.setattr(config, "OP_SCAN_COOLDOWN_SECONDS", 0.0)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 5.0, "total_revenue": 0.0})
    res = scan_opportunities(DEFAULT_AGENT_ID)
    assert res["ticket_created"] is True
    assert res["service"]
    assert res["suggested_price_usd"] > 0
    # one ticket landed in the inbox
    assert len(poll_inbox(DEFAULT_AGENT_ID, consume=False)) >= 1


def test_scan_cooldown_blocks_repeat(monkeypatch):
    monkeypatch.setattr(config, "OP_SCAN_ENABLED", True)
    monkeypatch.setattr(config, "OP_SCAN_COOLDOWN_SECONDS", 3600.0)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 5.0})
    first = scan_opportunities(DEFAULT_AGENT_ID)
    second = scan_opportunities(DEFAULT_AGENT_ID)
    assert first["ticket_created"] is True
    assert second["ticket_created"] is False
    assert second["reason"] == "cooldown"


def test_scan_safe_wrapper_captures_error(monkeypatch):
    # The wrapper must never raise: force the scan to blow up mid-flight and
    # assert the failure is captured as ticket_created=False + "error: ..." .
    # Ensure the scan gate is open so execution reaches the patched get_agent.
    monkeypatch.setattr(config, "OP_SCAN_ENABLED", True)

    def _boom(agent_id):
        raise RuntimeError("simulated db outage")

    with patch("agent_core.opportunity_scan.get_agent", _boom):
        res = run_opportunity_scan_safe(DEFAULT_AGENT_ID)
    assert res["ticket_created"] is False
    assert res["reason"].startswith("error:")
    assert "simulated db outage" in res["reason"]