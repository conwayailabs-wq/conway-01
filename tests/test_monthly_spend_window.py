"""MONTHLY_LIMIT_USD was declared and validated but never enforced (2026-10-14).

A sequence of spends that each stays inside the hourly/daily caps must still
be refused once the wallet-wide 30-day sum would exceed MONTHLY_LIMIT_USD.
Same counted statuses and same paths (pre-check and in-lock re-check) as the
hourly/daily windows. Hermetic: isolated DB from tests/conftest.py, USDC rows.
"""
import time
import uuid

import pytest

from config import config
from database import get_db
from guardrails import guardrails

DAY = 86400.0


@pytest.fixture(autouse=True)
def _iso(monkeypatch):
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.commit()
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(config, "PER_TX_LIMIT_USD", 100.0)
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 10.0)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 10.0)
    monkeypatch.setattr(config, "MONTHLY_LIMIT_USD", 25.0)


def _spent(amount, age, status="COMPLETED", agent_id="conway-01"):
    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_type, amount, recipient, status, timestamp,"
                     " agent_id, token) VALUES (?, 'USDC_TRANSFER', ?, 'R', ?, ?, ?, 'USDC')",
                     (f"mo_{uuid.uuid4().hex[:10]}", amount, status, time.time() - age, agent_id))
        conn.commit()


def _month_of_daily_spends():
    _spent(8.0, 2 * DAY)
    _spent(8.0, 9 * DAY, status="SUBMITTED")
    _spent(8.0, 20 * DAY, status="UNKNOWN_RECOVERY")  # $24 in 30 days, each day < $10


def test_daily_ok_but_monthly_exceeded_is_refused():
    _month_of_daily_spends()
    assert guardrails.spend_cap_violation(2.0, "USDC_TRANSFER") \
        == "Monthly spending limit ($25.00) reached!"
    assert guardrails.spend_cap_violation(1.0, "USDC_TRANSFER") is None  # equal to cap passes


def test_monthly_refused_inside_the_lock_conn():
    _month_of_daily_spends()
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            hit = guardrails.spend_cap_violation(2.0, "USDC_TRANSFER", "conway-01", conn=conn)
        finally:
            conn.rollback()
    assert hit == "Monthly spending limit ($25.00) reached!"


def test_monthly_is_wallet_wide_across_agents():
    _spent(8.0, 2 * DAY, agent_id="other-agent")
    _spent(8.0, 9 * DAY, agent_id="other-agent")
    _spent(8.0, 20 * DAY, agent_id="other-agent")
    assert guardrails.spend_cap_violation(2.0, "USDC_TRANSFER", "conway-01") \
        == "Monthly spending limit ($25.00) reached!"


def test_rows_older_than_30_days_do_not_count():
    _spent(8.0, 31 * DAY)
    _spent(8.0, 40 * DAY)
    _spent(8.0, 2 * DAY)
    assert guardrails.spend_cap_violation(9.0, "USDC_TRANSFER") is None
