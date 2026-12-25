"""
Phase 37 — Survival Economy Skills tests.

Verifies the agent can EARN (invoices, earnings report) and ADAPT
(learn declarative skill recipes) — all LOCAL-DB-ONLY, no broadcast.
"""
import uuid

import pytest

from database import get_db, init_db
from agent_core.tools import ALLOWED_TOOLS, _ensure_registry
from agent_core.skills.registry import SkillRegistry, SkillBlockedError

# L-4 (2026-10): execute_tool now enforces the per-tool policy, which quarantines
# these HIGH-risk skills for cognition. These tests exercise the SKILL itself,
# so they run it on the executor below the policy boundary; the boundary is
# covered by tests/test_tool_policy_boundary_l4.py.
def execute_tool(name, args):
    return _ensure_registry().execute(name, args)


@pytest.fixture(autouse=True)
def _reset_db():
    init_db()
    with get_db() as conn:
        for table in ["invoices", "learned_skills", "invoice_payments",
                      "work_deliveries", "realized_revenues"]:
            try:
                conn.execute(f"DELETE FROM {table}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.commit()


def _unique(name: str) -> str:
    return f"{name}_{uuid.uuid4().hex[:6]}"


# ---------------------------------------------------------------------------
# Earning
# ---------------------------------------------------------------------------

def test_create_service_invoice_opens_invoice_with_payment_address():
    task = _unique("task")
    res = execute_tool("create_service_invoice", {"task_id": task, "amount": 1.5})
    assert res["status"] == "OPEN"
    assert res["amount_usd"] == 1.5
    assert res["payment_address"], "agent must expose a payment address"
    assert res["invoice_id"].startswith("inv_")


def test_create_service_invoice_is_idempotent():
    task = _unique("task")
    a = execute_tool("create_service_invoice", {"task_id": task, "amount": 2.0})
    b = execute_tool("create_service_invoice", {"task_id": task, "amount": 2.0})
    assert a["invoice_id"] == b["invoice_id"]


def test_check_earnings_reports_pending_after_invoice():
    execute_tool("create_service_invoice", {"task_id": _unique("task"), "amount": 3.0})
    rep = execute_tool("check_earnings", {})
    assert rep["pending_usd"] >= 3.0
    assert rep["open_invoices"] >= 1
    assert "usdc_balance" in rep and "runway" in rep


def test_list_skills_includes_earn_and_adaptation_tools():
    execute_tool("check_earnings", {})  # triggers registration
    res = execute_tool("list_skills", {})
    for expected in ("check_earnings", "create_service_invoice", "learn_skill"):
        assert expected in res["skills"]


# ---------------------------------------------------------------------------
# Adaptation (learn_skill) — declarative recipes, never code
# ---------------------------------------------------------------------------

def test_learn_skill_registers_executable_recipe():
    name = _unique("learned")
    res = execute_tool("learn_skill", {
        "name": name,
        "description": "balance check then note it",
        "recipe": [
            {"skill": "audit_balance", "args": {}},
            # L-4: every step passes the per-tool policy; memory_append is not
            # a whitelisted tool, so the second step uses record_observation.
            {"skill": "record_observation",
             "args": {"content": "balance audit done: $prev"}},
        ],
    })
    assert res["learned"] is True
    # The learned skill is now executable like any other
    out = execute_tool(name, {})
    assert out["learned_skill"] == name
    assert len(out["steps"]) == 2
    # persistence: times_used incremented
    with get_db() as conn:
        row = conn.execute(
            "SELECT times_used FROM learned_skills WHERE name = ?", (name,)
        ).fetchone()
    assert row["times_used"] == 1


def test_learn_skill_rejects_unknown_base_skill():
    name = _unique("bad")
    _expect_skill_value_error({
        "name": name,
        "recipe": [{"skill": "totally_unknown_skill", "args": {}}],
    })
    with get_db() as conn:
        row = conn.execute(
            "SELECT name FROM learned_skills WHERE name = ?", (name,)
        ).fetchone()
    assert row is None, "failed recipes must not be persisted"


def test_learn_skill_rejects_invalid_name():
    _expect_skill_value_error({
        "name": "Bad Name With Spaces",
        "recipe": [{"skill": "noop", "args": {}}],
    })


def test_learned_skills_survive_reload():
    name = _unique("durable")
    execute_tool("learn_skill", {
        "name": name,
        "recipe": [{"skill": "noop", "args": {}}],
    })
    # Simulate a fresh process: reload from DB
    from agent_core.skills.earn_skills import load_learned_skills
    assert load_learned_skills() >= 1
    registry = SkillRegistry()
    assert registry.get_skill(name) is not None


def test_learned_skill_cannot_shadow_existing_skill():
    res = execute_tool("learn_skill", {
        "name": "audit_balance",  # already registered
        "recipe": [{"skill": "noop", "args": {}}],
    })
    assert res["learned"] is False


# ---------------------------------------------------------------------------
# Policy integration — earning actions flow through the policy engine
# ---------------------------------------------------------------------------

def test_policy_allows_earning_tools_from_planner():
    from policy.action_policy import ActionPolicyEngine
    from agent_core.planner import ActionProposal
    engine = ActionPolicyEngine()
    proposal = ActionProposal(
        tool="create_service_invoice",
        arguments={"task_id": "t1", "amount": 1.0},
        action_id=f"act_{uuid.uuid4().hex[:8]}",
        expected_outcome="invoice opened",
        risk_level="low",
        origin="planner",
        financial_effect=False,
        network_effect=False,
    )
    decision = engine.evaluate(proposal)
    assert decision.decision == "ALLOW"


def _expect_skill_value_error(tool_args):
    # registry.execute wraps handler ValueError into RuntimeError
    with pytest.raises((ValueError, RuntimeError)) as exc_info:
        execute_tool("learn_skill", tool_args)
    msg = str(exc_info.value)
    assert "Skill name must match" in msg or "unknown skill" in msg



def test_earning_tools_are_whitelisted():
    for tool in ("check_earnings", "create_service_invoice",
                 "deliver_work", "list_skills", "learn_skill"):
        assert tool in ALLOWED_TOOLS
