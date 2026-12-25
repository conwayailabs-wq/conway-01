"""W-3 (2026-10): init_db used to seed devnet/demo recipients into the spend
whitelist of EVERY database, Mainnet included, so guardrails accepted a devnet
treasury address as a Mainnet destination (the remote signer's own allowlist
was the only remaining barrier). Seeds are now devnet-only. Hermetic."""
import sqlite3

import pytest

import database
from config import config

_DEVNET_TREASURY = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = str(tmp_path / "w2.db")
    monkeypatch.setenv("CONWAY_DB_PATH", path)
    return path


def _wl(path):
    with sqlite3.connect(path) as c:
        return {r[0] for r in c.execute("SELECT address FROM whitelisted_addresses")}


def test_mainnet_db_gets_no_seeded_recipients(db, monkeypatch):
    monkeypatch.setattr(config, "NETWORK", "mainnet-beta")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    database.init_db()
    assert _wl(db) == set()


def test_mainnet_rpc_with_devnet_label_still_unseeded(db, monkeypatch):
    monkeypatch.setattr(config, "NETWORK", "devnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    database.init_db()
    assert _DEVNET_TREASURY not in _wl(db)


def test_devnet_db_keeps_devnet_treasury_seed(db, monkeypatch):
    monkeypatch.setattr(config, "NETWORK", "devnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.devnet.solana.com")
    database.init_db()
    assert _DEVNET_TREASURY in _wl(db)


def test_guardrails_refuse_legacy_seed_recipients_on_mainnet(db, monkeypatch):
    """Existing DBs (production included) still list the seeds: on Mainnet the
    guardrail refuses them as destinations whatever the whitelist table says."""
    from guardrails import guardrails
    database.init_db()
    with sqlite3.connect(db) as c:
        for a in database.DEVNET_SEED_RECIPIENTS:
            c.execute("INSERT OR IGNORE INTO whitelisted_addresses (address, label, added_at)"
                      " VALUES (?, 'legacy seed', 0)", (a,))
    monkeypatch.setattr(config, "NETWORK", "mainnet-beta")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    for a in sorted(database.DEVNET_SEED_RECIPIENTS):
        ok, reason = guardrails.validate_transaction_safety(0.01, a, "USDC_TRANSFER")
        assert ok is False and "seed" in reason, (a, reason)
