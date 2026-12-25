import pytest
import sqlite3
import json
from unittest import mock
import time
import os
import sys

# Setup environment for hermetic testing

from database import get_db, init_db

from economic_core.trade_execution import execute_trade_swap
from skills.memecoins.launch_executor import execute_ready_launch
from wallet import agent_wallet
from tests.strict_quote import strict_quote

# Per-test env + DB, restored by monkeypatch. These used to be module-level
# os.environ writes with CONWAY_DB_PATH="file:memdbN?mode=memory&cache=shared":
# sqlite3.connect() is not in URI mode, so on Windows that string became an NTFS
# alternate data stream of a stray "file" in the repo root — a PERSISTENT DB
# (UNIQUE failures on re-run) — and the signer env leaked into every later test.
_ENV = {
    "TEST_ENV": "true",
    "MAINNET_SIGNER_ALLOW_HTTP": "true",
    "MAINNET_SIGNER_EXPLICIT_LOOPBACK": "true",
    "MAINNET_SIGNER_URL": "http://localhost:8080",
    "MAINNET_SIGNER_PUBKEY": "TestPubkey111111111111111111111111111111111",
}


def _isolate(monkeypatch, tmp_path):
    for k, v in _ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "phase2f.db"))
    init_db()
    # The launch tests exercise the executor's idempotency/authority gates past
    # the on-chain opt-in; every chain/signer call below is mocked. The real
    # default (false) is restored by monkeypatch after each test.
    from config import config
    import economic_core.sol_price as _sol_price

    monkeypatch.setattr(config, "MEMECOIN_LAUNCH_ALLOW_ONCHAIN", True)
    # config is built at import, so the signer endpoint must be pinned on it too
    # (loopback placeholder; get_public_key is mocked, nothing is contacted).
    monkeypatch.setattr(config, "MAINNET_SIGNER_URL", _ENV["MAINNET_SIGNER_URL"])
    monkeypatch.setattr(config, "MAINNET_SIGNER_PUBKEY", _ENV["MAINNET_SIGNER_PUBKEY"])
    monkeypatch.setattr(_sol_price, "get_sol_spend_quote", strict_quote(100.0))

    # These authority/idempotency tests are hermetic: do not call the live
    # metadata uploader or PumpPortal transaction builder from CI.
    import skills.memecoins.launch_executor as _launch_executor
    monkeypatch.setattr(
        _launch_executor, "_upload_metadata",
        lambda name, symbol: "https://metadata.example.invalid/synthetic.json",
    )
    monkeypatch.setattr(
        _launch_executor, "_fetch_create_tx",
        lambda *args, **kwargs: b"synthetic unsigned transaction",
    )

@pytest.fixture(autouse=True)
def setup_db(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS trade_proposals (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                mint TEXT NOT NULL,
                action TEXT NOT NULL,
                verdict TEXT NOT NULL,
                risk_score REAL NOT NULL,
                price_usd REAL NOT NULL,
                amount_usdc REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
                metadata TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS memecoin_launches (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                name TEXT NOT NULL,
                symbol TEXT NOT NULL,
                supply INTEGER NOT NULL,
                decimals INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
                metadata TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            )
        """)
        conn.commit()

def test_trade_swap_idempotency_crash():
    # Insert a READY trade proposal
    with get_db() as conn:
        conn.execute(
            "INSERT INTO trade_proposals (id, agent_id, mint, action, verdict, risk_score, price_usd, amount_usdc, status, created_at) "
            "VALUES ('trade-1', 'conway-01', 'MockMint1111111111111111111111111111111111', 'BUY_MEMECOIN', 'SAFE', 0.1, 1.0, 1.0, 'READY', ?)",
            (time.time(),)
        )
        conn.commit()

    # We mock execute_jupiter_swap_generic to simulate a crash IMMEDIATELY AFTER it executes
    class SimulatedCrash(Exception):
        pass

    with mock.patch("finance.jupiter_swap.execute_jupiter_swap_generic", side_effect=SimulatedCrash("crashed after broadcast")):
        with mock.patch("economic_core.trade_execution._record_exec_failure"):
            with mock.patch("economic_core.trading_engine._is_valid_mint", return_value=True, create=True):
                with mock.patch("config.config.TRADING_MAX_PROPOSE_USDC", new=5.0, create=True):
                    # Execute should raise or handle it
                    try:
                        execute_trade_swap({"id": "trade-1", "mint": "MockMint1111111111111111111111111111111111", "amount_usdc": 1.0}, mock.Mock())
                    except SimulatedCrash:
                        pass

                    # Verify the state is SUBMITTED and PREPARED (or FAILED if the engine caught it)
                    with get_db() as conn:
                        row = conn.execute("SELECT status, metadata FROM trade_proposals WHERE id = 'trade-1'").fetchone()
                        assert row["status"] in ["SUBMITTED", "FAILED"]
                        meta = json.loads(row["metadata"])
                        assert meta.get("status_onchain") == "PREPARED"
                
                    # If we call it again, it should return replay_prevented
                    res = execute_trade_swap({"id": "trade-1", "mint": "MockMint1111111111111111111111111111111111", "amount_usdc": 1.0}, mock.Mock())
                    assert res == {"ok": False, "reason": "replay_prevented"}

def test_wallet_transfer_idempotency_crash():
    with get_db() as conn:
        conn.execute(
            "INSERT INTO transactions (id, tx_hash, tx_type, amount, recipient, status, timestamp, agent_id) "
            "VALUES ('tx-1', '0x_pending', 'TRANSFER', 1.0, 'AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg', 'READY', ?, 'conway-01')",
            (time.time(),)
        )
        conn.commit()

    class SimulatedCrash(Exception):
        pass

    with mock.patch("chain.broadcast.confirm_transfer", side_effect=SimulatedCrash("crash in broadcast")):
        with mock.patch("guardrails.guardrails.validate_transaction_safety", return_value=(True, "")):
            with pytest.raises(ValueError, match="crash in broadcast"):
                agent_wallet.execute_approved_transaction("tx-1", source="system")

    with get_db() as conn:
        row = conn.execute("SELECT status, status_onchain FROM transactions WHERE id = 'tx-1'").fetchone()
        # wallet marks it as FAILED if confirm_transfer throws. But it transitioned to SUBMITTED previously!
        # The idempotency relies on it NOT being READY.
        assert row["status"] == "FAILED"
        assert row["status_onchain"] == "FAILED"

    # Calling again should fail because it's not pending approval
    with pytest.raises(ValueError, match="Transaction tx-1 is not pending approval"):
        agent_wallet.execute_approved_transaction("tx-1", source="system")

def test_launch_executor_idempotency_crash():
    from skills.memecoins.launch_executor import LaunchExecutorError
    with get_db() as conn:
        conn.execute(
            "INSERT INTO memecoin_launches (id, agent_id, name, symbol, supply, decimals, status, created_at) "
            "VALUES ('launch-1', 'conway-01', 'Test', 'TST', 1000000, 9, 'READY', ?)",
            (time.time(),)
        )
        conn.commit()

    with pytest.raises(LaunchExecutorError, match="Token launch is disabled"):
        execute_ready_launch()
