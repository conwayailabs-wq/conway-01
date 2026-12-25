"""Offline receipt verification against synthetic RPC responses."""
import time

import pytest
from solders.keypair import Keypair
from solders.signature import Signature

from payment_service import work_receipts as receipts


@pytest.fixture()
def receipt(monkeypatch):
    owner = str(Keypair().pubkey())
    signature = str(Signature.default())
    memo = receipts.payment_memo("report", 0.05, owner, "k" * 43)
    ata = receipts._derive_treasury_usdc_ata(owner, receipts.config.USDC_MINT)
    balance = {"accountIndex": 0, "mint": receipts.config.USDC_MINT,
               "owner": owner, "uiTokenAmount": {"amount": "50000", "decimals": 6}}
    tx = {"blockTime": int(time.time()),
          "transaction": {"signatures": [signature], "message": {
              "accountKeys": [ata], "instructions": [{
                  "programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
                  "parsed": memo}]}},
          "meta": {"err": None, "preTokenBalances": [], "postTokenBalances": [balance]}}
    monkeypatch.setattr(receipts, "_rpc_get_transaction", lambda *_: tx)
    return tx, signature, owner, memo


def test_exact_finalized_receipt(receipt):
    _, sig, owner, memo = receipt
    assert receipts.verify_receipt(sig, 0.05, owner, memo)


@pytest.mark.parametrize("amount", ["49999", "50001", "0"])
def test_requires_exact_net_credit(receipt, amount):
    tx, sig, owner, memo = receipt
    tx["meta"]["postTokenBalances"][0]["uiTokenAmount"]["amount"] = amount
    assert not receipts.verify_receipt(sig, 0.05, owner, memo)


def test_missing_rpc_data_is_rejected(monkeypatch, receipt):
    _, sig, owner, memo = receipt
    monkeypatch.setattr(receipts, "_rpc_get_transaction", lambda *_: None)
    assert not receipts.verify_receipt(sig, 0.05, owner, memo)
