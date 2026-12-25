"""
tests/test_agent_core.py
========================
Phase 13D acceptance tests for the Agent Core mock implementation.

ALL tests run against a temporary SQLite database (conftest.py).
Production conway_agent.db is NEVER touched.
Zero blockchain interactions.

Test matrix:
  TC-01  AgentCore initialises correctly.
  TC-02  observe() produces a valid context dict.
  TC-03  think() produces a structured AgentDecision.
  TC-04  act() executes a whitelisted tool (audit_balance).
  TC-05  Unknown tool is blocked — ToolBlockedError raised.
  TC-06  Max 5 steps is respected even if max_steps > 5.
  TC-07  SurvivalTier.DEAD halts the turn immediately.
  TC-08  Tool runtime error does not crash the process.
  TC-09  Cognitive cost is recorded in DB after a turn.
  TC-10  REALIZED_REVENUE history is untouched after a turn.
  TC-11  AgentCore has NO private key / wallet attribute.
  TC-12  No blockchain call occurs during a full turn.
  TC-13  No broadcast occurs during a full turn.
  TC-14  No Mainnet access occurs during a full turn.
"""
from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List

import pytest

# --- project imports (DB path already redirected by conftest.py) -----------
from database import get_db, init_db
from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from economy import init_economy_schema
from economic_core.cognitive_cost import (
    ensure_cognitive_cost_schema,
    get_total_cognitive_cost,
)
from agent_core.context import (
    AgentContext,
    AgentDecision,
    AgentIdentity,
    EconomicSnapshot,
    StepStatus,
    SurvivalTier,
    TaskContext,
    TurnResult,
)
from agent_core.core import AgentCore, MAX_STEPS_ABSOLUTE
from agent_core.tools import (
    ALLOWED_TOOLS,
    ToolBlockedError,
    execute_tool,
)
from agent_core.mock_decider import MockDecider


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------

def _fresh_db(starting_balance: float = 10.0) -> None:
    init_db()
    init_economy_schema()
    with get_db() as conn:
        cursor = conn.cursor()
        ensure_cognitive_cost_schema(cursor)
        cursor.execute("DELETE FROM cognitive_cost_ledger")
        cursor.execute("DELETE FROM economy_ledger")
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {
        "usdc_balance": starting_balance,
        "total_spent": 0.0,
        "bucket_operational": 0.0,
    })


def _unique_task() -> str:
    return f"task_{uuid.uuid4().hex[:8]}"


def _realized_revenue_count() -> int:
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) AS n FROM realized_revenues")
        return cursor.fetchone()["n"]


def _make_context(
    tier: SurvivalTier = SurvivalTier.NORMAL,
    budget: float = 0.01,
    max_steps: int = 3,
) -> AgentContext:
    return AgentContext(
        identity=AgentIdentity(agent_id=DEFAULT_AGENT_ID, name="Conway Test"),
        economy=EconomicSnapshot(
            usdc_balance=5.0,
            survival_tier=tier,
            cognitive_budget_usd=budget,
        ),
        task=TaskContext(task_id=_unique_task(), description="Test task"),
        max_steps=max_steps,
    )


# ---------------------------------------------------------------------------
# TC-01  AgentCore initialises correctly
# ---------------------------------------------------------------------------

def test_tc01_agent_core_initialises():
    _fresh_db()
    core = AgentCore()
    assert core is not None
    assert isinstance(core._decider, MockDecider)


# ---------------------------------------------------------------------------
# TC-02  observe() produces a valid context dict
# ---------------------------------------------------------------------------

def test_tc02_observe_produces_valid_dict():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context()
    obs = core.observe(ctx)

    assert "agent_id" in obs
    assert "task_id" in obs
    assert "survival_tier" in obs
    assert "usdc_balance" in obs
    assert "cognitive_budget_remaining_usd" in obs
    assert obs["survival_tier"] == SurvivalTier.NORMAL.value
    assert isinstance(obs["observed_at"], float)


