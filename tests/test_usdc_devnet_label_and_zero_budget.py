"""V-1 / B-1 regressions (2026-10-12).

V-1: chain/devnet_tx.py records USDC rows with token "USDC-DEVNET". The spend
windows refused that label (ValuationError), so ONE such in-flight row blocked
every spend for 24h. It is now valued as USDC at face, but only for the
canonical devnet USDC mint; any other mint still refuses.

B-1: an agent budget of 0 (operator freeze) fell back to the global caps
because of `value or default`. Missing (None) -> global default; 0 -> 0.

Hermetic: isolated DB (CONWAY_DB_PATH), no network, no signing.
"""
import time
import uuid

import pytest

from agents_store import DEFAULT_AGENT_ID, update_agent
from config import config
from database import get_db
from finance import spend_valuation as sv
from guardrails import SecurityGuardrails, guardrails

DEVNET_MINT = sv.CANONICAL_USDC_MINTS["devnet"]


# ── V-1 ───────────────────────────────────────────────────────────────────
def test_usdc_devnet_row_valued_at_face_with_canonical_devnet_mint(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_USDC_MINT", DEVNET_MINT)
    row = {"tx_type": "USDC_TRANSFER", "token": "USDC-DEVNET", "mint": None, "amount": 1.5}
    assert sv.recorded_usd_micros(row) == 1_500_000
    row["mint"] = DEVNET_MINT
    assert sv.recorded_usd_micros(row) == 1_500_000


def test_usdc_devnet_row_with_unknown_mint_still_refused(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_USDC_MINT", DEVNET_MINT)
    row = {"tx_type": "USDC_TRANSFER", "token": "USDC-DEVNET", "mint": "FakeMint1111111111111111111111111111111111", "amount": 1.0}
    with pytest.raises(sv.ValuationError):
        sv.recorded_usd_micros(row)
    monkeypatch.setattr(config, "DEVNET_USDC_MINT", "FakeMint1111111111111111111111111111111111")
    row["mint"] = None
    with pytest.raises(sv.ValuationError):
        sv.recorded_usd_micros(row)


def test_sol_transfer_labelled_usdc_devnet_refused(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_USDC_MINT", DEVNET_MINT)
    with pytest.raises(sv.ValuationError):
        sv.recorded_usd_micros({"tx_type": "SOL_TRANSFER", "token": "USDC-DEVNET", "amount": 1.0})


def test_submitted_usdc_devnet_row_counts_in_window_instead_of_raising(monkeypatch):
    monkeypatch.setattr(config, "DEVNET_USDC_MINT", DEVNET_MINT)
    agent = f"v1_{uuid.uuid4().hex[:8]}"
    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_type, amount, recipient, token, status, timestamp, agent_id)"
                     " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (f"v1_{uuid.uuid4().hex[:12]}", "USDC_TRANSFER", 0.25, "r", "USDC-DEVNET", "SUBMITTED",
                      time.time(), agent))
        conn.commit()
    assert SecurityGuardrails._spent_usd_micros_since(time.time() - 3600, agent) == 250_000


# ── B-1 ───────────────────────────────────────────────────────────────────
@pytest.fixture
def default_agent(monkeypatch):
    with get_db() as conn:
        conn.execute("DELETE FROM transactions WHERE agent_id = ?", (DEFAULT_AGENT_ID,))
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 100.0, "is_paused": 0, "is_killed": 0, "status": "ALIVE",
                                    "budget_per_tx_usd": 5.0, "budget_hourly_usd": 3.0, "budget_daily_usd": 10.0})
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(guardrails, "trigger_auto_pause", lambda *a, **k: None)
    yield
    update_agent(DEFAULT_AGENT_ID, {"budget_per_tx_usd": 5.0, "budget_hourly_usd": 3.0, "budget_daily_usd": 10.0})


@pytest.mark.parametrize("field", ["budget_per_tx_usd", "budget_hourly_usd", "budget_daily_usd"])
def test_zero_agent_budget_freezes_instead_of_falling_back(default_agent, field):
    update_agent(DEFAULT_AGENT_ID, {field: 0.0})
    _, per_tx, hourly, daily = SecurityGuardrails._limits_for(DEFAULT_AGENT_ID)
    got = {"budget_per_tx_usd": per_tx, "budget_hourly_usd": hourly, "budget_daily_usd": daily}
    assert got[field] == 0.0
    value = sv.SpendValue("USDC", None, 10_000, 6, 10_000, "usdc_face", None)
    assert SecurityGuardrails._cap_reason(value, per_tx, hourly, daily, DEFAULT_AGENT_ID) is not None


def test_missing_agent_budget_uses_global_default(monkeypatch):
    import agents_store
    state = {"budget_per_tx_usd": None, "budget_hourly_usd": None, "budget_daily_usd": None}
    monkeypatch.setattr(agents_store, "get_agent", lambda _aid: state)
    _, per_tx, hourly, daily = SecurityGuardrails._limits_for("any-agent")
    assert (per_tx, hourly, daily) == (float(config.PER_TX_LIMIT_USD), float(config.HOURLY_LIMIT_USD),
                                       float(config.DAILY_LIMIT_USD))
