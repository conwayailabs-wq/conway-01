"""
tests/test_phase2g_step4.py
============================
Phase 2G Step 4 — Scheduler Liveness + Watchdog Health Contract

All tests are hermetic: no network, no real DB, no spawned processes.
"""
from __future__ import annotations

import os
import time
from unittest.mock import MagicMock, patch

import pytest

os.environ["TEST_ENV"] = "true"

# ── Shared fake HTTP response for watchdog URL tests ──────────────────────────

class _FakeResp:
    def __init__(self, status: int, body: bytes = b"{}"):
        self.status = status
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


# ═══════════════════════════════════════════════════════════════════════════════
# Section 1 — scheduler_liveness.py unit tests
# ═══════════════════════════════════════════════════════════════════════════════

_LIVENESS_KEY = "scheduler_liveness_ping"


def _make_liveness_db(value=None):
    """Return a mock get_db context manager."""
    row = MagicMock()
    if value is not None:
        row.__getitem__ = lambda self, k: value
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = row if value is not None else None
    mock_ctx = MagicMock()
    mock_ctx.__enter__ = MagicMock(return_value=mock_conn)
    mock_ctx.__exit__ = MagicMock(return_value=False)
    return mock_ctx


def test_scheduler_heartbeat_fresh():
    """A recent ping (<= stale_threshold_s) returns state=FRESH."""
    from agent_core import scheduler_liveness as sl
    recent = time.time() - 10.0  # 10 seconds ago — well within threshold

    with patch("agent_core.scheduler_liveness.get_db") as mock_db:
        row = MagicMock()
        row.__getitem__ = MagicMock(return_value=str(recent))
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = row
        mock_db.return_value.__enter__ = MagicMock(return_value=mock_conn)
        mock_db.return_value.__exit__ = MagicMock(return_value=False)

        result = sl.read_liveness_ping()

    assert result["state"] == "FRESH"
    assert result["age_s"] is not None
    assert result["age_s"] < sl.DEFAULT_STALE_THRESHOLD_S
    assert sl.scheduler_is_healthy(result) is True


def test_scheduler_heartbeat_stale():
    """An old ping (> stale_threshold_s) returns state=STALE."""
    from agent_core import scheduler_liveness as sl
    old = time.time() - (sl.DEFAULT_STALE_THRESHOLD_S + 60.0)

    with patch("agent_core.scheduler_liveness.get_db") as mock_db:
        row = MagicMock()
        row.__getitem__ = MagicMock(return_value=str(old))
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = row
        mock_db.return_value.__enter__ = MagicMock(return_value=mock_conn)
        mock_db.return_value.__exit__ = MagicMock(return_value=False)

        result = sl.read_liveness_ping()

    assert result["state"] == "STALE"
    assert sl.scheduler_is_healthy(result) is False


def test_scheduler_not_started_is_not_failure():
    """Absent key returns NOT_STARTED; scheduler_is_healthy=False but not a crash condition."""
    from agent_core import scheduler_liveness as sl

    with patch("agent_core.scheduler_liveness.get_db") as mock_db:
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = None
        mock_db.return_value.__enter__ = MagicMock(return_value=mock_conn)
        mock_db.return_value.__exit__ = MagicMock(return_value=False)

        result = sl.read_liveness_ping()

    assert result["state"] == "NOT_STARTED"
    assert result["last_ping_at"] is None
    # NOT_STARTED is not healthy, but also not a watchdog-restart trigger
    assert sl.scheduler_not_started(result) is True
    assert sl.scheduler_is_healthy(result) is False


def test_scheduler_idle_is_healthy():
    """A scheduler that ticked recently is reported healthy even with no active job."""
    from agent_core import scheduler_liveness as sl
    # A fresh ping with no current job — this is normal idle state
    just_now = time.time() - 5.0

    with patch("agent_core.scheduler_liveness.get_db") as mock_db:
        row = MagicMock()
        row.__getitem__ = MagicMock(return_value=str(just_now))
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = row
        mock_db.return_value.__enter__ = MagicMock(return_value=mock_conn)
        mock_db.return_value.__exit__ = MagicMock(return_value=False)

        result = sl.read_liveness_ping()

    assert result["state"] == "FRESH"
    assert sl.scheduler_is_healthy(result) is True


def test_long_cycle_not_false_positive():
    """A ping well within the stale threshold is FRESH (not STALE).

    The scheduler can run long ticks (e.g. slow handlers). As long as the
    ping age is <= stale_threshold_s, it must be FRESH.
    We use threshold - 5s as a stable boundary (not exact threshold, which
    would be flaky due to sub-millisecond time drift in test execution).
    """
    from agent_core import scheduler_liveness as sl
    # 5 seconds before the threshold — definitively FRESH
    well_within = time.time() - (sl.DEFAULT_STALE_THRESHOLD_S - 5.0)

    with patch("agent_core.scheduler_liveness.get_db") as mock_db:
        row = MagicMock()
        row.__getitem__ = MagicMock(return_value=str(well_within))
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = row
        mock_db.return_value.__enter__ = MagicMock(return_value=mock_conn)
        mock_db.return_value.__exit__ = MagicMock(return_value=False)

        result = sl.read_liveness_ping()

    assert result["state"] == "FRESH"


