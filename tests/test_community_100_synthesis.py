"""Tests for 100-agent cross-persona community deliberation & Conway-01 Gap/Idea Synthesizer."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import database


class _ClosingConn:
    """Wrap sqlite3 connection so `with get_db() as conn:` closes handle cleanly on Windows."""

    def __init__(self, path: str) -> None:
        self._conn = sqlite3.connect(path)
        self._conn.row_factory = sqlite3.Row

    def __enter__(self) -> sqlite3.Connection:
        return self._conn

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            self._conn.close()


def _init_temp_db(monkeypatch) -> str:
    fd, db_path = tempfile.mkstemp(suffix="_comm100.db")
    os.close(fd)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS autonomy_kv (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_memory_v3 (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            tier TEXT NOT NULL,
            task_id TEXT,
            content TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 0.5,
            created_at REAL NOT NULL,
            last_used_at REAL NOT NULL,
            metadata_json TEXT DEFAULT '{}'
        )
        """
    )
    conn.commit()
    conn.close()

    import agent_core.cognitive.consolidator as cc

    monkeypatch.setattr(database, "get_db", lambda: _ClosingConn(db_path))
    monkeypatch.setattr(cc, "get_db", lambda: _ClosingConn(db_path))

    def _kv_get(key: str):
        with _ClosingConn(db_path) as c:
            row = c.execute("SELECT value FROM autonomy_kv WHERE key = ?", (key,)).fetchone()
            return row[0] if row else None

    def _kv_set(key: str, value: str) -> None:
        with _ClosingConn(db_path) as c:
            c.execute(
                "INSERT OR REPLACE INTO autonomy_kv (key, value, updated_at) VALUES (?, ?, ?)",
                (key, str(value), time.time()),
            )
            c.commit()

    monkeypatch.setattr(database, "autonomy_kv_get", _kv_get)
    monkeypatch.setattr(database, "autonomy_kv_set", _kv_set)
    return db_path


