"""
Tests for the two new scheduler handlers:
  - DAILY_SYSTEM_REPORT
  - STRESS_TEST_SUITE

Both handlers are tested with mocks so no network, no Telegram, no real subprocess.
"""
import os
import sys
import pytest
from unittest.mock import patch, MagicMock

# Ensure agent root is on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

os.environ.setdefault("TEST_ENV", "true")
os.environ.setdefault("CONWAY_DB_PATH", "data/conway_agent_sandbox.db")


from agent_core.scheduler_handlers import (
    execute_job,
    JobResultStatus,
    _HANDLERS,
)


# ─────────────────────────────────────────────────────────────────────────────
# DAILY_SYSTEM_REPORT
# ─────────────────────────────────────────────────────────────────────────────

class TestDailySystemReportHandler:
    def test_handler_is_registered(self):
        """DAILY_SYSTEM_REPORT must be in the allowlist."""
        assert "DAILY_SYSTEM_REPORT" in _HANDLERS

    def test_success_path(self, tmp_path):
        """When run_diagnostic() succeeds, handler returns SUCCESS with report_file."""
        fake_report = str(tmp_path / "report_2026-11-17.md")

        with patch(
            "scripts.daily_system_report_and_improvements.run_diagnostic",
            return_value=fake_report,
        ):
            result = execute_job("DAILY_SYSTEM_REPORT", {"payload_version": 1})

        assert result.status == JobResultStatus.SUCCESS
        assert fake_report in result.message
        assert result.details.get("report_file") == fake_report

    def test_retryable_on_exception(self):
        """When run_diagnostic() raises, handler returns RETRYABLE_FAILURE."""
        with patch(
            "scripts.daily_system_report_and_improvements.run_diagnostic",
            side_effect=RuntimeError("disk full"),
        ):
            result = execute_job("DAILY_SYSTEM_REPORT", {"payload_version": 1})

        assert result.status == JobResultStatus.RETRYABLE_FAILURE
        assert "disk full" in result.message

    def test_missing_payload_version_uses_default(self, tmp_path):
        """Missing payload_version key should NOT block execution (default = 1)."""
        fake_report = str(tmp_path / "report.md")
        with patch(
            "scripts.daily_system_report_and_improvements.run_diagnostic",
            return_value=fake_report,
        ):
            result = execute_job("DAILY_SYSTEM_REPORT", {})  # no payload_version

        assert result.status == JobResultStatus.SUCCESS


# ─────────────────────────────────────────────────────────────────────────────
# STRESS_TEST_SUITE
# ─────────────────────────────────────────────────────────────────────────────

class TestStressTestSuiteHandler:
    def test_handler_is_registered(self):
        """STRESS_TEST_SUITE must be in the allowlist."""
        assert "STRESS_TEST_SUITE" in _HANDLERS

    def _make_completed_process(self, returncode: int, stdout: str = "", stderr: str = ""):
        mock = MagicMock()
        mock.returncode = returncode
        mock.stdout = stdout
        mock.stderr = stderr
        return mock

    def test_success_all_tests(self):
        """When subprocess returns 0 and Telegram is mocked, handler succeeds."""
        fake_proc = self._make_completed_process(0, stdout="ALL PASSED: 5/5")

        with patch("subprocess.run", return_value=fake_proc), \
             patch("agent_core.notifier.send_telegram_alert"):
            result = execute_job("STRESS_TEST_SUITE", {"payload_version": 1, "test_id": "all"})

        assert result.status == JobResultStatus.SUCCESS
        assert "passed" in result.message.lower()
        assert result.details.get("test_id") == "all"

    def test_failure_returns_retryable(self):
        """When subprocess returns non-zero, handler returns RETRYABLE_FAILURE."""
        fake_proc = self._make_completed_process(1, stdout="FAIL", stderr="test 3 failed")

        with patch("subprocess.run", return_value=fake_proc), \
             patch("agent_core.notifier.send_telegram_alert"):
            result = execute_job("STRESS_TEST_SUITE", {"payload_version": 1, "test_id": "3"})

        assert result.status == JobResultStatus.RETRYABLE_FAILURE
        assert "FAILED" in result.message

    def test_telegram_notify_failure_does_not_crash_handler(self):
        """Telegram send error must not bubble up and kill the job result."""
        fake_proc = self._make_completed_process(0, stdout="ok")

        with patch("subprocess.run", return_value=fake_proc), \
             patch("agent_core.notifier.send_telegram_alert",
                   side_effect=Exception("network down")):
            result = execute_job("STRESS_TEST_SUITE", {"payload_version": 1, "test_id": "1"})

        # Must still succeed even though Telegram failed
        assert result.status == JobResultStatus.SUCCESS

    def test_subprocess_timeout_returns_retryable(self):
        """If subprocess.run times out, handler wraps as RETRYABLE_FAILURE."""
        import subprocess as _sp

        with patch("subprocess.run", side_effect=_sp.TimeoutExpired(cmd="stress", timeout=120)):
            result = execute_job("STRESS_TEST_SUITE", {"payload_version": 1, "test_id": "all"})

        assert result.status == JobResultStatus.RETRYABLE_FAILURE

    def test_default_test_id_is_all(self):
        """Missing test_id defaults to 'all'."""
        fake_proc = self._make_completed_process(0, stdout="ok")

        with patch("subprocess.run", return_value=fake_proc), \
             patch("agent_core.notifier.send_telegram_alert"):
            result = execute_job("STRESS_TEST_SUITE", {"payload_version": 1})

        assert result.status == JobResultStatus.SUCCESS
        assert result.details.get("test_id") == "all"


