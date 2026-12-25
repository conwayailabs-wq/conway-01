"""Creator Goal — survival test as machine state ($5.000 em 30 dias).

Covers ``agent_core/creator_goal.py``: fail-closed when unconfigured, arm-once
window persisted in autonomy_kv, progress DERIVED from the ledger (only
COMPLETED OWNER_PROFIT_WITHDRAWAL transactions inside the window), status
transitions (NO_DATA / ON_TRACK / BEHIND / MET / EXPIRED), the briefing line
and the read-only ``GET /api/economy/creator-goal`` endpoint.

Hermetic: temp DB (conftest), no network, no signing, no broadcast. Every
assertion reads the ledger the same way production does — nothing here trusts a
self-declared number.
"""

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config  # noqa: E402
from database import autonomy_kv_delete, autonomy_kv_get, get_db, init_db  # noqa: E402
from agents_store import DEFAULT_AGENT_ID  # noqa: E402

KV_START = "creator_goal_start_ts"
DAY = 86400.0


def _reset_db():
    """Full reset + seed: mirrors test_phase39_autonomous_remit.py pattern."""
    init_db()
    from economy import init_economy_schema

    init_economy_schema()
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM audit_logs")
        conn.execute("DELETE FROM autonomy_kv WHERE key = ?", (KV_START,))
        conn.commit()
    from database import update_agent_state

    update_agent_state({
        "status": "ALIVE",
        "energy": 100.0,
        "sol_balance": 2.5,
        "usdc_balance": 100.0,
        "bucket_owner_profit": 50.0,
        "total_owner_withdrawn": 0.0,
        "is_paused": 0,
        "is_killed": 0,
    })


def _insert_tx(tx_id: str, amount: float, status: str, ts: float,
               tx_type: str = "OWNER_PROFIT_WITHDRAWAL", agent_id: str = DEFAULT_AGENT_ID):
    """Insert a creator withdrawal row exactly as the wallet path would."""
    with get_db() as conn:
        conn.execute(
            "INSERT INTO transactions (id, tx_type, amount, recipient, token, status, "
            "timestamp, approved_by_human, agent_id) VALUES (?, ?, ?, ?, 'USDC', ?, ?, 0, ?)",
            (tx_id, tx_type, amount, "CreatorWallet111111111111111111111111111111", status, ts, agent_id),
        )
        conn.commit()


@pytest.fixture(autouse=True)
def _isolate():
    _reset_db()
    yield


@pytest.fixture
def _armed_goal(monkeypatch):
    """$5000 / 30 days with the window armed at a fixed epoch (deterministic)."""
    start = 1_800_000_000.0
    monkeypatch.setattr(config, "CREATOR_GOAL_USDC", 5000.0)
    monkeypatch.setattr(config, "CREATOR_GOAL_DAYS", 30)
    monkeypatch.setattr(config, "CREATOR_GOAL_START_TS", start)
    return start


class TestCreatorGoalConfig:
    def test_fail_closed_when_unconfigured(self, monkeypatch):
        """No goal configured -> enabled False, never a fake 0% progress bar."""
        monkeypatch.setattr(config, "CREATOR_GOAL_USDC", 0.0)
        monkeypatch.setattr(config, "CREATOR_GOAL_DAYS", 0)

        from agent_core.creator_goal import get_creator_goal

        out = get_creator_goal()
        assert out["enabled"] is False
        assert "CREATOR_GOAL_USDC" in out["reason"]

    def test_partial_config_is_fail_closed(self, monkeypatch):
        """Goal without a window (or vice versa) must not invent a deadline."""
        monkeypatch.setattr(config, "CREATOR_GOAL_USDC", 5000.0)
        monkeypatch.setattr(config, "CREATOR_GOAL_DAYS", 0)

        from agent_core.creator_goal import get_creator_goal

        assert get_creator_goal()["enabled"] is False

    def test_never_raises_on_read_failure(self, monkeypatch):
        """A broken ledger read degrades to a fail-closed dict, not an exception."""
        monkeypatch.setattr(config, "CREATOR_GOAL_USDC", 5000.0)
        monkeypatch.setattr(config, "CREATOR_GOAL_DAYS", 30)

        import agent_core.creator_goal as cg

        def _boom(*_a, **_k):
            raise RuntimeError("ledger unavailable")

        monkeypatch.setattr(cg, "_remitted_in_window", _boom)
        out = cg.get_creator_goal()
        assert out["enabled"] is False
        assert "unavailable" in out["reason"]


