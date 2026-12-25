"""Phase SELF-WALLET + AUTONOMOUS-TOKEN — unit tests (hermetic, no RPC).

Covers:
  - build_and_sign_mint_tx: real 2-signer composition (payer via
    DevnetEphemeralKeyManager, mint keypair local) with CRYPTOGRAPHIC
    verification of both signatures over the identical message payload;
  - fail-closed refusal when the KeyManager returns an unsigned tx;
  - ensure_self_wallet: generate-once, never-overwrite (corrupt file),
    KV/registry consistency;
  - create_own_token: fail-closed gates + idempotency;
  - RemoteSignerClient auth header (P0-1 fix).
"""
from __future__ import annotations

import base64

import pytest

from config import config


# ---------------------------------------------------------------------------
# build_and_sign_mint_tx
# ---------------------------------------------------------------------------

def _mint_instructions(payer, mint_pubkey):
    from solders.system_program import CreateAccountParams, create_account
    from spl.token.constants import TOKEN_PROGRAM_ID
    from spl.token.instructions import initialize_mint
    from spl.token.models import InitializeMintParams

    return [
        create_account(
            CreateAccountParams(
                from_pubkey=payer,
                to_pubkey=mint_pubkey,
                lamports=1_500_000,  # below any real rent; test-only
                space=82,
                owner=TOKEN_PROGRAM_ID,
            )
        ),
        initialize_mint(
            InitializeMintParams(
                decimals=9,
                program_id=TOKEN_PROGRAM_ID,
                mint=mint_pubkey,
                mint_authority=payer,
                freeze_authority=payer,
            )
        ),
    ]


def test_build_and_sign_mint_tx_two_valid_signatures(tmp_path, monkeypatch):
    import json

    from solders.hash import Hash
    from solders.keypair import Keypair
    from solders.message import to_bytes_versioned
    from solders.pubkey import Pubkey
    from solders.signature import Signature
    from solders.transaction import VersionedTransaction

    from agent_core.own_token import build_and_sign_mint_tx
    from security.kms import DevnetEphemeralKeyManager

    # Provision a funded-devnet-style keypair file (Solana CLI JSON format).
    # The manager is fail-closed about AUTHORIZED_PUBKEY, so the test pins it
    # to the generated key (same mechanism, different key material).
    payer_kp = Keypair()
    kp_file = tmp_path / "devnet_kp.json"
    kp_file.write_text(json.dumps(list(bytes(payer_kp))))
    monkeypatch.setenv("SECURITY_KEYPAIR_PATH", str(kp_file))
    monkeypatch.setattr(
        DevnetEphemeralKeyManager, "AUTHORIZED_PUBKEY", str(payer_kp.pubkey())
    )

    km = DevnetEphemeralKeyManager()
    payer_pub = Pubkey.from_string(km.get_public_key())
    assert str(payer_pub) == str(payer_kp.pubkey())
    mint_kp = Keypair()
    instructions = _mint_instructions(payer_pub, mint_kp.pubkey())
    blockhash = Hash.from_string("11111111111111111111111111111111")

    tx, msg = build_and_sign_mint_tx(
        instructions, payer_pub, km, blockhash, mint_kp
    )

    assert len(tx.signatures) == 2
    payload = to_bytes_versioned(msg)
    # Signature 0 MUST verify against the payer pubkey...
    assert tx.signatures[0].verify(payer_pub, payload)
    # ...and signature 1 against the mint pubkey.
    assert tx.signatures[1].verify(mint_kp.pubkey(), payload)
    assert tx.signatures[0] != Signature.default()
    assert tx.signatures[1] != Signature.default()
    # Round-trip: the serialized tx must be broadcast-ready.
    assert VersionedTransaction.from_bytes(bytes(tx)).signatures == list(tx.signatures)


def test_build_and_sign_mint_tx_refuses_unsigned_payer():
    from solders.hash import Hash
    from solders.keypair import Keypair
    from solders.pubkey import Pubkey

    from agent_core.own_token import OwnTokenError, build_and_sign_mint_tx

    class SilentManager:
        """Mimics a KMS that silently returns the tx unsigned (fail path)."""

        def get_public_key(self) -> str:
            return str(Keypair().pubkey())

        def sign_transaction(self, tx_bytes: bytes) -> bytes:
            return tx_bytes

    payer = Keypair().pubkey()
    mint_kp = Keypair()
    instructions = _mint_instructions(payer, mint_kp.pubkey())
    blockhash = Hash.from_string("11111111111111111111111111111111")

    with pytest.raises(OwnTokenError, match="did not produce a payer signature"):
        build_and_sign_mint_tx(
            instructions, payer, SilentManager(), blockhash, mint_kp
        )


# ---------------------------------------------------------------------------
# ensure_self_wallet
# ---------------------------------------------------------------------------