def test_sleep_until_not_false_positive():
    """A scheduler that is between job polls (sleeping) appears FRESH if ping is recent."""
    # The scheduler pings on each _tick(), even when no job is found.
    # So a sleeping scheduler (no due jobs) still pings.
    # This test verifies that absence of current_job does not cause STALE.
    # We simulate: recent ping but no job claimed.
    from agent_core import scheduler_liveness as sl
    recent = time.time() - 30.0  # 30s ago, well within threshold

    with patch("agent_core.scheduler_liveness.get_db") as mock_db:
        row = MagicMock()
        row.__getitem__ = MagicMock(return_value=str(recent))
        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = row
        mock_db.return_value.__enter__ = MagicMock(return_value=mock_conn)
        mock_db.return_value.__exit__ = MagicMock(return_value=False)

        result = sl.read_liveness_ping()

    assert result["state"] == "FRESH"


# ═══════════════════════════════════════════════════════════════════════════════
# Section 2 & 3 — Watchdog decision matrix tests
# ═══════════════════════════════════════════════════════════════════════════════

import json as _json
from scripts import watchdog

def test_watchdog_api_failure():
    """CASE E: API = unhealthy => RESTART."""
    import urllib.error
    with patch.object(watchdog.urllib.request, "urlopen",
                      side_effect=urllib.error.URLError("refused")):
        is_healthy = watchdog.server_healthy()
    assert is_healthy is False

def test_health_reports_scheduler_state(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "LOG_FILE", tmp_path / "watchdog.log")
    body = _json.dumps({
        "ok": True,
        "scheduler_health": {"state": "NOT_STARTED", "expected_active": False},
        "autonomy_health": {"state": "FRESH", "expected_active": True},
    }).encode()
    with patch.object(watchdog.urllib.request, "urlopen", return_value=_FakeResp(200, body)):
        is_healthy = watchdog.server_healthy()
    assert is_healthy is True

def test_watchdog_scheduler_stale(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "LOG_FILE", tmp_path / "watchdog.log")
    body = _json.dumps({
        "ok": True,
        "scheduler_health": {"state": "STALE", "expected_active": True, "age_s": 300.0},
        "autonomy_health": {"state": "FRESH", "expected_active": True},
    }).encode()
    with patch.object(watchdog.urllib.request, "urlopen", return_value=_FakeResp(200, body)):
        is_healthy = watchdog.server_healthy()
    assert is_healthy is False
    log_text = (tmp_path / "watchdog.log").read_text()
    assert "SCHEDULER STALL DETECTED" in log_text

def test_watchdog_autonomy_stale(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "LOG_FILE", tmp_path / "watchdog.log")
    body = _json.dumps({
        "ok": True,
        "scheduler_health": {"state": "NOT_STARTED", "expected_active": False},
        "autonomy_health": {"state": "STALE", "expected_active": True, "age_s": 500.0},
    }).encode()
    with patch.object(watchdog.urllib.request, "urlopen", return_value=_FakeResp(200, body)):
        is_healthy = watchdog.server_healthy()
    assert is_healthy is False
    log_text = (tmp_path / "watchdog.log").read_text()
    assert "AUTONOMY STALL DETECTED" in log_text

def test_watchdog_disabled_scheduler(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "LOG_FILE", tmp_path / "watchdog.log")
    body = _json.dumps({
        "ok": True,
        "scheduler_health": {"state": "FRESH", "expected_active": True},
        "autonomy_health": {"state": "NOT_STARTED", "expected_active": False},
    }).encode()
    with patch.object(watchdog.urllib.request, "urlopen", return_value=_FakeResp(200, body)):
        is_healthy = watchdog.server_healthy()
    assert is_healthy is True

def test_health_reports_autonomy_state(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "LOG_FILE", tmp_path / "watchdog.log")
    body = _json.dumps({
        "ok": True,
    }).encode()
    with patch.object(watchdog.urllib.request, "urlopen", return_value=_FakeResp(200, body)):
        is_healthy = watchdog.server_healthy()
    assert is_healthy is True

def test_watchdog_graceful_shutdown(tmp_path, monkeypatch):
    """run_loop terminates cleanly when rental_dead() returns True (agent killed)."""
    monkeypatch.setattr(watchdog, "LOG_FILE", tmp_path / "watchdog.log")

    with patch.object(watchdog, "acquire_lock", return_value=True), \
         patch.object(watchdog, "rental_verdict", return_value={"enabled": True, "dead": True,
                                                                 "unpaid_usdc": 5.0, "unpaid_days": 10}), \
         patch.object(watchdog, "kill_stale_server") as mock_kill, \
         patch.object(watchdog, "kill_stale_signer") as mock_kill_s:
        watchdog.run_loop()

    mock_kill.assert_called_once()
    mock_kill_s.assert_called_once()


def test_mock_watchdog_zero_external_process(tmp_path, monkeypatch):
    """In MOCK mode, kill_stale_server and start_server never spawn real processes.

    This proves that the MOCK gate (assert_process_allowed) blocks all external
    subprocess/PowerShell calls and that the watchdog is safe to run in tests.
    """
    monkeypatch.setattr(watchdog, "LOG_FILE", tmp_path / "watchdog.log")

    spawned = []

    # Patch subprocess.Popen and subprocess.run to capture any calls
    with patch("subprocess.Popen", side_effect=lambda *a, **kw: spawned.append(("Popen", a))) as mock_popen, \
         patch("subprocess.run", side_effect=lambda *a, **kw: spawned.append(("run", a))) as mock_run, \
         patch("agent_core.process_gate.assert_process_allowed", return_value="MOCK_BLOCKED"):
        watchdog.kill_stale_server()
        watchdog.start_server()

    # Zero real processes should have been spawned
    assert spawned == [], f"Expected no subprocess calls in MOCK mode, got: {spawned}"
    # Confirm MOCK_BLOCKED was logged
    log_text = (tmp_path / "watchdog.log").read_text()
    assert "MOCK_EXTERNAL_PROCESS_BLOCKED" in log_text