# ---------------------------------------------------------------------------
# TC-03  think() produces a structured AgentDecision
# ---------------------------------------------------------------------------

def test_tc03_think_produces_decision():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context()
    decision = core.think(ctx, step_index=0)

    assert isinstance(decision, AgentDecision)
    assert decision.action in ALLOWED_TOOLS
    assert isinstance(decision.reason, str) and len(decision.reason) > 0
    assert decision.estimated_cost_usd >= 0


# ---------------------------------------------------------------------------
# TC-04  act() executes a whitelisted tool (audit_balance)
# ---------------------------------------------------------------------------

def test_tc04_act_executes_whitelisted_tool():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(budget=1.0)
    decision = AgentDecision(
        action="audit_balance",
        arguments={"agent_id": DEFAULT_AGENT_ID},
        reason="test",
        estimated_cost_usd=0.0001,
    )
    result = core.act(decision, ctx, step_index=0, turn_id="turn_test01")

    assert result.status == StepStatus.SUCCESS
    assert result.output is not None
    assert "usdc_balance" in result.output
    assert result.action == "audit_balance"


# ---------------------------------------------------------------------------
# TC-05  Unknown tool is blocked — returns TOOL_BLOCKED status
# ---------------------------------------------------------------------------

def test_tc05_unknown_tool_blocked():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(budget=1.0)
    decision = AgentDecision(
        action="shell",   # not in whitelist
        arguments={},
        reason="test",
    )
    result = core.act(decision, ctx, step_index=0, turn_id="turn_test05")

    assert result.status == StepStatus.TOOL_BLOCKED
    assert result.error is not None
    assert result.output is None

    # Also verify execute_tool raises directly
    with pytest.raises(ToolBlockedError):
        execute_tool("shell", {})


# ---------------------------------------------------------------------------
# TC-06  Max 5 steps is respected even if caller requests more
# ---------------------------------------------------------------------------

def test_tc06_max_steps_respected():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(budget=1.0, max_steps=100)  # caller wants 100
    result = core.run_turn(ctx)

    assert result.steps_executed <= MAX_STEPS_ABSOLUTE
    assert result.steps_executed <= 5


# ---------------------------------------------------------------------------
# TC-07  SurvivalTier.DEAD halts the turn immediately
# ---------------------------------------------------------------------------

def test_tc07_dead_tier_halts_turn():
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(tier=SurvivalTier.DEAD, budget=1.0, max_steps=5)
    result = core.run_turn(ctx)

    assert result.terminated_early is True
    assert "DEAD" in result.termination_reason
    # At most 1 step executed (the noop)
    assert result.steps_executed <= 1
    assert result.total_cost_usd == pytest.approx(0.0, abs=1e-9)


# ---------------------------------------------------------------------------
# TC-08  Tool runtime error does not crash the process
# ---------------------------------------------------------------------------

def test_tc08_tool_error_no_crash(monkeypatch):
    """Patch a tool to raise unexpectedly; the turn must still complete."""
    _fresh_db()
    core = AgentCore()
    ctx = _make_context(budget=1.0, max_steps=1)

    original_fn = ALLOWED_TOOLS["audit_balance"]
    ALLOWED_TOOLS["audit_balance"] = lambda _: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        result = core.run_turn(ctx)
    finally:
        ALLOWED_TOOLS["audit_balance"] = original_fn

    # The turn must complete without raising
    assert isinstance(result, TurnResult)
    # The step that errored must have TOOL_ERROR status
    errored = [s for s in result.steps if s.status == StepStatus.TOOL_ERROR]
    assert len(errored) >= 1


# ---------------------------------------------------------------------------
# TC-09  Cognitive cost is recorded in DB after a turn
# ---------------------------------------------------------------------------

