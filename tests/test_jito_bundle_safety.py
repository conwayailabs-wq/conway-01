"""
tests/test_jito_bundle_safety.py
================================
Jito bundle submission path — safety contract (hermetic: no network, no chain).

Why this file exists (forensic 2026-09-19):
  1. finance/jito_client.py resolved the signer with ``signer.pubkey()``, but no
     production signer exposes that name (security/kms.py has ``pubkey()``,
     security/remote_signer.py has ``get_public_key()``). Every bundle therefore
     died with AttributeError and FELL BACK to a plain RPC broadcast: the tip was
     never paid and MEV protection never actually applied.
  2. the fallback was unconditional — a bundle TIMEOUT (acceptance unknown) also
     fell through to an RPC broadcast of the SAME signed transaction, which can
     submit the same swap twice (duplicate spend).

Contract under test:
  - _signer_pubkey resolves both accessors and fails closed with neither;
  - tip bounds are enforced before the signer/network is touched;
  - accepted bundle -> bundle id and the RPC client never broadcasts;
  - provably rejected bundle -> safe RPC fallback;
  - uncertain bundle -> JupiterSwapError and NO second broadcast.
"""
from __future__ import annotations

import asyncio

import pytest

from solders.hash import Hash
from solders.message import Message
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.transaction import VersionedTransaction

from config import config
from finance import jito_client as jc
from finance import jupiter_swap as js

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
ANY_PUBKEY = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"


def _raw_tx() -> bytes:
    """A genuinely deserializable wire-format transaction (no instructions)."""
    msg = Message.new_with_blockhash(
        [], Pubkey.from_string(USDC_MINT), Hash.default()
    )
    return bytes(VersionedTransaction.populate(msg, [Signature.default()]))


class _RemoteSignerLike:
    """security/remote_signer.py shape (get_public_key only)."""

    def get_public_key(self):
        return ANY_PUBKEY


class _KmsLike:
    """security/kms.py shape (pubkey only)."""

    def pubkey(self):
        return Pubkey.from_string(ANY_PUBKEY)


class _NoAccessorSigner:
    def sign_transaction(self, tx_bytes: bytes) -> bytes:
        return tx_bytes


class _FakeRpcResponse:
    def __init__(self, value):
        self.value = value


class _FakeRpcClient:
    """Records every broadcast so a double submission is detectable."""

    instances: list = []

    def __init__(self, url, commitment=None):
        self.url = url
        self.sent = []
        self.closed = False
        _FakeRpcClient.instances.append(self)

    async def send_transaction(self, tx):
        self.sent.append(tx)
        return _FakeRpcResponse("RPC_SIGNATURE_XYZ")

    async def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _isolate_rpc(monkeypatch):
    _FakeRpcClient.instances = []
    monkeypatch.setattr("solana.rpc.async_api.AsyncClient", _FakeRpcClient)
    yield


def _install_jito(monkeypatch, behaviour):
    """Replace JitoClient with a stub that returns/raises `behaviour`."""

    class _FakeJito:
        def __init__(self, engine_url=""):
            self.engine_url = engine_url

        async def inject_tip_and_send(self, rpc_client, signer, tx, tip_lamports):
            if isinstance(behaviour, BaseException):
                raise behaviour
            return behaviour

    monkeypatch.setattr(jc, "JitoClient", _FakeJito)


def _last_rpc() -> _FakeRpcClient:
    assert _FakeRpcClient.instances, "the RPC client was never constructed"
    return _FakeRpcClient.instances[-1]


# ── signer interface ─────────────────────────────────────────────────────────


def test_signer_pubkey_accepts_the_remote_signer_accessor():
    assert jc._signer_pubkey(_RemoteSignerLike()) == Pubkey.from_string(ANY_PUBKEY)


def test_signer_pubkey_accepts_the_kms_accessor():
    assert jc._signer_pubkey(_KmsLike()) == Pubkey.from_string(ANY_PUBKEY)


def test_signer_pubkey_fails_closed_without_any_accessor():
    with pytest.raises(jc.JitoError):
        jc._signer_pubkey(_NoAccessorSigner())


# ── tip accounts / bounds ────────────────────────────────────────────────────


def test_tip_accounts_are_valid_mainnet_pubkeys():
    assert len(jc.JitoClient.TIP_ACCOUNTS) >= 4
    for account in jc.JitoClient.TIP_ACCOUNTS:
        assert isinstance(Pubkey.from_string(account), Pubkey)


#: The authoritative mainnet tip accounts, read FROM the block engine itself on
#: 2026-09-19 (`getTipAccounts` against
#: https://mainnet.block-engine.jito.wtf/api/v1/bundles). Pinned here on purpose:
#: Jito only accepts a bundle whose tip lands in one of THESE accounts, so a
#: "plausible" look-alike address is not a harmless typo — the tip is real SOL
#: that leaves the wallet, the bundle is rejected, and the swap falls back to a
#: plain RPC broadcast with the tip burned for nothing.
JITO_MAINNET_TIP_ACCOUNTS = frozenset({
    "96gYZGLnJYVFmbjzopPSU6QiEV5fGqZNyN9nmNhvrZU5",
    "HFqU5x63VTqvQss8hp11i4wVV8bD44PvwucfZ2bU7gRe",
    "Cw8CFyM9FkoMi7K7Crf6HNQqf4uEMzpKw6QNghXLvLkY",
    "ADaUMid9yfUytqMBgopwjb2DTLSokTSzL1zt6iGPaS49",
    "DfXygSm4jCyNCybVYYK6DwvWqjKee8pbDmJGcLWNDXjh",
    "ADuUkR4vqLUMWXxW9gh6D6L8pMSawimctcNZ5pGwDcEt",
    "3AVi9Tg9Uo68tJfuvoKvqKNWKkC5wPdSSdeBnizKZ6jT",
    "DttWaMuVvTiduZRnguLF7jNxTgiMBZ1hyAumKUiL2KRL",
})


