"""Phase 25 — Cognition & Memory Foundation tests (fail-closed, Solana-safe)."""
from __future__ import annotations

import time
from unittest.mock import patch

import pytest

from database import init_db, get_db
from agent_core.memory import (
    MemoryTier,
    store,
    retrieve,
    search,
    forget,
    promote,
    record_outcome,
    cleanup_expired,
)
from agent_core.context import AgentContext, TaskContext, AgentIdentity
from agent_core.context_manager import ContextManager
from agent_core.inference_router import InferenceRouter
from agent_core.autonomous_runner import AutonomousRunner


@pytest.fixture(autouse=True)
def setup_db():
    init_db()
    with get_db() as conn:
        conn.execute("DELETE FROM agent_memory_v3")
        conn.commit()
    yield


def test_memory_tiers():
    # 1. Store
    mem_id = store(
        "conway-test", MemoryTier.WORKING, "test working memory", ttl_seconds=3600
    )
    assert mem_id.startswith("mem_")

    # 2. Retrieve
    mem = retrieve(mem_id)
    assert mem is not None
    assert mem["content"] == "test working memory"
    assert mem["tier"] == "WORKING"

    # 3. Promote
    promoted = promote(mem_id, MemoryTier.EPISODIC)
    assert promoted is True

    mem2 = retrieve(mem_id)
    assert mem2["tier"] == "EPISODIC"

    # 4. Search
    results = search("conway-test", MemoryTier.EPISODIC)
    assert len(results) == 1

    # 5. Forget
    forgotten = forget(mem_id)
    assert forgotten is True
    assert retrieve(mem_id) is None


def test_working_memory_ttl_cleanup(monkeypatch):
    import agent_core.memory as _mem
    now = 1_700_000_000.0
    monkeypatch.setattr(_mem.time, "time", lambda: now)
    mem_id = store("conway-test", MemoryTier.WORKING, "ephemeral", ttl_seconds=1.0)
    monkeypatch.setattr(_mem.time, "time", lambda: now + 10.0)

    # retrieve() must purge and report miss
    assert retrieve(mem_id) is None

    # search() must not return expired rows
    monkeypatch.setattr(_mem.time, "time", lambda: now)
    store("conway-test", MemoryTier.WORKING, "also ephemeral", ttl_seconds=1.0)
    monkeypatch.setattr(_mem.time, "time", lambda: now + 10.0)
    assert search("conway-test", MemoryTier.WORKING) == []

    # explicit cleanup removes the residue rows
    monkeypatch.setattr(_mem.time, "time", lambda: now)
    store("conway-test", MemoryTier.WORKING, "residue", ttl_seconds=1.0)
    monkeypatch.setattr(_mem.time, "time", lambda: now + 10.0)
    deleted = cleanup_expired("conway-test")
    assert deleted >= 1

    # live rows are untouched by cleanup
    live_id = store("conway-test", MemoryTier.WORKING, "live", ttl_seconds=3600)
    cleanup_expired("conway-test")
    assert retrieve(live_id) is not None


def test_procedural_learning():
    # Record success
    pid1 = record_outcome(
        "conway-test", "task-1", "audit", ["toolA", "toolB"], True, 0.05
    )
    # Record failure
    pid2 = record_outcome(
        "conway-test", "task-2", "audit", ["toolA", "toolB"], False, 0.05
    )

    assert pid1
    assert pid1 == pid2  # Should update the same procedure

    proc = retrieve(pid1)
    meta = proc["metadata"]
    assert meta["success_count"] == 1
    assert meta["failure_count"] == 1
    assert meta["task_type"] == "audit"


def test_context_manager():
    # Seed memories
    store("conway-test", MemoryTier.WORKING, "User asked for balance")
    store("conway-test", MemoryTier.SEMANTIC, "Solana uses Ed25519")
    store("conway-test", MemoryTier.EPISODIC, "Completed audit last cycle")
    record_outcome(
        "conway-test", "task-x", "audit_balances", ["audit_wallet"], True, 0.0
    )

    ctx = AgentContext(
        identity=AgentIdentity(agent_id="conway-test"),
        task=TaskContext(description="Type: audit_balances"),
    )

    manager = ContextManager("conway-test")
    ctx = manager.assemble_context(ctx)

    assert len(ctx.memory) == 1
    content = ctx.memory[0].content
    assert "[PROCEDURAL MEMORY - Learned approaches for this task]" in content
    assert "[SEMANTIC MEMORY - Known facts]" in content
    assert "[EPISODIC MEMORY - Past events]" in content
    assert "[WORKING MEMORY - Recent events]" in content
    assert "Solana uses Ed25519" in content
    assert "Completed audit last cycle" in content


