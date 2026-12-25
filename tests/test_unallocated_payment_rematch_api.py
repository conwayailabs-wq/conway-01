"""Operator auth for financial unallocated-payment rematching endpoint."""

import pytest
from fastapi.testclient import TestClient

import database
from config import config
from main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "rematch_api.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_path))
    monkeypatch.setattr(database, "_DB_FILE", str(db_path), raising=False)
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", True)
    monkeypatch.setattr(config, "OPERATOR_TOKEN", "synthetic-finance-operator-token")
    database.init_db()
    return TestClient(app)


def test_financial_rematch_requires_operator_token(client):
    response = client.post(
        "/api/economy/unallocated/sig_example/match",
        json={"invoice_id": "inv_example"},
    )
    assert response.status_code == 401


def test_financial_rematch_fails_closed_when_operator_auth_disabled(client, monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", False)
    response = client.post(
        "/api/economy/unallocated/sig_example/match",
        headers={"X-Operator-Token": "synthetic-finance-operator-token"},
        json={"invoice_id": "inv_example"},
    )
    assert response.status_code == 503


def test_financial_rematch_routes_only_through_guarded_matcher(client, monkeypatch):
    monkeypatch.setattr(
        "economic_core.value_delivery.match_unallocated_payment_to_invoice",
        lambda signature, invoice_id: {
            "status": "SUCCESS",
            "signature": signature,
            "invoice_id": invoice_id,
        },
    )
    response = client.post(
        "/api/economy/unallocated/sig_example/match",
        headers={"X-Operator-Token": "synthetic-finance-operator-token"},
        json={"invoice_id": "inv_example"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["signature"] == "sig_example"
    assert response.json()["invoice_id"] == "inv_example"
