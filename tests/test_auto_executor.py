"""Phase 36 (Degrau B) - autonomous transaction executor tests.

Validates the fail-closed auto-executor: allowlist, caps (per-tx + batch),
OWNER_PROFIT_WITHDRAWAL never autonomous, type not in allowlist skipped,
guardrail rejections dont break the batch, OFF gate short-circuits.
"""

import pytest
from unittest.mock import patch

from agents_store import DEFAULT_AGENT_ID, get_agent, update_agent
from config import config
from database import get_db, log_audit
from wallet import agent_wallet

_TEST_RECIPIENT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"


@pytest.fixture(autouse=True)
def _reset_db():
    """Isolate each test: clear txs/audit/whitelist and seed test recipient."""
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM audit_logs")
        conn.execute("DELETE FROM whitelisted_addresses")
        conn.execute(
            "INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at) VALUES (?, ?, ?)",
            (_TEST_RECIPIENT, "test-recipient", 0.0),
        )
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {
        "usdc_balance": 100.0,
        "sol_balance": 1.0,
        "bucket_agent_profit": 0.0,
        "is_paused": 0,
        "is_killed": 0,
        "status": "ALIVE",
    })
    yield


def _stage_usdc(amount: float, recipient: str = _TEST_RECIPIENT):
    # Staged under a policy that does NOT require a human, so the row is READY:
    # the only state the autonomous executor may pick up (A-2).
    with patch.object(config, "REQUIRE_HUMAN_APPROVAL", False):
        tx = agent_wallet.stage_usdc_transfer(
            recipient=recipient, amount=amount, task_step_id="", agent_id=DEFAULT_AGENT_ID
        )
    assert tx["status"] == "READY"
    with get_db() as conn:
        conn.commit()
    return tx


def test_auto_executor_off_by_default():
    """Fail-closed gate: with the flag OFF, nothing executes even if txs exist.

    The flag is patched explicitly so the test is deterministic regardless of
    the operator's .env (which may legitimately enable devnet-sim autonomy).
    """
    from agent_core.auto_executor import run_autonomous_execution

    _stage_usdc(0.05)
    with patch.object(config, "DEVNET_AUTONOMOUS_EXECUTION", False):
        summary = run_autonomous_execution(DEFAULT_AGENT_ID)
    assert summary["gate"] == "OFF"
    assert summary["executed"] == 0


def test_auto_executor_respects_allowlist_and_caps():
    """Within the allowlist and per-tx cap, the tx executes autonomously."""
    from agent_core.auto_executor import run_autonomous_execution

    tx = _stage_usdc(0.05)
    # Quarantine cap patched high so this test exercises the CAPS layer in
    # isolation (quarantine behavior has its own suite in
    # test_autonomy_guardrails.py).
    with patch.object(config, "DEVNET_AUTONOMOUS_EXECUTION", True), \
         patch.object(config, "AUTONOMOUS_QUARANTINE_USDC", 1.0):
        summary = run_autonomous_execution(DEFAULT_AGENT_ID)

    assert summary["gate"] == "ON"
    assert summary["executed"] == 1
    assert summary["total_usd"] == 0.05

    with get_db() as conn:
        row = conn.execute("SELECT * FROM transactions WHERE id = ?", (tx["id"],)).fetchone()
    assert row is not None
    # MockLedger confirma de imediato (SUBMITTED→CONFIRMED); aceitar ambos.
    assert dict(row)["status_onchain"] in ("SUBMITTED", "CONFIRMED")


def test_auto_executor_skips_above_per_tx_cap():
    """A tx above the per-tx cap is skipped, not executed."""
    from agent_core.auto_executor import run_autonomous_execution

    _stage_usdc(0.5)
    with patch.object(config, "DEVNET_AUTONOMOUS_EXECUTION", True), \
         patch.object(config, "AUTONOMOUS_QUARANTINE_USDC", 1.0):
        summary = run_autonomous_execution(DEFAULT_AGENT_ID)

    assert summary["executed"] == 0
    assert any("cap" in s.get("reason", "") for s in summary["skipped"])


def test_auto_executor_respects_batch_cap():
    """Stops once the batch cap would be exceeded (oldest-first ordering)."""
    from agent_core.auto_executor import run_autonomous_execution

    _stage_usdc(0.10)
    _stage_usdc(0.10)
    _stage_usdc(0.10)
    with patch.object(config, "DEVNET_AUTONOMOUS_EXECUTION", True), \
         patch.object(config, "AUTONOMOUS_QUARANTINE_USDC", 1.0):
        summary = run_autonomous_execution(DEFAULT_AGENT_ID)

    assert summary["executed"] == 2
    assert summary["total_usd"] <= 0.25


