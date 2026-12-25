"""Phase M2.5-C — Internal credit market tests (hermetic, no network).

The agent earns compute credits by completing internal jobs. These tests
verify the fail-closed gating (disabled flag, cooldowns, daily cap) and that
credits really are credited to the append-only ledger + credits_state.
"""
from unittest.mock import patch

from config import config
from database import get_db, autonomy_kv_delete
from economic_core.credits import get_credits_state
from economic_core.internal_market import (
    INTERNAL_JOBS,
    run_internal_job,
    run_internal_job_safe,
    _earn_credits,
)
from agents_store import DEFAULT_AGENT_ID

_JOB = "health_report"


def _clean_market_state():
    for job in INTERNAL_JOBS:
        autonomy_kv_delete(f"internal_market_last_{job}")


def _enable(monkeypatch, max_daily=500.0):
    monkeypatch.setattr(config, "INTERNAL_MARKET_ENABLED", True)
    monkeypatch.setattr(config, "CREDITS_MAX_EARN_DAILY_CENTS", max_daily)
    _clean_market_state()


def _credits():
    return float(get_credits_state(DEFAULT_AGENT_ID).get("credits_cents") or 0.0)


# ---------------------------------------------------------------------------
# Disabled flag
# ---------------------------------------------------------------------------

def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "INTERNAL_MARKET_ENABLED", False)
    res = run_internal_job(DEFAULT_AGENT_ID, job_name=_JOB)
    assert res == {"ok": False, "reason": "disabled"}


def test_disabled_safe_wrapper_is_noop(monkeypatch):
    monkeypatch.setattr(config, "INTERNAL_MARKET_ENABLED", False)
    assert run_internal_job_safe(DEFAULT_AGENT_ID)["ok"] is False


# ---------------------------------------------------------------------------
# Credits pathway
# ---------------------------------------------------------------------------

def test_earn_credits_updates_ledger_and_state():
    before = _credits()  # seeds a baseline row via get_credits_state
    res = _earn_credits(DEFAULT_AGENT_ID, 40.0, "internal_health_report", "unit test")
    assert res["success"] is True
    assert abs(res["credits_cents"] - (before + 40.0)) < 1e-6
    with get_db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM credits_ledger"
            " WHERE agent_id=? AND entry_type='EARN'",
            (DEFAULT_AGENT_ID,),
        ).fetchone()
    assert int(row["c"]) == 1


def test_earn_credits_rejects_invalid_amount():
    assert _earn_credits(DEFAULT_AGENT_ID, -5.0, "x", "y")["success"] is False
    assert _earn_credits(DEFAULT_AGENT_ID, 0, "x", "y")["success"] is False
    assert _earn_credits(DEFAULT_AGENT_ID, float("nan"), "x", "y")["success"] is False


def test_earn_credits_daily_cap_enforced(monkeypatch):
    monkeypatch.setattr(config, "CREDITS_MAX_EARN_DAILY_CENTS", 50.0)
    assert _earn_credits(DEFAULT_AGENT_ID, 40.0, "a", "first")["success"] is True
    # 40 + 20 > 50 → blocked
    res = _earn_credits(DEFAULT_AGENT_ID, 20.0, "a", "second")
    assert res["success"] is False
    assert "cap" in res["reason"]


# ---------------------------------------------------------------------------
# run_internal_job — end-to-end + cooldown
# ---------------------------------------------------------------------------

def test_enabled_runs_job_and_earns(monkeypatch):
    _enable(monkeypatch)
    before = _credits()
    res = run_internal_job(DEFAULT_AGENT_ID, job_name=_JOB)
    assert res["ok"] is True
    assert res["job"] == _JOB
    assert res["reward_cents"] == float(INTERNAL_JOBS[_JOB]["reward_cents"])
    assert _credits() == before + res["reward_cents"]


def test_cooldown_blocks_repeat(monkeypatch):
    _enable(monkeypatch)
    first = run_internal_job(DEFAULT_AGENT_ID, job_name=_JOB)
    assert first["ok"] is True
    second = run_internal_job(DEFAULT_AGENT_ID, job_name=_JOB)
    assert second["ok"] is False
    assert second["reason"] == "cooldown"


def test_rotation_picks_eligible_job_when_no_name(monkeypatch):
    _enable(monkeypatch)
    # health_report cooldown is 1800s; none ran yet → rotation picks it first.
    res = run_internal_job(DEFAULT_AGENT_ID)  # job_name=None → rotation
    assert res["ok"] is True
    assert res["job"] == "health_report"


def test_safe_wrapper_catches_job_failure(monkeypatch):
    _enable(monkeypatch)
    with patch(
        "economic_core.internal_market._earn_credits",
        side_effect=RuntimeError("boom"),
    ):
        res = run_internal_job_safe(DEFAULT_AGENT_ID, job_name=_JOB)
    assert res["ok"] is False
    assert "boom" in res["reason"]


def test_daily_cap_parks_job_until_end_of_day(monkeypatch):
    """When the daily earn cap blocks a job, it must NOT retry every cycle.

    The job is parked (autonomy_kv marker set to end-of-day) so the rotation
    skips it until the next local midnight.
    """
    _enable(monkeypatch)
    with patch(
        "economic_core.internal_market._earn_credits",
        side_effect=lambda *a, **k: {"success": False, "reason": "daily earn cap exceeded"},
    ):
        res = run_internal_job(DEFAULT_AGENT_ID, job_name=_JOB)
        assert res["ok"] is False
        assert "cap" in res["reason"]
        # Park the remaining internal jobs by running the rotation.
        for _ in range(len(INTERNAL_JOBS)):
            run_internal_job(DEFAULT_AGENT_ID)
        # Every job is parked until tomorrow -> nothing is eligible.
        assert run_internal_job(DEFAULT_AGENT_ID)["reason"] == "no eligible job"