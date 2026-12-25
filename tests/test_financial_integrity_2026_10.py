"""Financial integrity regressions (audit 2026-10).

  * hourly/daily windows counted only COMPLETED rows: money in flight
    (SUBMITTED) or with an ambiguous outcome (UNKNOWN_RECOVERY) was invisible,
    and the cap check ran OUTSIDE the execution's write lock;
  * a failed send after signing was recorded as FAILED (frees the window and
    invites a duplicate payment) instead of UNKNOWN;
  * a recipient-name prefix exempted any transfer type from every spend cap;
  * the auto-executor treated an EMPTY type allowlist as "everything allowed",
    a batch override could RAISE the configured batch cap, a failed attempt did
    not count against the batch, and autonomous creator remits had no 24h cap.

Hermetic: mock ledger, fake broadcast, no signing, no network.
"""
import hashlib
import time
import uuid

import pytest
from solders.pubkey import Pubkey

from agents_store import DEFAULT_AGENT_ID, update_agent
from config import config
from database import get_db
from guardrails import guardrails
from wallet import agent_wallet


def _pubkey(seed: str) -> str:
    return str(Pubkey(hashlib.blake2b(seed.encode(), digest_size=32).digest()))


RCPT = _pubkey("fin-integrity-recipient")


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at) VALUES (?, ?, ?)",
                     (RCPT, "fin-integrity", 0.0))
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 100.0, "sol_balance": 1.0, "is_paused": 0, "is_killed": 0,
                                    "status": "ALIVE", "budget_per_tx_usd": 5.0, "budget_hourly_usd": 3.0,
                                    "budget_daily_usd": 10.0})
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    yield
    update_agent(DEFAULT_AGENT_ID, {"is_paused": 0, "status": "ALIVE"})


def _row(amount, status, tx_type="USDC_TRANSFER", approved_by_human=1, ts=None):
    tx_id = f"fin_{uuid.uuid4().hex[:12]}"
    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_type, amount, recipient, status, timestamp, agent_id,"
                     " approved_by_human) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (tx_id, tx_type, amount, RCPT, status, ts or time.time(), DEFAULT_AGENT_ID,
                      approved_by_human))
        conn.commit()
    return tx_id


