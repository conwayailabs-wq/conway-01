"""Tests for A1: PRODUCTION_LLM_TICK_ENABLED gates the cycle % 5 local LLM tick."""
from __future__ import annotations

from unittest.mock import patch

from agent_core.context import FullTurnReport, TurnFinalStatus
from agent_core.llm_adapter import OllamaProviderAdapter
from agent_core.production_config import ProductionConfig
from agent_core.production_runner import ProductionRunner


def _make_local_llm_runner(tmp_path) -> ProductionRunner:
    cfg = ProductionConfig(
        production_mode=True,
        db_path=str(tmp_path / "a1.db"),
        soul_path=str(tmp_path / "SOUL.md"),
        llm_provider="ollama",
        llm_model="llama3.2:1b",
    )
    adapter = OllamaProviderAdapter(model_name="llama3.2:1b", endpoint="http://127.0.0.1:11434/v1/chat/completions")
    runner = ProductionRunner(config=cfg, llm_adapter=adapter)
    # Simulate the local-LLM + MockDecider setup used in production when Ollama is enabled.
    from agent_core.mock_decider import MockDecider
    runner._local_llm = True
    runner._mock_only = False
    runner._mock_decider = MockDecider()
    return runner


def _dummy_report(ctx) -> FullTurnReport:
    from types import SimpleNamespace
    return SimpleNamespace(
        turn_id="t_test",
        task_id=ctx.task.task_id,
        final_status=TurnFinalStatus.SUCCESS,
        termination_reason="ok",
        step_observations=[],
        reflection=None,
        cognitive_cost_usd=0.0,
        total_tokens=0,
    )


def test_cycle_5_uses_mock_decider_when_flag_off_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("PRODUCTION_LLM_TICK_ENABLED", raising=False)
    runner = _make_local_llm_runner(tmp_path)
    runner._cycle_count = 4  # next cycle is 5

    observed = {}

    def _capture_turn(ctx):
        observed["adapter"] = runner.core._llm_adapter
        observed["decider"] = runner.core._decider
        observed["desc"] = ctx.task.description
        return _dummy_report(ctx)

    with patch("agent_core.production_runner.get_survival_state", return_value={"tier": "NORMAL", "runway": 30.0}), \
         patch("agent_core.production_runner.claim_task", return_value=None), \
         patch.object(runner.core, "run_full_turn", side_effect=_capture_turn):
        runner.run_cycle()

    assert observed["adapter"] is None
    assert observed["decider"] is runner._mock_decider
    assert observed["desc"] == "Production autonomous heartbeat tick"


def test_cycle_5_uses_local_llm_when_flag_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("PRODUCTION_LLM_TICK_ENABLED", "true")
    runner = _make_local_llm_runner(tmp_path)
    runner._cycle_count = 4  # next cycle is 5

    observed = {}

    def _capture_turn(ctx):
        observed["adapter"] = runner.core._llm_adapter
        observed["decider"] = runner.core._decider
        observed["desc"] = ctx.task.description
        return _dummy_report(ctx)

    with patch("agent_core.production_runner.get_survival_state", return_value={"tier": "NORMAL", "runway": 30.0}), \
         patch("agent_core.production_runner.claim_task", return_value=None), \
         patch.object(runner.core, "run_full_turn", side_effect=_capture_turn):
        runner.run_cycle()

    assert observed["adapter"] is runner.adapter
    assert observed["decider"] is None
    assert "Autonomous Market Scan" in observed["desc"]
