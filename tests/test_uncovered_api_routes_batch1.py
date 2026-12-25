"""Route-level tests for uncovered API modules (batch 1):
- api/routes_audit_logs.py
- api/routes_admin_demo.py
- api/routes_community.py
- api/routes_ecosystem.py
- api/routes_credits.py
"""

import json
import sqlite3
from contextlib import contextmanager

import pytest
from fastapi import HTTPException

from api import (
    routes_admin_demo,
    routes_audit_logs,
    routes_community,
    routes_credits,
    routes_ecosystem,
)
from models import TopupCreditsRequest, WhitelistAddressRequest
from security.auth import require_operator as auth_require_operator
from security.roles import require_admin, require_operator as roles_require_operator


def _route_deps(router, path: str, method: str):
    for r in router.routes:
        if getattr(r, "path", None) == path and method in getattr(r, "methods", set()):
            return [d.call for d in r.dependant.dependencies]
    raise AssertionError(f"Route {method} {path} not found on router")


def test_routes_audit_logs_read_and_export(monkeypatch):
    monkeypatch.setattr(routes_audit_logs, "get_recent_logs", lambda limit=100: [{"id": 1, "action": "TEST"}])
    monkeypatch.setattr(routes_audit_logs, "verify_audit_chain", lambda: {"valid": True, "checked": 1})
    monkeypatch.setattr(
        routes_audit_logs,
        "export_audit_bundle",
        lambda rows: {"count": len(rows), "rows": rows},
    )

    assert routes_audit_logs.list_logs() == [{"id": 1, "action": "TEST"}]
    assert routes_audit_logs.verify_audit()["valid"] is True

    exp = routes_audit_logs.export_audit(_auth=None)
    assert exp.status_code == 200
    assert json.loads(exp.body.decode("utf-8"))["count"] == 1
    assert "attachment" in exp.headers.get("content-disposition", "")

    assert roles_require_operator in _route_deps(routes_audit_logs.router, "/api/audit/export", "GET")


def test_routes_community_stats(monkeypatch):
    monkeypatch.setattr(routes_community, "get_stats", lambda: {"holders": 42, "viewers": 7})
    res = routes_community.community_stats()
    assert res == {"ok": True, "stats": {"holders": 42, "viewers": 7}}


def test_routes_admin_demo_whitelist_and_demo_run(monkeypatch, tmp_path):
    db_file = tmp_path / "admin_demo.db"
    conn_init = sqlite3.connect(db_file)
    conn_init.execute("CREATE TABLE whitelisted_addresses (address TEXT PRIMARY KEY, label TEXT, added_at REAL)")
    conn_init.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, is_simulated INTEGER)")
    conn_init.execute("CREATE TABLE transactions (id TEXT PRIMARY KEY, status TEXT, is_simulated INTEGER)")
    conn_init.commit()
    conn_init.close()

    @contextmanager
    def fake_get_db():
        c = sqlite3.connect(db_file)
        c.row_factory = sqlite3.Row
        try:
            yield c
        finally:
            c.close()

    monkeypatch.setattr(routes_admin_demo, "get_db", fake_get_db)
    monkeypatch.setattr(routes_admin_demo, "reset_agent", lambda x_reset_token="": {"ok": True})
    monkeypatch.setattr(
        routes_admin_demo.conway_agent,
        "run_entire_task",
        lambda prompt, is_simulated=True: {"task_id": "task_1", "simulated": is_simulated},
    )
    monkeypatch.setattr(routes_admin_demo, "get_transactions", lambda limit=10: [])

    add_res = routes_admin_demo.add_whitelist(
        WhitelistAddressRequest(address="So11111111111111111111111111111111111111112", label="WSOL"),
        _auth=None,
    )
    assert add_res["status"] == "SUCCESS"

    wl = routes_admin_demo.get_whitelist()
    assert len(wl) == 1
    assert wl[0]["label"] == "WSOL"

    demo = routes_admin_demo.run_standard_demo(x_reset_token="", _auth=None)
    assert demo["simulated"] is True

    assert require_admin in _route_deps(routes_admin_demo.router, "/api/demo/run", "POST")
    assert roles_require_operator in _route_deps(routes_admin_demo.router, "/api/whitelist", "POST")


def test_routes_ecosystem_health_and_auth():
    assert auth_require_operator in _route_deps(routes_ecosystem.router, "/api/ecosystem/snapshot", "GET")
    assert auth_require_operator in _route_deps(routes_ecosystem.router, "/api/ecosystem/force", "GET")

    health = routes_ecosystem.get_ecosystem_health()
    assert health["source"] == "defillama"


def test_routes_credits_status_summary_and_validation(monkeypatch):
    monkeypatch.setattr(routes_credits, "check_resources", lambda aid: {"agent_id": aid, "credits_cents": 500})
    monkeypatch.setattr(routes_credits, "credits_summary", lambda aid: {"agent_id": aid, "tier": "normal"})

    def bad_topup(aid, amount):
        raise ValueError("invalid topup amount")

    monkeypatch.setattr(routes_credits, "topup_credits", bad_topup)

    assert routes_credits.api_credits_status()["credits_cents"] == 500
    assert routes_credits.api_credits_summary()["tier"] == "normal"

    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        TopupCreditsRequest(amount_usd=-5.0)

    with pytest.raises(HTTPException) as exc:
        routes_credits.api_credits_topup(TopupCreditsRequest(amount_usd=10.0), _auth=None)
    assert exc.value.status_code == 400
    assert "invalid topup" in exc.value.detail

    assert auth_require_operator in _route_deps(routes_credits.router, "/api/credits/topup", "POST")
