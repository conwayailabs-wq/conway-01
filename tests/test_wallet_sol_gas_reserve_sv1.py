"""SV-1 (survival, 2026-10-13): the agent must survive on what it holds.
The real-money gas check required balance >= fee + GAS_MIN_RESERVE_SOL and,
separately, balance >= amount — never balance - amount >= fee + reserve. A
SOL_TRANSFER could therefore spend the gas reserve and leave the wallet unable
to pay any later fee. Hermetic: stubbed adapter and confirm_transfer, isolated
DB from tests/conftest.py, no signer, no network."""
import hashlib
import time
import uuid

import pytest
from solders.pubkey import Pubkey

import wallet as wallet_mod
from agents_store import DEFAULT_AGENT_ID, update_agent
from config import config
from database import get_db
from wallet import agent_wallet

RCPT = str(Pubkey(hashlib.blake2b(b"sv1-rcpt", digest_size=32).digest()))
BALANCE_SOL = 0.015609737  # the real Mainnet wallet balance, 2026-10-13


class _RealMoney:
    is_real_money = True


@pytest.fixture(autouse=True)
def _iso(monkeypatch):
    from finance import signing
    signing.ensure_schema()
    with get_db() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at)"
                     " VALUES (?, ?, ?)", (RCPT, "sv1", 0.0))
        conn.commit()
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 0.0, "sol_balance": BALANCE_SOL, "is_paused": 0,
                                    "is_killed": 0, "status": "ALIVE", "budget_per_tx_usd": 1000.0,
                                    "budget_hourly_usd": 1000.0, "budget_daily_usd": 1000.0})
    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(config, "GAS_MIN_RESERVE_SOL", 0.01)
    monkeypatch.setattr(wallet_mod, "get_finance_adapter", lambda: _RealMoney())
    import chain.broadcast as cb
    monkeypatch.setattr(cb, "confirm_transfer", lambda *_a, **_k: "sig_sv1")
    from finance import spend_valuation
    from economic_core.sol_price import SPEND_PRICE_SOURCES
    monkeypatch.setattr(spend_valuation, "_quote_provider", lambda: {
        "price": 107.62, "source": sorted(SPEND_PRICE_SOURCES)[0], "fetched_at": time.time()})


def _row(amount):
    tx_id = f"sv1_{uuid.uuid4().hex[:12]}"
    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_type, amount, recipient, status, timestamp,"
                     " agent_id, approved_by_human, token)"
                     " VALUES (?, 'SOL_TRANSFER', ?, ?, 'PENDING_APPROVAL', ?, ?, 1, 'SOL')",
                     (tx_id, amount, RCPT, time.time(), DEFAULT_AGENT_ID))
        conn.commit()
    return tx_id


def _status(tx_id):
    with get_db() as conn:
        return conn.execute("SELECT status FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


@pytest.mark.parametrize("amount", [0.015, 0.0156, 0.0057])
def test_sol_transfer_cannot_spend_gas_reserve(amount):
    tx = _row(amount)
    with pytest.raises(ValueError, match="(?i)gas"):
        agent_wallet.execute_approved_transaction(tx)
    assert _status(tx) == "PENDING_APPROVAL"


def test_sol_transfer_above_reserve_still_allowed():
    # 0.015609737 - 0.005 = 0.010609737 >= 0.01 reserve + 5000 lamports fee
    tx = _row(0.005)
    assert agent_wallet.execute_approved_transaction(tx)["status"] == "COMPLETED"


class _RealMoneyOnchain:
    is_real_money = True

    def __init__(self, sol):
        self._sol = sol

    def get_sol_balance(self):
        if isinstance(self._sol, Exception):
            raise self._sol
        return self._sol

    def get_usdc_balance(self):
        return 0.0


def test_gas_check_uses_onchain_sol_not_persisted(monkeypatch):
    """Review fix: a stale persisted sol_balance (0.30) must not authorise a
    transfer the real wallet (0.0156) cannot cover with its gas reserve."""
    update_agent(DEFAULT_AGENT_ID, {"sol_balance": 0.30})
    monkeypatch.setattr(wallet_mod, "get_finance_adapter", lambda: _RealMoneyOnchain(BALANCE_SOL))
    tx = _row(0.01)
    with pytest.raises(ValueError, match="(?i)gas"):
        agent_wallet.execute_approved_transaction(tx)
    assert _status(tx) == "PENDING_APPROVAL"


def test_gas_check_refuses_when_onchain_sol_unreadable(monkeypatch):
    update_agent(DEFAULT_AGENT_ID, {"sol_balance": 0.30})
    monkeypatch.setattr(wallet_mod, "get_finance_adapter",
                        lambda: _RealMoneyOnchain(RuntimeError("rpc down")))
    tx = _row(0.001)
    with pytest.raises(ValueError):
        agent_wallet.execute_approved_transaction(tx)
    assert _status(tx) == "PENDING_APPROVAL"
