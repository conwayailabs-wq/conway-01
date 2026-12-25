"""
tests/test_watchdog.py
======================
Sprint R-OPS — Watchdog unit tests (all mocked: no network, no processes).

Contract under test:
  - server_healthy: True iff /api/health returns 200; network errors = False.
  - restart_server: kills stale processes, starts server, waits for recovery.
  - run_loop: unhealthy -> restart; healthy -> no restart; lock prevents
    a second watchdog instance.
  - log(): appends timestamped lines (best-effort, never raises).
"""
from __future__ import annotations

import sys
from unittest.mock import MagicMock, patch

import pytest

from scripts import watchdog


@pytest.fixture(autouse=True)
def _isolate_watchdog_log(tmp_path, monkeypatch):
    """Never let the suite write into the PRODUCTION logs/watchdog.log.

    Regression (audit 2026-09-17): run_loop tests call log() with MOCKED
    verdicts, so the real file received fake supervision lines such as
    "RENT DEAD — creator invoice unpaid past grace (unpaid=$None days=None)"
    — a fabricated agent death sitting next to real history, while the actual
    investigation was reading that very log to reconstruct the :8443 signer
    outage. Test output must never contaminate forensic evidence.
    """
    monkeypatch.setattr(watchdog, "LOG_FILE", tmp_path / "watchdog.log")
    monkeypatch.setattr(watchdog, "_signer_backoff_until", 0.0)
    monkeypatch.setattr(watchdog, "_signer_consecutive_fails", 0)


# ── server_healthy ──────────────────────────────────────────────────────────


class _FakeResponse:
    def __init__(self, status, body=b"{}"):
        self.status = status
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_healthy_when_200():
    with patch.object(watchdog.urllib.request, "urlopen",
                      return_value=_FakeResponse(200)):
        assert watchdog.server_healthy() is True


def test_unhealthy_when_non_200():
    with patch.object(watchdog.urllib.request, "urlopen",
                      return_value=_FakeResponse(503)):
        assert watchdog.server_healthy() is False


def test_unhealthy_on_network_error():
    import urllib.error
    with patch.object(watchdog.urllib.request, "urlopen",
                      side_effect=urllib.error.URLError("refused")):
        assert watchdog.server_healthy() is False


# ── restart_server ──────────────────────────────────────────────────────────


def test_restart_recovers_after_start():
    with patch.object(watchdog, "kill_stale_server") as kill, \
         patch.object(watchdog, "start_server") as start, \
         patch.object(watchdog, "server_healthy",
                      side_effect=[False, True]):
        assert watchdog.restart_server() is True
    kill.assert_called_once()
    start.assert_called_once()


def test_restart_reports_failure_when_never_recovers():
    with patch.object(watchdog, "kill_stale_server"), \
         patch.object(watchdog, "start_server"), \
         patch.object(watchdog, "server_healthy", return_value=False), \
         patch.object(watchdog.time, "sleep"), \
         patch.object(watchdog, "STARTUP_TIMEOUT_S", 0):
        assert watchdog.restart_server() is False


# ── run_loop ────────────────────────────────────────────────────────────────


def test_run_loop_restarts_when_unhealthy(monkeypatch):
    monkeypatch.setattr(watchdog, "acquire_lock", lambda: True)
    calls = {"n": 0}

    def fake_sleep(_seconds):
        calls["n"] += 1
        if calls["n"] >= 2:  # stop after two iterations
            raise KeyboardInterrupt

    monkeypatch.setattr(watchdog.time, "sleep", fake_sleep)
    monkeypatch.setattr(watchdog, "server_healthy", lambda: False)
    monkeypatch.setattr(watchdog, "signer_healthy", lambda: True)
    restart = MagicMock()
    monkeypatch.setattr(watchdog, "restart_server", restart)
    with pytest.raises(KeyboardInterrupt):
        watchdog.run_loop()
    # one restart per unhealthy iteration (2 iterations -> 2 restarts)
    assert restart.call_count == 2


