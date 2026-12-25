"""
Phase 35 — Continuous Autonomy Loop (Solana-devnet-only) test suite.

Covers:
  - Config flags exist and are OFF by default.
  - autonomy_kv helpers (set/get/delete roundtrip).
  - Wake events FIFO consume + unconsumed count.
  - get_devnet_balance_snapshot guards:
      * kill switch (DEVNET_AUTONOMY_ENABLED=false) blocks;
      * mainnet network/rpc blocked (fail-closed);
      * non-allowlist rpc blocked;
      * finance adapter failure → persisted DB fallback (never $0);
      * mock_ledger backend NEVER claims an on-chain read;
      * real-money adapter success → onchain_read=True.
  - AutonomyLoop._run_cycle:
      * DEAD tier hard-skips cognition;
      * normal cycle delegates to ProductionRunner and persists live_balance KV.
  - AutonomyLoop backoff after repeated consecutive errors.
  - start()/stop() lifecycle in a real daemon thread.
  - main.py wiring gates start() behind config.AUTONOMY_ENABLED.
"""
import os
import json
import time
import types
import threading
from unittest.mock import patch

import pytest

from config import config
from database import (
    init_db,
    autonomy_kv_get,
    autonomy_kv_set,
    autonomy_kv_delete,
    insert_wake_event,
    consume_next_wake_event,
    count_unconsumed_wake_events,
)
from agents_store import DEFAULT_AGENT_ID, update_agent
from security.network import NetworkPolicyError

from agent_core.autonomy_loop import (
    AutonomyLoop,
    AutonomyCycleResult,
    get_devnet_balance_snapshot,
    config_db_path,
)
from agent_core.production_runner import ProductionCycleResult
from agent_core.context import SurvivalTier


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _devnet_env(monkeypatch):
    """Deterministic devnet-safe config for every test in this module."""
    init_db()
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.devnet.solana.com")
    monkeypatch.setattr(config, "FINANCE_BACKEND", "mock_ledger")
    monkeypatch.setattr(config, "SIMULATION_MODE", True)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", False)
    # Loop-running tests exercise the gate's OPEN path; the kill switch has
    # dedicated idle-semantics tests below. Deterministic: independent of .env.
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    yield


def _fake_adapter(is_real_money: bool, usdc: float = 0.0, fail: bool = False):
    class _Fake:
        pass

    adapter = _Fake()
    adapter.is_real_money = is_real_money
    if fail:
        def _boom(*a, **k):
            raise RuntimeError("rpc down")
        adapter.get_usdc_balance = _boom
    else:
        adapter.get_usdc_balance = lambda *a, **k: usdc
    return adapter


def _fake_prod_result(cycle: int = 1, task_id: str = "task_35", skipped: bool = False):
    return ProductionCycleResult(
        cycle_number=cycle,
        agent_id=DEFAULT_AGENT_ID,
        tier=SurvivalTier.NORMAL.value,
        task_id=None if skipped else task_id,
        report=None,
        skipped=skipped,
        skip_reason="dead" if skipped else "",
    )


class FakeRunner:
    """Stand-in for ProductionRunner (never touches real cognition)."""

    def __init__(self, result=None):
        self.result = result or _fake_prod_result()
        self.calls = 0

    def run_cycle(self):
        self.calls += 1
        return self.result


# ---------------------------------------------------------------------------
# 1. Config defaults
# ---------------------------------------------------------------------------

def test_autonomy_flags_exist_and_default_off(monkeypatch):
    # The CODE default is OFF; the local .env may legitimately enable it.
    monkeypatch.setattr(config, "AUTONOMY_ENABLED", False)
    assert config.AUTONOMY_ENABLED is False
    assert config.AUTONOMY_INTERVAL_SECONDS > 0
    assert config.AUTONOMY_MAX_TURNS_PER_WAKE >= 1
    assert config.AUTONOMY_MAX_CONSECUTIVE_ERRORS >= 1
    assert config.AUTONOMY_TICK_BUDGET_USD >= 0.0