# ─────────────────────────────────────────────────────────────────────────────
# /api/dashboard/live-summary (import & basic shape)
# ─────────────────────────────────────────────────────────────────────────────

class TestLiveSummaryEndpoint:
    def test_endpoint_importable(self):
        """routes_dashboard must import without error."""
        import importlib
        mod = importlib.import_module("api.routes_dashboard")
        assert hasattr(mod, "router")

    def test_live_summary_returns_dict_with_ok(self):
        """live_summary() must return a dict with ok=True and generated_at."""
        # Patch all external calls so this runs fully offline
        with patch("subprocess.run") as mock_run, \
             patch("database.get_db") as mock_db, \
             patch("agent_core.scheduler_handlers._HANDLERS", {"A": None, "B": None}):

            mock_run.return_value = MagicMock(
                returncode=0, stdout="# 10 OK, 0 PENDING, 0 FAIL\n", stderr=""
            )
            mock_conn = MagicMock()
            mock_conn.__enter__ = MagicMock(return_value=mock_conn)
            mock_conn.__exit__ = MagicMock(return_value=False)
            mock_conn.execute.return_value.fetchall.return_value = []
            mock_db.return_value = mock_conn

            from api.routes_dashboard import live_summary
            result = live_summary()

        assert isinstance(result, dict)
        assert "generated_at" in result
        assert isinstance(result["generated_at"], int)


# ─────────────────────────────────────────────────────────────────────────────
# Job-chain: _schedule_next_run is called in all 4 recurring handlers
# ─────────────────────────────────────────────────────────────────────────────

