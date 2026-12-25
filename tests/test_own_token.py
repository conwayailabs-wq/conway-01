"""Phase AUTONOMOUS-TOKEN tests — the agent's own SPL token.

No network: gate tests are pure config, signing test is real cryptography
against solders (both Ed25519 signatures verified over the exact message).
"""
import pytest
from solders.hash import Hash
from solders.keypair import Keypair
from solders.message import to_bytes_versioned
from solders.signature import Signature
from solders.transaction import VersionedTransaction

from agent_core import own_token
from agent_core.own_token import (
    MINT_KV_KEY,
    OwnTokenError,
    build_and_sign_mint_tx,
    create_own_token,
    get_own_token_mint,
)
from config import config
from database import autonomy_kv_set


class StubKeyManager:
    """Signs index 0 with a REAL local keypair (mirrors the remote contract)."""

    def __init__(self):
        self.kp = Keypair()

    def get_public_key(self) -> str:
        return str(self.kp.pubkey())

    def sign_transaction(self, tx_bytes: bytes) -> bytes:
        tx = VersionedTransaction.from_bytes(tx_bytes)
        msg = tx.message
        sig = self.kp.sign_message(to_bytes_versioned(msg))
        return bytes(VersionedTransaction.populate(msg, [sig]))


# ---------------------------------------------------------------------------
# Gate (fail-closed)
# ---------------------------------------------------------------------------


def test_disabled_by_default_raises(monkeypatch):
    monkeypatch.setattr(config, "OWN_TOKEN_ENABLED", False)
    with pytest.raises(OwnTokenError, match="OWN_TOKEN_ENABLED"):
        create_own_token("conway-01")


def test_broadcast_off_raises(monkeypatch):
    monkeypatch.setattr(config, "OWN_TOKEN_ENABLED", True)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", False)
    with pytest.raises(OwnTokenError, match="ALLOW_ONCHAIN_BROADCAST"):
        create_own_token("conway-01")


def test_mainnet_unknown_rpc_blocked(monkeypatch):
    monkeypatch.setattr(config, "OWN_TOKEN_ENABLED", True)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", True)
    monkeypatch.setattr(config, "NETWORK", "solana-mainnet")
    monkeypatch.setattr(
        "security.mainnet_gate.assert_mainnet_ready", lambda: None
    )
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://evil-rpc.example.com")
    with pytest.raises(OwnTokenError, match="Unknown Mainnet RPC"):
        create_own_token("conway-01")


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


def test_existing_mint_is_noop(monkeypatch):
    monkeypatch.setattr(config, "OWN_TOKEN_ENABLED", False)  # gate would block
    autonomy_kv_set(MINT_KV_KEY, "OwnMint1111111111111111111111111111111111")
    out = create_own_token("conway-01")
    assert out["already_existed"] is True
    assert out["mint"] == "OwnMint1111111111111111111111111111111111"


# ---------------------------------------------------------------------------
# Real crypto: 2-signer composition
# ---------------------------------------------------------------------------


def test_build_and_sign_mint_tx_two_valid_signatures():
    payer_km = StubKeyManager()
    mint_kp = Keypair()
    payer = payer_km.kp.pubkey()
    blockhash = Hash.from_bytes(bytes(32))  # deterministic, unused in verify

    instructions = []
    tx, msg = build_and_sign_mint_tx(
        instructions, payer, payer_km, blockhash, mint_kp
    )

    payload = to_bytes_versioned(msg)
    assert tx.signatures[0].verify(payer_km.kp.pubkey(), payload)
    # The mint keypair signature must verify over the SAME payload.
    assert tx.signatures[1].verify(mint_kp.pubkey(), payload)
    assert tx.signatures[0] != Signature.default()
    assert tx.signatures[1] != Signature.default()


def test_key_manager_no_signature_fails_closed():
    class BrokenKM:
        def get_public_key(self):
            return str(Keypair().pubkey())

        def sign_transaction(self, tx_bytes):
            return tx_bytes  # returns unsigned bytes!

    mint_kp = Keypair()
    with pytest.raises(OwnTokenError, match="did not produce a payer signature"):
        build_and_sign_mint_tx(
            [],
            Keypair().pubkey(),
            BrokenKM(),
            Hash.from_bytes(bytes(32)),
            mint_kp,
        )


def test_status_shape(monkeypatch):
    monkeypatch.setattr(config, "OWN_TOKEN_ENABLED", True)
    status = own_token.get_own_token_status()
    assert status["enabled"] is True
    assert status["created"] is False
    assert status["mint"] is None