def test_100_agents_partitioned_across_8_distinct_personas(monkeypatch) -> None:
    db_path = _init_temp_db(monkeypatch)
    try:
        from agent_core.cognitive.brain import cognitive_brain

        res = cognitive_brain.run_city_multi_agent_simulation(num_agents=100)
        assert res["status"] == "COMPLETED"
        assert res["agents_simulated"] == 100

        cs = res["community_synthesis"]
        personas = cs["personas_active"]
        assert len(personas) == 8
        assert sum(p["agent_count"] for p in personas) == 100
        assert cs["total_agents_participating"] == 100
        styles = {p["thinking_style"] for p in personas}
        assert len(styles) == 8
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_cross_persona_debates_require_different_thinking_styles(monkeypatch) -> None:
    db_path = _init_temp_db(monkeypatch)
    try:
        from agent_core.cognitive.brain import cognitive_brain

        res = cognitive_brain.run_city_multi_agent_simulation(num_agents=100)
        debates = res["community_synthesis"]["cross_community_debates"]
        assert len(debates) >= 6
        for deb in debates:
            assert deb["proposer_persona"] != deb["challenger_persona"]
            assert deb["proposer_thinking_style"] != deb["challenger_thinking_style"]
            assert deb["proposal_argument"]
            assert deb["counter_challenge"]
            assert deb["synthesis_outcome"]
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_conway_extracts_gaps_good_ideas_and_blocks_auto_airdrop(monkeypatch) -> None:
    db_path = _init_temp_db(monkeypatch)
    try:
        from agent_core.cognitive.brain import cognitive_brain

        res = cognitive_brain.run_city_multi_agent_simulation(num_agents=100)
        cs = res["community_synthesis"]

        assert cs["total_quadratic_votes_cast"] >= 100
        assert len(cs["missing_gaps"]) >= 3
        assert len(cs["good_ideas"]) >= 3
        assert len(cs["rejected_or_deferred"]) >= 2

        for gap in cs["missing_gaps"]:
            assert gap["quadratic_score"] > 0
            assert gap["supporters_count"] > 0
            assert gap["conway_action_plan"]

        for idea in cs["good_ideas"]:
            assert idea["guardrail_safe"] is True
            assert idea["conway_verdict"] == "APPROVED_IDEA"
            assert idea["quadratic_score"] > 0

        airdrop_blocks = [
            r for r in cs["rejected_or_deferred"] if "airdrop" in (r["title"] + r["reason"]).lower()
        ]
        assert len(airdrop_blocks) >= 1
        assert airdrop_blocks[0]["conway_verdict"] == "REJECTED_GOVERNANCE_NO_AUTO_AIRDROP"
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_community_synthesis_persisted_and_exposed_fast_in_routes(monkeypatch) -> None:
    db_path = _init_temp_db(monkeypatch)
    try:
        from agent_core.cognitive.brain import cognitive_brain
        import api.routes_city as rc

        monkeypatch.setenv("TEST_ENV", "true")
        monkeypatch.setattr(rc, "get_db", lambda: _ClosingConn(db_path))
        monkeypatch.setattr(rc, "build_city_state", lambda: {"metrics": {"real_citizens_active": 0}, "citizens": []})
        monkeypatch.setattr(rc, "evaluate_pending_suggestion_outcomes", lambda: [])
        monkeypatch.setattr(rc, "_ensure_suggestion_outcomes_table", lambda conn: None)
        monkeypatch.setitem(rc._CITIZENS_FEED_CACHE, "data", None)
        monkeypatch.setitem(rc._CITIZENS_FEED_CACHE, "ts", 0.0)
        monkeypatch.setitem(rc._LEARNING_LOOP_CACHE, "data", None)
        monkeypatch.setitem(rc._LEARNING_LOOP_CACHE, "ts", 0.0)

        cognitive_brain.run_city_multi_agent_simulation(num_agents=100)
        persisted = json.loads(database.autonomy_kv_get("conway_community_synthesis") or "{}")
        assert len(persisted.get("missing_gaps", [])) >= 3
        assert len(persisted.get("good_ideas", [])) >= 3

        t0 = time.perf_counter()
        feed = rc.get_city_citizens_live_feed()
        coro = rc.get_city_learning_loop()
        try:
            coro.send(None)
            raise AssertionError("Expected immediate coroutine return")
        except StopIteration as stop:
            loop = stop.value
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        assert elapsed_ms < 500.0
        assert "community_synthesis" in feed
        assert len(feed["community_synthesis"]["missing_gaps"]) >= 3
        assert len(loop["community_synthesis"]["good_ideas"]) >= 3
        assert len(loop["demanding_citizens_simulation"]["community_synthesis"]["cross_community_debates"]) >= 6
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_100_unique_system_linked_specialists_roster_and_endpoint() -> None:
    from agent_core.cognitive.community_roster import PERSONA_DEFINITIONS, SPECIALIST_ROSTER_100
    import api.routes_city as rc
    import scripts.public_gateway as pg

    assert len(SPECIALIST_ROSTER_100) == 100
    assert len({s["agent_id"] for s in SPECIALIST_ROSTER_100}) == 100
    assert len({s["profession"] for s in SPECIALIST_ROSTER_100}) == 100
    assert len({s["persona_id"] for s in SPECIALIST_ROSTER_100}) == len(PERSONA_DEFINITIONS) == 8
    for s in SPECIALIST_ROSTER_100:
        assert s["technology"]
        assert s["linked_system_module"]
        assert (ROOT / s["linked_system_module"]).exists(), f"Missing linked module on disk: {s['linked_system_module']}"

    res_all = rc.get_city_specialists()
    assert res_all["ok"] is True
    assert res_all["total"] == 100
    assert res_all["returned"] == 100
    assert res_all["unique_professions"] == 100
    assert sum(p["agent_count"] for p in res_all["personas"]) == 100

    res_depin = rc.get_city_specialists(persona="depin_operator")
    assert res_depin["returned"] == 12
    assert all(s["persona_id"] == "depin_operator" for s in res_depin["specialists"])

    res_solana = rc.get_city_specialists(q="Solana")
    assert res_solana["returned"] >= 4
    assert all("solana" in (s["profession"] + s["technology"] + s["linked_system_module"]).lower() for s in res_solana["specialists"])

    assert pg._allowed("GET", "/api/city/specialists") is True

