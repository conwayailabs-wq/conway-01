"""Block 5 — DEVNET end-to-end safety + multi-cycle soak with restart.

Never touches mainnet: devnet config, mock ledger, simulation on, no broadcast;
temp DB; the real ProductionRunner/AgentCore with the deterministic decider
(Ollama is exercised only by the opt-in test at the bottom).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def devnet(tmp_path, monkeypatch):
    import database
    from config import config

    db = tmp_path / "soak.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    database.init_db()
    for k, v in {"NETWORK": "solana-devnet", "SOLANA_RPC_URL": "https://api.devnet.solana.com",
                 "FINANCE_BACKEND": "mock_ledger", "SIMULATION_MODE": True, "ALLOW_ONCHAIN_BROADCAST": False,
                 "DEVNET_AUTONOMY_ENABLED": True, "TRADING_ENGINE_ENABLED": False, "SELF_CODING_ENABLED": False,
                 "MEMECOIN_LAUNCH_ENABLED": False, "PROFIT_AUTO_REMIT_ENABLED": False, "ARBITRAGE_SCAN_ENABLED": False,
                 "LP_FARMING_ENABLED": False, "HERALD_ENABLED": False, "LEARNING_ANCHOR_ENABLED": False,
                 "GAS_REFILL_ENABLED": False, "RECONCILIATION_AUTO_REFRESH": False}.items():
        monkeypatch.setattr(config, k, v, raising=False)
    normal = lambda *a, **k: {"tier": "NORMAL", "runway": 30.0}  # noqa: E731
    monkeypatch.setattr("agent_core.autonomy_loop.get_survival_state", normal)
    monkeypatch.setattr("agent_core.production_runner.get_survival_state", normal)
    monkeypatch.setattr("agent_core.autonomy_loop.get_devnet_balance_snapshot",
                        lambda agent_id: {"usdc_balance": 5.0, "sol_balance": 0.1, "onchain_read": False,
                                          "backend": "mock_ledger", "network": "solana-devnet"})
    yield db


def _counts():
    from database import get_db

    with get_db() as conn:
        mem = conn.execute("SELECT COUNT(*) FROM agent_memory_v3").fetchone()[0]
        tx = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        has_ops = conn.execute("SELECT 1 FROM sqlite_master WHERE name='signer_operations'").fetchone()
        ops = conn.execute("SELECT COUNT(*) FROM signer_operations").fetchone()[0] if has_ops else 0
        st = conn.execute("SELECT active_cycle_status FROM scheduling_authority WHERE id=1").fetchone()[0]
    return mem, tx, ops, st


def test_startup_imports_and_validates_without_touching_the_network(tmp_path):
    import config as config_module

    # An operator shell: none of the flags pytest's conftest injects into os.environ.
    injected = set(config_module.SANDBOX_SAFE_VALUES) | {"NETWORK", "SIMULATION_MODE", "ALLOW_ONCHAIN_BROADCAST",
                                                          "FINANCE_BACKEND", "SOLANA_RPC_URL"}
    env = {k: v for k, v in os.environ.items() if k not in injected}
    env.update(
        CONWAY_DB_PATH=str(tmp_path / "boot.db"),
        AUTONOMY_ENABLED="false",
        RECONCILIATION_AUTO_REFRESH="false",
        NETWORK="solana-devnet",
        SOLANA_RPC_URL="https://api.devnet.solana.com",
        SIMULATION_MODE="true",
        ALLOW_ONCHAIN_BROADCAST="false",
        FINANCE_BACKEND="mock_ledger",
    )
    code = ("import main; from config import config; "
            "assert config.NETWORK == 'solana-devnet' and config.SIMULATION_MODE and not config.ALLOW_ONCHAIN_BROADCAST; "
            "assert not config.SELF_CODING_ENABLED; "
            "assert not main.autonomy_loop.is_running(); "
            "print('BOOT_OK', config.LLM_PROVIDER)")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    assert out.returncode == 0, out.stderr[-2000:]
    assert "BOOT_OK" in out.stdout


def test_soak_multiple_cycles_restart_and_single_authority(devnet):
    from agent_core.autonomy_loop import AutonomyLoop
    from agent_core.memory import get_recent_memories
    from agents_store import DEFAULT_AGENT_ID

    mem0, tx0, ops0, _ = _counts()
    first = AutonomyLoop()
    assert first._hold_legacy_authority()
    for i in range(6):
        res = first._run_cycle("interval", f"soak {i}")
        assert not res.skipped, res.skip_reason                 # think/decide/tool/persist ran
        assert _counts()[3] == "NO_ACTIVE_CYCLE"                # cycle registry released every time
    mem1 = _counts()[0]
    assert mem1 > mem0                                          # memory persisted

    second = AutonomyLoop()                                     # "restart" while the first still holds the lease
    assert second._hold_legacy_authority() is False
    from database import get_db

    with get_db() as conn:                                      # first process dies: its lease lapses
        conn.execute("UPDATE scheduling_authority SET lease_until = ? WHERE id = 1", (time.time() - 1,))
        conn.commit()
    assert second._hold_legacy_authority() is True
    assert get_recent_memories(DEFAULT_AGENT_ID, limit=5)        # the new process sees the old memory
    for i in range(3):
        assert not second._run_cycle("interval", f"after restart {i}").skipped
    assert first._hold_legacy_authority() is False              # the old owner can never come back silently
    mem2, tx2, ops2, st = _counts()
    assert mem2 > mem1 and st == "NO_ACTIVE_CYCLE"
    assert tx2 == tx0 and ops2 == ops0                          # no financial operation was created by the soak


def test_soak_crash_mid_cycle_requires_operator_recovery(devnet):
    from agent_core.autonomy_loop import AutonomyLoop
    from database import get_db

    a = AutonomyLoop()
    a._hold_legacy_authority()
    with mock.patch.object(a, "_runner", mock.Mock(run_cycle=mock.Mock(side_effect=SystemExit("crash")))):
        with pytest.raises(SystemExit):
            a._run_cycle("interval", "crash")
    # The finally-block released the cycle (normal crash inside Python). Simulate a hard kill instead:
    from agent_core.scheduling_authority import begin_productive_cycle

    cyc = begin_productive_cycle(a._sched_owner_id, a._sched_generation, lease_duration_s=900)
    with get_db() as conn:
        conn.execute("UPDATE scheduling_authority SET lease_until = ?, cycle_lease_until = ? WHERE id = 1",
                     (time.time() - 1, time.time() - 1))
        conn.commit()
    b = AutonomyLoop()
    assert b._hold_legacy_authority() is True
    res = b._run_cycle("interval", "after hard kill")
    assert res.skipped and res.skip_reason == "CYCLE_BEGIN_BLOCKED"   # UNKNOWN_RECOVERY: no auto-resume
    assert cyc


@pytest.mark.skipif(os.getenv("RUN_OLLAMA_E2E") != "1", reason="opt-in: needs a local Ollama (RUN_OLLAMA_E2E=1)")
def test_live_local_ollama_decision_is_a_whitelisted_tool():
    """Think/decide with the REAL local model; the result is only ever a
    decision object — execution still goes through the ALLOWED_TOOLS gate."""
    from agent_core.context import AgentContext, AgentIdentity, EconomicSnapshot, TaskContext
    from agent_core.core import AgentCore
    from agent_core.llm_adapter import LLMAdapterError, OllamaProviderAdapter
    from llm.local_llm_gate import local_llm_base_url, local_llm_model

    from dotenv import dotenv_values

    llm_env = dotenv_values(ROOT / "llm.env")            # non-secret overlay (pytest forces provider=mock)
    model = local_llm_model() or llm_env.get("OLLAMA_MODEL")
    base = local_llm_base_url() or llm_env.get("OLLAMA_BASE_URL")
    if not model or not base or not base.startswith(("http://127.0.0.1", "http://localhost")):
        pytest.skip("loopback Ollama not configured in llm.env")
    adapter = OllamaProviderAdapter(model_name=model, endpoint=base)
    ctx = AgentContext(identity=AgentIdentity(), economy=EconomicSnapshot(usdc_balance=1.0, runway_days=10),
                       task=TaskContext(task_id="ollama_e2e", description="Check your balance and report it."),
                       memory=[], soul="", max_steps=1)
    try:
        resp = adapter.decide(ctx, AgentCore(llm_adapter=adapter)._build_tool_schemas(), timeout=300)
    except LLMAdapterError as exc:      # a malformed/slow answer is handled as an error, never executed
        pytest.xfail(f"local model did not return a parseable decision: {exc}")
    assert isinstance(resp.decision.action, str) and resp.decision.action
    assert resp.metadata.model
