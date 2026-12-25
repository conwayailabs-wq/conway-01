"""Regression test for the V0 prefix fix (2026-09-11 forensic).

The loopback signer must sign the on-wire message bytes INCLUDING the 0x80
version prefix. The test runs the server's exact signing-branch logic against
a fresh Jupiter V0 quote and asserts server bytes == on-wire message bytes.
"""
import base64
import json
import urllib.request

import pytest
from solders.message import MessageV0
from solders.signature import Signature
from solders.transaction import VersionedTransaction

PAYER = "AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
SOL = "So11111111111111111111111111111111111111112"
QUOTE = (
    "https://lite-api.jup.ag/swap/v1/quote?inputMint=" + SOL + "&outputMint=" + USDC
    + "&amount=10000000&slippageBps=50"
)
SWAP = "https://lite-api.jup.ag/swap/v1/swap"
pytestmark = pytest.mark.skipif(
    __import__("os").getenv("CONWAY_LIVE_JUPITER_TESTS", "") != "1",
    reason="live Jupiter/network test (opt-in via CONWAY_LIVE_JUPITER_TESTS=1)",
)


def test_signer_branch_matches_onwire_message_bytes():
    req = urllib.request.Request(QUOTE, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        quote = json.loads(r.read().decode())
    payload = {"quoteResponse": quote, "userPublicKey": PAYER, "wrapAndUnwrapSol": True}
    req = urllib.request.Request(
        SWAP, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        swap = json.loads(r.read().decode())
    tx = VersionedTransaction.from_bytes(base64.b64decode(swap["swapTransaction"]))
    msg = tx.message
    assert isinstance(msg, MessageV0)

    # Exact replica of scripts/remote_signer_server.py signing branch:
    if isinstance(msg, MessageV0):
        sign_bytes = b"\x80" + bytes(msg)  # V0 prefix + message
    elif hasattr(msg, "to_bytes_versioned"):
        sign_bytes = msg.to_bytes_versioned()
    else:
        sign_bytes = bytes(msg)

    rebuilt = bytes(VersionedTransaction.populate(msg, [Signature.from_bytes(bytes(64))]))
    assert sign_bytes == rebuilt[1 + 64:]
