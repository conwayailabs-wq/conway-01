"""Phase 39 — Autonomous Creator Remittance integration tests.

Validates the opt-in autonomous path: when
``PROFIT_REMIT_AUTONOMOUS`` is enabled behind the mainnet gate +
multisig, an OWNER_PROFIT_WITHDRAWAL tx is staged as READY so the
auto-executor can push it without human approval, capped by
``PROFIT_REMIT_AUTONOMOUS_MAX_USD``.

Default (flag OFF) must still stage as PENDING_APPROVAL — no
regression on the fail-closed security posture.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config  # noqa: E402
from database import get_db, init_db  # noqa: E402
from agents_store import DEFAULT_AGENT_ID  # noqa: E402


def _reset_db():
    """Full reset + seed: mirrors test_economy.py pattern."""
    init_db()
    from economy import init_economy_schema

    init_economy_schema()
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM task_steps")
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM audit_logs")
        conn.execute("DELETE FROM economy_ledger")
        conn.commit()
    from database import update_agent_state

    update_agent_state({
        "status": "ALIVE",
        "energy": 100.0,
        "sol_balance": 2.5,
        "usdc_balance": 100.0,
        "total_spent": 0.0,
        "bucket_operational": 40.0,
        "bucket_reserve": 10.0,
        "bucket_owner_profit": 50.0,
        "total_owner_withdrawn": 0.0,
        "is_paused": 0,
        "is_killed": 0,
    })


@pytest.fixture(autouse=True)
def _isolate():
    _reset_db()
    yield


@pytest.fixture
def _profit_seed():
    """Ensure the default agent has bucket_agent_profit > 0 for withdrawal."""
    from agents_store import get_agent, update_agent

    update_agent(DEFAULT_AGENT_ID, {"bucket_agent_profit": 50.0, "usdc_balance": 100.0})


class TestPhase39Integration:
    """Integration tests for stage_profit_remit with mocked ledger."""

    def test_flag_off_stages_pending_approval(self, monkeypatch, _profit_seed):
        """Default fail-closed: withdrawal always goes to PENDING_APPROVAL."""
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", False)
        monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", True)

        from agent_core.profit_remit import stage_profit_remit

        tx = stage_profit_remit(agent_id=DEFAULT_AGENT_ID, amount=10.0)
        assert tx["status"] == "PENDING_APPROVAL"
        assert tx["tx_type"] == "OWNER_PROFIT_WITHDRAWAL"

    def test_flag_on_below_cap_stages_ready(self, monkeypatch, _profit_seed):
        """Flag ON + below cap -> READY (auto-executable)."""
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True)
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 25.0)
        monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", True)

        from agent_core.profit_remit import stage_profit_remit

        tx = stage_profit_remit(agent_id=DEFAULT_AGENT_ID, amount=10.0)
        assert tx["status"] == "READY"
        assert tx["tx_type"] == "OWNER_PROFIT_WITHDRAWAL"

    def test_flag_on_at_cap_stages_ready(self, monkeypatch, _profit_seed):
        """Exactly at cap is still allowed (boundary)."""
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True)
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 25.0)
        monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", True)

        from agent_core.profit_remit import stage_profit_remit

        tx = stage_profit_remit(agent_id=DEFAULT_AGENT_ID, amount=25.0)
        assert tx["status"] == "READY"

    def test_flag_on_above_cap_stages_pending(self, monkeypatch, _profit_seed):
        """Above cap -> must fall back to PENDING_APPROVAL (human gate)."""
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True)
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 25.0)
        monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", True)

        from agent_core.profit_remit import stage_profit_remit

        tx = stage_profit_remit(agent_id=DEFAULT_AGENT_ID, amount=30.0)
        assert tx["status"] == "PENDING_APPROVAL"

    def test_audit_trail_records_autonomous_remit(self, monkeypatch, _profit_seed):
        """Every staged withdrawal emits an OWNER_PROFIT_STAGED audit log."""
        import json

        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", False)
        monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", True)

        from agent_core.profit_remit import stage_profit_remit
        from database import get_recent_logs

        tx = stage_profit_remit(agent_id=DEFAULT_AGENT_ID, amount=10.0)

        logs = get_recent_logs(limit=20)
        remit_logs = [l for l in logs if l.get("log_type") == "OWNER_PROFIT_STAGED"]
        assert len(remit_logs) >= 1
        details = json.loads(remit_logs[-1].get("details_json") or "{}")
        assert details.get("autonomous") is False
        assert details.get("tx_id") == tx["id"]


class TestPhase39FailClosed:
    """Security posture: flag cannot be bypassed by other config."""

    def test_flag_off_ignores_autonomy_flags(self, monkeypatch, _profit_seed):
        """Flag OFF + everything else ON -> still PENDING_APPROVAL."""
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", False)
        monkeypatch.setattr(config, "REQUIRE_HUMAN_APPROVAL", False)
        monkeypatch.setattr(config, "AUTONOMY_ENABLED", True)
        monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", True)

        from agent_core.profit_remit import stage_profit_remit

        tx = stage_profit_remit(agent_id=DEFAULT_AGENT_ID, amount=10.0)
        assert tx["status"] == "PENDING_APPROVAL"