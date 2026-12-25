"""Phase EARN-LEARN — income learner tests (hermetic: temp DB, no network, no money).

Covers: disabled flag is a no-op, attribution reads the REAL revenue chain,
channel mapping is deterministic, scorecard attribution, memory + lesson
persistence with grounded provenance, and the zero-revenue learning signal.
"""
import time

import pytest

from config import config
from database import get_db, init_db, log_audit
from agent_core.income_learner import (
    collect_revenue_attribution,
    score_channels,
    learn_from_scorecard,
    run_income_learner_safe,
    _channel_from_task,
)


@pytest.fixture(autouse=True)
def _reset_db(monkeypatch):
    init_db()
    with get_db() as conn:
        for table in ["lessons", "audit_logs", "agent_memory_v3",
                      "income_learner_state", "realized_revenues",
                      "invoices", "tasks", "agent_tasks_v2"]:
            try:
                conn.execute(f"DELETE FROM {table}")
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        conn.commit()
    monkeypatch.setattr(config, "INCOME_LEARNER_ENABLED", False)
    monkeypatch.setattr(config, "INCOME_LEARNER_INTERVAL_SECONDS", 0.0)
    yield


def test_scorecard_revenue_requires_onchain_confirmation():
    """Audit fix: delivered-but-unpaid work is NOT revenue (no max(gross, realized))."""
    attrib = {
        "captured_at": 1.0,
        "completed_work": {"count": 2, "gross_usdc": 0.05},
        "realized": {"total_usdc": 0.0, "count": 0, "last_sig": None},
        "invoices": {"paid": 0, "pending": 2},
        "channel_attempts": {},
    }
    score = score_channels(attrib)
    assert score["marketplace"]["revenue_usdc"] == pytest.approx(0.0)
    assert score["marketplace"]["orders"] == 0
    assert score["marketplace"]["earned_unpaid_usdc"] == pytest.approx(0.05)


def test_scorecard_realized_revenue_and_unpaid_split():
    attrib = {
        "captured_at": 1.0,
        "completed_work": {"count": 3, "gross_usdc": 0.07},
        "realized": {"total_usdc": 0.02, "count": 1, "last_sig": "sig"},
        "invoices": {"paid": 1, "pending": 2},
        "channel_attempts": {},
    }
    score = score_channels(attrib)
    assert score["marketplace"]["revenue_usdc"] == pytest.approx(0.02)
    assert score["marketplace"]["earned_unpaid_usdc"] == pytest.approx(0.05)


def test_unpaid_work_lesson_signal():
    log_audit("TEST", "INFO", "seed", {})
    score = {
        "marketplace": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0,
                        "earned_unpaid_usdc": 0.05},
        "x402": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
        "livestream": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
        "work_inbox": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
        "internal": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
    }
    out = learn_from_scorecard(score, {"captured_at": 1.0}, "conway-01")
    assert out["lesson"].get("status") in ("STORED", "ALREADY_STORED")
    with get_db() as conn:
        les = conn.execute(
            "SELECT summary FROM lessons WHERE name='learn_income_channels'"
        ).fetchone()
    assert les and "UNPAID" in les["summary"]


def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "INCOME_LEARNER_ENABLED", False)
    out = run_income_learner_safe("conway-01")
    assert out["skipped"] == "disabled"


def test_channel_mapping_deterministic():
    assert _channel_from_task("", "x402_payment") == "x402"
    assert _channel_from_task("Livestream pitch engine", "") == "livestream"
    assert _channel_from_task("OP_SCAN opportunity ticket", "") == "work_inbox"
    assert _channel_from_task("Deep research report", "") == "marketplace"
    assert _channel_from_task("heartbeat", "") == "internal"


