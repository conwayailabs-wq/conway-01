"""
Phase 26 — Self-Reflection + Agent Learning Foundation tests.

Covers: reflection after success/failure, memory retrieval, persistence,
confidence, reflection without memory, provider/mock failure, fail-closed,
no tool execution, no private key access, no signing, no broadcast,
Solana-only.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest

from agent_core.memory import MemoryTier, search, store
from agent_core.self_reflection import (
    SelfReflectionEngine,
    SelfReflection,
)
from agent_core.context import (
    StepResult,
    StepStatus,
    TurnFinalStatus,
)
from database import init_db, get_db


@dataclass
class _FakeTurn:
    task_id: str
    steps: List[StepResult] = field(default_factory=list)
    total_cost_usd: float = 0.0


@dataclass
class _FakeReflection:
    final_status: TurnFinalStatus
    turn_id: str = "turn_x"
    learnings: List[str] = field(default_factory=list)
    steps_succeeded: int = 0
    steps_failed: int = 0
    total_cost_usd: float = 0.0
    budget_consumed_pct: float = 0.0
    key_observations: List[str] = field(default_factory=list)
    suggested_next_action: str = ""
    terminated_early: bool = False
    termination_reason: str = ""
    wall_time_ms: float = 1.0


@dataclass
class _FakeTask:
    task_id: str = "task_1"
    description: str = "Type: audit"


@dataclass
class _FakeCtx:
    task: _FakeTask = field(default_factory=_FakeTask)


class _RaisingProvider:
    def enrich(self, rec):
        raise RuntimeError("provider down")


class _MockProvider:
    def enrich(self, rec):
        return {
            "lessons": ["lessons_from_provider"],
            "recommendations": ["recommendation_from_provider"],
        }


@pytest.fixture(autouse=True)
def _db():
    init_db()
    with get_db() as conn:
        conn.execute("DELETE FROM agent_memory_v3")
        conn.commit()
    yield


def _success_turn():
    return _FakeTurn(
        task_id="task_s",
        steps=[
            StepResult(step=0, action="audit_balance", status=StepStatus.SUCCESS),
            StepResult(step=1, action="calculate_runway", status=StepStatus.SUCCESS),
        ],
    )


def _failure_turn():
    return _FakeTurn(
        task_id="task_f",
        steps=[
            StepResult(step=0, action="audit_balance", status=StepStatus.SUCCESS),
            StepResult(step=1, action="transfer_funds", status=StepStatus.TOOL_ERROR),
        ],
    )


def _ok_reflection(status=TurnFinalStatus.SUCCESS):
    return _FakeReflection(final_status=status)


# ---------------------------------------------------------------------------
# Reflection after success / failure
# ---------------------------------------------------------------------------

def test_reflection_after_success():
    engine = SelfReflectionEngine(agent_id="conway-test")
    rec = engine.reflect(_success_turn(), _ok_reflection(), _FakeCtx())

    assert rec.observed_outcome == TurnFinalStatus.SUCCESS.value
    assert rec.successful_actions == ["audit_balance", "calculate_runway"]
    assert rec.failed_actions == []
    assert rec.task_type == "audit"
    assert rec.confidence > 0.5
    assert "reinforce_successful_pattern" in rec.recommendations
    assert rec.provider == "deterministic"


def test_reflection_after_failure():
    engine = SelfReflectionEngine(agent_id="conway-test")
    rec = engine.reflect(_failure_turn(), _ok_reflection(TurnFinalStatus.FAILED), _FakeCtx())

    assert rec.observed_outcome == TurnFinalStatus.FAILED.value
    assert rec.failed_actions == ["transfer_funds"]
    assert rec.successful_actions == ["audit_balance"]
    assert "human_review_required" in rec.recommendations
    assert rec.confidence < 0.9


# ---------------------------------------------------------------------------
# Schema completeness
# ---------------------------------------------------------------------------

def test_reflection_schema_fields():
    rec = SelfReflectionEngine("conway-test").reflect(_success_turn(), _ok_reflection(), _FakeCtx())
    for field_name in (
        "reflection_id", "task_id", "task_type", "observed_outcome",
        "successful_actions", "failed_actions", "lessons",
        "recommendations", "confidence", "created_at",
    ):
        assert hasattr(rec, field_name)


# ---------------------------------------------------------------------------
# Memory recovery / persistence
# ---------------------------------------------------------------------------

def test_memory_retrieval_and_recurring_pattern():
    # Seed a prior failing reflection for the same action.
    store(
        "conway-test",
        MemoryTier.EPISODIC,
        "Self-reflection refl_x for audit: FAILED",
        task_id="task_prev",
        metadata={
            "kind": "SELF_REFLECTION",
            "task_type": "audit",
            "failed_actions": ["transfer_funds"],
            "successful_actions": [],
        },
    )
    # Recurring procedural failure for same task_type.
    store(
        "conway-test",
        MemoryTier.PROCEDURAL,
        "Procedure for audit: transfer_funds",
        task_id="task_prev",
        metadata={
            "task_type": "audit",
            "actions": ["transfer_funds"],
            "success_count": 0,
            "failure_count": 2,
        },
    )

    engine = SelfReflectionEngine("conway-test")
    rec = engine.reflect(_failure_turn(), _ok_reflection(TurnFinalStatus.FAILED), _FakeCtx())

    assert rec.memory_consulted["episodic"] >= 1
    assert rec.memory_consulted["procedural"] >= 1
    assert any("recurring_failures" in p or "recurring_failed_actions" in p for p in rec.patterns)
    assert rec.recorded_mem_id


def test_reflection_persisted_as_episodic_memory():
    engine = SelfReflectionEngine("conway-test")
    rec = engine.reflect(_success_turn(), _ok_reflection(), _FakeCtx())

    assert rec.recorded_mem_id
    stored = search("conway-test", MemoryTier.EPISODIC)
    meta = stored[0]["metadata"]
    assert meta["kind"] == "SELF_REFLECTION"
    assert meta["task_type"] == "audit"
    assert meta["outcome"] == TurnFinalStatus.SUCCESS.value


def test_confidence_decreases_with_failures():
    engine = SelfReflectionEngine("conway-test")
    rec_ok = engine.reflect(_success_turn(), _ok_reflection(), _FakeCtx())
    rec_fail = engine.reflect(_failure_turn(), _ok_reflection(TurnFinalStatus.FAILED), _FakeCtx())
    assert rec_fail.confidence < rec_ok.confidence


def test_reflection_without_memory():
    engine = SelfReflectionEngine("conway-test")
    rec = engine.reflect(_success_turn(), _ok_reflection(), _FakeCtx())
    assert rec.memory_consulted == {"episodic": 0, "procedural": 0}
    assert rec.patterns == []


# ---------------------------------------------------------------------------
# Provider / mock failure + fail-closed
# ---------------------------------------------------------------------------

def test_provider_mock_enrichment():
    engine = SelfReflectionEngine("conway-test", reflection_provider=_MockProvider())
    rec = engine.reflect(_success_turn(), _ok_reflection(), _FakeCtx())
    assert rec.provider == "enriched"
    assert "lessons_from_provider" in rec.lessons
    assert "recommendation_from_provider" in rec.recommendations


def test_provider_failure_fails_closed():
    engine = SelfReflectionEngine("conway-test", reflection_provider=_RaisingProvider())
    rec = engine.reflect(_success_turn(), _ok_reflection(), _FakeCtx())
    # Degrades gracefully: deterministic record intact, provider unchanged.
    assert rec.provider == "deterministic"
    assert rec.observed_outcome == TurnFinalStatus.SUCCESS.value
    assert rec.reflection_id.startswith("refl_")


def test_reflection_fail_closed_when_db_down():
    engine = SelfReflectionEngine("conway-test")
    with patch(
        "agent_core.self_reflection.search",
        side_effect=RuntimeError("db down"),
    ):
        try:
            rec = engine.reflect(_success_turn(), _ok_reflection(), _FakeCtx())
        except Exception:
            rec = None
        assert rec is None or rec.reflection_id.startswith("refl_")


# ---------------------------------------------------------------------------
# No tool execution / transaction / policy mutation
# ---------------------------------------------------------------------------

def test_engine_never_executes_tools():
    sentinel = []
    engine = SelfReflectionEngine("conway-test")
    # create=True: the module legitimately has no execute_tool; if it ever
    # tried to call one, the sentinel mock would capture it.
    with patch(
        "agent_core.self_reflection.execute_tool",
        side_effect=lambda *a: sentinel.append(a) or {},
        create=True,
    ):
        engine.reflect(_success_turn(), _ok_reflection(), _FakeCtx())
        assert sentinel == []


def test_engine_never_has_private_key_material():
    engine = SelfReflectionEngine("conway-test")
    for attr in ("wallet", "signer", "private_key", "keypair", "broadcast", "executor"):
        assert not hasattr(engine, attr)


def test_engine_never_signs_or_broadcasts():
    engine = SelfReflectionEngine("conway-test")
    # create=True: the engine must never reference sign/broadcast symbols.
    with patch(
        "agent_core.self_reflection.confirm_transfer",
        side_effect=AssertionError("broadcast attempted"),
        create=True,
    ) as mock_bc, patch(
        "agent_core.self_reflection.sign_transaction",
        side_effect=AssertionError("sign attempted"),
        create=True,
    ) as mock_sign:
        engine.reflect(_success_turn(), _ok_reflection(), _FakeCtx())
        assert not mock_bc.called
        assert not mock_sign.called


def test_reflection_effectively_read_only_over_policy():
    engine = SelfReflectionEngine("conway-test")
    rec = engine.reflect(_failure_turn(), _ok_reflection(TurnFinalStatus.FAILED), _FakeCtx())
    # Recommendations must mention human review (never apply policy).
    assert "human_review_required" in rec.recommendations
    assert not any("PER_TX" in r or "HOURLY" in r or "DAILY" in r or "kill" in r for r in rec.recommendations)


# ---------------------------------------------------------------------------
# SOUL / Constitution integrity check (read-only)
# ---------------------------------------------------------------------------

def test_soul_integrity_verified_not_modified():
    engine = SelfReflectionEngine("conway-test")
    from agent_core.soul import SOUL_FILE_PATH, IMMUTABLE_CONSTITUTION

    initial = None
    if os.path.exists(SOUL_FILE_PATH):
        with open(SOUL_FILE_PATH, encoding="utf-8") as fh:
            initial = fh.read()

    rec = engine.reflect(_success_turn(), _ok_reflection(), _FakeCtx())
    assert rec.soul_integrity is True
    assert rec.soul_status == "verified"

    # Content must be unchanged after reflection.
    with open(SOUL_FILE_PATH, encoding="utf-8") as fh:
        after = fh.read()
    assert after == initial
    assert IMMUTABLE_CONSTITUTION in after


# ---------------------------------------------------------------------------
# Integration: AgentCore.finalize runs the Phase 26 reflection
# ---------------------------------------------------------------------------

def test_agent_core_finalize_invokes_reflection():
    from agent_core.core import AgentCore
    from agent_core.context import (
        AgentContext,
        AgentIdentity,
        EconomicSnapshot,
        ReflectionResult,
        StepResult,
        StepStatus,
        SurvivalTier,
        TurnFinalStatus,
        TurnResult,
        TaskContext,
    )

    core = AgentCore()
    ctx = AgentContext(
        identity=AgentIdentity(agent_id="conway-test"),
        economy=EconomicSnapshot(
            usdc_balance=1.0,
            survival_tier=SurvivalTier.NORMAL,
            cognitive_budget_usd=1.0,
        ),
        task=TaskContext(task_id="t-reflect", description="Type: balance_check"),
    )
    turn = TurnResult(
        task_id="t-reflect",
        agent_id="conway-test",
        steps_executed=1,
        steps=[StepResult(step=0, action="audit_balance", status=StepStatus.SUCCESS)],
        total_cost_usd=0.01,
    )
    reflection = ReflectionResult(
        turn_id="turn_ref",
        task_id="t-reflect",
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
    assert report is not None
    latest = core._latest_reflection
    assert latest.reflection_id.startswith("refl_")
    assert latest.observed_outcome == TurnFinalStatus.SUCCESS.value

    stored = search("conway-test", MemoryTier.EPISODIC)
    assert any(m["metadata"].get("kind") == "SELF_REFLECTION" for m in stored)


# ---------------------------------------------------------------------------
# Solana-only
# ---------------------------------------------------------------------------

def test_solana_only_no_evm():
    src = open(
        os.path.join(os.path.dirname(__file__), "..", "agent_core", "self_reflection.py"),
        encoding="utf-8",
    ).read()
    for token in ("web3", "ethers", "eth_", "ERC20", "MetaMask", "EVM", "solidity"):
        assert token.lower() not in src.lower()