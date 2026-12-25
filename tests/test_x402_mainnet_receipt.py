"""x402 paid work on Mainnet: a real USDC payment to the agent is accepted,
anything else is refused (2026-10-14, "the agent must earn" — first real
revenue path). Hermetic: the RPC transaction is injected, no I/O, no keys."""
from __future__ import annotations

import time

import pytest
from solders.signature import Signature

from config import config
from payment_service import work_receipts as wr
from payment_service.reconciliation import _derive_treasury_usdc_ata
from security.network import MAINNET_RPC_ALLOWLIST

MAINNET_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
DEVNET_MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
AGENT = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"  # public address only
PAYER_ATA = "11111111111111111111111111111112"
SIG = str(Signature.from_bytes(bytes([7] * 64)))
KEY = "k" * 40
PRICE = 0.05


@pytest.fixture(autouse=True)
def mainnet(monkeypatch):
    monkeypatch.setattr(config, "NETWORK", "solana-mainnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", sorted(MAINNET_RPC_ALLOWLIST)[0])
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", True)


def _tx(memo, *, mint=MAINNET_MINT, received=50_000, pre=0, ata_created=False,
        err=None, age=30, owner=AGENT):
    ata = _derive_treasury_usdc_ata(AGENT, MAINNET_MINT)

    def bal(amount):
        return {"accountIndex": 1, "mint": mint, "owner": owner,
                "uiTokenAmount": {"amount": str(amount), "decimals": 6}}

    return {
        "blockTime": int(time.time()) - age,
        "meta": {"err": err,
                 "preTokenBalances": [] if ata_created else [bal(pre)],
                 "postTokenBalances": [bal(pre + received)]},
        "transaction": {
            "signatures": [SIG],
            "message": {
                "accountKeys": [{"pubkey": PAYER_ATA}, {"pubkey": ata}],
                "instructions": [{"programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
                                  "parsed": memo}],
            },
        },
    }


def _verify(monkeypatch, tx):
    monkeypatch.setattr(wr, "_rpc_get_transaction", lambda sig, url: tx)
    memo = wr.payment_memo("audit this", PRICE, AGENT, KEY)
    return wr.verify_receipt(SIG, PRICE, AGENT, memo), memo


def _memo():
    return wr.payment_memo("audit this", PRICE, AGENT, KEY)


def test_mainnet_quote_uses_mainnet_mint_and_label():
    assert config.USDC_MINT == MAINNET_MINT
    assert config.CAIP2_NETWORK == "solana:mainnet"


def test_exact_mainnet_usdc_payment_is_accepted(monkeypatch):
    ok, _ = _verify(monkeypatch, _tx(_memo(), pre=1_000_000))
    assert ok is True


def test_payment_that_creates_the_agent_usdc_account_is_accepted(monkeypatch):
    # The agent has no USDC account yet: the payer creates it in the same tx.
    ok, _ = _verify(monkeypatch, _tx(_memo(), ata_created=True))
    assert ok is True


@pytest.mark.parametrize("kw", [
    {"mint": DEVNET_MINT},          # devnet USDC on a mainnet deployment
    {"received": 49_999},           # underpaid
    {"received": 50_001},           # not the exact price
    {"err": {"InstructionError": [0, "x"]}},
    {"age": 3600},                  # stale receipt
    {"owner": PAYER_ATA},           # credited account not owned by the agent
])
def test_wrong_payment_is_refused(monkeypatch, kw):
    ok, _ = _verify(monkeypatch, _tx(_memo(), **kw))
    assert ok is False


def test_memo_for_another_order_is_refused(monkeypatch):
    other = wr.payment_memo("another request", PRICE, AGENT, KEY)
    ok, _ = _verify(monkeypatch, _tx(other))
    assert ok is False


def test_rpc_unavailable_is_refused(monkeypatch):
    ok, _ = _verify(monkeypatch, None)
    assert ok is False


def test_memo_binds_the_network(monkeypatch):
    mainnet_memo = _memo()
    monkeypatch.setattr(config, "NETWORK", "solana-devnet")
    monkeypatch.setattr(config, "SOLANA_RPC_URL", "https://api.devnet.solana.com")
    monkeypatch.setattr(config, "MAINNET_AUTOMATON_MODE", False)
    assert _memo() != mainnet_memo
