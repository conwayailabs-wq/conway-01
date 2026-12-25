import pytest
import time
import os
import sqlite3


from database import get_db, init_db

from skills.memecoins.launch_executor import execute_ready_launch, LaunchExecutorError
from unittest import mock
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
        conn.execute("DELETE FROM memecoin_launches")
        conn.commit()

def test_launch_executor_mainnet_multisig_gate():
    """Token launch is permanently disabled by policy ($CONWAY-only trading)."""
    with pytest.raises(LaunchExecutorError, match="disabled"):
        execute_ready_launch()
