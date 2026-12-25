"""Phase R3b — Automatic creator remittance tests (hermetic, stage-only)."""
import json
from unittest.mock import patch

import pytest

from config import config
from agents_store import DEFAULT_AGENT_ID, update_agent
from database import autonomy_kv_delete, get_db
from agent_core.profit_remit import check_and_stage, run_profit_remit_safe

T0 = 1_700_000_000.0


@pytest.fixture(autouse=True)
def _clean_state():
    autonomy_kv_delete("profit_remit_last_at")
    yield
    autonomy_kv_delete("profit_remit_last_at")


def _set_profit(amount: float) -> None:
    update_agent(DEFAULT_AGENT_ID, {"bucket_agent_profit": amount})


def _stage_pending_withdrawal() -> None:
    """Insert a pending OWNER_PROFIT_WITHDRAWAL row directly (blocks staging)."""
    with get_db() as conn:
        conn.execute(
            "INSERT INTO transactions (id, tx_hash, tx_type, amount, recipient,"
            " token, status, timestamp, approved_by_human, agent_id)"
            " VALUES (?, '0x_pending', 'OWNER_PROFIT_WITHDRAWAL', 1.0, 'AbidYzg',"
            " 'USDC', 'PENDING_APPROVAL', ?, 0, ?)",
            (f"tx_pend_{int(T0)}", T0, DEFAULT_AGENT_ID),
        )
        conn.commit()


def _enable(monkeypatch, threshold=5.0, fraction=0.5, cooldown=0.0):
    monkeypatch.setattr(config, "PROFIT_AUTO_REMIT_ENABLED", True)
    monkeypatch.setattr(config, "PROFIT_REMIT_THRESHOLD_USDC", threshold)
    monkeypatch.setattr(config, "PROFIT_REMIT_FRACTION", fraction)
    monkeypatch.setattr(config, "PROFIT_REMIT_COOLDOWN_SECONDS", cooldown)
    monkeypatch.setattr(config, "SOL_FIRST_STRATEGY_ENABLED", False)


def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(config, "PROFIT_AUTO_REMIT_ENABLED", False)
    _set_profit(100.0)
    res = check_and_stage(DEFAULT_AGENT_ID)
    assert res == {"staged": False, "reason": "disabled"}


def test_below_threshold_is_skipped(monkeypatch):
    _enable(monkeypatch, threshold=5.0)
    _set_profit(4.99)
    res = check_and_stage(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert res["reason"] == "below threshold"


def test_stages_fraction_of_profit(monkeypatch):
    _enable(monkeypatch, threshold=5.0, fraction=0.5)
    _set_profit(10.0)
    res = check_and_stage(DEFAULT_AGENT_ID)
    assert res["staged"] is True
    assert res["amount"] == 5.0
    assert res["tx_id"]

    with get_db() as conn:
        row = conn.execute(
            "SELECT tx_type, status, approved_by_human FROM transactions WHERE id = ?",
            (res["tx_id"],),
        ).fetchone()
    assert row["tx_type"] == "OWNER_PROFIT_WITHDRAWAL"
    assert row["status"] == "PENDING_APPROVAL"
    assert row["approved_by_human"] == 0


def test_pending_withdrawal_blocks_new_staging(monkeypatch):
    _enable(monkeypatch)
    _set_profit(50.0)
    _stage_pending_withdrawal()
    res = check_and_stage(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert res["reason"] == "withdrawal already pending"


def test_cooldown_blocks_second_remit(monkeypatch):
    _enable(monkeypatch, threshold=2.0, cooldown=86400.0)
    _set_profit(10.0)
    first = check_and_stage(DEFAULT_AGENT_ID)
    assert first["staged"] is True
    _set_profit(10.0)
    second = check_and_stage(DEFAULT_AGENT_ID)
    assert second["reason"] == "withdrawal already pending"


def test_stage_error_is_swallowed_by_safe_wrapper(monkeypatch):
    _enable(monkeypatch, threshold=5.0)
    _set_profit(10.0)
    # No CREATOR_PAYOUT_WALLET configured → stage_owner_withdrawal raises
    # (fail-closed) → the safe wrapper converts it into a non-fatal result.
    with patch.object(config, "CREATOR_PAYOUT_WALLET", ""), \
         patch.object(config, "TREASURY_OWNER_WALLET", ""):
        res = run_profit_remit_safe(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert "error" in res["reason"]


def test_prefers_exact_minute_of_day_for_take_profit(monkeypatch):
    from agent_core import profit_remit as remit
    from database import autonomy_kv_set

    autonomy_kv_set(
        "profit_take_minute_stats",
        json.dumps({
            "1200": {"attempts": 5, "success": 5},
            "1201": {"attempts": 5, "success": 2},
        }),
    )

    assert remit._get_preferred_minute() == 1200

    monkeypatch.setattr(remit, "_cooldown_ok", lambda: True)
    monkeypatch.setattr(remit, "_pending_withdrawal_exists", lambda *_: False)
    monkeypatch.setattr(remit, "_get_preferred_minute", lambda: 1200)
    monkeypatch.setattr(remit, "_current_minute_of_day", lambda *_args, **_kwargs: 1200)
    _set_profit(10.0)
    _enable(monkeypatch, threshold=5.0, fraction=0.5, cooldown=0.0)
    with patch.object(config, "CREATOR_PAYOUT_WALLET", "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"):
        res = remit.check_and_stage(DEFAULT_AGENT_ID)
    assert res["staged"] is True
