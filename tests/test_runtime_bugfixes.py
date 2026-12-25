"""Regression tests for live-detected runtime bugs:
1. HEAD /api/x402/openapi.json and HEAD /openapi.json return 200 (not 405).
2. /api/health fails open fast without stalling when SQLite is locked.
3. DurableScheduler._run_with_db_retry retries transient 'database is locked' errors.
"""

import sqlite3
from unittest.mock import patch

from fastapi.testclient import TestClient

from agent_core.durable_scheduler import DurableSchedulerWorker
from main import app


def test_openapi_head_returns_200():
    client = TestClient(app)
    with patch("payment_service.x402_exact.public_url", return_value="https://conwayagent.net"), patch(
        "payment_service.x402_exact.facilitator_url", return_value="https://facilitator.payai.network"
    ), patch("payment_service.x402_exact.fee_payer", return_value="6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"):
        r1 = client.head("/api/x402/openapi.json")
        r2 = client.head("/openapi.json")
    assert r1.status_code == 200
    assert r2.status_code == 200


def test_api_health_fails_open_on_sqlite_lock():
    client = TestClient(app)
    with patch("api.routes_status.get_agent_state", return_value={"status": "RUNNING"}), patch(
        "agent_core.scheduler_liveness.read_liveness_ping", return_value={"state": "FRESH"}
    ), patch("sqlite3.connect", side_effect=sqlite3.OperationalError("database is locked")):
        r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert data["autonomy_health"]["state"] == "UNKNOWN"


def test_durable_scheduler_retries_transient_db_lock():
    sched = DurableSchedulerWorker()
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise sqlite3.OperationalError("database is locked")
        return "ok"

    with patch("agent_core.durable_scheduler.time.sleep"):
        assert sched._run_with_db_retry(flaky) == "ok"
    assert calls["n"] == 3
