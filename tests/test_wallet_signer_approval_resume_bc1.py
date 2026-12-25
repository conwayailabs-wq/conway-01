"""BC-1 (audit 2026-10-13): on Mainnet the remote signer answers the first
call for an operation with ApprovalRequired (nothing signed, request filed,
signer_operations state AWAITING_APPROVAL). The wallet treated that as a
broadcast failure: the row went FAILED and could never be re-executed after
the operators approved, so no remote-signer transfer could ever complete.
Now the row returns to its approvable status (nothing was spent) and the same
tx_id / operation_id resumes once approvals exist. Hermetic: stubbed
confirm_transfer, isolated DB from tests/conftest.py, no signer, no network."""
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

RCPT = str(Pubkey(hashlib.blake2b(b"bc1-rcpt", digest_size=32).digest()))


@pytest.fixture(autouse=True)
def _iso(monkeypatch):
    from finance import signing
    signing.ensure_schema()
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at)"
                     " VALUES (?, ?, ?)", (RCPT, "bc1", 0.0))
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 100.0, "sol_balance": 1.0, "is_paused": 0,
                                    "is_killed": 0, "status": "ALIVE", "budget_per_tx_usd": 5.0,
                                    "budget_hourly_usd": 3.0, "budget_daily_usd": 10.0})
    monkeypatch.setattr(config, "SIMULATION_MODE", False)


def _row(amount, status="PENDING_APPROVAL"):
    tx_id = f"bc1_{uuid.uuid4().hex[:12]}"
    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_type, amount, recipient, status, timestamp,"
                     " agent_id, approved_by_human) VALUES (?, 'USDC_TRANSFER', ?, ?, ?, ?, ?, 1)",
                     (tx_id, amount, RCPT, status, time.time(), DEFAULT_AGENT_ID))
        conn.commit()
    return tx_id


def _set_signer_state(op_id, state):
    with get_db() as conn:
        conn.execute("INSERT OR REPLACE INTO signer_operations (operation_id, operation_type, network,"
                     " intent_digest, state, created_at, updated_at)"
                     " VALUES (?, 'transfer', 'solana-mainnet', 'd', ?, ?, ?)",
                     (op_id, state, time.time(), time.time()))
        conn.commit()


def _status(tx_id):
    with get_db() as conn:
        return conn.execute("SELECT status, status_onchain FROM transactions WHERE id = ?",
                            (tx_id,)).fetchone()


@pytest.mark.parametrize("initial", ["PENDING_APPROVAL", "READY"])
def test_approval_required_keeps_row_resumable_and_completes_after_approval(monkeypatch, initial):
    import chain.broadcast as cb
    from finance import signing

    tx = _row(2.0, initial)
    calls = []

    def signer(*_a, operation_id="", **_k):
        calls.append(operation_id)
        if len(calls) == 1:
            _set_signer_state(operation_id, "AWAITING_APPROVAL")
            raise signing.ApprovalRequired("operator approvals required")
        _set_signer_state(operation_id, "BROADCAST")
        return "sig_after_approval"

    monkeypatch.setattr(cb, "confirm_transfer", signer)

    with pytest.raises(ValueError, match="awaiting operator approval"):
        agent_wallet.execute_approved_transaction(tx)
    assert tuple(_status(tx)) == (initial, "PENDING")
    # Nothing was signed: the spend window is not charged while waiting.
    assert guardrails.get_daily_spent(DEFAULT_AGENT_ID) == 0.0

    done = agent_wallet.execute_approved_transaction(tx)  # operators approved
    assert done["status"] == "COMPLETED"
    assert calls == [tx, tx]  # same operation_id both times
    assert tuple(_status(tx)) == ("COMPLETED", "CONFIRMED")


def test_genuine_pre_signer_failure_still_marks_failed(monkeypatch):
    import chain.broadcast as cb

    tx = _row(2.0)

    def boom(*_a, operation_id="", **_k):
        raise RuntimeError("rpc down before signing")

    monkeypatch.setattr(cb, "confirm_transfer", boom)
    with pytest.raises(ValueError, match="broadcast failed"):
        agent_wallet.execute_approved_transaction(tx)
    assert _status(tx)[0] == "FAILED"


def test_ambiguous_signer_state_still_unknown_recovery(monkeypatch):
    import chain.broadcast as cb

    tx = _row(2.0)

    def signed_then_lost(*_a, operation_id="", **_k):
        _set_signer_state(operation_id, "SIGNED")
        raise RuntimeError("connection reset after signing")

    monkeypatch.setattr(cb, "confirm_transfer", signed_then_lost)
    with pytest.raises(ValueError, match="UNKNOWN"):
        agent_wallet.execute_approved_transaction(tx)
    assert _status(tx)[0] == "UNKNOWN_RECOVERY"
