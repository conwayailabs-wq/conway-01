"""AS-H1 (audit 2026-10-13): /api/catalog/tasks/{id}/authorize and /execute
had no operator auth — X-Client-ID is caller-declared, not a credential — so
any network caller could reserve budget and make the agent run LLM + fetches.
Both must now require the operator token. Hermetic: temp DB, no lifespan."""
import pytest
from fastapi.testclient import TestClient

import database
from config import config

CLIENT = "client_h1"
_REGISTERED_CLIENT = {}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "h1_catalog.db"))
    monkeypatch.setattr(config, "REQUIRE_OPERATOR_AUTH", True)
    monkeypatch.setattr(config, "OPERATOR_TOKEN", "h1-operator-token")
    database.init_db()
    from main import app
    return TestClient(app)


def _pending_task(client):
    registered = client.post("/api/catalog/clients/register", json={})
    assert registered.status_code == 200, registered.text
    credentials = registered.json()
    _REGISTERED_CLIENT.clear()
    _REGISTERED_CLIENT.update(credentials)
    res = client.post("/api/catalog/research/request", headers={
        "X-Client-ID": credentials["client_id"],
        "X-Client-Token": credentials["client_token"],
    }, json={
        "client_id": credentials["client_id"],
        "objective": "h1 probe",
        "requested_output": "JSON",
        "agreed_price": 1.0,
        "agreed_asset": "USDC",
    })
    assert res.status_code == 200, res.text
    return res.json()["task_id"]


def _auth_rows(tid):
    with database.get_db() as c:
        return c.execute(
            "SELECT COUNT(*) FROM task_authorizations WHERE task_id = ?", (tid,)
        ).fetchone()[0]


@pytest.mark.parametrize("action", ["authorize", "execute"])
@pytest.mark.parametrize("token", [None, "wrong-token"])
def test_catalog_action_requires_operator(client, action, token):
    tid = _pending_task(client)
    headers = {"X-Client-ID": CLIENT}
    if token is not None:
        headers["X-Operator-Token"] = token
    res = client.post(f"/api/catalog/tasks/{tid}/{action}", headers=headers)
    assert res.status_code == 401
    assert _auth_rows(tid) == 0


def test_operator_can_still_authorize(client):
    tid = _pending_task(client)
    res = client.post(
        f"/api/catalog/tasks/{tid}/authorize",
        headers={
            "X-Client-ID": _REGISTERED_CLIENT["client_id"],
            "X-Operator-Token": "h1-operator-token",
        },
    )
    assert res.status_code != 401
    assert res.status_code != 403
