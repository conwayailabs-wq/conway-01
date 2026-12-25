"""Route-level tests for uncovered API modules (batch 2):
- api/routes_business.py
- api/routes_product.py
- api/routes_replication.py
- api/routes_tasks.py
"""

import sqlite3
from contextlib import contextmanager

import pytest
from fastapi import HTTPException

from api import routes_business, routes_product, routes_replication, routes_tasks
from models import RemitChildRequest, SpawnChildRequest, TaskCreateRequest
from security.auth import require_operator as auth_require_operator


def _route_deps(router, path: str, method: str):
    for r in router.routes:
        if getattr(r, "path", None) == path and method in getattr(r, "methods", set()):
            return [d.call for d in r.dependant.dependencies]
    raise AssertionError(f"Route {method} {path} not found on router")


def test_routes_business_reads_and_mutations(monkeypatch):
    monkeypatch.setattr(routes_business, "evaluate_business_health", lambda aid: {"mode": "NORMAL", "agent_id": aid})
    monkeypatch.setattr(routes_business, "business_summary", lambda aid: {"agent_id": aid, "children": 0})
    monkeypatch.setattr(routes_business, "should_create_child", lambda pid: {"should_spawn": False})
    monkeypatch.setattr(
        routes_business,
        "should_prune_child",
        lambda cid: (_ for _ in ()).throw(ValueError("unknown child")) if cid == "missing" else {"prune": False},
    )
    monkeypatch.setattr(
        routes_business,
        "child_pays_parent",
        lambda cid, amount, note="": {"remitted": amount, "child_id": cid},
    )
    monkeypatch.setattr(routes_business, "optimize_costs", lambda aid: {"optimized": True, "agent_id": aid})

    assert routes_business.api_business_health()["mode"] == "NORMAL"
    assert routes_business.api_business_summary()["children"] == 0
    assert routes_business.api_should_spawn()["should_spawn"] is False

    with pytest.raises(HTTPException) as exc:
        routes_business.api_should_prune("missing")
    assert exc.value.status_code == 404

    assert routes_business.api_should_prune("c1")["prune"] is False
    assert routes_business.api_child_remit("c1", RemitChildRequest(amount=10.0), _auth=None)["remitted"] == 10.0
    assert routes_business.api_optimize_costs(_auth=None)["optimized"] is True

    assert auth_require_operator in _route_deps(routes_business.router, "/api/business/children/{child_id}/remit", "POST")


def test_routes_product_plans_and_positioning(monkeypatch):
    monkeypatch.setattr(
        routes_product,
        "product_catalog",
        lambda: {
            "value_proposition": "Autonomous Ops",
            "commercial_model": "B2B Pilot",
            "forbidden_paths": ["mainnet_custody"],
            "icp": "AI Teams",
            "plans": [{"name": "Pilot", "price_usd": 149}],
        },
    )
    assert routes_product.list_product_plans()["plans"][0]["name"] == "Pilot"
    pos = routes_product.product_positioning()
    assert pos["not_an_investment_product"] is True
    assert pos["mainnet_enabled"] is False
    assert pos["guaranteed_returns"] is False


def test_routes_replication_list_get_and_spawn(monkeypatch):
    monkeypatch.setattr(routes_replication, "list_children", lambda parent_id=None, only_active=True: [{"id": "c1"}])
    monkeypatch.setattr(routes_replication, "lineage_summary", lambda pid: {"active": 1})
    monkeypatch.setattr(routes_replication, "get_child", lambda cid: {"id": cid} if cid == "c1" else None)
    monkeypatch.setattr(routes_replication, "list_child_events", lambda cid, limit=20: [{"event": "SPAWN"}])
    monkeypatch.setattr(routes_replication, "spawn_child", lambda **kw: {"id": "c2", "name": kw["name"]})

    listed = routes_replication.api_list_children()
    assert listed["count"] == 1

    with pytest.raises(HTTPException) as exc:
        routes_replication.api_get_child("missing")
    assert exc.value.status_code == 404

    assert routes_replication.api_get_child("c1")["events"][0]["event"] == "SPAWN"

    spawned = routes_replication.api_spawn_child(
        SpawnChildRequest(name="worker-a", genesis_prompt="do research", parent_id="conway-01"),
        _auth=None,
    )
    assert spawned["status"] == "SPAWNED"
    assert auth_require_operator in _route_deps(routes_replication.router, "/api/replication/children", "POST")


def test_routes_tasks_create_paused_and_list(monkeypatch, tmp_path):
    db_file = tmp_path / "tasks.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT, status TEXT, created_at REAL)")
    conn.execute("CREATE TABLE task_steps (id TEXT PRIMARY KEY, task_id TEXT, step_order INTEGER, status TEXT)")
    conn.execute("INSERT INTO tasks VALUES ('t1', 'Check cashbox', 'COMPLETED', 100.0)")
    conn.execute("INSERT INTO task_steps VALUES ('s1', 't1', 1, 'DONE')")
    conn.commit()
    conn.close()

    @contextmanager
    def fake_get_db():
        c = sqlite3.connect(db_file)
        c.row_factory = sqlite3.Row
        try:
            yield c
        finally:
            c.close()

    monkeypatch.setattr(routes_tasks, "get_db", fake_get_db)
    monkeypatch.setattr(routes_tasks, "get_agent_state", lambda: {"is_paused": True, "status": "PAUSED"})

    with pytest.raises(HTTPException) as exc:
        routes_tasks.create_and_run_task(TaskCreateRequest(title="Run task"), _auth=None)
    assert exc.value.status_code == 400

    tasks = routes_tasks.list_tasks()
    assert len(tasks) == 1
    assert tasks[0]["steps"][0]["status"] == "DONE"
    assert auth_require_operator in _route_deps(routes_tasks.router, "/api/tasks", "POST")
