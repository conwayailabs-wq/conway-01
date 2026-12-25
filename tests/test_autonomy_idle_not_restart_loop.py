"""Regression: an autonomy loop that is idle-by-gate must not trigger watchdog restarts.

Observed in production (2026-11-27): last_cycle = {"idle": true, "reason":
"MAINNET GATE BLOCKED ..."} was older than the stale limit, /health reported
STALE, and scripts/watchdog.py restarted the HTTP server every ~3 minutes.
Each restart dropped :8000, so the public site returned Cloudflare HTML 502
pages and the storefront showed "Unexpected token '<'". A restart cannot open
a config gate, so idle-by-gate is reported as IDLE and treated as healthy.
"""
from __future__ import annotations

import json
import sqlite3
import time
from unittest.mock import patch

from scripts import watchdog


class _FakeResp:
    def __init__(self, status: int, body: bytes):
        self.status = status
        self._body = body

    def read(self, *_a):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_watchdog_treats_idle_autonomy_as_healthy(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "LOG_FILE", tmp_path / "watchdog.log")
    body = json.dumps({
        "ok": True,
        "scheduler_health": {"state": "NOT_STARTED", "expected_active": False},
        "autonomy_health": {
            "state": "IDLE",
            "idle_reason": "MAINNET GATE BLOCKED",
            "expected_active": True,
            "age_s": 7700.0,
        },
    }).encode()
    with patch.object(watchdog.urllib.request, "urlopen", return_value=_FakeResp(200, body)):
        assert watchdog.server_healthy() is True


def test_health_reports_idle_for_gated_autonomy_loop(tmp_path, monkeypatch):
    import database
    from api import routes_status

    db_file = tmp_path / "health_idle.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE autonomy_kv (key TEXT PRIMARY KEY, value TEXT)")
    old = time.time() - 7700.0
    conn.execute(
        "INSERT INTO autonomy_kv (key, value) VALUES ('last_cycle', ?)",
        (json.dumps({"idle": True, "reason": "MAINNET GATE BLOCKED — missing: x", "at": old}),),
    )
    conn.commit()
    conn.close()

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(database, "get_db_file", lambda: str(db_file))

    payload = routes_status.healthcheck()
    if hasattr(payload, "body"):
        payload = json.loads(payload.body)
    ah = payload["autonomy_health"]
    assert ah["state"] == "IDLE"
    assert "MAINNET GATE BLOCKED" in ah["idle_reason"]


def test_health_still_reports_stale_for_hung_active_loop(tmp_path, monkeypatch):
    import database
    from api import routes_status

    db_file = tmp_path / "health_stale.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE autonomy_kv (key TEXT PRIMARY KEY, value TEXT)")
    old = time.time() - 7700.0
    conn.execute(
        "INSERT INTO autonomy_kv (key, value) VALUES ('last_cycle', ?)",
        (json.dumps({"cycle": 10, "final_status": "SUCCESS", "at": old}),),
    )
    conn.commit()
    conn.close()

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(database, "get_db_file", lambda: str(db_file))

    payload = routes_status.healthcheck()
    if hasattr(payload, "body"):
        payload = json.loads(payload.body)
    assert payload["autonomy_health"]["state"] == "STALE"