def test_tip_accounts_are_exactly_the_canonical_jito_set():
    """Regression guard for the fabricated-address bug (6 of 8 were wrong).

    Every entry must be a canonical Jito account and the whole set must be
    covered: a subset means a swap can still choose a bogus tip account, and an
    extra entry means a real tip is paid to a wallet Jito does not recognise.
    """
    accounts = jc.JitoClient.TIP_ACCOUNTS
    assert len(accounts) == len(set(accounts)), "duplicate tip accounts"
    assert set(accounts) == JITO_MAINNET_TIP_ACCOUNTS, (
        "tip accounts drifted from the canonical Jito mainnet set: "
        f"missing={sorted(JITO_MAINNET_TIP_ACCOUNTS - set(accounts))} "
        f"unknown={sorted(set(accounts) - JITO_MAINNET_TIP_ACCOUNTS)}"
    )


def test_tip_accounts_never_include_the_known_bogus_entries():
    """The exact fabricated addresses must stay out (they burned real SOL)."""
    bogus = {
        "96gYZGLnJYVFmbjzopPSU6QiCRK2Uhdg5hZENaKucp9k",
        "Cw8CFyM9FkoMi7K7Crf6HNQqf4uEMzpKw6QNghXLvVkY",
        "DfXygSm4jWgNCk3r8H6K5b1q9YMyx2E72j27W6Bnf1Kx",
        "ADuUkR4vqLUMWXxW9gh6D6L8pMSawimctcNZ5pGwTc53",
        "3AVi9Tg9Uo68tJfuvoKvqKNWKkC5wPdCEC6Z1ZzGHvPA",
        "83NqM6m4k4o75w6pTfT8Lww5eGfVb2d1x4H13BtxF1b4",
    }
    assert bogus.isdisjoint(set(jc.JitoClient.TIP_ACCOUNTS))


def test_get_random_tip_account_always_returns_a_canonical_account():
    client = jc.JitoClient()
    for _ in range(50):
        assert str(client.get_random_tip_account()) in JITO_MAINNET_TIP_ACCOUNTS


@pytest.mark.parametrize("tip", [0, 1, jc.MIN_TIP_LAMPORTS - 1])
def test_tip_below_the_minimum_is_refused_before_any_network_io(tip):
    client = jc.JitoClient()
    with pytest.raises(jc.JitoError):
        asyncio.run(client.inject_tip_and_send(None, None, None, tip))


def test_tip_above_the_ceiling_is_refused():
    client = jc.JitoClient()
    with pytest.raises(jc.JitoError):
        asyncio.run(
            client.inject_tip_and_send(None, None, None, jc.MAX_TIP_LAMPORTS + 1)
        )


# ── submission path decisions ────────────────────────────────────────────────


def test_bundle_accepted_is_the_only_submission(monkeypatch):
    monkeypatch.setattr(config, "USE_JITO_BUNDLES", True)
    monkeypatch.setattr(config, "JITO_TIP_LAMPORTS", 10000)
    _install_jito(monkeypatch, "BUNDLE123")

    txid = asyncio.run(js._submit_transaction(_raw_tx(), _RemoteSignerLike()))

    assert txid == "jito_bundle_BUNDLE123"
    assert _last_rpc().sent == [], "RPC must not broadcast when the bundle landed"


def test_bundles_disabled_uses_the_plain_rpc_path(monkeypatch):
    monkeypatch.setattr(config, "USE_JITO_BUNDLES", False)

    txid = asyncio.run(js._submit_transaction(_raw_tx(), _RemoteSignerLike()))

    assert txid == "RPC_SIGNATURE_XYZ"
    assert len(_last_rpc().sent) == 1


def test_provably_rejected_bundle_falls_back_to_rpc(monkeypatch):
    """Only a PROVEN rejection may be re-broadcast."""
    monkeypatch.setattr(config, "USE_JITO_BUNDLES", True)
    _install_jito(monkeypatch, jc.JitoRejectedError("blocked by policy"))

    txid = asyncio.run(js._submit_transaction(_raw_tx(), _RemoteSignerLike()))

    assert txid == "RPC_SIGNATURE_XYZ"
    assert len(_last_rpc().sent) == 1


def test_uncertain_bundle_never_re_broadcasts(monkeypatch):
    """A timeout/5xx may already be live: a second broadcast risks double spend."""
    monkeypatch.setattr(config, "USE_JITO_BUNDLES", True)
    _install_jito(monkeypatch, jc.JitoUncertainError("timeout"))

    with pytest.raises(js.JupiterSwapError) as exc:
        asyncio.run(js._submit_transaction(_raw_tx(), _RemoteSignerLike()))

    assert "duplicate" in str(exc.value)
    assert _last_rpc().sent == [], "uncertain state must never trigger a 2nd broadcast"


def test_unexpected_jito_failure_also_refuses_to_re_broadcast(monkeypatch):
    monkeypatch.setattr(config, "USE_JITO_BUNDLES", True)
    _install_jito(monkeypatch, RuntimeError("unclassified"))

    with pytest.raises(js.JupiterSwapError):
        asyncio.run(js._submit_transaction(_raw_tx(), _RemoteSignerLike()))

    assert _last_rpc().sent == []