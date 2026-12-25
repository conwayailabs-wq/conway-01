"""Client acceptance delivers + invoices automatically (2026-10-13).

deliver_work is HIGH risk and never reachable from the LLM, and its price
argument would overwrite the agreed fee; delivery is therefore deterministic:
the accept route delivers at the STORED price, with no separate /deliver call.
"""
from unittest.mock import patch
import time

import pytest
from fastapi import HTTPException

from agent import ConwayAutomatonAgent
from api.routes_catalog import (
    WorkRequest,
    accept_task,
    authorize_task,
    deliver_task,
    reject_task,
    request_research,
    submit_for_acceptance,
)
from database import get_db, init_db


@pytest.fixture(autouse=True)
def _clean_db():
    init_db()
    with get_db() as conn:
        for table in ("invoice_payments", "invoices", "task_resource_usage", "work_products",
                      "task_authorizations", "task_costs", "tasks"):
            conn.execute(f"DELETE FROM {table}")
        # This lifecycle suite exercises authorized work, so its mock treasury
        # must be internally consistent with the policy engine's reserve checks.
        conn.execute(
            """UPDATE treasury_allocations SET
               on_chain_reconciled_bu = 0,
               total_balance_bu = 500000000,
               virtual_seed_bu = 500000000,
               operating_reserve_bu = 100000000,
               operating_budget_bu = 400000000,
               committed_funds_bu = 0,
               profit_retained_bu = 0,
               updated_at = ?""",
            (time.time(),),
        )
        conn.commit()


def _submitted_task(price=50.0):
    req = WorkRequest(client_id="client_ad", objective="Auto delivery", requested_output="JSON",
                      agreed_price=price, agreed_asset="USDC")
    task_id = request_research(req)["task_id"]
    authorize_task(task_id, x_client_id="client_ad")
    ConwayAutomatonAgent().execute_authorized_task(task_id)
    submit_for_acceptance(task_id, x_client_id="client_ad")
    return task_id


def _row(sql, *args):
    with get_db() as conn:
        r = conn.execute(sql, args).fetchone()
        return dict(r) if r else None


def test_accept_delivers_and_invoices_at_the_stored_price():
    task_id = _submitted_task(price=50.0)
    res = accept_task(task_id, x_client_id="client_ad")

    assert res["acceptance_status"] == "ACCEPTED"
    assert res["delivery"]["status"] == "SUCCESS"
    assert res["delivery"]["delivery_status"] == "DELIVERED"
    wp = _row("SELECT delivery_status, agreed_price_usd, client_id FROM work_products WHERE task_id = ?", task_id)
    assert wp == {"delivery_status": "DELIVERED", "agreed_price_usd": 50.0, "client_id": "client_ad"}
    inv = _row("SELECT status, amount, expected_amount_base_units, customer_id FROM invoices WHERE task_id = ?", task_id)
    assert inv == {"status": "OPEN", "amount": 50.0, "expected_amount_base_units": 50_000_000,
                   "customer_id": "client_ad"}
    assert _row("SELECT client_fee_usd FROM tasks WHERE id = ?", task_id)["client_fee_usd"] == 50.0


def test_accept_does_not_touch_treasury_or_revenue():
    task_id = _submitted_task()
    before = _row("SELECT * FROM treasury_allocations")
    accept_task(task_id, x_client_id="client_ad")
    assert _row("SELECT * FROM treasury_allocations") == before
    assert _row("SELECT status FROM invoices WHERE task_id = ?", task_id)["status"] == "OPEN"


def test_manual_deliver_after_accept_is_idempotent_and_returns_the_invoice():
    task_id = _submitted_task()
    inv_id = accept_task(task_id, x_client_id="client_ad")["delivery"]["invoice_id"]
    res = deliver_task(task_id, x_client_id="client_ad")
    assert res["status"] == "ALREADY_DELIVERED"
    assert res["invoice_id"] == inv_id
    with get_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM invoices WHERE task_id = ?", (task_id,)).fetchone()[0] == 1


