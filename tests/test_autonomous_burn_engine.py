"""Unit tests for economic_core/autonomous_burn_engine.py."""

import sys
import time
from types import SimpleNamespace

from economic_core.autonomous_burn_engine import AutonomousBurnEngine, BurnPolicy


def test_evaluate_burn_readiness_cooldown_and_threshold(tmp_path):
    engine = AutonomousBurnEngine(
        BurnPolicy(min_burn_tokens=100.0, max_burn_tokens_per_tx=500.0, cooldown_seconds=3600),
        db_path=str(tmp_path / "burn1.db"),
    )
    engine.last_burn_timestamp = time.time() - 60  # 60s ago < 3600s

    res = engine.evaluate_burn_readiness(1000.0)
    assert res["ready"] is False
    assert "Cooldown active" in res["reason"]
    assert res["amount"] == 0.0

    engine.last_burn_timestamp = 0.0
    low = engine.evaluate_burn_readiness(50.0)
    assert low["ready"] is False
    assert "below minimum threshold" in low["reason"]
    assert low["amount"] == 0.0


def test_evaluate_burn_readiness_caps_at_max_per_tx(tmp_path):
    engine = AutonomousBurnEngine(
        BurnPolicy(min_burn_tokens=100.0, max_burn_tokens_per_tx=1000.0, cooldown_seconds=60),
        db_path=str(tmp_path / "burn2.db"),
    )
    res = engine.evaluate_burn_readiness(5000.0)
    assert res["ready"] is True
    assert res["amount"] == 1000.0


def test_execute_autonomous_cycle_dry_run_and_skip(tmp_path):
    engine = AutonomousBurnEngine(
        BurnPolicy(min_burn_tokens=100.0, max_burn_tokens_per_tx=1000.0, dry_run=True),
        db_path=str(tmp_path / "burn3.db"),
    )
    skipped = engine.execute_autonomous_cycle(50.0)
    assert skipped["status"] == "SKIPPED"
    assert skipped["details"]["ready"] is False

    zero_forced = engine.execute_autonomous_cycle(50.0, force=True)
    assert zero_forced["status"] == "SKIPPED"
    assert zero_forced["reason"] == "Zero tokens to burn"

    sim = engine.execute_autonomous_cycle(2500.0)
    assert sim["status"] == "SIMULATED"
    assert sim["tokens_burned"] == 1000.0
    assert sim["tx_signature"] == "SIMULATED_DRY_RUN_TX_SIG"


def test_execute_autonomous_cycle_success_and_error(tmp_path, monkeypatch):
    monkeypatch.setenv("CONWAY_AUTONOMOUS_BURN_ENABLED", "true")
    engine = AutonomousBurnEngine(
        BurnPolicy(
            min_burn_tokens=100.0,
            max_burn_tokens_per_tx=500.0,
            cooldown_seconds=3600,
            dry_run=False,
            enabled=True,
        ),
        db_path=str(tmp_path / "burn4.db"),
    )
    calls = []

    def fake_execute_burn(tokens_to_burn: float):
        calls.append(tokens_to_burn)
        return {"signature": "FAKE_SIG_123"}

    monkeypatch.setitem(
        sys.modules,
        "scripts.execute_onchain_burn",
        SimpleNamespace(execute_burn=fake_execute_burn),
    )

    res = engine.execute_autonomous_cycle(800.0)
    assert res["status"] == "SUCCESS"
    assert res["tokens_burned"] == 500.0
    assert res["tx_signature"] == "FAKE_SIG_123"
    assert calls == [500.0]

    # Immediately running again should be skipped by cooldown
    after = engine.execute_autonomous_cycle(800.0)
    assert after["status"] == "SKIPPED"

    # Error path when execute_burn raises (use a fresh instance/DB so cooldown isn't DB-persisted from above)
    engine_err = AutonomousBurnEngine(
        BurnPolicy(
            min_burn_tokens=100.0,
            max_burn_tokens_per_tx=500.0,
            cooldown_seconds=3600,
            dry_run=False,
            enabled=True,
        ),
        db_path=str(tmp_path / "burn4_err.db"),
    )

    def failing_burn(tokens_to_burn: float):
        raise RuntimeError("rpc timeout")

    monkeypatch.setitem(
        sys.modules,
        "scripts.execute_onchain_burn",
        SimpleNamespace(execute_burn=failing_burn),
    )
    err = engine_err.execute_autonomous_cycle(800.0)
    assert err["status"] == "ERROR"
    assert "rpc timeout" in err["error"]
