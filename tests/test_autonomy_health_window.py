"""Autonomy health window vs a slow local-LLM cycle (2026-10-14 audit).

The fixed 180s FRESH window was shorter than one qwen3:8b cycle (280-336s in
soak5/6). scripts/watchdog.py restarts the server on STALE, so every LLM cycle
would be killed mid-turn. The window now covers interval + warm-up +
max_steps x AGENT_STEP_TIMEOUT_SEC + slack, and AUTONOMY_STALE_AFTER_SEC
overrides it.
"""
import json
import time

import pytest

from api import routes_status


@pytest.fixture
def last_cycle(monkeypatch):
    """Drive healthcheck() with a last_cycle row of a given age (no real DB)."""
    import database
    # Import before patching get_db: a module first imported under the patch
    # would bind the fake for good (`from database import get_db`).
    import agent_core.autonomy_loop  # noqa: F401
    import agent_core.scheduler_liveness  # noqa: F401

    class _Conn:
        def __init__(self, age):
            self.age = age

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, *a, **k):
            row = {"value": json.dumps({"at": time.time() - self.age})}
            return type("C", (), {"fetchone": lambda _s: row})()

    monkeypatch.setattr(routes_status, "get_agent_state", lambda: {"status": "PAUSED"})
    monkeypatch.setenv("DATABASE_URL", "sqlite:///mock")
    for k in ("AUTONOMY_STALE_AFTER_SEC", "OLLAMA_WARMUP_TIMEOUT_SEC"):
        monkeypatch.delenv(k, raising=False)

    def _state(age):
        monkeypatch.setattr(database, "get_db", lambda: _Conn(age))
        return routes_status.healthcheck()["autonomy_health"]["state"]

    return _state


def test_slow_llm_cycle_is_fresh_with_300s_step_timeout(last_cycle, monkeypatch):
    monkeypatch.setenv("AGENT_STEP_TIMEOUT_SEC", "300")
    # soak6 max cycle 336s + 60s interval: must not trigger a watchdog restart.
    assert last_cycle(400) == "FRESH"
    assert routes_status.autonomy_stale_after_s() >= 60 + 120 + 5 * 300


def test_dead_loop_still_goes_stale(last_cycle, monkeypatch):
    monkeypatch.setenv("AGENT_STEP_TIMEOUT_SEC", "300")
    assert last_cycle(routes_status.autonomy_stale_after_s() + 1) == "STALE"


def test_override_and_floor(last_cycle, monkeypatch):
    monkeypatch.setenv("AUTONOMY_STALE_AFTER_SEC", "200")
    assert last_cycle(199) == "FRESH"
    assert last_cycle(201) == "STALE"
    monkeypatch.delenv("AUTONOMY_STALE_AFTER_SEC")
    monkeypatch.setenv("AGENT_STEP_TIMEOUT_SEC", "1")
    monkeypatch.setenv("OLLAMA_WARMUP_TIMEOUT_SEC", "1")
    monkeypatch.setattr(routes_status.config, "AUTONOMY_INTERVAL_SECONDS", 1, raising=False)
    assert routes_status.autonomy_stale_after_s() == 180.0   # never tighter than before


@pytest.mark.parametrize("bad", ["abc", "-5", "0", "inf", "nan"])
def test_bad_values_fall_back(monkeypatch, bad):
    monkeypatch.setenv("AUTONOMY_STALE_AFTER_SEC", bad)
    monkeypatch.setenv("AGENT_STEP_TIMEOUT_SEC", bad)
    v = routes_status.autonomy_stale_after_s()
    assert 180.0 <= v < float("inf")