class TestCreatorGoalWindow:
    def test_window_arms_once_and_persists(self, monkeypatch):
        """First read arms the clock; later reads reuse it (no silent reset)."""
        monkeypatch.setattr(config, "CREATOR_GOAL_USDC", 5000.0)
        monkeypatch.setattr(config, "CREATOR_GOAL_DAYS", 30)
        monkeypatch.setattr(config, "CREATOR_GOAL_START_TS", 0.0)
        autonomy_kv_delete(KV_START)

        from agent_core.creator_goal import get_creator_goal

        first = get_creator_goal(now=1_800_000_000.0)
        assert first["enabled"] is True
        assert first["started_at_ts"] == 1_800_000_000.0
        assert autonomy_kv_get(KV_START) is not None

        second = get_creator_goal(now=1_800_000_000.0 + 5 * DAY)
        assert second["started_at_ts"] == 1_800_000_000.0
        assert second["days_elapsed"] == pytest.approx(5.0, abs=0.01)

    def test_explicit_start_overrides_persisted_marker(self, monkeypatch):
        """Operator override (CREATOR_GOAL_START_TS) always wins."""
        monkeypatch.setattr(config, "CREATOR_GOAL_USDC", 5000.0)
        monkeypatch.setattr(config, "CREATOR_GOAL_DAYS", 30)
        monkeypatch.setattr(config, "CREATOR_GOAL_START_TS", 1_700_000_000.0)
        with get_db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO autonomy_kv (key, value, updated_at) VALUES (?, ?, ?)",
                (KV_START, repr(1_800_000_000.0), time.time()),
            )
            conn.commit()

        from agent_core.creator_goal import get_creator_goal

        out = get_creator_goal(now=1_700_000_000.0 + 3 * DAY)
        assert out["started_at_ts"] == 1_700_000_000.0
        assert out["deadline_ts"] == 1_700_000_000.0 + 30 * DAY

    def test_deadline_is_start_plus_days(self, _armed_goal):
        from agent_core.creator_goal import get_creator_goal

        out = get_creator_goal(now=_armed_goal)
        assert out["deadline_ts"] == _armed_goal + 30 * DAY
class TestCreatorGoalAccounting:
    """Progress must come from the ledger, never from a declared number."""

    def test_only_completed_in_window_counts(self, _armed_goal):
        """COMPLETED inside the window counts; everything else is excluded."""
        s = _armed_goal
        _insert_tx("tx_ok_1", 1000.0, "COMPLETED", s + 1 * DAY)
        _insert_tx("tx_ok_2", 500.0, "COMPLETED", s + 10 * DAY)
        # Excluded: wrong status (human still must approve / rejected / failed).
        _insert_tx("tx_pending", 999.0, "PENDING_APPROVAL", s + 2 * DAY)
        _insert_tx("tx_ready", 999.0, "READY", s + 2 * DAY)
        _insert_tx("tx_rejected", 999.0, "REJECTED", s + 2 * DAY)
        _insert_tx("tx_failed", 999.0, "FAILED", s + 2 * DAY)
        # Excluded: before the window opened (previous cycle must not leak in).
        _insert_tx("tx_before", 999.0, "COMPLETED", s - 1 * DAY)

        from agent_core.creator_goal import get_creator_goal

        out = get_creator_goal(now=s + 12 * DAY)
        assert out["progress_usdc"] == 1500.0
        assert out["remaining_usdc"] == 3500.0
        assert out["pct_complete"] == 30.0

    def test_non_creator_withdrawal_is_excluded(self, _armed_goal):
        """A COMPLETED USDC_TRANSFER is spending, not creator payout."""
        s = _armed_goal
        _insert_tx("tx_transfer", 400.0, "COMPLETED", s + 1 * DAY, tx_type="USDC_TRANSFER")
        _insert_tx("tx_payout", 250.0, "COMPLETED", s + 1 * DAY)

        from agent_core.creator_goal import get_creator_goal

        assert get_creator_goal(now=s + 2 * DAY)["progress_usdc"] == 250.0

    def test_status_no_data_when_nothing_paid(self, _armed_goal):
        """Zero progress is reported as NO_DATA, not a fake ON_TRACK."""
        from agent_core.creator_goal import get_creator_goal

        out = get_creator_goal(now=_armed_goal + 5 * DAY)
        assert out["status"] == "NO_DATA"
        assert out["pct_complete"] == 0.0

    def test_status_met_when_goal_reached(self, _armed_goal):
        s = _armed_goal
        _insert_tx("tx_1", 3000.0, "COMPLETED", s + 1 * DAY)
        _insert_tx("tx_2", 2000.0, "COMPLETED", s + 2 * DAY)

        from agent_core.creator_goal import get_creator_goal

        out = get_creator_goal(now=s + 3 * DAY)
        assert out["status"] == "MET"
        assert out["progress_usdc"] == 5000.0
        assert out["remaining_usdc"] == 0.0
        assert out["required_daily_usdc"] is None  # nothing left to chase

    def test_status_expired_after_deadline(self, _armed_goal):
        s = _armed_goal
        _insert_tx("tx_1", 100.0, "COMPLETED", s + 1 * DAY)

        from agent_core.creator_goal import get_creator_goal

        out = get_creator_goal(now=s + 31 * DAY)
        assert out["status"] == "EXPIRED"
        assert out["days_left"] == 0.0
        assert out["required_daily_usdc"] is None

    def test_on_track_and_behind_use_time_pacing(self, _armed_goal):
        """Pace is compared against elapsed time, not a fixed threshold."""
        s = _armed_goal
        _insert_tx("tx_1", 1000.0, "COMPLETED", s + 1 * DAY)  # 20% at day 6

        from agent_core.creator_goal import get_creator_goal

        out = get_creator_goal(now=s + 6 * DAY)
        assert out["status"] == "ON_TRACK"
        assert out["pct_complete"] == 20.0

        # Same money, much later: 20% at day 20 of 30 is behind schedule.
        late = get_creator_goal(now=s + 20 * DAY)
        assert late["status"] == "BEHIND"
        assert late["required_daily_usdc"] > 0
        assert late["observed_daily_usdc"] == round(1000.0 / 20.0, 4)

    def test_eta_projection_from_observed_pace(self, _armed_goal):
        s = _armed_goal
        _insert_tx("tx_1", 500.0, "COMPLETED", s + 5 * DAY)  # 100/day

        from agent_core.creator_goal import get_creator_goal

        out = get_creator_goal(now=s + 10 * DAY)
        assert out["eta_days_at_current_pace"] == 90.0  # 4500 left at 50/day


