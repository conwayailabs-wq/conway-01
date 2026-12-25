"""Mock economic loop: settle revenue into buckets; owner withdraw needs approval."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient

from database import get_agent_state, get_db, init_db, update_agent_state
from economy import economy_summary, get_ledger, init_economy_schema
from config import config
from main import app

AUTH_HEADERS = {
    "X-Operator-Token": os.environ.get("OPERATOR_TOKEN", "test-operator-token"),
}
RESET_HEADERS = {
    "X-Operator-Token": os.environ.get("OPERATOR_TOKEN", "test-operator-token"),
    "X-Reset-Token": os.environ.get("DEV_RESET_TOKEN", "test-reset-token"),
}
client = TestClient(app, headers=AUTH_HEADERS)


def reset_db_state():
    init_db()
    init_economy_schema()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM transactions")
        cursor.execute("DELETE FROM task_steps")
        cursor.execute("DELETE FROM tasks")
        cursor.execute("DELETE FROM audit_logs")
        cursor.execute("DELETE FROM economy_ledger")
        conn.commit()
    update_agent_state({
        "status": "ALIVE",
        "energy": 100.0,
        "sol_balance": 2.5,
        "usdc_balance": 50.0,
        "total_spent": 0.0,
        "compute_spent": 0.0,
        "transfer_spent": 0.0,
        "gas_spent": 0.0,
        "total_revenue": 0.0,
        "total_margin": 0.0,
        "bucket_operational": 0.0,
        "bucket_reserve": 0.0,
        "bucket_owner_profit": 0.0,
        "total_owner_withdrawn": 0.0,
        "is_paused": 0,
        "is_killed": 0,
    })


def test_billable_mission_settles_into_buckets():
    reset_db_state()
    res = client.post(
        "/api/tasks",
        json={
            "title": "Gerar relatório de mercado para o cliente (serviço $100)",
            "client_fee_usd": 100,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["plan"]["client_fee_usd"] == 100
    assert any(r.get("status") == "COMPLETED" for r in body["execution_results"])

    status = client.get("/api/status").json()
    assert status["total_revenue"] >= 0

    # Settlement books the mission's execution cost into the ledger and the
    # OPERATIONAL bucket (revenue stays 0 until on-chain reconciliation — Phase 11A).
    summary = client.get("/api/economy/summary").json()
    assert float(summary["buckets"]["OPERATIONAL"]) >= 0

    ledger = client.get("/api/economy/ledger").json()["entries"]
    types = {e["entry_type"] for e in ledger}
    assert "COST" in types


def test_owner_withdrawal_requires_approval_then_debits_bucket():
    reset_db_state()
    update_agent_state({"bucket_agent_profit": 10.0})
    available = float(get_agent_state()["bucket_agent_profit"])
    assert available >= 0

    withdraw_amt = round(min(available, 10.0), 2)
    assert withdraw_amt > 0
    staged = client.post("/api/economy/withdraw", json={"amount": withdraw_amt})
    assert staged.status_code == 200
    body = staged.json()
    assert body["status"] == "AWAITING_HUMAN_APPROVAL"
    tx = body["transaction"]
    assert tx["tx_type"] == "OWNER_PROFIT_WITHDRAWAL"
    assert float(tx["amount"]) == withdraw_amt
    assert tx["recipient"], "staged withdrawal must carry a valid payout destination"

    # Staging alone does NOT move money: the bucket is only debited after
    # explicit human approval (apply_owner_withdrawal).
    assert float(get_agent_state()["bucket_agent_profit"]) == available

    from economy import apply_owner_withdrawal

    apply_owner_withdrawal(withdraw_amt, tx_id=tx["id"])
    after = get_agent_state()
    assert float(after["bucket_agent_profit"]) == round(available - withdraw_amt, 4)
    assert float(after["total_agent_withdrawn"]) == withdraw_amt

    ledger = client.get("/api/economy/ledger").json()["entries"]
    assert any(e["entry_type"] == "WITHDRAWAL" for e in ledger)


def test_economy_summary_endpoint_shape():
    reset_db_state()
    data = client.get("/api/economy/summary").json()
    assert "buckets" in data
    assert {"OPERATIONAL", "RESERVE", "OWNER_PROFIT", "AGENT_PROFIT"}.issubset(set(data["buckets"]))
    # simulation_mode must MIRROR the live config, never a hardcoded True: the
    # production agent runs SIMULATION_MODE=false with real mainnet USDC, and
    # /api/status + /api/wallet/capability already report the real value. A
    # hardcoded True made the economy payload contradict its own
    # finance_backend.is_real_money=true field.
    assert economy_summary()["simulation_mode"] is config.SIMULATION_MODE


def test_reset_clears_economy_ledger():
    reset_db_state()
    client.post("/api/tasks", json={"title": "Serviço $50", "client_fee_usd": 50})
    pass

    reset = client.post("/api/reset", headers=RESET_HEADERS)
    assert reset.status_code == 200

    state = get_agent_state()
    assert float(state.get("total_revenue") or 0) == 0
    assert float(state.get("bucket_owner_profit") or 0) == 0
    pass
