"""R-1 (2026-10-13): PROCESS_PROPOSAL must not schedule a retry of a trade that
may already be on-chain.

execute_trade_swap claims READY -> SUBMITTED atomically before any Jupiter /
signer call and only returns the row to READY for failures proven to happen
before anything was sent. The handler used to map ANY exception (and any
non-specific failure) to RETRYABLE_FAILURE — e.g. a crash after the claim, with
the row left SUBMITTED — inviting a second attempt of the same trade. The result
is now decided from the persisted proposal state, never from the exception text.
"""
from unittest.mock import MagicMock, patch

import pytest

from agent_core.scheduler_handlers import JobResultStatus, execute_job
from database import get_db
from tests.test_scheduler_handlers import _insert_proposal, isolated_db  # noqa: F401  (autouse fixture)


def _set_status(pid, status):
    with get_db() as conn:
        conn.execute("UPDATE trade_proposals SET status = ? WHERE id = ?", (status, pid))
        conn.commit()


def _run(pid, dispatch):
    adapter = MagicMock(is_real_money=True, key_manager=MagicMock())
    with patch("agent_core.scheduler_handlers.config") as cfg, \
         patch("finance.get_finance_adapter", return_value=adapter), \
         patch("economic_core.trading_engine.dispatch_proposal_execution", side_effect=dispatch):
        cfg.TRADING_AUTO_EXECUTE = True
        return execute_job("PROCESS_PROPOSAL", {"payload_version": 1, "proposal_id": pid})


def _claim_then(effect):
    """Simulate execute_trade_swap: claim (READY -> SUBMITTED), then `effect`."""
    def dispatch(proposal, _signer):
        _set_status(proposal["id"], "SUBMITTED")
        if isinstance(effect, BaseException):
            raise effect
        return effect
    return dispatch


def test_exception_after_the_claim_is_unknown_not_retryable():
    pid = _insert_proposal("READY")
    r = _run(pid, _claim_then(RuntimeError("connection reset while sending")))
    assert r.status == JobResultStatus.UNKNOWN_RECOVERY
    assert "state=SUBMITTED" in r.message


def test_generic_failure_after_the_claim_is_unknown_not_retryable():
    pid = _insert_proposal("READY")
    r = _run(pid, _claim_then({"ok": False, "reason": "unexpected"}))
    assert r.status == JobResultStatus.UNKNOWN_RECOVERY


def test_exception_before_the_claim_is_retryable():
    pid = _insert_proposal("READY")

    def dispatch(_proposal, _signer):
        raise RuntimeError("quote endpoint down")  # nothing claimed, row still READY

    r = _run(pid, dispatch)
    assert r.status == JobResultStatus.RETRYABLE_FAILURE


def test_released_claim_is_retryable():
    pid = _insert_proposal("READY")

    def dispatch(proposal, _signer):
        _set_status(proposal["id"], "SUBMITTED")
        _set_status(proposal["id"], "READY")  # proven pre-broadcast failure -> released
        return {"ok": False, "reason": "no route"}

    r = _run(pid, dispatch)
    assert r.status == JobResultStatus.RETRYABLE_FAILURE


def test_exception_after_execution_is_replay_prevented():
    pid = _insert_proposal("READY")

    def dispatch(proposal, _signer):
        _set_status(proposal["id"], "EXECUTED")
        raise RuntimeError("audit log write failed after success")

    r = _run(pid, dispatch)
    assert r.status == JobResultStatus.REPLAY_PREVENTED


@pytest.mark.parametrize("terminal", ["FAILED", "QUARANTINED", "REJECTED"])
def test_terminal_state_after_failure_is_terminal(terminal):
    pid = _insert_proposal("READY")

    def dispatch(proposal, _signer):
        _set_status(proposal["id"], terminal)
        return {"ok": False, "reason": "gave up"}

    r = _run(pid, dispatch)
    assert r.status == JobResultStatus.TERMINAL_FAILURE


def test_unreadable_state_is_unknown_never_retried():
    pid = _insert_proposal("READY")

    def dispatch(_proposal, _signer):
        raise RuntimeError("boom")

    real_get_db = get_db
    calls = {"n": 0}

    def flaky_get_db():
        calls["n"] += 1
        if calls["n"] > 1:  # first call = the handler's own SELECT; later = classification
            raise OSError("database is locked")
        return real_get_db()

    with patch("agent_core.scheduler_handlers.get_db", side_effect=flaky_get_db):
        r = _run(pid, dispatch)
    assert r.status == JobResultStatus.UNKNOWN_RECOVERY