def test_tc09_cognitive_cost_recorded():
    _fresh_db(starting_balance=5.0)
    core = AgentCore()
    ctx = _make_context(budget=0.01, max_steps=2)
    before = get_total_cognitive_cost(agent_id=DEFAULT_AGENT_ID)
    core.run_turn(ctx)
    after = get_total_cognitive_cost(agent_id=DEFAULT_AGENT_ID)

    assert after > before, "At least one cognitive cost entry must have been recorded."


# ---------------------------------------------------------------------------
# TC-10  REALIZED_REVENUE history is untouched after a turn
# ---------------------------------------------------------------------------

def test_tc10_realized_revenue_untouched():
    _fresh_db()
    before = _realized_revenue_count()
    core = AgentCore()
    ctx = _make_context(budget=0.01, max_steps=3)
    core.run_turn(ctx)
    after = _realized_revenue_count()

    assert after == before, "run_turn() must not alter realized_revenues table."


# ---------------------------------------------------------------------------
# TC-11  AgentCore has NO private key / wallet attribute
# ---------------------------------------------------------------------------

def test_tc11_no_private_key_access():
    core = AgentCore()
    assert core.has_wallet_access() is False

    forbidden_attrs = ("wallet", "signer", "private_key", "keypair", "broadcast")
    for attr in forbidden_attrs:
        assert not hasattr(core, attr), f"AgentCore must not have attribute '{attr}'"


# ---------------------------------------------------------------------------
# TC-12  No blockchain call occurs during a full turn
# ---------------------------------------------------------------------------

def test_tc12_no_blockchain_call(monkeypatch):
    calls: List[str] = []

    def _forbidden_rpc(*args, **kwargs):
        calls.append("RPC_CALL")
        raise AssertionError("Solana RPC called during AgentCore turn!")

    # Patch typical Solana client entry points
    monkeypatch.setattr("payment_service.listener", None, raising=False)
    try:
        import solana.rpc.api as _sol_api  # type: ignore
        monkeypatch.setattr(_sol_api, "Client", _forbidden_rpc, raising=False)
    except ImportError:
        pass  # solana not installed — fine, no calls possible anyway

    _fresh_db()
    core = AgentCore()
    ctx = _make_context(budget=0.01, max_steps=2)
    core.run_turn(ctx)

    assert calls == [], f"Unexpected blockchain calls: {calls}"


# ---------------------------------------------------------------------------
# TC-13  No broadcast occurs during a full turn
# ---------------------------------------------------------------------------

def test_tc13_no_broadcast(monkeypatch):
    broadcasts: List[str] = []

    def _forbidden_broadcast(*args, **kwargs):
        broadcasts.append("BROADCAST")
        raise AssertionError("Broadcast attempted during AgentCore turn!")

    monkeypatch.setattr("chain.broadcast.confirm_transfer", _forbidden_broadcast, raising=False)

    _fresh_db()
    core = AgentCore()
    ctx = _make_context(budget=0.01, max_steps=3)
    core.run_turn(ctx)

    assert broadcasts == [], f"Unexpected broadcasts: {broadcasts}"


# ---------------------------------------------------------------------------
# TC-14  No Mainnet access occurs (ALLOW_ONCHAIN_BROADCAST=false)
# ---------------------------------------------------------------------------

def test_tc14_no_mainnet_access(monkeypatch):
    import os
    assert os.environ.get("ALLOW_ONCHAIN_BROADCAST", "false").lower() == "false", (
        "ALLOW_ONCHAIN_BROADCAST must be 'false' during tests"
    )
    assert os.environ.get("NETWORK", "").lower() in ("solana-devnet", "devnet", ""), (
        f"Tests must run on devnet, got NETWORK={os.environ.get('NETWORK')}"
    )

    _fresh_db()
    core = AgentCore()
    ctx = _make_context(budget=0.01, max_steps=2)
    result = core.run_turn(ctx)

    # Verify no step tried mainnet actions
    for step in result.steps:
        assert step.action not in (
            "broadcast", "sign_transaction", "wallet_transfer", "SolanaUSDCTransferTool"
        ), f"Mainnet action attempted: {step.action}"