def test_auto_executor_never_executes_owner_profit_withdrawal():
    """OWNER_PROFIT_WITHDRAWAL is NEVER eligible - creator money stays human-gated."""
    from agent_core.auto_executor import run_autonomous_execution
    from economy import stage_owner_withdrawal

    update_agent(DEFAULT_AGENT_ID, {"bucket_agent_profit": 10.0})
    with patch.object(config, "CREATOR_PAYOUT_WALLET", _TEST_RECIPIENT):
        try:
            owner_tx = stage_owner_withdrawal(0.05)
        except ValueError:
            pytest.skip("Creator payout not configured in test env")

    # Force it READY so the TYPE layer is what is under test (A-2 would already
    # skip a PENDING_APPROVAL row before reaching it).
    with get_db() as conn:
        conn.execute("UPDATE transactions SET status = 'READY' WHERE id = ?", (owner_tx["id"],))
        conn.commit()

    with patch.object(config, "DEVNET_AUTONOMOUS_EXECUTION", True):
        summary = run_autonomous_execution(DEFAULT_AGENT_ID)

    assert summary["executed"] == 0
    assert any(s.get("reason") == "type not autonomous" for s in summary["skipped"])


def test_self_payout_withdrawal_is_blocked():
    """A withdrawal targeting the agent's OWN wallet is refused (accounting integrity).

    Regression guard for the stale pre-CREATOR_PAYOUT_WALLET placeholder txs:
    approving those would book profit as withdrawn while the funds never left
    the agent.
    """
    from economy import stage_owner_withdrawal
    from wallet import agent_wallet

    update_agent(DEFAULT_AGENT_ID, {"bucket_agent_profit": 10.0})
    own_address = "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
    with patch.object(config, "CREATOR_PAYOUT_WALLET", own_address), \
         patch.object(agent_wallet, "get_public_address", lambda aid=None: own_address):
        with pytest.raises(ValueError, match="Self-payout blocked"):
            stage_owner_withdrawal(0.05)



def test_auto_executor_skips_type_not_in_allowlist():
    """FUND_CHILD not in the allowlist -> skipped."""
    from agent_core.auto_executor import run_autonomous_execution

    tx = _stage_usdc(0.05)
    with get_db() as conn:
        conn.execute("UPDATE transactions SET tx_type = 'FUND_CHILD' WHERE id = ?", (tx["id"],))
        conn.commit()

    with patch.object(config, "DEVNET_AUTONOMOUS_EXECUTION", True), \
         patch.object(config, "AUTONOMOUS_TX_TYPES", "USDC_TRANSFER"):
        summary = run_autonomous_execution(DEFAULT_AGENT_ID)

    assert summary["executed"] == 0
    assert any(s.get("reason") == "type not autonomous" for s in summary["skipped"])


def test_auto_executor_audits_each_run():
    """Every auto-execution run writes an audit entry."""
    from agent_core.auto_executor import run_autonomous_execution

    _stage_usdc(0.05)
    with patch.object(config, "DEVNET_AUTONOMOUS_EXECUTION", True), \
         patch.object(config, "AUTONOMOUS_QUARANTINE_USDC", 1.0):
        run_autonomous_execution(DEFAULT_AGENT_ID)

    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs WHERE log_type = 'AUTONOMOUS_EXECUTION'"
        ).fetchall()
    assert len(rows) >= 1


def test_pending_approval_is_never_executed_autonomously():
    """A-2: a row waiting for a human (PENDING_APPROVAL) is not an authorization."""
    from agent_core.auto_executor import run_autonomous_execution

    with patch.object(config, "REQUIRE_HUMAN_APPROVAL", True), \
         patch.object(config, "MAINNET_AUTOMATON_MODE", False):
        tx = agent_wallet.stage_usdc_transfer(
            recipient=_TEST_RECIPIENT, amount=0.05, task_step_id="", agent_id=DEFAULT_AGENT_ID
        )
    assert tx["status"] == "PENDING_APPROVAL"
    with patch.object(config, "DEVNET_AUTONOMOUS_EXECUTION", True), \
         patch.object(config, "AUTONOMOUS_QUARANTINE_USDC", 1.0):
        summary = run_autonomous_execution(DEFAULT_AGENT_ID)
    assert summary["executed"] == 0
    with get_db() as conn:
        row = dict(conn.execute("SELECT status, approved_by_human FROM transactions WHERE id = ?",
                                (tx["id"],)).fetchone())
    assert row["status"] == "PENDING_APPROVAL"
