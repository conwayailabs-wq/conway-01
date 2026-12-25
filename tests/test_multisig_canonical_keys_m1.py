"""Regression M-1: one Ed25519 operator key written in two base64 encodings
(canonical + non-canonical padding bits) must never count as two operators.

Before the fix MT_OPERATOR_PUBKEYS="K,K'" enabled a 2-of-2 multisig that ONE
human satisfied by approving once under each spelling.
"""
import base64
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from config import config
from security import multisig as ms

TX = "m1_canonical_keys_tx"
RCPT = "creator-wallet"
_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


def _pub(k):
    return base64.b64encode(k.public_key().public_bytes(serialization.Encoding.Raw,
                                                        serialization.PublicFormat.Raw)).decode()


def _non_canonical(b64):
    """Same 32 bytes, different string: set an unused low bit of the last char."""
    assert b64.endswith("=") and len(b64) == 44
    alt = b64[:42] + _ALPHABET[_ALPHABET.index(b64[42]) ^ 1] + "="
    assert alt != b64
    assert base64.b64decode(alt, validate=True) == base64.b64decode(b64, validate=True)
    return alt


def _setup(monkeypatch, keys_csv):
    monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", keys_csv)
    monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", 2)
    monkeypatch.setattr(config, "MT_MULTISIG_THRESHOLD_USD", 1.0)


def test_same_key_two_encodings_does_not_enable_two_of_two(monkeypatch):
    k = _pub(Ed25519PrivateKey.generate())
    _setup(monkeypatch, f"{k},{_non_canonical(k)}")
    assert ms.is_multisig_enabled() is False


def test_one_operator_cannot_satisfy_quorum_with_two_encodings(monkeypatch):
    priv = Ed25519PrivateKey.generate()
    k = _pub(priv)
    _setup(monkeypatch, f"{k},{_non_canonical(k)}")
    payload = ms._canonical_payload(TX, 5.0, RCPT, time.time())
    for op in (k, _non_canonical(k)):
        try:
            ms.add_approval(tx_id=TX, operator_id=op,
                            payload_b64=base64.b64encode(payload.encode()).decode(),
                            signature_b64=base64.b64encode(priv.sign(payload.encode())).decode(),
                            recipient=RCPT, amount_usd=5.0)
        except ValueError:
            pass
    ok, info = ms.check_approvals(TX, amount_usd=5.0, recipient=RCPT)
    assert ok is False and info["collected"] < 2


def test_two_distinct_canonical_keys_still_enabled(monkeypatch):
    _setup(monkeypatch, ",".join(_pub(Ed25519PrivateKey.generate()) for _ in range(2)))
    assert ms.is_multisig_enabled() is True
