"""Regression: application multisig approvals are bound to amount, freshness
and the CURRENT operator set.

Several callers use a fixed tx_id per operation kind (e.g. "debt_convert_auto",
"adapter_swap_usdc_to_sol"). check_approvals counted every stored approval for
that id, so one old approval authorized every later operation of that kind at
any amount, and approvals of a de-registered operator kept counting.
"""
import base64
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from config import config
from database import get_db
from finance.spend_valuation import value_usdc
from security import multisig as ms

TX = "debt_convert_auto"
RCPT = "creator-wallet"


def _pub(k):
    return base64.b64encode(k.public_key().public_bytes(serialization.Encoding.Raw,
                                                        serialization.PublicFormat.Raw)).decode()


@pytest.fixture
def ops(monkeypatch):
    keys = [Ed25519PrivateKey.generate() for _ in range(2)]
    monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", ",".join(_pub(k) for k in keys))
    monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", 2)
    monkeypatch.setattr(config, "MT_MULTISIG_THRESHOLD_USD", 1.0)
    ms._ensure_table()
    with get_db() as conn:
        conn.execute("DELETE FROM approval_sigs WHERE tx_id = ?", (TX,))
        conn.commit()
    return keys


def _approve(keys, amount, created_at=None):
    created_at = time.time() if created_at is None else created_at
    payload = ms._canonical_payload(TX, amount, RCPT, created_at)
    for k in keys:
        ms.add_approval(tx_id=TX, operator_id=_pub(k),
                        payload_b64=base64.b64encode(payload.encode()).decode(),
                        signature_b64=base64.b64encode(k.sign(payload.encode())).decode(),
                        recipient=RCPT, amount_usd=amount)


def test_fresh_quorum_for_the_same_amount_passes(ops):
    _approve(ops, 5.0)
    ms.require_multisig(TX, value_usdc(5.0))
    _approve(ops, 5.0, created_at=time.time() + 1)      # each use needs its own quorum
    ms.require_multisig(TX, value_usdc(5.0), recipient=RCPT)


def test_old_approval_does_not_authorize_a_different_amount(ops):
    _approve(ops, 5.0)
    with pytest.raises(PermissionError):
        ms.require_multisig(TX, value_usdc(500.0))
    with pytest.raises(PermissionError):
        ms.require_multisig(TX, value_usdc(5.0), recipient="attacker-wallet")


def test_stale_approvals_expire(ops):
    _approve(ops, 5.0, created_at=time.time() - ms.APPROVAL_MAX_AGE_SECONDS - 5)
    with pytest.raises(PermissionError):
        ms.require_multisig(TX, value_usdc(5.0))


def test_deregistered_operator_no_longer_counts(ops, monkeypatch):
    _approve(ops, 5.0)
    monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS",
                        ",".join([_pub(ops[0]), _pub(Ed25519PrivateKey.generate())]))
    with pytest.raises(PermissionError):
        ms.require_multisig(TX, value_usdc(5.0))


def test_tampered_stored_approval_never_counts(ops):
    _approve(ops, 5.0)
    with get_db() as conn:
        conn.execute("UPDATE approval_sigs SET amount_usd = 500.0 WHERE tx_id = ?", (TX,))
        conn.commit()
    with pytest.raises(PermissionError):
        ms.require_multisig(TX, value_usdc(500.0))


def test_approvals_are_single_use(ops):
    """A fixed tx_id with the same amount: one quorum authorizes ONE operation."""
    _approve(ops, 5.0)
    ms.require_multisig(TX, value_usdc(5.0))
    with pytest.raises(PermissionError):
        ms.require_multisig(TX, value_usdc(5.0))


def test_consumed_approval_cannot_be_resubmitted(ops):
    created = time.time()
    _approve(ops, 5.0, created_at=created)
    ms.require_multisig(TX, value_usdc(5.0))
    with pytest.raises(ValueError, match="already used"):
        _approve(ops, 5.0, created_at=created)          # replay of the captured payloads
    _approve(ops, 5.0, created_at=created + 1)          # a NEW approval works
    ms.require_multisig(TX, value_usdc(5.0))


def test_concurrent_gates_consume_the_quorum_once(ops):
    import threading

    _approve(ops, 5.0)
    results, barrier = [], threading.Barrier(4)

    def go():
        barrier.wait()
        try:
            ms.require_multisig(TX, value_usdc(5.0))
            results.append("ok")
        except PermissionError:
            results.append("refused")

    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["ok", "refused", "refused", "refused"]