def test_ensure_self_wallet_generates_once(tmp_path, monkeypatch):
    from security.wallet_registry import get_primary_wallet

    from agent_core.self_wallet import (
        ensure_self_wallet,
        get_self_wallet_pubkey,
    )

    key_path = tmp_path / "agent_wallet.key"
    monkeypatch.setenv("CONWAY_SELF_WALLET_KEY", str(key_path))

    first = ensure_self_wallet("conway-01")
    assert first["created"] is True
    pubkey = first["pubkey"]
    # Must be a valid base58 Solana pubkey.
    from solders.pubkey import Pubkey

    Pubkey.from_string(pubkey)
    assert key_path.exists()
    raw = base64.b64decode(key_path.read_bytes().strip())
    assert len(raw) == 64  # 32 secret + 32 public (solders Keypair format)

    # Second call: idempotent, same identity, file NOT rewritten.
    mtime = key_path.stat().st_mtime_ns
    second = ensure_self_wallet("conway-01")
    assert second["created"] is False
    assert second["pubkey"] == pubkey
    assert key_path.stat().st_mtime_ns == mtime

    # Cross-restart consistency surface.
    assert get_self_wallet_pubkey() == pubkey
    primary = get_primary_wallet("conway-01")
    assert primary is not None and primary["public_key"] == pubkey

    # No private material may leak into the return value.
    assert "secret" not in str(first).lower()
    assert base64.b64encode(raw).decode() not in str(first)


def test_ensure_self_wallet_refuses_corrupt_file(tmp_path, monkeypatch):
    from agent_core.self_wallet import ensure_self_wallet

    key_path = tmp_path / "corrupt.key"
    key_path.write_bytes(b"not-a-keypair")
    monkeypatch.setenv("CONWAY_SELF_WALLET_KEY", str(key_path))
    with pytest.raises(ValueError, match="unreadable/corrupt"):
        ensure_self_wallet("conway-01")
    # Fail-closed: the corrupt file was NOT overwritten.
    assert key_path.read_bytes() == b"not-a-keypair"


# ---------------------------------------------------------------------------
# create_own_token — fail-closed gates + idempotency
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# create_own_token — fail-closed gates + idempotency
# ---------------------------------------------------------------------------

def test_create_own_token_disabled_by_default(monkeypatch):
    from agent_core.own_token import OwnTokenError, create_own_token

    monkeypatch.setattr(config, "OWN_TOKEN_ENABLED", False)
    with pytest.raises(OwnTokenError, match="OWN_TOKEN_ENABLED"):
        create_own_token()


def test_create_own_token_requires_broadcast_flag(monkeypatch):
    from agent_core.own_token import OwnTokenError, create_own_token

    monkeypatch.setattr(config, "OWN_TOKEN_ENABLED", True)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", False)
    # conftest pins NETWORK=devnet, so IS_MAINNET is False -> gate stops at
    # the broadcast flag without touching the mainnet gate.
    with pytest.raises(OwnTokenError, match="ALLOW_ONCHAIN_BROADCAST"):
        create_own_token()


def test_create_own_token_idempotent(monkeypatch):
    from agent_core.own_token import (
        MINT_KV_KEY,
        create_own_token,
        get_own_token_mint,
    )
    from database import autonomy_kv_set

    existing = "So11111111111111111111111111111111111111112"
    autonomy_kv_set(MINT_KV_KEY, existing)
    monkeypatch.setattr(config, "OWN_TOKEN_ENABLED", False)  # gate must NOT run

    res = create_own_token()
    assert res["already_existed"] is True
    assert res["mint"] == existing
    assert get_own_token_mint() == existing


# ---------------------------------------------------------------------------
# Remote signer client — auth header (P0-1)
# ---------------------------------------------------------------------------

def test_remote_signer_client_sends_bearer_token(monkeypatch):
    from security.remote_signer import RemoteSignerClient

    monkeypatch.setenv("MAINNET_SIGNER_ALLOW_HTTP", "true")
    # The signer URL below is LOOPBACK, so the SSRF guard must be told this is an
    # intentional loopback configuration. conftest pins
    # MAINNET_SIGNER_EXPLICIT_LOOPBACK=false as the hermetic baseline, so opt in
    # here instead of relying on .secrets/.env (which CI does not have).
    monkeypatch.setenv("MAINNET_SIGNER_EXPLICIT_LOOPBACK", "true")
    pubkey = "TestPubkey1111111111111111111111111111111"
    monkeypatch.setattr(config, "MAINNET_SIGNER_TOKEN", "tok-abc-123")
    client = RemoteSignerClient("http://127.0.0.1:8443", signer_pubkey=pubkey)
    headers = client._auth_headers()
    assert headers["Authorization"] == "Bearer tok-abc-123"
    assert headers["Content-Type"] == "application/json"

    monkeypatch.setattr(config, "MAINNET_SIGNER_TOKEN", "")
    headers = client._auth_headers()
    assert "Authorization" not in headers  # empty token = no header (fail-closed)