def test_failed_auto_delivery_keeps_acceptance_and_retries_on_next_accept():
    task_id = _submitted_task()
    with patch("economic_core.value_delivery.deliver_work_product", side_effect=RuntimeError("db busy")):
        res = accept_task(task_id, x_client_id="client_ad")
    assert res["acceptance_status"] == "ACCEPTED"
    assert res["delivery"] == {"status": "FAILED", "reason": "AUTO_DELIVERY_ERROR: RuntimeError"}
    assert _row("SELECT acceptance_status, delivery_status FROM work_products WHERE task_id = ?", task_id) == {
        "acceptance_status": "ACCEPTED", "delivery_status": "PENDING"}
    assert _row("SELECT invoice_id FROM invoices WHERE task_id = ?", task_id) is None

    again = accept_task(task_id, x_client_id="client_ad")
    assert again["already_accepted"] is True
    assert again["delivery"]["delivery_status"] == "DELIVERED"
    assert _row("SELECT status FROM invoices WHERE task_id = ?", task_id)["status"] == "OPEN"


def test_rejected_work_is_never_delivered():
    task_id = _submitted_task()
    reject_task(task_id, x_client_id="client_ad")
    with pytest.raises(HTTPException):
        accept_task(task_id, x_client_id="client_ad")
    assert _row("SELECT invoice_id FROM invoices WHERE task_id = ?", task_id) is None


def test_other_client_cannot_trigger_delivery():
    task_id = _submitted_task()
    with pytest.raises(HTTPException):
        accept_task(task_id, x_client_id="intruder")
    assert _row("SELECT acceptance_status FROM work_products WHERE task_id = ?", task_id)["acceptance_status"] \
        == "AWAITING_CLIENT_ACCEPTANCE"
    assert _row("SELECT invoice_id FROM invoices WHERE task_id = ?", task_id) is None


# --- /execute hands the finished work to the client automatically ---------

def _executed_via_route(price=50.0):
    from api.routes_catalog import execute_task
    req = WorkRequest(client_id="client_ad", objective="Auto submit", requested_output="JSON",
                      agreed_price=price, agreed_asset="USDC")
    task_id = request_research(req)["task_id"]
    authorize_task(task_id, x_client_id="client_ad")
    return task_id, execute_task(task_id, x_client_id="client_ad", _auth=None)


def test_execute_submits_for_acceptance_without_invoicing():
    task_id, res = _executed_via_route()
    assert res["acceptance"]["acceptance_status"] == "AWAITING_CLIENT_ACCEPTANCE"
    wp = _row("SELECT acceptance_status, delivery_status, acceptance_expires_at FROM work_products "
              "WHERE task_id = ?", task_id)
    assert wp["acceptance_status"] == "AWAITING_CLIENT_ACCEPTANCE"
    assert wp["delivery_status"] == "PENDING"
    assert wp["acceptance_expires_at"] is not None
    assert _row("SELECT invoice_id FROM invoices WHERE task_id = ?", task_id) is None


def test_full_flow_execute_then_accept_invoices_once():
    task_id, _ = _executed_via_route(price=25.0)
    res = accept_task(task_id, x_client_id="client_ad")
    assert res["delivery"]["delivery_status"] == "DELIVERED"
    inv = _row("SELECT status, amount FROM invoices WHERE task_id = ?", task_id)
    assert inv == {"status": "OPEN", "amount": 25.0}


def test_manual_submit_after_auto_submit_still_works():
    task_id, _ = _executed_via_route()
    again = submit_for_acceptance(task_id, x_client_id="client_ad")
    assert again["acceptance_status"] == "AWAITING_CLIENT_ACCEPTANCE"


def test_failed_auto_submit_keeps_execution_result():
    from api import routes_catalog

    def _boom(*_a, **_k):
        raise HTTPException(status_code=400, detail="nope")

    with patch.object(routes_catalog, "submit_for_acceptance", side_effect=_boom):
        task_id, res = _executed_via_route()
    assert res["status"] == "COMPLETED" and res["work_product_id"]
    assert res["acceptance"] == {"status": "FAILED", "reason": "nope"}
    assert _row("SELECT acceptance_status FROM work_products WHERE task_id = ?", task_id)["acceptance_status"] \
        == "PENDING"
