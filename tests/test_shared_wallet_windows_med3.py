"""MED-3 (audit 2026-10-13): the hourly/daily windows summed only the calling
agent's rows, so K agents signing with the ONE Mainnet key got K x the global
cap. The global HOURLY/DAILY limits now also bind the wallet-wide sum.
Hermetic: isolated DB from tests/conftest.py, USDC rows at face value."""
import time
import uuid

import pytest

from agents_store import create_agent, update_agent
from config import config
from database import get_db
from guardrails import guardrails


@pytest.fixture(autouse=True)
def _iso(monkeypatch):
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.commit()
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(config, "PER_TX_LIMIT_USD", 100.0)
    monkeypatch.setattr(config, "HOURLY_LIMIT_USD", 6.0)
    monkeypatch.setattr(config, "DAILY_LIMIT_USD", 10.0)


def _spent(agent_id, amount, age=0.0):
    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_type, amount, recipient, status, timestamp,"
                     " agent_id, token) VALUES (?, 'USDC_TRANSFER', ?, 'R', 'COMPLETED', ?, ?, 'USDC')",
                     (f"m3_{uuid.uuid4().hex[:10]}", amount, time.time() - age, agent_id))
        conn.commit()


def test_second_agent_cannot_reuse_the_daily_cap():
    a, b = create_agent("med3-a")["agent_id"], create_agent("med3-b")["agent_id"]
    _spent(a, 5.0, age=7200)
    _spent(a, 4.0, age=7200)  # agent A: $9 today
    assert guardrails.spend_cap_violation(2.0, "USDC_TRANSFER", b) \
        == "Daily spending limit ($10.00) reached!"
    assert guardrails.spend_cap_violation(1.0, "USDC_TRANSFER", b) is None


def test_second_agent_cannot_reuse_the_hourly_cap():
    a, b = create_agent("med3-c")["agent_id"], create_agent("med3-d")["agent_id"]
    _spent(a, 5.0)
    assert guardrails.spend_cap_violation(2.0, "USDC_TRANSFER", b) \
        == "Hourly spending limit ($6.00) reached!"


def test_per_agent_budget_above_global_is_still_bounded_by_the_wallet():
    a = create_agent("med3-e")["agent_id"]
    update_agent(a, {"budget_daily_usd": 1000.0, "budget_hourly_usd": 1000.0})
    _spent(a, 9.0, age=7200)
    assert guardrails.spend_cap_violation(2.0, "USDC_TRANSFER", a) \
        == "Daily spending limit ($10.00) reached!"


def test_per_agent_budget_below_global_still_applies():
    a = create_agent("med3-f")["agent_id"]
    update_agent(a, {"budget_daily_usd": 3.0})
    _spent(a, 2.5, age=7200)
    assert guardrails.spend_cap_violation(1.0, "USDC_TRANSFER", a) \
        == "Daily spending limit ($3.00) reached!"