def test_attribution_reads_revenue_chain():
    with get_db() as conn:
        conn.execute(
            # realized_at uses the canonical ISO-8601 UTC TEXT default
            # (Phase 2A-C04), exactly as economy.py writes it.
            "INSERT INTO realized_revenues (id, invoice_id, signature, "
            "amount_base_units, amount_usdc) "
            "VALUES ('r1', 'inv1', 'sig123', 10000, 0.01)"
        )
        conn.execute(
            "INSERT INTO tasks (id, title, status, agent_gross_usd, created_at) "
            "VALUES ('t1', 'Research report', 'COMPLETED', 0.01, ?)",
            (time.time(),),
        )
        conn.commit()
    attrib = collect_revenue_attribution("conway-01")
    assert attrib["realized"]["count"] == 1
    assert attrib["realized"]["total_usdc"] == pytest.approx(0.01)
    assert attrib["completed_work"]["count"] == 1
    assert attrib["completed_work"]["gross_usdc"] == pytest.approx(0.01)


def test_scorecard_attributes_revenue():
    attrib = {
        "captured_at": 1.0,
        "completed_work": {"count": 1, "gross_usdc": 0.01},
        "realized": {"total_usdc": 0.01, "count": 1, "last_sig": "sig"},
        "invoices": {"paid": 1, "pending": 0},
        "channel_attempts": {"autonomy_tick": 5, "opportunity_scan": 2},
    }
    score = score_channels(attrib)
    assert score["marketplace"]["revenue_usdc"] == pytest.approx(0.01)
    assert score["marketplace"]["orders"] == 1
    assert score["internal"]["attempts"] == 5
    assert score["work_inbox"]["attempts"] == 2


def test_learn_persists_memory_lesson(monkeypatch):
    log_audit("TEST", "INFO", "seed", {})
    score = {
        "marketplace": {"revenue_usdc": 0.01, "orders": 1, "attempts": 3},
        "x402": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
        "livestream": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
        "work_inbox": {"revenue_usdc": 0.0, "orders": 0, "attempts": 1},
        "internal": {"revenue_usdc": 0.0, "orders": 0, "attempts": 4},
    }
    out = learn_from_scorecard(score, {"captured_at": 1.0}, "conway-01")
    assert out["memory_id"]
    assert out["lesson"].get("status") in ("STORED", "ALREADY_STORED")
    with get_db() as conn:
        mem = conn.execute(
            "SELECT COUNT(*) FROM agent_memory_v3 WHERE id=?",
            (out["memory_id"],),
        ).fetchone()
        les = conn.execute(
            "SELECT summary FROM lessons WHERE name='learn_income_channels'"
        ).fetchone()
    assert mem[0] == 1
    assert les and "marketplace" in les["summary"]


def test_zero_revenue_lesson_signal(monkeypatch):
    log_audit("TEST", "INFO", "seed", {})
    score = {
        "marketplace": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
        "x402": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
        "livestream": {"revenue_usdc": 0.0, "orders": 0, "attempts": 0},
        "work_inbox": {"revenue_usdc": 0.0, "orders": 0, "attempts": 2},
        "internal": {"revenue_usdc": 0.0, "orders": 0, "attempts": 10},
    }
    out = learn_from_scorecard(score, {"captured_at": 1.0}, "conway-01")
    assert out["lesson"].get("status") in ("STORED", "ALREADY_STORED")
    with get_db() as conn:
        les = conn.execute(
            "SELECT summary FROM lessons WHERE name='learn_income_channels'"
        ).fetchone()
    assert les and "$0.0000" in les["summary"]


def test_no_signal_no_lesson():
    score = {ch: {"revenue_usdc": 0.0, "orders": 0, "attempts": 0}
             for ch in ("marketplace", "x402", "livestream",
                        "work_inbox", "internal")}
    out = learn_from_scorecard(score, {"captured_at": 1.0}, "conway-01")
    assert out["lesson"].get("state") == "skipped"


def test_run_pipeline_completes(monkeypatch):
    monkeypatch.setattr(config, "INCOME_LEARNER_ENABLED", True)
    log_audit("TEST", "INFO", "seed", {})
    with get_db() as conn:
        conn.execute(
            "INSERT INTO tasks (id, title, status, agent_gross_usd, created_at) "
            "VALUES ('t9', 'Research work', 'COMPLETED', 0.01, ?)",
            (time.time(),),
        )
        conn.commit()
    out = run_income_learner_safe("conway-01")
    assert out["captured"] is True
    assert out["observed"] is True
    assert out["skipped"] == "completed"