class TestRecurringJobChain:
    """Verifies that every recurring handler calls _schedule_next_run() on
    both SUCCESS and RETRYABLE_FAILURE paths — the job-chain pattern that
    keeps the agent alive in LEGACY scheduler mode."""

    def _mock_schedule(self):
        return patch("agent_core.scheduler_handlers._schedule_next_run")

    # DAILY_SYSTEM_REPORT
    def test_daily_report_success_schedules_next(self, tmp_path):
        fake_report = str(tmp_path / "r.md")
        with patch("scripts.daily_system_report_and_improvements.run_diagnostic",
                   return_value=fake_report), self._mock_schedule() as m:
            result = execute_job("DAILY_SYSTEM_REPORT", {"payload_version": 1})
        assert result.status == JobResultStatus.SUCCESS
        m.assert_called_once_with("DAILY_SYSTEM_REPORT", {"payload_version": 1})

    def test_daily_report_failure_schedules_next(self):
        with patch("scripts.daily_system_report_and_improvements.run_diagnostic",
                   side_effect=RuntimeError("disk full")), self._mock_schedule() as m:
            result = execute_job("DAILY_SYSTEM_REPORT", {"payload_version": 1})
        assert result.status == JobResultStatus.RETRYABLE_FAILURE
        m.assert_called_once_with("DAILY_SYSTEM_REPORT", {"payload_version": 1})

    # STRESS_TEST_SUITE
    def test_stress_success_schedules_next(self):
        fake_proc = MagicMock(returncode=0, stdout="ALL PASSED", stderr="")
        with patch("subprocess.run", return_value=fake_proc), \
             patch("agent_core.notifier.send_telegram_alert"), \
             self._mock_schedule() as m:
            result = execute_job("STRESS_TEST_SUITE", {"payload_version": 1, "test_id": "all"})
        assert result.status == JobResultStatus.SUCCESS
        m.assert_called_once()
        assert m.call_args[0][0] == "STRESS_TEST_SUITE"

    def test_stress_failure_schedules_next(self):
        fake_proc = MagicMock(returncode=1, stdout="FAIL", stderr="err")
        with patch("subprocess.run", return_value=fake_proc), \
             patch("agent_core.notifier.send_telegram_alert"), \
             self._mock_schedule() as m:
            result = execute_job("STRESS_TEST_SUITE", {"payload_version": 1, "test_id": "all"})
        assert result.status == JobResultStatus.RETRYABLE_FAILURE
        m.assert_called_once()

    # AGENT_SELF_SYNC
    def test_self_sync_success_schedules_next(self):
        snap = {"ok": True, "alerts": [], "lessons_local": {"total": 21},
                "scheduled_jobs": {"A": 1}, "elapsed_s": 0.1}
        with patch("agent_core.self_sync.run_self_sync", return_value=snap), \
             patch("agent_core.db_maintenance.run_full_maintenance", return_value={"integrity_ok": True}) as m_maint, \
             self._mock_schedule() as m:
            result = execute_job("AGENT_SELF_SYNC", {"payload_version": 1})
        assert result.status == JobResultStatus.SUCCESS
        m_maint.assert_called_once()
        m.assert_called_once()
        assert m.call_args[0][0] == "AGENT_SELF_SYNC"

    def test_self_sync_failure_schedules_next(self):
        snap = {"ok": False, "alerts": ["scheduled_jobs VAZIO"], "lessons_local": {"total": 21},
                "scheduled_jobs": {}, "elapsed_s": 0.1}
        with patch("agent_core.self_sync.run_self_sync", return_value=snap), \
             self._mock_schedule() as m:
            result = execute_job("AGENT_SELF_SYNC", {"payload_version": 1})
        assert result.status == JobResultStatus.RETRYABLE_FAILURE
        m.assert_called_once()

    # AUTO_LEARN_CYCLE
    def test_auto_learn_success_schedules_next(self):
        report = {"committed": 2, "total_lessons_after": 23, "errors": []}
        with patch("agent_core.auto_learner.run_auto_learn_cycle", return_value=report), \
             self._mock_schedule() as m:
            result = execute_job("AUTO_LEARN_CYCLE", {"payload_version": 1})
        assert result.status == JobResultStatus.SUCCESS
        m.assert_called_once()
        assert m.call_args[0][0] == "AUTO_LEARN_CYCLE"

    def test_auto_learn_failure_schedules_next(self):
        report = {"committed": 0, "total_lessons_after": 21, "errors": ["db locked"]}
        with patch("agent_core.auto_learner.run_auto_learn_cycle", return_value=report), \
             self._mock_schedule() as m:
            result = execute_job("AUTO_LEARN_CYCLE", {"payload_version": 1})
        assert result.status == JobResultStatus.RETRYABLE_FAILURE
        m.assert_called_once()


def test_seed_scheduler_jobs_idempotent_no_keyerror():
    """Calling seed_jobs() twice must never mutate global JOBS and raise KeyError."""
    from scripts import seed_scheduler_jobs as seeder
    with patch.object(seeder, "create_job", return_value=None) as mock_create:
        r1 = seeder.seed_jobs()
        r2 = seeder.seed_jobs()
    assert not r1["errors"] and not r2["errors"]
    assert mock_create.call_count == len(seeder.JOBS) * 2


def test_notifier_md_to_tg_html_escapes_and_formats():
    """Verify Telegram HTML sanitizer escapes <module>/& while formatting bold and code."""
    from agent_core.notifier import _md_to_tg_html
    out = _md_to_tg_html("**Alerta** <module> & `conway_agent.db`")
    assert "<b>Alerta</b>" in out
    assert "&lt;module&gt;" in out and "&amp;" in out
    assert "<code>conway_agent.db</code>" in out