def _status(tx_id):
    with get_db() as conn:
        return conn.execute("SELECT status FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


# ── spend windows ─────────────────────────────────────────────────────────


def test_in_flight_and_ambiguous_spends_count_against_the_windows():
    _row(1.0, "COMPLETED")
    _row(0.5, "SUBMITTED")
    _row(0.25, "UNKNOWN_RECOVERY")
    _row(9.0, "FAILED")
    _row(9.0, "PENDING_APPROVAL")
    assert guardrails.get_daily_spent(DEFAULT_AGENT_ID) == pytest.approx(1.75)
    assert guardrails.get_hourly_spent(DEFAULT_AGENT_ID) == pytest.approx(1.75)


def test_recipient_prefix_no_longer_exempts_a_transfer_from_caps():
    ok, msg = guardrails.validate_transaction_safety(
        6.0, "OwnerTreasuryWithdrawalAddress99999999999999", tx_type="USDC_TRANSFER", agent_id=DEFAULT_AGENT_ID)
    assert not ok and "Per-transaction limit" in msg


def test_two_executions_cannot_both_pass_the_window(monkeypatch):
    """Both passed the pre-check (simulated race): the in-lock re-check stops
    the second one before anything is submitted."""
    import chain.broadcast as cb

    a, b = _row(2.0, "PENDING_APPROVAL"), _row(2.0, "PENDING_APPROVAL")
    monkeypatch.setattr(guardrails, "validate_transaction_safety", lambda *a, **k: (True, "raced"))
    monkeypatch.setattr(cb, "confirm_transfer", lambda *a, **k: "fake_hash_" + uuid.uuid4().hex)
    agent_wallet.execute_approved_transaction(a)
    assert _status(a) == "COMPLETED"
    with pytest.raises(ValueError, match="Hourly spending limit"):       # 2 + 2 > 3
        agent_wallet.execute_approved_transaction(b)
    assert _status(b) == "PENDING_APPROVAL"


# ── ambiguous broadcast outcome ───────────────────────────────────────────


def _signer_state(op_id, state):
    from finance.signing import ensure_schema

    ensure_schema()
    with get_db() as conn:
        conn.execute("INSERT OR REPLACE INTO signer_operations (operation_id, operation_type, network,"
                     " intent_digest, state, created_at, updated_at) VALUES (?, 'transfer', 'solana-devnet',"
                     " 'd', ?, ?, ?)", (op_id, state, time.time(), time.time()))
        conn.commit()


@pytest.mark.parametrize("signer_state", ["PREPARED", "SIGNED", "BROADCAST", "UNKNOWN"])
def test_send_failure_after_signing_is_unknown_not_failed(monkeypatch, signer_state):
    import chain.broadcast as cb

    tx = _row(1.0, "PENDING_APPROVAL")

    def send(*a, operation_id="", **k):
        _signer_state(operation_id, signer_state)
        raise TimeoutError("RPC timed out after send")

    monkeypatch.setattr(cb, "confirm_transfer", send)
    with pytest.raises(ValueError, match="UNKNOWN"):
        agent_wallet.execute_approved_transaction(tx)
    assert _status(tx) == "UNKNOWN_RECOVERY"
    assert guardrails.get_daily_spent(DEFAULT_AGENT_ID) == pytest.approx(1.0)   # still counted
    with pytest.raises(ValueError, match="not pending approval"):               # never retried
        agent_wallet.execute_approved_transaction(tx)


def test_failure_before_the_signer_is_failed(monkeypatch):
    import chain.broadcast as cb

    tx = _row(1.0, "PENDING_APPROVAL")

    def refuse(*a, **k):
        raise RuntimeError("Broadcast on-chain bloqueado (ALLOW_ONCHAIN_BROADCAST=false).")

    monkeypatch.setattr(cb, "confirm_transfer", refuse)
    with pytest.raises(ValueError, match="broadcast failed"):
        agent_wallet.execute_approved_transaction(tx)
    assert _status(tx) == "FAILED"


# ── auto-executor ─────────────────────────────────────────────────────────


@pytest.fixture
def autoexec(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_AUTONOMOUS_EXECUTION", True)
    monkeypatch.setattr(config, "AUTONOMOUS_QUARANTINE_USDC", 100.0)
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", False)
    from agent_core.auto_executor import run_autonomous_execution
    return run_autonomous_execution  # picks READY rows only (A-2)


def test_empty_type_allowlist_executes_nothing(monkeypatch, autoexec):
    monkeypatch.setattr(config, "AUTONOMOUS_TX_TYPES", "")
    tx = _row(0.01, "READY")
    out = autoexec(DEFAULT_AGENT_ID)
    assert out["executed"] == 0 and any(s["tx_id"] == tx for s in out["skipped"])
    assert _status(tx) == "READY"


def test_batch_override_can_only_lower_the_cap(monkeypatch, autoexec):
    monkeypatch.setattr(config, "AUTONOMOUS_TX_TYPES", "USDC_TRANSFER")
    monkeypatch.setattr(config, "AUTONOMOUS_EXECUTION_BATCH_USDC", 0.05)
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_LIMITS_USDC", {"PER_TX": 1.0})
    tx = _row(0.10, "READY")
    out = autoexec(DEFAULT_AGENT_ID, batch_override=1_000.0)
    assert out["executed"] == 0 and any("batch cap" in s["reason"] for s in out["skipped"])
    assert _status(tx) == "READY"


def test_a_failed_attempt_still_uses_batch_room(monkeypatch, autoexec):
    monkeypatch.setattr(config, "AUTONOMOUS_TX_TYPES", "USDC_TRANSFER")
    monkeypatch.setattr(config, "AUTONOMOUS_EXECUTION_BATCH_USDC", 0.15)
    monkeypatch.setattr(config, "DEVNET_AUTONOMY_LIMITS_USDC", {"PER_TX": 1.0})
    first = _row(0.10, "READY", ts=time.time() - 10)
    second = _row(0.10, "READY", ts=time.time())
    attempted = []

    def ambiguous(tx_id, source="human"):
        attempted.append(tx_id)
        raise ValueError("On-chain outcome UNKNOWN (reconciliation required)")

    monkeypatch.setattr(agent_wallet, "execute_approved_transaction", ambiguous)
    out = autoexec(DEFAULT_AGENT_ID)
    assert attempted == [first]
    assert any(s["tx_id"] == second and "batch cap" in s["reason"] for s in out["skipped"])


def test_autonomous_creator_remits_have_an_independent_24h_cap(monkeypatch, autoexec):
    monkeypatch.setattr(config, "AUTONOMOUS_TX_TYPES", "USDC_TRANSFER")
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS", True)
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", 10.0)
    monkeypatch.setattr(config, "PROFIT_REMIT_AUTONOMOUS_DAILY_MAX_USD", 10.0)
    _row(8.0, "COMPLETED", tx_type="OWNER_PROFIT_WITHDRAWAL", approved_by_human=0)
    pending = _row(5.0, "READY", tx_type="OWNER_PROFIT_WITHDRAWAL", approved_by_human=0)
    called = []
    monkeypatch.setattr(agent_wallet, "execute_approved_transaction", lambda *a, **k: called.append(a))
    out = autoexec(DEFAULT_AGENT_ID)
    assert not called
    assert any(q["tx_id"] == pending and "24h cap" in q["reason"] for q in out["quarantined"])
