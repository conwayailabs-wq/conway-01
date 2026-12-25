"""Row 9 — wake events end to end on the real loop thread.

force_wake (LEGACY mode) -> autonomy_wake_events row -> AutonomyLoop._run thread
consumes it -> one cycle runs with triggered_by="wake_event" and the operator's
reason. A paused agent never consumes the event (no cognition while paused).
"""
import threading
import time
import types

import pytest

from config import config
from database import (
    consume_next_wake_event,
    count_unconsumed_wake_events,
    init_db,
)
from agent_core.autonomy_loop import AutonomyLoop

_real_sleep = time.sleep


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    init_db()
    monkeypatch.setattr(config, "AUTONOMY_SCHEDULING_MODE", "LEGACY")
    monkeypatch.setattr(config, "AUTONOMY_INTERVAL_SECONDS", 3600)
    monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", False)
    monkeypatch.setattr(
        "agent_core.autonomy_loop.time",
        types.SimpleNamespace(time=time.time, sleep=lambda s: _real_sleep(0.01)),
    )
    while consume_next_wake_event():
        pass
    yield
    while consume_next_wake_event():
        pass


def _start(monkeypatch, paused: bool):
    loop = AutonomyLoop()
    cycles = []

    def _record(self, triggered_by, reason):
        cycles.append((triggered_by, reason))
        return types.SimpleNamespace(report=None, skip_reason="")

    loop._run_cycle = types.MethodType(_record, loop)
    loop._handle_autonomy_gate = lambda: False
    loop._hold_legacy_authority = lambda: True
    monkeypatch.setattr(
        "agent_core.autonomy_loop.get_agent",
        lambda agent_id: {"is_paused": paused, "is_killed": False},
    )
    monkeypatch.setattr("agent_core.autonomy_loop.autonomy_kv_get", lambda key: None)
    thread = threading.Thread(target=loop._run, daemon=True)
    thread.start()
    _real_sleep(0.3)  # let the start-up drain of stale events finish
    return loop, thread, cycles


def _stop(loop, thread):
    loop._stop_event = True
    thread.join(timeout=5.0)
    assert thread.is_alive() is False


def test_force_wake_runs_one_cycle_on_the_loop_thread(monkeypatch):
    loop, thread, cycles = _start(monkeypatch, paused=False)
    try:
        event_id = loop.force_wake("operator e2e wake")
        assert isinstance(event_id, int) and event_id > 0
        deadline = time.time() + 5.0
        while time.time() < deadline and not cycles:
            _real_sleep(0.02)
    finally:
        _stop(loop, thread)
    assert cycles == [("wake_event", "operator e2e wake")]
    assert count_unconsumed_wake_events() == 0


def test_paused_agent_never_consumes_wake_event(monkeypatch):
    loop, thread, cycles = _start(monkeypatch, paused=True)
    try:
        loop.force_wake("must wait while paused")
        _real_sleep(0.5)
    finally:
        _stop(loop, thread)
    assert cycles == []
    assert count_unconsumed_wake_events() == 1
