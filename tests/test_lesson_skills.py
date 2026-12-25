"""Phase 40 — lesson skills tests (hermetic: temp DB, no network, no money).

Covers: registration, derive from real audit entries, store with real
provenance, fabricated provenance rejected, idempotency, and the
SelfReflectionEngine materialization hook (opt-in flag).
"""
import uuid

import pytest

from config import config
from database import get_db, init_db, log_audit
from agent_core.skills.registry import SkillRegistry


@pytest.fixture(autouse=True)
def _reset_db():
    init_db()
    with get_db() as conn:
        for table in ["lessons", "audit_logs"]:
            try:
                conn.execute(f"DELETE FROM {table}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.commit()
    yield


def _seed_failure(message: str = "swap broadcast failed") -> str:
    log_audit("TEST_FAILURE", "ERROR", message, {"op": "test"})
    with get_db() as conn:
        row = conn.execute(
            "SELECT log_hash FROM audit_logs WHERE log_type='TEST_FAILURE'"
            " ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return row["log_hash"]


def test_lesson_skills_register_into_registry():
    from agent_core.skills.lesson_skills import register_lesson_skills

    registry = SkillRegistry()
    register_lesson_skills()
    for name in ("derive_lesson", "store_lesson", "list_lessons"):
        assert registry.get_skill(name), f"skill '{name}' must be registered"


def test_store_lesson_requires_real_provenance():
    import functools
    from agent_core.injection_defense import ContentOrigin
    from agent_core.tools import _ensure_registry
    # Below the policy boundary (L-4). Verified internal origin, so P4's
    # injection defense does not mask the provenance-hash check under test.
    execute_tool = functools.partial(_ensure_registry().execute,
                                     provenance=ContentOrigin.TRUSTED_AGENT_STATE)

    log_hash = _seed_failure()
    res = execute_tool("store_lesson", {
        "name": "prov_ok",
        "summary": "broadcast failures need preflight checks",
        "provenance": [log_hash],
    })
    assert res["status"] == "STORED"

    # Fabricated provenance must be rejected (lessons stay grounded).
    from agent_core.skills.registry import SkillSchemaValidationError
    with pytest.raises(Exception):
        execute_tool("store_lesson", {
            "name": "prov_bad",
            "summary": "fabricated",
            "provenance": ["f" * 64],
        })


def test_store_lesson_is_idempotent():
    from agent_core.tools import _ensure_registry
    execute_tool = _ensure_registry().execute  # below the policy boundary (L-4)

    log_hash = _seed_failure()
    args = {"name": "idem_lesson", "summary": "s", "provenance": [log_hash]}
    a = execute_tool("store_lesson", args)
    b = execute_tool("store_lesson", args)
    assert a["status"] == "STORED"
    assert b["status"] == "ALREADY_STORED"


def test_derive_lesson_returns_recent_failures():
    from agent_core.tools import _ensure_registry
    execute_tool = _ensure_registry().execute  # below the policy boundary (L-4)

    log_hash = _seed_failure("preflight simulation failed")
    res = execute_tool("derive_lesson", {"limit": 10})
    assert res["count"] >= 1
    assert any(f["log_hash"] == log_hash for f in res["failures"])


def test_materialize_lesson_skill_end_to_end():
    from agent_core.skills.lesson_skills import materialize_lesson_skill

    _seed_failure("autonomy tick broadcast failed")
    out = materialize_lesson_skill(
        "conway-test",
        "autonomy_tick",
        ["broadcast"],
        ["recurring_failures:autonomy_tick"],
    )
    assert out is not None
    assert out["status"] in ("STORED", "ALREADY_STORED")
    assert out["task_type"] == "autonomy_tick"

    # Idempotent: second materialization does not duplicate.
    out2 = materialize_lesson_skill(
        "conway-test", "autonomy_tick", ["broadcast"],
        ["recurring_failures:autonomy_tick"],
    )
    assert out2["status"] == "ALREADY_STORED"


def test_materialize_lesson_none_without_pattern():
    from agent_core.skills.lesson_skills import materialize_lesson_skill

    _seed_failure()
    out = materialize_lesson_skill("conway-test", "task_x", ["a"], [])
    assert out is None


def test_reflection_hook_creates_lesson_when_flag_on(monkeypatch):
    """The SelfReflectionEngine hook materializes lessons (opt-in flag)."""
    monkeypatch.setattr(config, "REFLECTION_LEARN_SKILLS_ENABLED", True)
    from agent_core.memory import search, store, MemoryTier
    from agent_core.self_reflection import SelfReflectionEngine

    agent = "conway-learn-test"
    # Seed procedural memory with 2 failures for the same task_type so
    # _detect_patterns fires (recurring_failures:reflection_test).
    for _ in range(2):
        store(
            agent_id=agent,
            tier=MemoryTier.PROCEDURAL,
            content="task_type:reflection_test last_action:broadcast outcome:FAILED",
            task_id="t1",
            metadata={"kind": "PROCEDURAL", "task_type": "reflection_test",
                      "success_count": 0, "failure_count": 2},
        )
    _seed_failure("broadcast failed for reflection_test")

    engine = SelfReflectionEngine(agent)
    rec = engine.reflect(None, None, None, task_type="reflection_test")
    assert rec.patterns, "recurring pattern must be detected"
    assert getattr(rec, "learned_skill", None) is not None
    # The lesson must be grounded: provenance_count > 0 (real audit hashes).
    assert rec.learned_skill.get("provenance_count", 0) >= 1, (
        "lesson must cite real audit log hashes")


def test_reflection_hook_noop_when_flag_off(monkeypatch):
    monkeypatch.setattr(config, "REFLECTION_LEARN_SKILLS_ENABLED", False)
    from agent_core.self_reflection import SelfReflectionEngine

    engine = SelfReflectionEngine("conway-learn-test")
    rec = engine.reflect(None, None, None, task_type="whatever")
    assert getattr(rec, "learned_skill", None) is None