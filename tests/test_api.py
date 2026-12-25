import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from main import app
from database import init_db, get_db, update_agent_state

AUTH_HEADERS = {
    "X-Operator-Token": os.environ.get("OPERATOR_TOKEN", "test-operator-token"),
    "X-Reset-Token": os.environ.get("DEV_RESET_TOKEN", "test-reset-token"),
}
client = TestClient(app, headers=AUTH_HEADERS)
anon_client = TestClient(app)


def reset_db_state():
    init_db()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM transactions")
        cursor.execute("DELETE FROM task_steps")
        cursor.execute("DELETE FROM tasks")
        cursor.execute("DELETE FROM audit_logs")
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
        "is_paused": 0,
        "is_killed": 0,
    })


def test_health_and_version_endpoints():
    reset_db_state()
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True
    assert health.json()["mode"] in ["mock-devnet-sim", "devnet-real"]
    assert health.json()["mainnet_blocked"] is True
    assert health.json()["broadcast_enabled"] is False
    assert health.json()["auth_required"] is True

    version = client.get("/api/version")
    assert version.status_code == 200
    body = version.json()
    assert body["solana_first"] is True
    assert "human_approval_queue" in body["capabilities"]


def test_api_full_mock_transfer_flow():
    reset_db_state()
    created = client.post("/api/tasks", json={"title": "Analisar mercado e enviar 2 USDC para o parceiro"})
    assert created.status_code == 200
    assert created.json()["execution_results"][-1]["status"] == "AWAITING_APPROVAL"

    txs = client.get("/api/transactions").json()
    assert txs["count_pending"] == 1
    tx = txs["pending_approvals"][0]
    assert tx["amount"] == 2.0

    approved = client.post("/api/approve-tx", json={"transaction_id": tx["id"]})
    assert approved.status_code == 200
    body = approved.json()
    assert body["transaction"]["status"] == "COMPLETED"
    assert body["resume"]["resumed"] is True

    status = client.get("/api/status").json()
    assert status["transfer_spent"] == 2.0
    assert status["compute_spent"] == 0.065
    assert status["total_spent"] == 2.0651

    tasks = client.get("/api/tasks").json()
    assert tasks[0]["status"] == "COMPLETED"
    assert all(step["status"] == "COMPLETED" for step in tasks[0]["steps"])


def test_reject_missing_transaction_returns_404():
    reset_db_state()
    res = client.post("/api/reject-tx", json={"transaction_id": "tx_missing"})
    assert res.status_code == 404


def test_reject_pending_transaction_marks_task_failed():
    reset_db_state()
    created = client.post("/api/tasks", json={"title": "Analisar mercado e enviar 1.5 USDC para o parceiro"})
    assert created.status_code == 200
    tx = client.get("/api/transactions").json()["pending_approvals"][0]
    assert tx["amount"] == 1.5

    rejected = client.post("/api/reject-tx", json={"transaction_id": tx["id"]})
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "REJECTED"

    tasks = client.get("/api/tasks").json()
    assert tasks[0]["status"] == "FAILED"
    financial = [s for s in tasks[0]["steps"] if s["tool_name"] == "SolanaUSDCTransferTool"][0]
    assert financial["status"] == "FAILED"

    status = client.get("/api/status").json()
    assert status["usdc_balance"] == 49.965
    assert status["transfer_spent"] == 0.0


def test_audit_verify_endpoint_and_demo_runner():
    reset_db_state()
    demo = client.post("/api/demo/run")
    assert demo.status_code == 200
    body = demo.json()
    assert body["status"] == "AWAITING_HUMAN_APPROVAL"
    assert len(body["pending_approvals"]) == 1
    assert body["pending_approvals"][0]["amount"] == 2.0

    audit = client.get("/api/audit/verify")
    assert audit.status_code == 200
    assert audit.json()["ok"] is True
    assert audit.json()["count"] > 0


def test_status_and_logs_never_leak_private_key():
    reset_db_state()
    status = str(client.get("/api/status").json()).lower()
    assert "private_key" not in status
    assert "solana_private" not in status
    logs = str(client.get("/api/logs").json()).lower()
    assert "private_key" not in logs
    assert "solana_private" not in logs


def test_pause_blocks_transaction_approval():
    reset_db_state()
    created = client.post("/api/tasks", json={"title": "Analisar mercado e enviar 1.5 USDC para o parceiro"})
    assert created.status_code == 200
    tx = client.get("/api/transactions").json()["pending_approvals"][0]
    assert client.post("/api/pause").status_code == 200
    approved = client.post("/api/approve-tx", json={"transaction_id": tx["id"]})
    assert approved.status_code == 400
    detail = str(approved.json().get("detail", "")).lower()
    assert "paused" in detail or "blocked" in detail


def test_audit_export_includes_verification_and_download_header():
    reset_db_state()
    demo = client.post("/api/demo/run")
    assert demo.status_code == 200
    exported = client.get("/api/audit/export")
    assert exported.status_code == 200
    body = exported.json()
    assert body["verification"]["ok"] is True
    assert body["count"] > 0
    assert "attachment" in exported.headers.get("content-disposition", "").lower()
    assert "private_key" not in str(body).lower()


def test_mutating_endpoints_require_operator_token():
    reset_db_state()
    denied = anon_client.post("/api/pause")
    assert denied.status_code == 401


def test_reset_without_reset_token_is_forbidden():
    reset_db_state()
    only_operator = TestClient(app, headers={"X-Operator-Token": AUTH_HEADERS["X-Operator-Token"]})
    denied = only_operator.post("/api/reset")
    assert denied.status_code == 403
