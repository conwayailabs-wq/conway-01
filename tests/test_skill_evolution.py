"""tests/test_skill_evolution.py - Phase EVO-1: procedural memory -> skills."""
import sqlite3
import time

import pytest

import agent_core.skill_evolution as evo
from agent_core.skill_evolution import (
    consolidate_skills,
    recall_skills,
    run_skill_consolidation_safe,
)
from config import config

AID = "conway-01"
LESSON = "Budget or adapter issue triggered MockDecider fallback in survival tier"


@pytest.fixture(autouse=True)
def _iso(monkeypatch, tmp_path):
    db = str(tmp_path / "evo_test.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db)
    import database
    database._DB_PATH = db  # pylint: disable=protected-access
    database.init_db()
    monkeypatch.setattr(config, "EVO_SKILLS_ENABLED", True)
    monkeypatch.setattr(config, "EVO_SKILLS_MIN_CLUSTER", 5)
    monkeypatch.setattr(config, "EVO_SKILLS_COOLDOWN_SECONDS", 0.0)
    yield


def _add_memory(content, tier="PROCEDURAL", conf=0.8, ts=None):
    with sqlite3.connect(config.__dict__.get("_", None) or __import__("os").environ["CONWAY_DB_PATH"]) as conn:
        conn.execute(
            "INSERT INTO agent_memory_v3 (id, agent_id, tier, task_id, content, "
            "metadata_json, confidence, created_at) VALUES (?, ?, ?, '', ?, '{}', ?, ?)",
            (f"m_{time.time_ns()}_{content[:8]}", AID, tier, content, conf, ts or time.time()),
        )


def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "EVO_SKILLS_ENABLED", False)
    for _ in range(6):
        _add_memory(LESSON)
    res = consolidate_skills(AID)
    assert not res["ok"]
    assert "disabled" in res["reason"]


def test_repeated_lesson_becomes_skill():
    for i in range(6):
        _add_memory(f"{LESSON} variant {i}")
    _add_memory("some unique single observation", tier="PROCEDURAL")
    res = consolidate_skills(AID)
    assert res["ok"]
    assert res["written"] == 1
    skills = recall_skills(AID)
    assert len(skills) == 1
    assert skills[0]["occurrences"] == 6
    assert "MockDecider" in skills[0]["description"]


def test_singleton_noise_not_promoted():
    for i in range(3):
        _add_memory(f"tiny cluster {i}")
    res = consolidate_skills(AID)
    assert res["ok"] and res["written"] == 0
    assert recall_skills(AID) == []


def test_idempotent_second_run():
    for _ in range(7):
        _add_memory(LESSON)
    first = consolidate_skills(AID)
    second = consolidate_skills(AID)
    assert first["written"] == 1
    assert second["written"] == 1
    assert len(recall_skills(AID, limit=10)) == 1  # replaced, not duplicated


def test_dry_run_writes_nothing():
    for _ in range(5):
        _add_memory(LESSON)
    res = consolidate_skills(AID, dry_run=True)
    assert res["ok"] and res["dry_run"] and res["candidates"] == 1
    assert recall_skills(AID) == []


def test_cooldown_gate(monkeypatch):
    for _ in range(5):
        _add_memory(LESSON)
    monkeypatch.setattr(config, "EVO_SKILLS_COOLDOWN_SECONDS", 3600.0)
    first = run_skill_consolidation_safe(AID)
    assert first["ok"]
    second = run_skill_consolidation_safe(AID)
    assert not second["ok"] and second["reason"] == "cooldown"


def test_episodic_never_mined():
    for _ in range(6):
        _add_memory(LESSON, tier="EPISODIC")
    res = consolidate_skills(AID)
    assert res["ok"] and res["written"] == 0
