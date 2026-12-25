"""Credential-backed catalog client identity tests.

All requests use a temporary SQLite database, synthetic tokens and the TestClient.
No network, signer, wallet or production credential is involved.
"""
from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient

import database
from config import config
from main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "catalog_client_auth.db"))
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", True)
    monkeypatch.setattr(config, "OPERATOR_TOKEN", "synthetic-operator-token")
    database.init_db()
    return TestClient(app)


def _register(client):
    response = client.post("/api/catalog/clients/register", json={})
    assert response.status_code == 200, response.text
    assert response.headers.get("Cache-Control") == "no-store"
    credentials = response.json()
    assert credentials["client_id"]
    assert credentials["client_token"]
    return credentials


def _headers(credentials):
    return {
        "X-Client-ID": credentials["client_id"],
        "X-Client-Token": credentials["client_token"],
    }


def _work_request(client_id):
    return {
        "client_id": client_id,
        "objective": "Credential auth test",
        "requested_output": "JSON",
        "agreed_price": 10.0,
        "agreed_asset": "USDC",
    }


def test_registration_persists_only_token_digest(client):
    credentials = _register(client)
    with database.get_db() as conn:
        row = conn.execute(
            "SELECT client_id, token_hash, revoked_at FROM catalog_client_credentials WHERE client_id = ?",
            (credentials["client_id"],),
        ).fetchone()

    assert row is not None
    assert row["token_hash"] == hashlib.sha256(
        credentials["client_token"].encode("utf-8")
    ).hexdigest()
    assert row["token_hash"] != credentials["client_token"]
    assert row["revoked_at"] is None


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Client-ID": "invented-client"},
        {"X-Client-ID": "invented-client", "X-Client-Token": "wrong-token"},
    ],
)
def test_catalog_request_requires_valid_client_credentials(client, headers):
    response = client.post(
        "/api/catalog/research/request",
        headers=headers,
        json=_work_request("invented-client"),
    )
    assert response.status_code == 401


def test_request_client_id_must_match_authenticated_identity(client):
    credentials = _register(client)
    response = client.post(
        "/api/catalog/research/request",
        headers=_headers(credentials),
        json=_work_request("someone-else"),
    )
    assert response.status_code == 403


def test_client_can_read_only_its_own_task(client):
    owner = _register(client)
    other = _register(client)
    created = client.post(
        "/api/catalog/research/request",
        headers=_headers(owner),
        json=_work_request(owner["client_id"]),
    )
    assert created.status_code == 200, created.text
    task_id = created.json()["task_id"]

    own = client.get(
        f"/api/catalog/tasks/{task_id}",
        headers=_headers(owner),
    )
    assert own.status_code == 200, own.text

    foreign = client.get(
        f"/api/catalog/tasks/{task_id}",
        headers=_headers(other),
    )
    assert foreign.status_code == 403


def test_client_token_cannot_replace_operator_authorization(client):
    credentials = _register(client)
    created = client.post(
        "/api/catalog/research/request",
        headers=_headers(credentials),
        json=_work_request(credentials["client_id"]),
    )
    assert created.status_code == 200, created.text
    task_id = created.json()["task_id"]

    response = client.post(
        f"/api/catalog/tasks/{task_id}/authorize",
        headers=_headers(credentials),
    )
    assert response.status_code == 401
    with database.get_db() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM task_authorizations WHERE task_id = ?",
            (task_id,),
        ).fetchone()[0]
    assert count == 0


def test_operator_can_rotate_credentials_but_old_token_stops_working(client):
    credentials = _register(client)
    rotated = client.post(
        f"/api/catalog/clients/{credentials['client_id']}/credentials",
        headers={"X-Operator-Token": "synthetic-operator-token"},
    )
    assert rotated.status_code == 200, rotated.text
    assert rotated.headers.get("Cache-Control") == "no-store"
    replacement = rotated.json()
    assert replacement["client_id"] == credentials["client_id"]
    assert replacement["client_token"] != credentials["client_token"]

    old_request = client.post(
        "/api/catalog/research/request",
        headers=_headers(credentials),
        json=_work_request(credentials["client_id"]),
    )
    assert old_request.status_code == 401

    new_request = client.post(
        "/api/catalog/research/request",
        headers=_headers(replacement),
        json=_work_request(replacement["client_id"]),
    )
    assert new_request.status_code == 200, new_request.text

def test_rotation_fails_closed_when_operator_auth_is_disabled(client, monkeypatch):
    credentials = _register(client)
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", False)

    response = client.post(
        f"/api/catalog/clients/{credentials['client_id']}/credentials",
        headers={"X-Operator-Token": "synthetic-operator-token"},
    )
    assert response.status_code == 503

    # Failed rotation must leave the current credential intact.
    still_valid = client.post(
        "/api/catalog/research/request",
        headers=_headers(credentials),
        json=_work_request(credentials["client_id"]),
    )
    assert still_valid.status_code == 200, still_valid.text

@pytest.mark.parametrize("action", ["authorize", "execute"])
def test_privileged_catalog_action_fails_closed_when_operator_auth_disabled(
    client, monkeypatch, action
):
    credentials = _register(client)
    created = client.post(
        "/api/catalog/research/request",
        headers=_headers(credentials),
        json=_work_request(credentials["client_id"]),
    )
    assert created.status_code == 200, created.text
    task_id = created.json()["task_id"]

    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", False)
    response = client.post(
        f"/api/catalog/tasks/{task_id}/{action}",
        headers={
            **_headers(credentials),
            "X-Operator-Token": "synthetic-operator-token",
        },
    )
    assert response.status_code == 503

    with database.get_db() as conn:
        auth_count = conn.execute(
            "SELECT COUNT(*) FROM task_authorizations WHERE task_id = ?", (task_id,)
        ).fetchone()[0]
        task = conn.execute(
            "SELECT status FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        product_count = conn.execute(
            "SELECT COUNT(*) FROM work_products WHERE task_id = ?", (task_id,)
        ).fetchone()[0]
    assert auth_count == 0
    assert task["status"] == "PENDING"
    assert product_count == 0

