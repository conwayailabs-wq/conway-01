"""H-3 regressions (2026-10): spend windows count a spend when it is RESERVED.

Before: the hourly/daily windows (and the autonomous remit 24 h total) filtered
counted rows by `timestamp`, the STAGING time. Execution never touched it, so
transfers staged more than a day earlier and executed now were invisible to
every window: stage N sub-cap transfers, wait, execute them all. Now the row
carries `spend_reserved_at` (set when it moves to SUBMITTED / SENDING) and the
windows use COALESCE(spend_reserved_at, timestamp).

Hermetic: mock ledger, fake broadcast / fake KMS, no network, no funds.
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

RCPT = str(Pubkey(hashlib.blake2b(b"h3-recipient", digest_size=32).digest()))
TWO_DAYS_AGO = time.time() - 2 * 86400


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at) VALUES (?, ?, ?)",
                     (RCPT, "h3", 0.0))
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 100.0, "sol_balance": 10.0, "is_paused": 0, "is_killed": 0,
                                    "status": "ALIVE", "budget_per_tx_usd": 5.0, "budget_hourly_usd": 3.0,
                                    "budget_daily_usd": 10.0})
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(guardrails, "trigger_auto_pause", lambda *a, **k: None)
    import chain.broadcast as cb
    monkeypatch.setattr(cb, "confirm_transfer", lambda *a, **k: "fake_" + uuid.uuid4().hex)
    yield
    update_agent(DEFAULT_AGENT_ID, {"is_paused": 0, "status": "ALIVE"})


def _stage_old_usdc(amount):
    tx = agent_wallet.stage_usdc_transfer(amount=amount, recipient=RCPT, idempotency_key=uuid.uuid4().hex)
    with get_db() as conn:  # staged two days ago, executed only now
        conn.execute("UPDATE transactions SET timestamp = ? WHERE id = ?", (TWO_DAYS_AGO, tx["id"]))
        conn.commit()
    return tx["id"]


def _status(tx_id):
    with get_db() as conn:
        return conn.execute("SELECT status FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


def test_old_staged_rows_executed_now_count_in_the_windows():
    first, second = _stage_old_usdc(2.0), _stage_old_usdc(2.0)
    agent_wallet.execute_approved_transaction(first)
    assert _status(first) == "COMPLETED"
    assert guardrails.get_hourly_spent(DEFAULT_AGENT_ID) == pytest.approx(2.0)
    assert guardrails.get_daily_spent(DEFAULT_AGENT_ID) == pytest.approx(2.0)
    # 2.0 already executed this hour + 2.0 > $3 hourly cap
    assert guardrails.spend_cap_violation(2.0, "USDC_TRANSFER", DEFAULT_AGENT_ID) \
        == "Hourly spending limit ($3.00) reached!"
    with pytest.raises(ValueError, match="Hourly spending limit"):
        agent_wallet.execute_approved_transaction(second)
    assert _status(second) == "PENDING_APPROVAL"


def test_devnet_sending_reservation_is_stamped():
    import chain.devnet_tx as dt
    from tests.test_devnet_send_outcome_l5 import FakeKMS
    from unittest.mock import patch
    from solders.hash import Hash

    tx_id = f"h3_{uuid.uuid4().hex[:12]}"
    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_type, amount, recipient, token, status, timestamp, agent_id)"
                     " VALUES (?, 'SOL_TRANSFER', 0.01, ?, 'SOL', 'PENDING_APPROVAL', ?, ?)",
                     (tx_id, RCPT, TWO_DAYS_AGO, DEFAULT_AGENT_ID))
        conn.commit()
    kms = FakeKMS()
    before = time.time()
    with patch.object(dt, "_require_devnet", lambda: None), patch.object(dt, "_kms", lambda: kms), \
            patch.object(dt, "_latest_blockhash_info", lambda: (str(Hash.new_unique()), 1_000)), \
            patch.object(dt, "_send_raw_tx", dt._first_signature), \
            patch.object(config, "TX_CONFIRM_MAX_ATTEMPTS", 0):
        dt.broadcast_transaction(tx_id)
    with get_db() as conn:
        reserved = conn.execute("SELECT spend_reserved_at FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]
    assert reserved is not None and reserved >= before


def _insert(status, ts, reserved=None, tx_type="USDC_TRANSFER", amount=1.0, approved=1):
    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_type, amount, recipient, token, status, timestamp, agent_id,"
                     " approved_by_human, spend_reserved_at) VALUES (?, ?, ?, ?, 'USDC-MOCK', ?, ?, ?, ?, ?)",
                     (f"h3_{uuid.uuid4().hex[:12]}", tx_type, amount, RCPT, status, ts, DEFAULT_AGENT_ID,
                      approved, reserved))
        conn.commit()


def test_legacy_rows_without_reservation_time_fall_back_to_timestamp():
    _insert("SUBMITTED", time.time(), reserved=None)      # recent legacy row: counted
    _insert("COMPLETED", TWO_DAYS_AGO, reserved=None)     # old legacy row: outside both windows
    assert guardrails.get_hourly_spent(DEFAULT_AGENT_ID) == pytest.approx(1.0)
    assert guardrails.get_daily_spent(DEFAULT_AGENT_ID) == pytest.approx(1.0)


def test_autonomous_remit_24h_total_uses_reservation_time():
    from agent_core.auto_executor import _autonomous_remit_spent_24h

    _insert("SUBMITTED", TWO_DAYS_AGO, reserved=time.time(), tx_type="OWNER_PROFIT_WITHDRAWAL", amount=4.0,
            approved=0)
    _insert("COMPLETED", TWO_DAYS_AGO, reserved=None, tx_type="OWNER_PROFIT_WITHDRAWAL", amount=7.0, approved=0)
    assert _autonomous_remit_spent_24h(DEFAULT_AGENT_ID) == pytest.approx(4.0)