def test_run_loop_no_restart_when_healthy(monkeypatch):
    monkeypatch.setattr(watchdog, "acquire_lock", lambda: True)
    calls = {"n": 0}

    def fake_sleep(_seconds):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(watchdog.time, "sleep", fake_sleep)
    monkeypatch.setattr(watchdog, "server_healthy", lambda: True)
    monkeypatch.setattr(watchdog, "signer_healthy", lambda: True)
    restart = MagicMock()
    monkeypatch.setattr(watchdog, "restart_server", restart)
    with pytest.raises(KeyboardInterrupt):
        watchdog.run_loop()
    restart.assert_not_called()


def test_lock_prevents_second_instance(monkeypatch):
    # Bind an ephemeral port so this test never collides with a LIVE watchdog
    # that may already hold LOCK_PORT (8765) on the dev machine.
    import socket

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    free_port = probe.getsockname()[1]
    probe.close()
    monkeypatch.setattr(watchdog, "LOCK_PORT", free_port)

    assert watchdog.acquire_lock() is True
    try:
        assert watchdog.acquire_lock() is False  # port already bound
    finally:
        if watchdog._lock_socket is not None:
            watchdog._lock_socket.close()
            watchdog._lock_socket = None


def test_lock_uses_exclusive_addruse_regression_windows(monkeypatch):
    """Regression: Windows allows double-bind without SO_EXCLUSIVEADDRUSE."""
    created = {}

    class FakeSock:
        def setsockopt(self, level, opt, val):
            created["opts"] = (level, opt, val)

        def bind(self, addr):
            created["addr"] = addr

        def listen(self, _n):
            pass

        def close(self):
            pass

    monkeypatch.setattr(watchdog.socket, "socket", lambda *a, **k: FakeSock())
    monkeypatch.setattr(watchdog.socket, "SO_EXCLUSIVEADDRUSE", 9999,
                        raising=False)
    assert watchdog.acquire_lock() is True
    assert created["opts"] == (watchdog.socket.SOL_SOCKET, 9999, 1)
    watchdog._lock_socket = None  # FakeSock, nothing to really close


# ── log() ───────────────────────────────────────────────────────────────────


def test_log_appends_timestamped_line(tmp_path, monkeypatch):
    target = tmp_path / "watchdog.log"
    monkeypatch.setattr(watchdog, "LOG_FILE", target)
    watchdog.log("hello world")
    content = target.read_text(encoding="utf-8")
    assert "hello world" in content
    assert content.startswith("[")


def test_log_never_raises_on_bad_path(monkeypatch):
    from pathlib import Path

    monkeypatch.setattr(watchdog, "LOG_FILE", Path("Z:/nope/x.log"))
    watchdog.log("should not crash")  # no exception expected


# ── signer supervision (forensic 2026-09-17) ─────────────────────────────────
#
# The signer is the agent's ONLY way to move value on-chain. It died on
# 09/Sep and nothing noticed for 8 days: /api/health stayed green while every
# mainnet action failed with "connection refused" on :8443. These tests pin the
# new contract: the watchdog probes :8443 and RESTARTS it, with the same rigor
# it applies to the server.


def test_signer_healthy_when_serving():
    with patch.object(watchdog.urllib.request, "urlopen",
                      return_value=_FakeResponse(200)):
        assert watchdog.signer_healthy() is True


def test_signer_healthy_on_401_auth_on():
    """401 is the DESIGNED answer: alive listener + auth ON (P0-1)."""
    import urllib.error
    err = urllib.error.HTTPError(watchdog.SIGNER_URL, 401, "unauthorized", {}, None)
    with patch.object(watchdog.urllib.request, "urlopen", side_effect=err):
        assert watchdog.signer_healthy() is True


def test_signer_down_on_connection_refused():
    """The exact production symptom: nothing listening on :8443."""
    import urllib.error
    with patch.object(watchdog.urllib.request, "urlopen",
                      side_effect=urllib.error.URLError("refused")):
        assert watchdog.signer_healthy() is False