def test_context_manager_fail_closed_on_search_error():
    ctx = AgentContext(
        identity=AgentIdentity(agent_id="conway-test"),
        task=TaskContext(description="Type: audit"),
    )
    with patch(
        "agent_core.context_manager.search", side_effect=RuntimeError("db down")
    ):
        manager = ContextManager("conway-test")
        out = manager.assemble_context(ctx)
    assert out.memory == []


def test_inference_router_fallback():
    router = InferenceRouter("fake_fail")  # unknown provider -> no primary adapter
    ctx = AgentContext()
    decision = router.decide(ctx, {}, 0)
    assert decision.action is not None
    assert decision.llm_metadata["provider"] == "mock_fallback"


def test_inference_router_defaults_to_mock_without_api_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    router = InferenceRouter("openai")
    assert router.primary_adapter is None
    decision = router.decide(AgentContext(), {}, 0)
    assert decision.llm_metadata["provider"] == "mock_fallback"


def test_agent_core_no_wallet_access():
    from agent_core.core import AgentCore

    core = AgentCore()
    assert core.has_wallet_access() is False


def test_agent_core_finalize_records_procedural():
    from agent_core.context import (
        EconomicSnapshot,
        ReflectionResult,
        StepResult,
        StepStatus,
        SurvivalTier,
        TurnFinalStatus,
        TurnResult,
    )
    from agent_core.core import AgentCore

    core = AgentCore()
    ctx = AgentContext(
        identity=AgentIdentity(agent_id="conway-test"),
        economy=EconomicSnapshot(
            usdc_balance=1.0,
            survival_tier=SurvivalTier.NORMAL,
            cognitive_budget_usd=1.0,
        ),
        task=TaskContext(task_id="t-final", description="Type: balance_check"),
    )
    turn = TurnResult(
        task_id="t-final",
        agent_id="conway-test",
        steps_executed=1,
        steps=[
            StepResult(step=0, action="audit_balance", status=StepStatus.SUCCESS)
        ],
        total_cost_usd=0.01,
    )
    reflection = ReflectionResult(
        turn_id="turn_x",
        task_id="t-final",
        steps_executed=1,
        steps_succeeded=1,
        steps_failed=0,
        total_cost_usd=0.01,
        budget_consumed_pct=0.01,
        key_observations=[],
        learnings=[],
        suggested_next_action="noop",
        final_status=TurnFinalStatus.SUCCESS,
        terminated_early=False,
        termination_reason="",
        wall_time_ms=1.0,
    )

    report = core.finalize(ctx, turn, reflection, {}, [], time.time())
    assert report.final_status == TurnFinalStatus.SUCCESS

    procs = search("conway-test", MemoryTier.PROCEDURAL)
    matching = [p for p in procs if "balance_check" in (p.get("content") or "")]
    assert len(matching) == 1
    assert matching[0]["metadata"]["success_count"] == 1

    # Second identical finalize upserts in-place rather than bloating table with duplicate row
    ctx2 = AgentContext(
        identity=AgentIdentity(agent_id="conway-test"),
        economy=ctx.economy,
        task=TaskContext(task_id="t-final-2", description="Type: balance_check"),
    )
    turn2 = TurnResult(
        task_id="t-final-2",
        agent_id="conway-test",
        steps_executed=1,
        steps=[
            StepResult(step=0, action="audit_balance", status=StepStatus.SUCCESS)
        ],
        total_cost_usd=0.01,
    )
    core.finalize(ctx2, turn2, reflection, {}, [], time.time())
    procs_after = [p for p in search("conway-test", MemoryTier.PROCEDURAL) if "balance_check" in (p.get("content") or "")]
    assert len(procs_after) == 1
    assert procs_after[0]["metadata"]["success_count"] == 2
    assert procs_after[0]["metadata"]["occurrences"] == 2
    assert procs_after[0]["task_id"] == "t-final-2"


def test_autonomous_runner_with_phase25():
    """Runner executes a full cycle with Phase 25 wiring intact (order-independent)."""
    from agents_store import get_agent, DEFAULT_AGENT_ID

    agent_id = "conway-test"
    try:
        get_agent(agent_id)
    except KeyError:
        # Other suites may wipe the agents table; fall back to the seeded default.
        agent_id = DEFAULT_AGENT_ID

    runner = AutonomousRunner(agent_id=agent_id)
    res = runner.run_cycle()
    assert res.skipped is False or "DEAD" in res.skip_reason


def test_phase25_modules_never_touch_broadcast_or_signing():
    import inspect

    import agent_core.context_manager as cm
    import agent_core.inference_router as ir
    import agent_core.memory as mem

    forbidden = (
        "confirm_transfer",
        "sign_transaction",
        "send_transaction",
        "ALLOW_ONCHAIN_BROADCAST",
        "Keypair",
        "mainnet-beta",
    )
    for mod in (mem, ir, cm):
        src = inspect.getsource(mod)
        for token in forbidden:
            assert token not in src, (
                f"{mod.__name__} references forbidden token '{token}'"
            )

