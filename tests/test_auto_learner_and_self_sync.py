"""
Tests for agent_core.auto_learner and agent_core.self_sync.
Tests execute hermetically against sandbox / mocked state with no network.
"""
from __future__ import annotations

import os
import sys
import pytest
from unittest.mock import patch, MagicMock

# Ensure agent root is on path
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("TEST_ENV", "true")
os.environ.setdefault("CONWAY_DB_PATH", "data/conway_agent_sandbox.db")

from agent_core.auto_learner import (
    extract_lessons_from_audit_logs,
    extract_lessons_from_db_lessons_table,
    commit_lesson_candidates,
    run_auto_learn_cycle,
)
from agent_core.self_sync import run_self_sync
from agent_core.scheduler_handlers import execute_job, JobResultStatus, _HANDLERS


class TestAutoLearner:
    def test_extract_lessons_from_audit_logs(self):
        """Should filter out skip patterns and format candidate lessons."""
        mock_rows = [
            ("RPC_ERROR", "ERROR", "Solana RPC timeout on slot 29019283", '{"rpc": "mainnet"}', 1700000000),
            ("TEST_WARN", "WARNING", "test_ignore_this_failure", '{}', 1700000001),  # should skip
            ("DB_LOCK", "CRITICAL", "SQLite database busy during checkpoint", '{"mode": "wal"}', 1700000002),
        ]

        with patch("database.get_db") as mock_db, \
             patch("agent_core.auto_learner._load_local_lessons", return_value=[]):
            mock_conn = MagicMock()
            mock_conn.__enter__ = MagicMock(return_value=mock_conn)
            mock_conn.__exit__ = MagicMock(return_value=False)
            mock_conn.execute.return_value.fetchall.return_value = mock_rows
            mock_db.return_value = mock_conn

            candidates = extract_lessons_from_audit_logs(limit=10)

        assert len(candidates) == 2
        assert "Solana RPC timeout" in candidates[0]["situation"]
        assert candidates[0]["audit_level"] == "ERROR"
        assert "SQLite database busy" in candidates[1]["situation"]
        assert candidates[1]["audit_level"] == "CRITICAL"

    def test_commit_lesson_candidates(self):
        """Should call add_lesson for each candidate."""
        candidates = [
            {"situation": "Sit 1", "decision": "Dec 1", "outcome": "Out 1"},
            {"situation": "Sit 2", "decision": "Dec 2", "outcome": "Out 2"},
        ]
        with patch("agent_core.learner.add_lesson") as mock_add:
            count = commit_lesson_candidates(candidates)
            assert count == 2
            assert mock_add.call_count == 2

    def test_run_auto_learn_cycle_success(self):
        """run_auto_learn_cycle should aggregate, commit, and return summary."""
        with patch("agent_core.auto_learner.extract_lessons_from_audit_logs", return_value=[
            {"situation": "S1", "decision": "D1", "outcome": "O1"}
        ]), \
        patch("agent_core.auto_learner.extract_lessons_from_db_lessons_table", return_value=[]), \
        patch("agent_core.auto_learner.commit_lesson_candidates", return_value=1), \
        patch("agent_core.notifier.send_telegram_alert") as mock_tg:
            res = run_auto_learn_cycle(notify=True)

        assert res["ok"] is True
        assert res["committed"] == 1
        assert mock_tg.call_count == 1

    def test_auto_learn_handler_in_scheduler(self):
        """AUTO_LEARN_CYCLE handler must be registered in scheduler."""
        assert "AUTO_LEARN_CYCLE" in _HANDLERS
        with patch("agent_core.auto_learner.run_auto_learn_cycle", return_value={
            "committed": 2, "total_lessons_after": 25, "errors": []
        }):
            res = execute_job("AUTO_LEARN_CYCLE", {"payload_version": 1, "notify": False})

        assert res.status == JobResultStatus.SUCCESS
        assert "+2 lições novas" in res.message


class TestSelfSync:
    def test_self_sync_alert_when_no_jobs(self):
        """When scheduled_jobs is empty, run_self_sync should flag an alert."""
        with patch("agent_core.self_sync._get_scheduled_jobs_state", return_value={}), \
             patch("agent_core.self_sync._get_audit_log_counts", return_value={"errors_last_1h": 0}), \
             patch("agent_core.self_sync._check_critical_tables_health", return_value={}), \
             patch("database.get_db") as mock_db, \
             patch("database.log_audit"):
            mock_conn = MagicMock()
            mock_conn.__enter__ = MagicMock(return_value=mock_conn)
            mock_conn.__exit__ = MagicMock(return_value=False)
            mock_db.return_value = mock_conn

            res = run_self_sync(notify=False)

        assert res["ok"] is False
        assert any("scheduled_jobs VAZIO" in a for a in res["alerts"])

    def test_self_sync_healthy_when_jobs_present(self):
        """When scheduled_jobs has entries and no errors, ok must be True."""
        mock_jobs = {"DAILY_SYSTEM_REPORT": {"SCHEDULED": 1}}
        with patch("agent_core.self_sync._get_scheduled_jobs_state", return_value=mock_jobs), \
             patch("agent_core.self_sync._get_audit_log_counts", return_value={"errors_last_1h": 0}), \
             patch("agent_core.self_sync._check_critical_tables_health", return_value={"audit_logs": {"ok": True}}), \
             patch("database.get_db") as mock_db, \
             patch("database.log_audit"):
            mock_conn = MagicMock()
            mock_conn.__enter__ = MagicMock(return_value=mock_conn)
            mock_conn.__exit__ = MagicMock(return_value=False)
            mock_db.return_value = mock_conn

            res = run_self_sync(notify=False)

        assert res["ok"] is True
        assert len(res["alerts"]) == 0

    def test_agent_self_sync_handler_in_scheduler(self):
        """AGENT_SELF_SYNC handler must be registered in scheduler."""
        assert "AGENT_SELF_SYNC" in _HANDLERS
        with patch("agent_core.self_sync.run_self_sync", return_value={
            "ok": True,
            "alerts": [],
            "lessons_local": {"total": 21},
            "scheduled_jobs": {"A": 1, "B": 1},
            "elapsed_s": 0.5,
        }):
            res = execute_job("AGENT_SELF_SYNC", {"payload_version": 1, "notify": False})

        assert res.status == JobResultStatus.SUCCESS
        assert "Self-sync OK" in res.message

    def test_self_sync_no_false_alert_for_optional_spend_tracking_and_lessons(self, monkeypatch, tmp_path):
        """Fresh init_db() DB without legacy spend_tracking/lessons must not trigger SELF-SYNC ALERT."""
        from database import init_db, get_db

        monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "self_sync_clean.db"))
        init_db()
        with get_db() as conn:
            conn.execute(
                "INSERT INTO scheduled_jobs (id, job_type, status, next_run_at, created_at, updated_at) "
                "VALUES ('j1', 'AGENT_SELF_SYNC', 'SCHEDULED', 9999999999, 1.0, 1.0)"
            )

        res = run_self_sync(notify=False)
        assert res["ok"] is True
        assert res["alerts"] == []
        assert res["table_health"]["spend_tracking"]["ok"] is True
        assert res["table_health"]["lessons"]["ok"] is True
        assert res["lessons_db_count"] == 0
        assert res["spend_today_usd"] == {}


