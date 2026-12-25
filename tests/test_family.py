"""tests/test_family.py - Phase FAM-1 child-agent lifecycle (accounting-only).

Fail-closed family: spawn gates (enabled flag, tier, caps), restricted child
permissions, revenue split (fee -> parent -> child), parent kill-switch.
"""
import pytest

import agent_core.family as family
from agent_core.family import (
    child_report_revenue,
    family_status,
    parent_kill_child,
    spawn_child,
)
import agents_store
from agents_store import get_agent
import database
from config import config

PARENT = "conway-01"


@pytest.fixture(autouse=True)
def _iso(monkeypatch, tmp_path):
    db = str(tmp_path / "family_test.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db)
    database._DB_PATH = db  # pylint: disable=protected-access
    database.init_db()
    # Mock finance backend: children only ever get mock wallets.
    monkeypatch.setattr(agents_store, "get_finance_adapter", lambda: _FakeAdapter())
    monkeypatch.setattr(config, "FAMILY_ENABLED", True)
    monkeypatch.setattr(config, "FAMILY_MAX_CHILDREN", 2)
    monkeypatch.setattr(config, "FAMILY_CHILD_MAX_BUDGET_USD", 0.50)
    monkeypatch.setattr(config, "FAMILY_MAX_PROFIT_SHARE_PCT", 50.0)
    monkeypatch.setattr(config, "PLATFORM_FEE_RATIO", 0.10)
    yield


class _FakeAdapter:
    is_real_money = False
    kind = type("K", (), {"value": "mock"})()

    def make_mock_wallet_address(self, agent_id, name):
        return f"MOCKWK{abs(hash(agent_id)) % 10**30:030d}"


def _tier_normal(monkeypatch):
    monkeypatch.setattr(
        "agent_core.family.get_survival_state", lambda: {"tier": "NORMAL"}
    )


def _tier_low(monkeypatch):
    monkeypatch.setattr(
        "agent_core.family.get_survival_state", lambda: {"tier": "LOW_COMPUTE"}
    )


def test_disabled_by_default(monkeypatch):
    monkeypatch.setattr(config, "FAMILY_ENABLED", False)
    _tier_normal(monkeypatch)
    res = spawn_child(PARENT, "worker-1", 0.10, 30.0)
    assert not res["ok"]
    assert "disabled" in res["reason"]


def test_spawn_gates(monkeypatch):
    _tier_normal(monkeypatch)
    # budget too big
    assert not spawn_child(PARENT, "w", 5.0, 30.0)["ok"]
    # share too big
    assert not spawn_child(PARENT, "w", 0.10, 80.0)["ok"]
    # zero budget
    assert not spawn_child(PARENT, "w", 0.0, 30.0)["ok"]


def test_spawn_blocked_when_tier_low(monkeypatch):
    _tier_low(monkeypatch)
    res = spawn_child(PARENT, "worker-1", 0.10, 30.0)
    assert not res["ok"]
    assert "tier" in res["reason"]


def test_spawn_ok_and_permissions_restricted(monkeypatch):
    _tier_normal(monkeypatch)
    res = spawn_child(PARENT, "worker-1", 0.25, 40.0)
    assert res["ok"]
    child = get_agent(res["child_id"])
    perms = child["permissions"]
    assert perms["can_transfer"] is False
    assert perms["can_withdraw_profit"] is False
    assert perms["can_create_tasks"] is True
    assert child["budget_daily_usd"] == 0.25
    assert child["usdc_balance"] == 0.0
    st = family_status(PARENT)
    assert st["active_children"] == 1
    assert st["children"][0]["name"] == "worker-1"


def test_max_children_cap(monkeypatch):
    _tier_normal(monkeypatch)
    assert spawn_child(PARENT, "w1", 0.10, 30.0)["ok"]
    assert spawn_child(PARENT, "w2", 0.10, 30.0)["ok"]
    res = spawn_child(PARENT, "w3", 0.10, 30.0)
    assert not res["ok"]
    assert "max active children" in res["reason"]


def test_revenue_split_math(monkeypatch):
    _tier_normal(monkeypatch)
    res = spawn_child(PARENT, "worker-1", 0.50, 40.0)
    cid = res["child_id"]
    parent_before = get_agent(PARENT)["bucket_agent_profit"] or 0.0
    out = child_report_revenue(cid, gross_usd=1.00, cost_usd=0.20)
    assert out["ok"]
    s = out["split"]
    # profit 0.80 | fee 10% = 0.08 | net 0.72 | parent 40% = 0.288 | child 0.432
    assert s["profit"] == pytest.approx(0.80)
    assert s["platform_fee"] == pytest.approx(0.08)
    assert s["parent_share"] == pytest.approx(0.288)
    assert s["child_retained"] == pytest.approx(0.432)
    parent_after = get_agent(PARENT)["bucket_agent_profit"]
    assert parent_after - parent_before == pytest.approx(0.288)
    child = get_agent(cid)
    assert child["total_revenue"] == pytest.approx(1.00)
    assert child["bucket_agent_profit"] == pytest.approx(0.432)
    st = family_status(PARENT)
    assert st["children"][0]["repaid_usd"] == pytest.approx(0.288)


def test_killed_child_cannot_report(monkeypatch):
    _tier_normal(monkeypatch)
    cid = spawn_child(PARENT, "worker-1", 0.10, 30.0)["child_id"]
    assert parent_kill_child(PARENT, cid, "underperformance")["ok"]
    res = child_report_revenue(cid, 1.00)
    assert not res["ok"]
    assert "KILLED" in res["reason"]


def test_only_parent_can_kill(monkeypatch):
    _tier_normal(monkeypatch)
    cid = spawn_child(PARENT, "worker-1", 0.10, 30.0)["child_id"]
    res = parent_kill_child("some-other-agent", cid)
    assert not res["ok"]
    assert "only the parent" in res["reason"]


def test_kill_sets_state(monkeypatch):
    _tier_normal(monkeypatch)
    cid = spawn_child(PARENT, "worker-1", 0.10, 30.0)["child_id"]
    res = parent_kill_child(PARENT, cid, "test")
    assert res["ok"]
    child = get_agent(cid)
    assert child["is_killed"] == 1
    st = family_status(PARENT)
    assert st["active_children"] == 0
    assert st["children"][0]["status"] == "KILLED"


def test_real_money_backend_refused(monkeypatch):
    _tier_normal(monkeypatch)
    monkeypatch.setattr(
        agents_store, "get_finance_adapter", lambda: _RealAdapter()
    )
    res = spawn_child(PARENT, "worker-1", 0.10, 30.0)
    assert not res["ok"]
    assert "refused" in res["reason"]


class _RealAdapter:
    is_real_money = True

    def make_mock_wallet_address(self, agent_id, name):  # pragma: no cover
        raise RuntimeError("should never be called")