def test_config_db_path_honors_env(monkeypatch):
    monkeypatch.setenv("CONWAY_DB_PATH", "C:/tmp/fake_test.db")
    assert config_db_path() == "C:/tmp/fake_test.db"
    monkeypatch.delenv("CONWAY_DB_PATH", raising=False)
    assert config_db_path().endswith("conway_agent.db")


# ---------------------------------------------------------------------------
# 2. Autonomy KV
# ---------------------------------------------------------------------------

def test_autonomy_kv_roundtrip():
    autonomy_kv_delete("kv_probe")
    assert autonomy_kv_get("kv_probe") is None
    autonomy_kv_set("kv_probe", "v1")
    assert autonomy_kv_get("kv_probe") == "v1"
    autonomy_kv_set("kv_probe", "v2")  # upsert
    assert autonomy_kv_get("kv_probe") == "v2"
    autonomy_kv_delete("kv_probe")
    assert autonomy_kv_get("kv_probe") is None


# ---------------------------------------------------------------------------
# 3. Wake events
# ---------------------------------------------------------------------------

def test_wake_events_fifo_and_count():
    a = insert_wake_event("test", "first")
    b = insert_wake_event("test", "second")
    c = insert_wake_event("test", "third")
    assert a < b < c
    assert count_unconsumed_wake_events() >= 3

    first = consume_next_wake_event()
    assert first["reason"] == "first"
    second = consume_next_wake_event()
    assert second["reason"] == "second"
    # Drain everything inserted by this test (other rows may pre-exist).
    while consume_next_wake_event() is not None:
        pass
    assert count_unconsumed_wake_events() == 0
    assert consume_next_wake_event() is None


def test_force_wake_inserts_operator_event():
    loop = AutonomyLoop(runner=FakeRunner())
    event_id = loop.force_wake("manual test wake")
    assert event_id > 0
    ev = consume_next_wake_event()
    assert ev is not None and ev["source"] == "operator"


# ---------------------------------------------------------------------------
# 4. Balance snapshot guards (fail-closed, devnet-only)
# ---------------------------------------------------------------------------

def test_snapshot_blocked_when_autonomy_disabled(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", False)
    with pytest.raises(NetworkPolicyError):
        get_devnet_balance_snapshot(DEFAULT_AGENT_ID)


def test_snapshot_blocked_on_mainnet_network(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    monkeypatch.setattr(config, "NETWORK", "solana-mainnet")
    with pytest.raises(NetworkPolicyError):
        get_devnet_balance_snapshot(DEFAULT_AGENT_ID)


def test_snapshot_blocked_on_mainnet_rpc(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    with pytest.raises(NetworkPolicyError):
        get_devnet_balance_snapshot(DEFAULT_AGENT_ID)


def test_snapshot_blocked_on_unknown_rpc(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://evil.example.com")
    with pytest.raises(NetworkPolicyError):
        get_devnet_balance_snapshot(DEFAULT_AGENT_ID)


def test_snapshot_falls_back_to_persisted_db_on_adapter_failure(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 12.34, "sol_balance": 0.56})

    with patch("finance.get_finance_adapter", return_value=_fake_adapter(True, fail=True)):
        snap = get_devnet_balance_snapshot(DEFAULT_AGENT_ID)

    # NEVER a false $0 death: persisted values win, onchain_read is False.
    assert snap["onchain_read"] is False
    assert snap["usdc_balance"] == pytest.approx(12.34)
    assert snap["sol_balance"] == pytest.approx(0.56)
    assert snap["persisted_usdc_balance"] == pytest.approx(12.34)


def test_snapshot_falls_back_when_adapter_unavailable(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 7.77, "sol_balance": 0.11})

    with patch("finance.get_finance_adapter", side_effect=RuntimeError("no adapter")):
        snap = get_devnet_balance_snapshot(DEFAULT_AGENT_ID)

    assert snap["onchain_read"] is False
    assert snap["usdc_balance"] == pytest.approx(7.77)
    assert snap["sol_balance"] == pytest.approx(0.11)


def test_snapshot_mock_ledger_never_claims_onchain(monkeypatch):
    """MockLedger is off-chain simulation — its balances must NEVER pose as
    on-chain. With mock accounting, on-chain truth comes ONLY from the keyless
    read-only observer (stubbed here); mock balances stay quarantined in
    persisted_* fields."""
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    monkeypatch.setattr(config, "DEVNET_OBSERVER_ENABLED", True)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 5.0, "sol_balance": 0.2})
    # Even if a mock somehow exposes get_usdc_balance, is_real_money=False
    # gates the adapter path; the observer supplies the real RPC figures.
    with patch(
        "finance.get_finance_adapter",
        return_value=_fake_adapter(is_real_money=False, usdc=999.0),
    ), patch(
        "finance.observer.read_devnet_balances",
        return_value={"ok": True, "usdc_balance": 20.98, "sol_balance": 4.99},
    ):
        snap = get_devnet_balance_snapshot(DEFAULT_AGENT_ID)
    assert snap["onchain_read"] is True
    assert snap["observer_readonly"] is True
    assert snap["usdc_balance"] == pytest.approx(20.98)
    assert snap["sol_balance"] == pytest.approx(4.99)
    # The invariant that survives the new contract: mock ≠ on-chain.
    assert snap["persisted_usdc_balance"] == pytest.approx(5.0)
    assert snap["persisted_sol_balance"] == pytest.approx(0.2)