def test_signer_down_on_5xx():
    """A 500 means the process is up but broken — that must NOT read as healthy."""
    import urllib.error
    err = urllib.error.HTTPError(watchdog.SIGNER_URL, 500, "boom", {}, None)
    with patch.object(watchdog.urllib.request, "urlopen", side_effect=err):
        assert watchdog.signer_healthy() is False


def test_restart_signer_recovers():
    with patch.object(watchdog, "kill_stale_signer") as kill, \
         patch.object(watchdog, "start_signer") as start, \
         patch.object(watchdog, "signer_healthy", side_effect=[False, True]), \
         patch.object(watchdog.time, "sleep"):
        assert watchdog.restart_signer() is True
    kill.assert_called_once()
    start.assert_called_once()


def test_restart_signer_reports_failure():
    with patch.object(watchdog, "kill_stale_signer"), \
         patch.object(watchdog, "start_signer"), \
         patch.object(watchdog, "signer_healthy", return_value=False), \
         patch.object(watchdog.time, "sleep"), \
         patch.object(watchdog, "STARTUP_TIMEOUT_S", 0):
        assert watchdog.restart_signer() is False


def test_run_loop_restarts_signer_when_down(monkeypatch):
    monkeypatch.setattr(watchdog, "acquire_lock", lambda: True)
    monkeypatch.setattr(watchdog, "rental_verdict", lambda: {})
    monkeypatch.setattr(watchdog, "server_healthy", lambda: True)
    monkeypatch.setattr(watchdog, "signer_healthy", lambda: False)
    calls = {"n": 0}

    def fake_sleep(_seconds):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(watchdog.time, "sleep", fake_sleep)
    restart = MagicMock()
    monkeypatch.setattr(watchdog, "restart_signer", restart)
    with pytest.raises(KeyboardInterrupt):
        watchdog.run_loop()
    assert restart.call_count == 2  # one rescue attempt per iteration


def test_run_loop_leaves_healthy_signer_alone(monkeypatch):
    monkeypatch.setattr(watchdog, "acquire_lock", lambda: True)
    monkeypatch.setattr(watchdog, "rental_verdict", lambda: {})
    monkeypatch.setattr(watchdog, "server_healthy", lambda: True)
    monkeypatch.setattr(watchdog, "signer_healthy", lambda: True)
    calls = {"n": 0}

    def fake_sleep(_seconds):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(watchdog.time, "sleep", fake_sleep)
    restart = MagicMock()
    monkeypatch.setattr(watchdog, "restart_signer", restart)
    with pytest.raises(KeyboardInterrupt):
        watchdog.run_loop()
    restart.assert_not_called()


def test_rent_dead_kills_server_and_signer(monkeypatch):
    """Dead agent: stop supervision AND take the hot-key signer down with it."""
    monkeypatch.setattr(watchdog, "acquire_lock", lambda: True)
    monkeypatch.setattr(watchdog, "rental_verdict",
                        lambda: {"enabled": True, "dead": True})
    kill_server = MagicMock()
    kill_signer = MagicMock()
    monkeypatch.setattr(watchdog, "kill_stale_server", kill_server)
    monkeypatch.setattr(watchdog, "kill_stale_signer", kill_signer)
    watchdog.run_loop()  # returns instead of looping
    kill_server.assert_called_once()
    kill_signer.assert_called_once()


# ─ gateway supervision (Phase PUB-1) ───────────────────────────────────────
# The storefront is the ONLY revenue surface. Started by hand until 2026-09-18,
# it could die while /api/health kept answering 200 — the same blind spot the
# 8-day signer outage exposed. It must therefore be supervised, and only when
# the operator enabled it.


def test_gateway_enabled_prefers_process_env(monkeypatch):
    """Precedence mirrors config.py: the process env wins over .secrets/.env."""
    monkeypatch.setenv("GATEWAY_ENABLED", "true")
    assert watchdog.gateway_enabled() is True
    monkeypatch.setenv("GATEWAY_ENABLED", "false")
    assert watchdog.gateway_enabled() is False