class TestCreatorGoalBriefing:
    """The agent must SEE the mission at decision time, not just in prose."""

    def test_line_reports_ledger_truth(self, _armed_goal):
        s = _armed_goal
        _insert_tx("tx_1", 1000.0, "COMPLETED", s + 1 * DAY)

        from agent_core.creator_goal import creator_goal_line

        line = creator_goal_line()
        assert "$5000/30d" in line
        assert "paid=$1000.00" in line
        assert "20.00%" in line
        assert "status=ON_TRACK" in line

    def test_line_empty_when_unconfigured(self, monkeypatch):
        """Fail-closed: no goal -> no line (never a fake mission statement)."""
        monkeypatch.setattr(config, "CREATOR_GOAL_USDC", 0.0)
        monkeypatch.setattr(config, "CREATOR_GOAL_DAYS", 0)

        from agent_core.creator_goal import creator_goal_line

        assert creator_goal_line() == ""

    def test_briefing_includes_creator_goal(self, _armed_goal):
        _insert_tx("tx_1", 1000.0, "COMPLETED", _armed_goal + 1 * DAY)

        from agent_core.ops_briefing import build_ops_briefing

        text = build_ops_briefing(DEFAULT_AGENT_ID, max_chars=4000)
        assert "CREATOR_GOAL=$5000/30d" in text
        assert "paid=$1000.00" in text

    def test_briefing_omits_goal_when_unconfigured(self, monkeypatch):
        """Unconfigured goal must not inject a misleading zero-progress line."""
        monkeypatch.setattr(config, "CREATOR_GOAL_USDC", 0.0)
        monkeypatch.setattr(config, "CREATOR_GOAL_DAYS", 0)

        from agent_core.ops_briefing import build_ops_briefing

        text = build_ops_briefing(DEFAULT_AGENT_ID, max_chars=4000)
        assert "CREATOR_GOAL=" not in text


class TestCreatorGoalEndpoint:
    """GET /api/economy/creator-goal — read-only, never signs/broadcasts."""

    def test_endpoint_returns_ledger_derived_progress(self, _armed_goal):
        _insert_tx("tx_1", 1000.0, "COMPLETED", _armed_goal + 1 * DAY)

        from fastapi.testclient import TestClient

        from main import app

        resp = TestClient(app).get("/api/economy/creator-goal")
        assert resp.status_code == 200
        body = resp.json()
        assert body["enabled"] is True
        assert body["goal_usdc"] == 5000.0
        assert body["goal_days"] == 30
        assert body["progress_usdc"] == 1000.0
        assert body["remaining_usdc"] == 4000.0

    def test_endpoint_fail_closed_when_unconfigured(self, monkeypatch):
        monkeypatch.setattr(config, "CREATOR_GOAL_USDC", 0.0)
        monkeypatch.setattr(config, "CREATOR_GOAL_DAYS", 0)

        from fastapi.testclient import TestClient

        from main import app

        resp = TestClient(app).get("/api/economy/creator-goal")
        assert resp.status_code == 200
        body = resp.json()
        assert body["enabled"] is False
        assert "not configured" in body["reason"]