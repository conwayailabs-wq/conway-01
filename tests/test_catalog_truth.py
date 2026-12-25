import pytest
import time
from fastapi.testclient import TestClient
from main import app
from database import get_db, init_db

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_db():
    init_db()
    with get_db() as conn:
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM task_steps")
        conn.execute("DELETE FROM work_products")
        conn.execute("DELETE FROM invoices")
        conn.execute("DELETE FROM invoice_payments")
        conn.execute("DELETE FROM treasury_allocations")
        conn.execute(
            """
            INSERT INTO treasury_allocations (
                id, total_balance_bu, virtual_seed_bu, on_chain_reconciled_bu,
                unallocated_onchain_funds_bu, operating_reserve_bu, profit_retained_bu,
                operating_budget_bu, committed_funds_bu, updated_at
            )
            VALUES ('default_treasury', 500000000, 500000000, 0, 0, 0, 0, 500000000, 0, ?)
            """, (time.time(),)
        )
        conn.commit()
    yield


def _register_client():
    response = client.post("/api/catalog/clients/register", json={})
    assert response.status_code == 200, response.text
    credentials = response.json()
    assert credentials["client_id"] and credentials["client_token"]
    headers = {
        "X-Client-ID": credentials["client_id"],
        "X-Client-Token": credentials["client_token"],
    }
    return credentials, headers


def _get_treasury():
    with get_db() as conn:
        return dict(conn.execute(
            "SELECT * FROM treasury_allocations WHERE id = 'default_treasury'"
        ).fetchone())


def test_A_catalog_contains_real_capabilities():
    res = client.get("/api/catalog")
    assert res.status_code == 200
    data = res.json()
    assert "capabilities" in data
    caps = data["capabilities"]
    assert len(caps) > 0
    assert caps[0]["capability_id"] == "research"
    assert caps[0]["pricing_status"] == "CONFIGURABLE"


def test_B_no_fabricated_price():
    res = client.get("/api/catalog")
    caps = res.json()["capabilities"]
    for cap in caps:
        assert "price" not in cap or cap["price"] is None
        assert cap["pricing_status"] == "CONFIGURABLE"


def test_C_only_usdc_and_sol_accepted():
    credentials, headers = _register_client()
    client_id = credentials["client_id"]
    res = client.post("/api/catalog/research/request", headers=headers, json={
        "client_id": client_id,
        "objective": "Test",
        "requested_output": "JSON",
        "agreed_price": 50,
        "agreed_asset": "USDC"
    })
    assert res.status_code == 200, res.text

    res2 = client.post("/api/catalog/research/request", headers=headers, json={
        "client_id": client_id,
        "objective": "Test",
        "requested_output": "JSON",
        "agreed_price": 1,
        "agreed_asset": "SOL"
    })
    assert res2.status_code == 200, res2.text


def test_D_other_assets_rejected():
    credentials, headers = _register_client()
    res = client.post("/api/catalog/research/request", headers=headers, json={
        "client_id": credentials["client_id"],
        "objective": "Test",
        "requested_output": "JSON",
        "agreed_price": 50,
        "agreed_asset": "ETH"
    })
    assert res.status_code == 400


def test_E_missing_price_rejected():
    credentials, headers = _register_client()
    res = client.post("/api/catalog/research/request", headers=headers, json={
        "client_id": credentials["client_id"],
        "objective": "Test",
        "requested_output": "JSON",
        "agreed_price": 0,
        "agreed_asset": "USDC"
    })
    assert res.status_code == 400


def test_F_G_H_request_creates_task_not_revenue_nor_treasury_mutation():
    initial_treasury = _get_treasury()
    credentials, headers = _register_client()

    res = client.post("/api/catalog/research/request", headers=headers, json={
        "client_id": credentials["client_id"],
        "objective": "Big task",
        "requested_output": "JSON",
        "agreed_price": 1000,
        "agreed_asset": "USDC"
    })
    assert res.status_code == 200, res.text
    task_id = res.json()["task_id"]

    final_treasury = _get_treasury()
    assert initial_treasury == final_treasury, "Treasury was mutated!"

    with get_db() as conn:
        task = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
        assert task["status"] == "PENDING"
        assert conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0] == 0


def test_I_J_K_L_M_N_O_catalog_economic_invariants():
    sol_credentials, sol_headers = _register_client()
    res = client.post("/api/catalog/research/request", headers=sol_headers, json={
        "client_id": sol_credentials["client_id"],
        "objective": "Sol task",
        "requested_output": "JSON",
        "agreed_price": 2.5,
        "agreed_asset": "SOL"
    })
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["valuation_status"] == "UNMEASURED"
    assert data["agreed_amount_base_units"] == 2500000000

    usdc_credentials, usdc_headers = _register_client()
    res2 = client.post("/api/catalog/research/request", headers=usdc_headers, json={
        "client_id": usdc_credentials["client_id"],
        "objective": "USDC task",
        "requested_output": "JSON",
        "agreed_price": 10.123456,
        "agreed_asset": "USDC"
    })
    assert res2.status_code == 200, res2.text
    data2 = res2.json()
    assert data2["agreed_amount_base_units"] == 10123456


def test_security_zero_capabilities():
    res = client.get("/api/catalog")
    sec = res.json()["capabilities"][0]["security_status"]
    assert sec["broadcast"] == "BLOCKED"
    assert sec["signing"] == "BLOCKED"
    assert sec["autonomous_spending"] == "BLOCKED"
    assert sec["mainnet"] == "BLOCKED"
