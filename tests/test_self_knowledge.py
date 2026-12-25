"""Phase LEARN-3 — self-knowledge tests (hermetic: temp DB, no network, no money).

Covers: disabled flag is a no-op, snapshot captures read-only state, the
snapshot survives wallet read failures (fail-closed), observations persist
to EPISODIC memory + audit, and lessons only materialize with real
provenance from the audit trail.
"""
import time

import pytest

from config import config
from database import get_db, init_db, log_audit
from agent_core.self_knowledge import (
    capture_system_snapshot,
    derive_behavior_lesson,
    run_self_knowledge_safe,
    store_self_observation,
)


@pytest.fixture(autouse=True)
def _reset_db(monkeypatch):
    init_db()
    with get_db() as conn:
        for table in ["lessons", "audit_logs", "agent_memory_v3",
                      "self_knowledge_state"]:
            try:
                conn.execute(f"DELETE FROM {table}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.commit()
    monkeypatch.setattr(config, "SELF_KNOWLEDGE_ENABLED", False)
    monkeypatch.setattr(config, "SELF_KNOWLEDGE_INTERVAL_SECONDS", 0.0)
    yield


def _seed_audit(level="INFO", log_type="TEST_EVENT"):
    log_audit(log_type, level, "test trail entry", {"op": "test"})
    with get_db() as conn:
        row = conn.execute(
            "SELECT log_hash FROM audit_logs WHERE log_type=? ORDER BY id DESC LIMIT 1",
            (log_type,),
        ).fetchone()
    return row["log_hash"]


def _stub_wallet(monkeypatch, sol=0.05, usdc=0.2):
    """Patch sys.modules['wallet'] so the lazy import inside
    capture_system_snapshot resolves to the stub (hermetic, no RPC)."""
    import sys
    import types
    wallet_mod = types.SimpleNamespace(
        agent_wallet=types.SimpleNamespace(
            get_balances=lambda agent_id=None: (sol, usdc)
        )
    )
    monkeypatch.setitem(sys.modules, "wallet", wallet_mod)
    return wallet_mod


def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "SELF_KNOWLEDGE_ENABLED", False)
    out = run_self_knowledge_safe("conway-01")
    assert out["skipped"] == "disabled"


def test_snapshot_reads_audit_counts(monkeypatch):
    _stub_wallet(monkeypatch)
    _seed_audit("INFO", "TEST_OK")
    _seed_audit("WARN", "TEST_WARN")
    _seed_audit("WARNING", "TEST_WARNING")
    _seed_audit("ERROR", "TEST_ERR")
    shot = capture_system_snapshot("conway-01")
    assert shot["audit"]["warn"] >= 2
    assert shot["audit"]["error"] >= 1
    assert shot["audit"]["recent_log_hash"]  # grounded provenance available
    assert shot["agent_state"].get("status") == "ALIVE"


def test_snapshot_fail_closed_on_wallet_error(monkeypatch):
    import sys
    import types
    monkeypatch.setitem(sys.modules, "wallet", types.SimpleNamespace(
        agent_wallet=types.SimpleNamespace(
            get_balances=lambda agent_id=None: (_ for _ in ()).throw(RuntimeError("rpc down"))
        )
    ))
    shot = capture_system_snapshot("conway-01")
    # Never raises; source records the failure honestly.
    assert "unread" in shot["wallet"]["source"]


def test_observe_persists_memory_and_audit(monkeypatch):
    _stub_wallet(monkeypatch)
    _seed_audit("INFO", "TEST_OK")
    shot = capture_system_snapshot("conway-01")
    out = store_self_observation(shot, "conway-01", "system_snapshot")
    assert out["memory_id"]
    assert out["audited"] is True
    assert out["kind"] == "system_snapshot"
    with get_db() as conn:
        mem = conn.execute(
            "SELECT COUNT(*) FROM agent_memory_v3 WHERE id=?",
            (out["memory_id"],),
        ).fetchone()
        audit = conn.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE log_type='SELF_KNOWLEDGE'"
        ).fetchone()
    assert mem[0] == 1
    assert audit[0] >= 1


def test_lesson_requires_real_provenance(monkeypatch):
    _stub_wallet(monkeypatch)
    _seed_audit("ERROR", "TEST_ERR")
    shot = capture_system_snapshot("conway-01")
    res = derive_behavior_lesson(shot, "conway-01")
    # Success path returns the store_lesson payload (status=STORED);
    # skip paths return state=skipped.
    assert res.get("status") == "STORED" and res.get("kind") == "lesson", res
    with get_db() as conn:
        row = conn.execute(
            "SELECT summary FROM lessons WHERE name='observe_own_system'"
        ).fetchone()
    assert row and "Self-observation" in row["summary"]


def test_healthy_window_no_lesson(monkeypatch):
    _stub_wallet(monkeypatch)
    _seed_audit("INFO", "TEST_OK")
    shot = capture_system_snapshot("conway-01")
    res = derive_behavior_lesson(shot, "conway-01")
    assert res["state"] == "skipped"


def test_run_pipeline_completes(monkeypatch):
    monkeypatch.setattr(config, "SELF_KNOWLEDGE_ENABLED", True)
    _stub_wallet(monkeypatch)
    _seed_audit("INFO", "TEST_OK")
    out = run_self_knowledge_safe("conway-01")
    assert out["captured"] is True
    assert out["observed"] is True
    assert out["skipped"] == "completed"
    assert out["memory_id"]