def test_gateway_enabled_falls_back_to_the_secrets_file(tmp_path, monkeypatch):
    """With no OS env var the operator's .env decides (the real deployment)."""
    monkeypatch.delenv("GATEWAY_ENABLED", raising=False)
    monkeypatch.setattr(watchdog, "ROOT", tmp_path)
    secrets = tmp_path / ".secrets"
    secrets.mkdir()
    (secrets / ".env").write_text(
        "# comment\nGATEWAY_ENABLED=true\n", encoding="utf-8")
    assert watchdog.gateway_enabled() is True


def test_gateway_disabled_when_no_signal_at_all(tmp_path, monkeypatch):
    """Fail-closed: a missing file/flag never starts supervising a gateway."""
    monkeypatch.delenv("GATEWAY_ENABLED", raising=False)
    monkeypatch.setattr(watchdog, "ROOT", tmp_path)
    assert watchdog.gateway_enabled() is False


def test_gateway_healthy_when_allowlisted_route_answers():
    with patch.object(watchdog.urllib.request, "urlopen",
                      return_value=_FakeResponse(200)):
        assert watchdog.gateway_healthy() is True


def test_gateway_still_healthy_when_a_route_is_blocked_by_policy():
    """403 = policy working, NOT an outage: never restart over a blocked route."""
    import urllib.error
    err = urllib.error.HTTPError(watchdog.GATEWAY_PROBE_URL, 403, "forbidden", {}, None)
    with patch.object(watchdog.urllib.request, "urlopen", side_effect=err):
        assert watchdog.gateway_healthy() is True


def test_gateway_unhealthy_on_5xx():
    import urllib.error
    err = urllib.error.HTTPError(watchdog.GATEWAY_PROBE_URL, 500, "boom", {}, None)
    with patch.object(watchdog.urllib.request, "urlopen", side_effect=err):
        assert watchdog.gateway_healthy() is False


def test_gateway_unhealthy_on_connection_refused():
    """Nothing listening on :8787 — the exact symptom of a dead storefront."""
    import urllib.error
    with patch.object(watchdog.urllib.request, "urlopen",
                      side_effect=urllib.error.URLError("refused")):
        assert watchdog.gateway_healthy() is False


def test_restart_gateway_recovers():
    with patch.object(watchdog, "kill_stale_gateway") as kill, \
         patch.object(watchdog, "start_gateway") as start, \
         patch.object(watchdog, "gateway_healthy", side_effect=[False, True]), \
         patch.object(watchdog.time, "sleep"):
        assert watchdog.restart_gateway() is True
    kill.assert_called_once()
    start.assert_called_once()


def test_restart_gateway_reports_failure():
    with patch.object(watchdog, "kill_stale_gateway"), \
         patch.object(watchdog, "start_gateway"), \
         patch.object(watchdog, "gateway_healthy", return_value=False), \
         patch.object(watchdog.time, "sleep"), \
         patch.object(watchdog, "STARTUP_TIMEOUT_S", 0):
        assert watchdog.restart_gateway() is False


def _loop_until_interrupt(monkeypatch, iterations: int = 2):
    """Run the supervision loop for N iterations, then break out."""
    # Backoff state is module-global; start each loop test from a clean slate.
    monkeypatch.setattr(watchdog, "_gateway_backoff_until", 0.0)
    monkeypatch.setattr(watchdog, "_gateway_consecutive_fails", 0)
    monkeypatch.setattr(watchdog, "acquire_lock", lambda: True)
    monkeypatch.setattr(watchdog, "rental_verdict", lambda: {})
    monkeypatch.setattr(watchdog, "server_healthy", lambda: True)
    monkeypatch.setattr(watchdog, "signer_healthy", lambda: True)
    monkeypatch.setattr(watchdog.time, "sleep", _raise_after(iterations))
    restart = MagicMock()
    monkeypatch.setattr(watchdog, "restart_gateway", restart)
    return restart


