"""Regression M-2: an MT_OPERATOR_PUBKEYS entry that is not a valid Ed25519 key
(not strict base64, or not exactly 32 bytes) can never sign, so it must never
count as an operator. Any such entry makes the whole config invalid (fail-closed).

Before the fix "K,lixo" enabled a 2-of-2 multisig (and passed the Mainnet gate's
multisig check) although only ONE human could ever approve.
"""
import base64

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from config import config
from finance.spend_valuation import value_usdc
from security import multisig as ms


def _pub():
    return base64.b64encode(Ed25519PrivateKey.generate().public_key().public_bytes_raw()).decode()


def _setup(monkeypatch, keys_csv):
    monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", keys_csv)
    monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", 2)
    monkeypatch.setattr(config, "MT_MULTISIG_THRESHOLD_USD", 1.0)


_BAD = [
    "lixo",                                    # not base64 at all
    "opkey1",                                  # placeholder (decodes to 4 bytes)
    _pub().rstrip("="),                        # 43 chars, unpadded: not strict base64
    base64.b64encode(b"\x01" * 31).decode(),   # strict base64, 31 bytes
    base64.b64encode(b"\x01" * 33).decode(),   # strict base64, 33 bytes
]


@pytest.mark.parametrize("bad", _BAD)
def test_invalid_entry_makes_config_invalid(monkeypatch, bad):
    _setup(monkeypatch, f"{_pub()},{bad}")
    assert ms.operator_pubkeys() == ()
    assert ms.is_multisig_enabled() is False
    assert ms.multisig_required_for(value_usdc(1_000_000)) is False


def test_mainnet_gate_multisig_check_fails_with_invalid_entry(monkeypatch):
    from security.mainnet_gate import evaluate_mainnet_readiness

    _setup(monkeypatch, f"{_pub()},lixo")
    checks = {c["id"]: c["ok"] for c in evaluate_mainnet_readiness()["checks"]}
    assert checks["multisig"] is False
    assert "multisig" in evaluate_mainnet_readiness()["blocking"]


def test_valid_keys_still_enabled(monkeypatch):
    keys = [_pub(), _pub()]
    _setup(monkeypatch, ",".join(keys))
    assert ms.operator_pubkeys() == tuple(keys)
    assert ms.is_multisig_enabled() is True