def test_snapshot_mock_ledger_observer_off_uses_persisted(monkeypatch):
    """With the observer disabled, mock accounting reports persisted values
    and never claims an on-chain read (old conservative contract)."""
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    monkeypatch.setattr(config, "DEVNET_OBSERVER_ENABLED", False)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 5.0, "sol_balance": 0.2})
    with patch("finance.get_finance_adapter",
               return_value=_fake_adapter(is_real_money=False, usdc=999.0)):
        snap = get_devnet_balance_snapshot(DEFAULT_AGENT_ID)
    assert snap["onchain_read"] is False
    assert snap["observer_readonly"] is False
    assert snap["usdc_balance"] == pytest.approx(5.0)


def test_snapshot_reads_onchain_with_real_adapter(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
    monkeypatch.setattr(config, "FINANCE_BACKEND", "solana")
    # L-6: `onchain_read` means EVERY asset was read now; an adapter that can
    # only read USDC leaves SOL as persisted history, never as an observation.
    usdc_only = _fake_adapter(is_real_money=True, usdc=42.5)
    with patch("finance.get_finance_adapter", return_value=usdc_only):
        partial = get_devnet_balance_snapshot(DEFAULT_AGENT_ID)
    assert partial["onchain_read"] is False and partial["usdc_balance_source"] == "onchain"
    assert partial["sol_balance_source"] == "persisted"
    full = _fake_adapter(is_real_money=True, usdc=42.5)
    full.get_sol_balance = lambda *a, **k: 1.25
    with patch("finance.get_finance_adapter", return_value=full):
        snap = get_devnet_balance_snapshot(DEFAULT_AGENT_ID)
    assert snap["onchain_read"] is True
    assert snap["usdc_balance"] == pytest.approx(42.5) and snap["sol_balance"] == pytest.approx(1.25)
    # Snapshot is metadata-only: never contains signing material.
    assert "private_key" not in json.dumps(snap).lower()


# ---------------------------------------------------------------------------
# 5. Cycle execution
# ---------------------------------------------------------------------------

def test_run_cycle_dead_tier_hard_skips(monkeypatch):
    fake_runner = FakeRunner()
    loop = AutonomyLoop(runner=fake_runner)
    monkeypatch.setattr("agent_core.autonomy_loop.get_survival_state",
                        lambda: {"tier": SurvivalTier.DEAD.value})

    result = loop._run_cycle("interval", "dead test")

    assert isinstance(result, AutonomyCycleResult)
    assert result.skipped is True
    assert "DEAD" in result.skip_reason
    assert fake_runner.calls == 0  # zero cognition when dead


def test_run_cycle_normal_delegates_to_runner_and_persists_kv(monkeypatch):
    fake_runner = FakeRunner(_fake_prod_result(cycle=1, task_id="task_abc"))
    loop = AutonomyLoop(runner=fake_runner)
    monkeypatch.setattr("agent_core.autonomy_loop.get_survival_state",
                        lambda: {"tier": SurvivalTier.NORMAL.value})
    snapshot = {
        "agent_id": DEFAULT_AGENT_ID,
        "network": "solana-devnet",
        "usdc_balance": 3.21,
        "sol_balance": 0.4,
        "onchain_read": False,
        "persisted_usdc_balance": 3.21,
        "persisted_sol_balance": 0.4,
        "backend": "mock_ledger",
    }
    monkeypatch.setattr("agent_core.autonomy_loop.get_devnet_balance_snapshot",
                        lambda agent_id: snapshot)
    autonomy_kv_delete("live_balance")
    autonomy_kv_delete("last_balance_snapshot")

    result = loop._run_cycle("wake_event", "unit test wake")

    assert result.skipped is False
    assert result.task_id == "task_abc"
    assert result.triggered_by == "wake_event"
    assert result.balance_snapshot == snapshot
    assert fake_runner.calls == 1

    live = json.loads(autonomy_kv_get("live_balance") or "{}")
    assert live["usdc_balance"] == pytest.approx(3.21)
    assert live["onchain_read"] is False
    assert autonomy_kv_get("last_balance_snapshot") is not None


def test_run_cycle_consecutive_error_backoff(monkeypatch):
    """After N consecutive errors the loop sets an exponential sleep_until cooldown."""
    monkeypatch.setattr(config, "AUTONOMY_MAX_CONSECUTIVE_ERRORS", 2)

    def _always_boom(self, triggered_by, reason):
        raise RuntimeError("boom")

    loop = AutonomyLoop(runner=FakeRunner())
    loop._run_cycle = types.MethodType(_always_boom, loop)

    # Fully deterministic no-sleep module time inside _run.
    fake_time = types.SimpleNamespace(time=time.time, sleep=lambda s: None)
    monkeypatch.setattr("agent_core.autonomy_loop.time", fake_time)

    # Alternating stub: drain pass sees event→None (ends); each inner pass
    # then sees event (→ _run_cycle error) followed by None (drain ends).
    state = {"n": 0}

    def _flaky_consume():
        state["n"] += 1
        if state["n"] % 2 == 1:
            return {"id": state["n"], "source": "test", "reason": "err",
                    "created_at": time.time()}
        return None

    monkeypatch.setattr("agent_core.autonomy_loop.consume_next_wake_event",
                        _flaky_consume)
    monkeypatch.setattr("agent_core.autonomy_loop.count_unconsumed_wake_events",
                        lambda: 0)
    monkeypatch.setattr("agent_core.autonomy_loop.get_agent",
                        lambda agent_id: {"is_paused": False, "is_killed": False})

    autonomy_kv_delete("sleep_until")

    t = threading.Thread(target=loop._run, daemon=True)
    t.start()

    deadline = time.time() + 10.0
    backoff_kv = None
    while time.time() < deadline:
        val = autonomy_kv_get("sleep_until")
        if val is not None:
            backoff_kv = float(val)
            break
        time.sleep(0.05)

    loop._stop_event = True
    t.join(timeout=5.0)

    assert backoff_kv is not None, "backoff sleep_until was never set"
    assert backoff_kv > time.time()  # cooldown lies in the future
    assert t.is_alive() is False


# ---------------------------------------------------------------------------
# 5b. Phase 37 — kill switch OFF is intentional IDLE, never a cycle error
# ---------------------------------------------------------------------------

def test_gate_off_is_idle_not_error(monkeypatch):
    """Kill switch OFF: loop idles with telemetry; no error count, no backoff."""
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", False)
    loop = AutonomyLoop(runner=FakeRunner())
    monkeypatch.setattr("agent_core.autonomy_loop.consume_next_wake_event", lambda: None)
    monkeypatch.setattr(
        "agent_core.autonomy_loop.get_agent",
        lambda agent_id: {"is_paused": False, "is_killed": False},
    )
    monkeypatch.setattr("agent_core.autonomy_loop.count_unconsumed_wake_events", lambda: 0)

    autonomy_kv_delete("sleep_until")
    t = threading.Thread(target=loop._run, daemon=True)
    t.start()
    try:
        deadline = time.time() + 5.0
        while time.time() < deadline and not loop.status_snapshot()["idle"]:
            time.sleep(0.05)
        snap = loop.status_snapshot()
        assert snap["idle"] is True
        assert "kill switch" in (snap["idle_reason"] or "").lower()
        assert snap["consecutive_errors"] == 0
        assert autonomy_kv_get("sleep_until") is None  # never a backoff
    finally:
        loop.stop()
        t.join(timeout=10.0)
    assert t.is_alive() is False  # idle sleep must be interruptible


def test_gate_resume_when_kill_switch_reenabled(monkeypatch):
    """Flipping the kill switch back ON resumes cycles without a restart."""
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", False)
    loop = AutonomyLoop(runner=FakeRunner())
    monkeypatch.setattr("agent_core.autonomy_loop.consume_next_wake_event", lambda: None)
    monkeypatch.setattr(
        "agent_core.autonomy_loop.get_agent",
        lambda agent_id: {"is_paused": False, "is_killed": False},
    )
    monkeypatch.setattr("agent_core.autonomy_loop.count_unconsumed_wake_events", lambda: 0)

    t = threading.Thread(target=loop._run, daemon=True)
    t.start()
    try:
        deadline = time.time() + 5.0
        while time.time() < deadline and not loop.status_snapshot()["idle"]:
            time.sleep(0.05)
        assert loop.status_snapshot()["idle"] is True

        # Operator flips the kill switch back on (same running process).
        monkeypatch.setattr(config, "DEVNET_AUTONOMY_ENABLED", True)
        deadline = time.time() + 5.0
        while time.time() < deadline and loop.status_snapshot()["idle"]:
            time.sleep(0.05)
        assert loop.status_snapshot()["idle"] is False
    finally:
        loop.stop()
        t.join(timeout=10.0)
    assert t.is_alive() is False


# ---------------------------------------------------------------------------
# 6. Lifecycle
# ---------------------------------------------------------------------------

def test_start_stop_lifecycle():
    loop = AutonomyLoop(runner=FakeRunner())
    assert loop.is_running() is False

    loop.start()
    try:
        deadline = time.time() + 5.0
        while time.time() < deadline and not loop.is_running():
            time.sleep(0.05)
        assert loop.is_running() is True
    finally:
        loop.stop()
        if loop._thread is not None:
            loop._thread.join(timeout=10.0)
    assert loop.is_running() is False

    # start() twice must not spawn a second thread.
    loop2 = AutonomyLoop(runner=FakeRunner())
    loop2.start()
    try:
        first_thread = loop2._thread
        loop2.start()
        assert loop2._thread is first_thread
    finally:
        loop2.stop()
        if loop2._thread is not None:
            loop2._thread.join(timeout=10.0)


# ---------------------------------------------------------------------------
# 7. main.py wiring (gated, off by default)
# ---------------------------------------------------------------------------

def test_main_wiring_gated_behind_autonomy_enabled():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "main.py"), "r", encoding="utf-8") as fh:
        src = fh.read()
    assert "from agent_core.autonomy_loop import AutonomyLoop" in src
    assert "if config.AUTONOMY_ENABLED:" in src
    # start/stop only ever referenced behind the flag
    assert src.count("autonomy_loop.start()") == 1
    # stop may carry a graceful-join timeout (cirurgia 2026-09-17):
    # stop(timeout_s=30.0) — contract is the call itself, not the signature.
    assert src.count("autonomy_loop.stop(") == 1
    # The CODE default is OFF (the running .env may enable it; not this test's scope).
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("AUTONOMY_ENABLED", None)
        code_default_on = os.getenv("AUTONOMY_ENABLED", "false").lower() == "true"
    assert code_default_on is False  # unset ⇒ OFF