def _raise_after(iterations: int):
    calls = {"n": 0}

    def fake_sleep(_seconds):
        calls["n"] += 1
        if calls["n"] >= iterations:
            raise KeyboardInterrupt

    return fake_sleep


def test_run_loop_restarts_gateway_when_enabled_and_down(monkeypatch):
    monkeypatch.setattr(watchdog, "gateway_enabled", lambda: True)
    monkeypatch.setattr(watchdog, "gateway_healthy", lambda: False)
    restart = _loop_until_interrupt(monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        watchdog.run_loop()
    assert restart.call_count == 2  # one rescue attempt per iteration


def test_run_loop_leaves_a_disabled_gateway_alone(monkeypatch):
    """Fail-closed: with the flag off the watchdog never touches :8787, even
    when nothing answers there (the default test baseline)."""
    monkeypatch.setattr(watchdog, "gateway_enabled", lambda: False)
    monkeypatch.setattr(watchdog, "gateway_healthy", lambda: False)
    restart = _loop_until_interrupt(monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        watchdog.run_loop()
    restart.assert_not_called()


def test_run_loop_leaves_a_healthy_gateway_alone(monkeypatch):
    monkeypatch.setattr(watchdog, "gateway_enabled", lambda: True)
    monkeypatch.setattr(watchdog, "gateway_healthy", lambda: True)
    restart = _loop_until_interrupt(monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        watchdog.run_loop()
    restart.assert_not_called()


# ─ console window suppression ─────────────────────────────────────────────


def test_no_window_flag_matches_the_windows_constant():
    """NO_WINDOW is CREATE_NO_WINDOW where it exists, a no-op otherwise."""
    if hasattr(watchdog.subprocess, "CREATE_NO_WINDOW"):
        assert watchdog.NO_WINDOW == watchdog.subprocess.CREATE_NO_WINDOW
    else:
        assert watchdog.NO_WINDOW == 0


def test_kill_helpers_spawn_no_visible_console(monkeypatch):
    """Forensic 2026-09-18: the scheduled task launches the watchdog through
    pythonw.exe, i.e. with NO console. A console-less parent hands every
    console child a NEW VISIBLE console window unless CREATE_NO_WINDOW is
    passed — so every supervised restart (the signer was restarting roughly
    every 20 minutes) opened PowerShell windows on the operator's desktop and
    they piled up. All three powershell helpers must request the flag.
    """
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return MagicMock(returncode=0)

    fake_subprocess = MagicMock()
    fake_subprocess.run = fake_run
    monkeypatch.setattr(watchdog, "subprocess", fake_subprocess)
    monkeypatch.setitem(sys.modules, "psutil", None)

    watchdog.kill_stale_server()
    watchdog.kill_stale_signer()
    watchdog.kill_stale_gateway()

    assert [cmd[0] for cmd, _ in calls] == ["powershell"] * 3
    for _, kwargs in calls:
        assert kwargs.get("creationflags") == watchdog.NO_WINDOW


def test_start_signer_preserves_pq_transport_flags(tmp_path, monkeypatch):
    sec_dir = tmp_path / "sec"
    sec_dir.mkdir()
    (sec_dir / "signer_pq_transport.json").write_text("{}", encoding="utf-8")
    (sec_dir / "signer_policy.json").write_text("{}", encoding="utf-8")
    (sec_dir / "signer.key").write_text("k", encoding="utf-8")
    fake_root = tmp_path / "repo"
    (fake_root / ".secrets").mkdir(parents=True)
    (fake_root / ".secrets" / ".env").write_text(
        "MAINNET_SIGNER_PQ_TRANSPORT_REQUIRED=true\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(watchdog, "ROOT", fake_root)
    monkeypatch.setenv("CONWAY_SECRETS_DIR", str(sec_dir))
    monkeypatch.delenv("SIGNER_PQ_TRANSPORT_REQUIRED", raising=False)
    monkeypatch.delenv("SIGNER_PQ_TRANSPORT_KEY_FILE", raising=False)
    monkeypatch.delenv("MAINNET_SIGNER_PQ_TRANSPORT_REQUIRED", raising=False)

    captured = {}

    def _fake_popen(*args, **kwargs):
        captured["env"] = kwargs.get("env", {})
        return MagicMock()

    monkeypatch.setattr(watchdog.subprocess, "Popen", _fake_popen)
    with patch("agent_core.process_gate.assert_process_allowed", return_value=None):
        watchdog.start_signer()

    assert captured["env"]["SIGNER_PQ_TRANSPORT_KEY_FILE"] == str(sec_dir / "signer_pq_transport.json")
    assert captured["env"]["SIGNER_PQ_TRANSPORT_REQUIRED"] == "true"


def test_run_loop_skips_when_controlled_restart_lock_active(tmp_path, monkeypatch):
    lock_file = tmp_path / ".conway_restarting.lock"
    lock_file.write_text("9999", encoding="utf-8")
    monkeypatch.setattr(watchdog, "_RESTART_LOCK_FILE", lock_file)
    monkeypatch.setattr(watchdog, "acquire_lock", lambda: True)
    restart_srv = MagicMock()
    restart_gw = MagicMock()
    monkeypatch.setattr(watchdog, "restart_server", restart_srv)
    monkeypatch.setattr(watchdog, "restart_gateway", restart_gw)
    monkeypatch.setattr(watchdog.time, "sleep", _raise_after(1))
    with pytest.raises(KeyboardInterrupt):
        watchdog.run_loop()
    restart_srv.assert_not_called()
    restart_gw.assert_not_called()


def test_run_loop_resets_gateway_backoff_when_server_recovers(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "_RESTART_LOCK_FILE", tmp_path / "nonexistent_lock_file")
    monkeypatch.setattr(watchdog, "gateway_enabled", lambda: True)
    monkeypatch.setattr(watchdog, "gateway_healthy", lambda: False)
    monkeypatch.setattr(watchdog, "_gateway_backoff_until", 9e12)
    monkeypatch.setattr(watchdog, "_gateway_consecutive_fails", 4)
    monkeypatch.setattr(watchdog, "acquire_lock", lambda: True)
    monkeypatch.setattr(watchdog, "rental_verdict", lambda: {})
    monkeypatch.setattr(watchdog, "server_healthy", lambda: True)
    monkeypatch.setattr(watchdog, "signer_healthy", lambda: True)
    monkeypatch.setattr(watchdog.time, "sleep", _raise_after(1))
    restart_gw = MagicMock()
    monkeypatch.setattr(watchdog, "restart_gateway", restart_gw)
    with pytest.raises(KeyboardInterrupt):
        watchdog.run_loop()
    restart_gw.assert_called_once()
    assert watchdog._gateway_backoff_until == 0.0


def test_start_signer_skips_fast_on_acl_isolation(tmp_path, monkeypatch):
    sec_dir = tmp_path / "conway-secrets"
    sec_dir.mkdir()
    (sec_dir / "signer.key").write_text("k", encoding="utf-8")
    monkeypatch.setenv("CONWAY_SECRETS_DIR", str(sec_dir))
    monkeypatch.setattr(watchdog, "_signer_consecutive_fails", 0)
    monkeypatch.setattr(watchdog, "_signer_backoff_until", 0.0)

    def _deny_open(path, *a, **kw):
        raise PermissionError("ACL isolation active")

    monkeypatch.setattr("builtins.open", _deny_open)
    with patch("agent_core.process_gate.assert_process_allowed", return_value=None), \
         patch.object(watchdog.subprocess, "Popen") as mock_popen, \
         patch.object(watchdog, "kill_stale_signer"), \
         patch.object(watchdog.time, "sleep") as mock_sleep:
        assert watchdog.start_signer() is False
        assert watchdog.restart_signer() is False
        mock_popen.assert_not_called()
        assert watchdog._signer_consecutive_fails == 1
        assert watchdog._signer_backoff_until > 0.0
        # Only the initial 1s port settle sleep runs, never the 90s startup wait
        assert mock_sleep.call_count == 1

