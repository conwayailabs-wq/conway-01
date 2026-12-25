"""Tests for Phase R-Autonomo: soft quarantine + turn transfer limit.

Validates the automaton-inspired pattern we copied from Conway-Research:
  - ``classify_autonomous_tx``: creator/funding money and amounts above the
    quarantine cap are NEVER autonomously executed (human approval remains).
  - ``run_autonomous_execution`` respects the quarantine verdict, reports
    ``quarantined`` separately, and stops after the per-turn transfer limit.
"""

import hashlib

import pytest

from agents_store import DEFAULT_AGENT_ID, update_agent
from config import config
from database import get_db
from guardrails import guardrails
from solders.pubkey import Pubkey
from wallet import agent_wallet

_WHITELISTED = {
    "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg": "seed-treasury",
}


def _pubkey(seed: str) -> str:
    return str(Pubkey(hashlib.blake2b(seed.encode(), digest_size=32).digest()))


@pytest.fixture(autouse=True)
def _isolate_db():
    """Isolate each test: clear txs, seed whitelist for our recipients."""
    recipients = set(_WHITELISTED)
    recipients.add(_pubkey("below-cap-1"))
    for i in range(3):
        recipients.add(_pubkey(f"turn-{i}"))
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        for addr in recipients:
            conn.execute(
                "INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at)"
                " VALUES (?, ?, ?)",
                (addr, "test-recipient", 0.0),
            )
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {
        "usdc_balance": 100.0,
        "sol_balance": 1.0,
        "is_paused": 0,
        "is_killed": 0,
        "status": "ALIVE",
    })
    yield


def _stage(amount: float, recipient: str = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"):
    # READY = staged without a human requirement: the only state the autonomous
    # executor picks up (A-2); PENDING_APPROVAL rows wait for a human.
    from unittest.mock import patch as _patch
    with _patch.object(config, "REQUIRE_HUMAN_APPROVAL", False):
        return agent_wallet.stage_usdc_transfer(
            recipient=recipient, amount=amount, task_step_id="", agent_id=DEFAULT_AGENT_ID
        )


class TestClassifyAutonomousTx:
    def test_creator_withdrawal_never_autonomous(self):
        assert (
            guardrails.classify_autonomous_tx(0.001, "OWNER_PROFIT_WITHDRAWAL", DEFAULT_AGENT_ID)
            == "quarantine"
        )

    def test_fund_child_never_autonomous(self):
        assert (
            guardrails.classify_autonomous_tx(0.05, "FUND_CHILD", DEFAULT_AGENT_ID)
            == "quarantine"
        )

    def test_below_cap_auto(self):
        config.AUTONOMOUS_QUARANTINE_USDC = 0.02
        assert guardrails.classify_autonomous_tx(0.01, "USDC_TRANSFER", DEFAULT_AGENT_ID) == "auto"

    def test_above_cap_quarantine(self):
        config.AUTONOMOUS_QUARANTINE_USDC = 0.02
        assert guardrails.classify_autonomous_tx(0.10, "USDC_TRANSFER", DEFAULT_AGENT_ID) == "quarantine"


class TestPhase39AutonomousProfitRemit:
    """P2 — opt-in autonomous creator remittance behind a hard cap."""

    def test_flag_off_default_quarantines(self, monkeypatch):
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", False)
        assert (
            guardrails.classify_autonomous_tx(1.0, "OWNER_PROFIT_WITHDRAWAL", DEFAULT_AGENT_ID)
            == "quarantine"
        )

    def test_flag_on_below_cap_is_auto(self, monkeypatch):
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True)
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 25.0)
        assert (
            guardrails.classify_autonomous_tx(10.0, "OWNER_PROFIT_WITHDRAWAL", DEFAULT_AGENT_ID)
            == "auto"
        )

    def test_flag_on_at_cap_is_auto(self, monkeypatch):
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True)
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 25.0)
        assert (
            guardrails.classify_autonomous_tx(25.0, "OWNER_PROFIT_WITHDRAWAL", DEFAULT_AGENT_ID)
            == "auto"
        )

    def test_flag_on_above_cap_quarantines(self, monkeypatch):
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True)
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 25.0)
        assert (
            guardrails.classify_autonomous_tx(25.01, "OWNER_PROFIT_WITHDRAWAL", DEFAULT_AGENT_ID)
            == "quarantine"
        )

    def test_allowlist_gated_by_flag(self, monkeypatch):
        from agent_core.auto_executor import _allowlist

        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", False)
        assert "OWNER_PROFIT_WITHDRAWAL" not in _allowlist()

        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True)
        assert "OWNER_PROFIT_WITHDRAWAL" in _allowlist()

    def test_caps_fail_closed_without_flag(self, monkeypatch):
        from agent_core.auto_executor import _caps_for

        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", False)
        assert _caps_for("OWNER_PROFIT_WITHDRAWAL") == (0.0, 0.0)

        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True)
        monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 25.0)
        assert _caps_for("OWNER_PROFIT_WITHDRAWAL") == (25.0, 25.0)


class TestAutoExecutorQuarantineAndTurnLimit:
    def test_quarantined_tx_left_for_human(self, monkeypatch):
        monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", True)
        monkeypatch.setattr(config, "AUTONOMOUS_QUARANTINE_USDC", 0.02)
        tx = _stage(0.50)  # above 0.02 → quarantine

        from agent_core.auto_executor import run_autonomous_execution

        summary = run_autonomous_execution(DEFAULT_AGENT_ID)
        assert summary["gate"] == "ON"
        assert summary["executed"] == 0
        assert any(q["tx_id"] == tx["id"] for q in summary["quarantined"])

    def test_below_cap_executes(self, monkeypatch):
        monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", True)
        monkeypatch.setattr(config, "AUTONOMOUS_QUARANTINE_USDC", 0.02)
        tx = _stage(0.005, recipient=_pubkey("below-cap-1"))

        from agent_core.auto_executor import run_autonomous_execution

        summary = run_autonomous_execution(DEFAULT_AGENT_ID, batch_override=10.0)
        assert not any(q["tx_id"] == tx["id"] for q in summary["quarantined"])
        assert any(d["tx_id"] == tx["id"] for d in summary["detail"])

    def test_turn_transfer_limit(self, monkeypatch):
        monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", True)
        monkeypatch.setattr(config, "AUTONOMOUS_QUARANTINE_USDC", 0.02)
        staged = [_stage(0.001, recipient=_pubkey(f"turn-{i}")) for i in range(3)]

        from agent_core.auto_executor import run_autonomous_execution

        monkeypatch.setattr(config, "AUTONOMOUS_TURN_TRANSFER_LIMIT", 1)
        summary = run_autonomous_execution(DEFAULT_AGENT_ID, batch_override=10.0)

        staged_ids = {t["id"] for t in staged}
        executed_ids = {d["tx_id"] for d in summary["detail"]}
        assert len(executed_ids & staged_ids) <= 1
        assert any("turn transfer limit" in s.get("reason", "") for s in summary["skipped"])


class TestAlertingNoop:
    def test_no_webhook_is_noop(self, monkeypatch):
        from alerting import send_alert

        monkeypatch.setattr(config, "AUTONOMOUS_NOTIFY_WEBHOOK", "")
        assert send_alert("APPROVE", "test") is False  # no-op, never raises