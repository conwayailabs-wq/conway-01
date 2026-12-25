"""Unit tests for Solana Token-2022 BurnChecked and v0 ALT receipt verification."""

import struct
import time
from unittest.mock import patch

import pytest
from solders.keypair import Keypair
from solders.pubkey import Pubkey

from api.routes_storefront_api import _verify_sol_card_receipt
from scripts.execute_onchain_burn import (
    TOKEN_2022_PUBKEY,
    build_burn_checked_instruction,
)


def test_build_burn_checked_instruction_format():
    token_acc = Pubkey.from_string("GSBL3Ro1FFdqDjvBjNsLuDNDZBggGZBwdKwY9kxLMB6K")
    mint = Pubkey.from_string("5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump")
    owner = Pubkey.from_string("6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt")

    ix = build_burn_checked_instruction(
        token_account=token_acc,
        mint=mint,
        owner=owner,
        burn_base_units=12_000_000,
        decimals=6,
    )
    assert ix.program_id == TOKEN_2022_PUBKEY
    assert bytes(ix.data) == bytes([15]) + struct.pack("<QB", 12_000_000, 6)
    assert len(ix.accounts) == 3
    assert ix.accounts[0].is_writable and not ix.accounts[0].is_signer
    assert ix.accounts[1].is_writable and not ix.accounts[1].is_signer
    assert ix.accounts[2].is_signer and not ix.accounts[2].is_writable

    with pytest.raises(ValueError):
        build_burn_checked_instruction(token_acc, mint, owner, 0, decimals=6)


def test_verify_sol_card_receipt_resolves_v0_loaded_addresses():
    sig = str(Keypair().sign_message(b"conway-test"))
    sender = str(Keypair().pubkey())
    recipient = str(Keypair().pubkey())
    now_ts = int(time.time())

    fake_tx = {
        "blockTime": now_ts - 5,
        "meta": {
            "err": None,
            "preBalances": [500_000_000, 100_000_000],
            "postBalances": [399_995_000, 200_000_000],
            "loadedAddresses": {
                "writable": [recipient],
                "readonly": [],
            },
        },
        "transaction": {
            "signatures": [sig],
            "message": {
                "accountKeys": [{"pubkey": sender}],
            },
        },
    }

    with patch("payment_service.pricing.quote_sol_lamports", return_value=100_000_000), patch(
        "payment_service.work_receipts._rpc_get_transaction", return_value=fake_tx
    ):
        assert _verify_sol_card_receipt(sig, 10.5, recipient) is True

    with patch("payment_service.pricing.quote_sol_lamports", return_value=100_000_001), patch(
        "payment_service.work_receipts._rpc_get_transaction", return_value=fake_tx
    ):
        assert _verify_sol_card_receipt(sig, 10.5, recipient) is False

