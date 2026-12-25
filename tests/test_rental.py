"""Tests for the REAL RENT survival invoice (agent_core/rental.py + staging).

The rent is a machine-state invoice like the reference automaton's VM bill:
it accrues per day, is paid ONLY by COMPLETED non-simulated creator
withdrawals, and past the grace period the verdict is DEAD.
"""
from __future__ import annotations

from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from agent_core.profit_remit import check_and_stage_rent
from agent_core.rental import KV_START, get_rental_status
from agents_store import DEFAULT_AGENT_ID
from config import config
from database import autonomy_kv_delete, get_db

NOW = 1_800_000_000.0
DAY = 86400.0


def _rental(**over):
    """Patch the four RENTAL_* knobs at call time (rental reads them live)."""
    defaults = {"enforce": True, "daily": 0.05, "grace": 3.0, "start": 0.0}
    defaults.update(over)
    return [
        patch.object(config, "RENTAL_ENFORCE", defaults["enforce"], create=True),
        patch.object(config, "RENTAL_DAILY_USDC", defaults["daily"], create=True),
        patch.object(config, "RENTAL_GRACE_DAYS", defaults["grace"], create=True),
        patch.object(config, "RENTAL_START_TS", defaults["start"], create=True),
    ]


def _rented(**over):
    """Apply the rental patches as a single context manager."""
    stack = ExitStack()
    for p in _rental(**over):
        stack.enter_context(p)
    return stack


def _add_tx(status: str, amount: float, ts: float, simulated: int = 0) -> None:
    with get_db() as conn:
        conn.execute(
            "INSERT INTO transactions (id, tx_hash, tx_type, amount, recipient,"
            " token, status, timestamp, approved_by_human, agent_id, is_simulated)"
            " VALUES (?, ?, 'OWNER_PROFIT_WITHDRAWAL', ?, 'AbidYzg', 'USDC',"
            " ?, ?, 0, ?, ?)",
            (
                f"tx_{status}_{ts}_{simulated}",
                f"0x_{ts}_{simulated}",
                amount,
                status,
                ts,
                DEFAULT_AGENT_ID,
                simulated,
            ),
        )


def setup_function() -> None:  # noqa: N802 - pytest hook
    autonomy_kv_delete(KV_START)
    autonomy_kv_delete("rent_stage_last_at")


def teardown_function() -> None:  # noqa: N802 - pytest hook
    autonomy_kv_delete(KV_START)
    autonomy_kv_delete("rent_stage_last_at")


# ---------------------------------------------------------------------------
# Verdict (agent_core/rental.py)
# ---------------------------------------------------------------------------


def test_disabled_is_fail_open_never_dead():
    with _rented(enforce=False):
        st = get_rental_status(now=NOW)
    assert st["enabled"] is False
    assert st["dead"] is False
    assert st["status"] == "DISABLED"


def test_zero_daily_rent_is_disabled():
    with _rented(daily=0.0):
        st = get_rental_status(now=NOW)
    assert st["enabled"] is False
    assert st["dead"] is False


def test_alive_within_grace_window():
    with _rented(start=NOW - 1 * DAY):
        st = get_rental_status(now=NOW)
    assert st["enabled"] is True
    assert st["dead"] is False
    assert st["status"] == "BEHIND"  # owes, but inside grace
    assert st["grace_left_days"] > 0


def test_dead_past_grace_with_zero_payments():
    with _rented(start=NOW - 10 * DAY):
        st = get_rental_status(now=NOW)
    assert st["enabled"] is True
    assert st["dead"] is True
    assert st["status"] == "DEAD"
    assert st["unpaid_usdc"] > 0.4  # 10 days * 0.05


def test_completed_real_payment_keeps_alive():
    _add_tx("COMPLETED", 1.0, NOW - 5 * DAY, simulated=0)
    with _rented(start=NOW - 10 * DAY):
        st = get_rental_status(now=NOW)
    assert st["paid_usdc"] == 1.0
    assert st["dead"] is False
    assert st["status"] == "PAID"


def test_staged_pending_tx_never_pays_rent():
    _add_tx("PENDING_APPROVAL", 1.0, NOW - 5 * DAY)
    with _rented(start=NOW - 10 * DAY):
        st = get_rental_status(now=NOW)
    assert st["paid_usdc"] == 0.0
    assert st["dead"] is True


def test_simulated_tx_never_pays_rent():
    _add_tx("COMPLETED", 1.0, NOW - 5 * DAY, simulated=1)
    with _rented(start=NOW - 10 * DAY):
        st = get_rental_status(now=NOW)
    assert st["paid_usdc"] == 0.0
    assert st["dead"] is True


def test_payment_before_window_never_pays_rent():
    _add_tx("COMPLETED", 1.0, NOW - 20 * DAY, simulated=0)  # before start_ts
    with _rented(start=NOW - 10 * DAY):
        st = get_rental_status(now=NOW)
    assert st["paid_usdc"] == 0.0
    assert st["dead"] is True


# ---------------------------------------------------------------------------
# Staging (agent_core/profit_remit.check_and_stage_rent)
# ---------------------------------------------------------------------------


def _stage_patches(unpaid_start=NOW - 2 * DAY, real_money=False, live_balance=0.0):
    return [
        *_rental(start=unpaid_start),  # 2 days * 0.05 = $0.10 unpaid
        patch("time.time", return_value=NOW),  # freeze the clock: NOW > unpaid_start
        patch("economy.stage_owner_withdrawal", return_value={"id": 99}),
        patch(
            "finance.get_finance_adapter",
            return_value=SimpleNamespace(
                is_real_money=real_money, get_usdc_balance=lambda: live_balance
            ),
        ),
    ]


def _entered(patches):
    """Enter every patch of the list in one ExitStack context manager."""
    stack = ExitStack()
    for p in patches:
        stack.enter_context(p)
    return stack


def test_rent_staging_happy_path_and_cooldown():
    patches = _stage_patches()
    with _entered(patches):
        first = check_and_stage_rent(DEFAULT_AGENT_ID)
        assert first["staged"] is True
        assert first["kind"] == "RENT"
        assert first["amount"] == 0.10
        assert first["tx_id"] == 99

        second = check_and_stage_rent(DEFAULT_AGENT_ID)
        assert second["staged"] is False
        assert second["reason"] == "cooldown"


def test_rent_staging_needs_enforcement():
    with _rented(enforce=False, start=NOW - 2 * DAY):
        res = check_and_stage_rent(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert res["reason"] == "rental not enforced"


def test_rent_staging_blocked_by_pending_withdrawal():
    _add_tx("PENDING_APPROVAL", 1.0, NOW - DAY)
    patches = _stage_patches()
    with _entered(patches):
        res = check_and_stage_rent(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert res["reason"] == "withdrawal already pending"


def test_rent_staging_capped_by_live_balance_when_real_money():
    patches = _stage_patches(real_money=True, live_balance=0.07)
    with _entered(patches):
        res = check_and_stage_rent(DEFAULT_AGENT_ID)
    assert res["staged"] is True
    assert res["amount"] == 0.07  # min(unpaid=0.10, live=0.07)


def test_rent_staging_refuses_when_real_balance_is_zero():
    patches = _stage_patches(real_money=True, live_balance=0.0)
    with _entered(patches):
        res = check_and_stage_rent(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert "insufficient live USDC" in res["reason"]


def test_rent_staging_no_debt_no_stage():
    patches = _stage_patches(unpaid_start=NOW)  # window starts now → nothing owed
    with _entered(patches):
        res = check_and_stage_rent(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert res["reason"] == "no unpaid rent"
