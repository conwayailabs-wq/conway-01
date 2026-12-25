"""Mainnet boot syncs every wallet identity to MAINNET_SIGNER_PUBKEY (2026-10-14).

agents.public_key was already synced on a Mainnet boot, but the legacy
agent_state.public_key and the agent_wallets primary (the wallet that
reconciliation and the reserve check use) kept the old devnet key.
Isolated temp DB only, public keys only: no network, no signing.
"""
from __future__ import annotations

import pytest

from config import config

OLD = "AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc"
NEW = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"


@pytest.fixture()
def devnet_db(tmp_path, monkeypatch):
    import database
    from security.wallet_registry import register_wallet

    db = tmp_path / "identity.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    database.init_db()
    register_wallet(agent_id="conway-01", label="self-owned", public_key=OLD, make_primary=True)
    yield db


def _identities():
    from database import get_db
    from finance.reconciliation_state import primary_wallet

    with get_db() as conn:
        agents_pk = conn.execute("SELECT public_key FROM agents WHERE is_default = 1").fetchone()[0]
        state_pk = conn.execute("SELECT public_key FROM agent_state WHERE id = 1").fetchone()[0]
        primary = primary_wallet(conn)
    return agents_pk, state_pk, primary


def _boot_mainnet(monkeypatch, signer_pubkey=NEW):
    import database

    monkeypatch.setattr(config, "NETWORK", "mainnet-beta")
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)
    monkeypatch.setattr(config, "SIMULATION_MODE", True)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", False)
    monkeypatch.setattr(config, "MAINNET_SIGNER_PUBKEY", signer_pubkey)
    database.init_db()


def test_mainnet_boot_syncs_all_identities(devnet_db, monkeypatch):
    _boot_mainnet(monkeypatch)
    assert _identities() == (NEW, NEW, NEW)


def test_mainnet_boot_is_idempotent(devnet_db, monkeypatch):
    from database import get_db

    _boot_mainnet(monkeypatch)
    _boot_mainnet(monkeypatch)
    assert _identities() == (NEW, NEW, NEW)
    with get_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM agent_wallets WHERE is_primary = 1").fetchone()[0] == 1


def test_ensure_self_wallet_keeps_signer_primary_on_mainnet(devnet_db, monkeypatch, tmp_path):
    from agent_core.self_wallet import ensure_self_wallet

    _boot_mainnet(monkeypatch)
    monkeypatch.setenv("CONWAY_SELF_WALLET_KEY", str(tmp_path / "never_created.key"))
    ensure_self_wallet("conway-01")
    assert _identities()[2] == NEW
    assert not (tmp_path / "never_created.key").exists()


def test_invalid_signer_pubkey_does_not_touch_registry(devnet_db, monkeypatch):
    _boot_mainnet(monkeypatch, signer_pubkey="not-a-pubkey")
    assert _identities()[2] == OLD


def test_devnet_boot_unchanged(devnet_db):
    import database

    database.init_db()
    agents_pk, state_pk, primary = _identities()
    assert primary == OLD
    assert agents_pk != NEW and state_pk != NEW
