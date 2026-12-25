import base64
import time

import pytest
from solders.keypair import Keypair

import miner_onboarding.pow_passport as pp


def _sign(kp, tag, ts):
    w = str(kp.pubkey())
    sig = kp.sign_message(pp.pow_claim_message(tag, w, ts))
    return w, base64.b64encode(bytes(sig)).decode()


def test_valid_claim_signature_accepted():
    kp = Keypair(); ts = int(time.time())
    w, sig = _sign(kp, "rig_a", ts)
    assert pp.verify_pow_claim_proof("rig_a", w, ts, sig) is None


def test_missing_signature_rejected():
    kp = Keypair()
    assert pp.verify_pow_claim_proof("rig_a", str(kp.pubkey()), 0, "") is not None


def test_signature_from_other_wallet_rejected():
    owner, attacker = Keypair(), Keypair(); ts = int(time.time())
    _, sig = _sign(attacker, "rig_a", ts)
    assert "does not verify" in pp.verify_pow_claim_proof("rig_a", str(owner.pubkey()), ts, sig)


def test_expired_and_tampered_tag_rejected():
    kp = Keypair(); ts = int(time.time()) - 1000
    w, sig = _sign(kp, "rig_a", ts)
    assert "expired" in pp.verify_pow_claim_proof("rig_a", w, ts, sig)
    ts2 = int(time.time())
    w, sig2 = _sign(kp, "rig_a", ts2)
    assert pp.verify_pow_claim_proof("rig_b", w, ts2, sig2) is not None


def test_binding_requires_wallet_prefix_case_sensitive(monkeypatch):
    monkeypatch.delenv("CONWAY_POW_EXEMPT_TAGS", raising=False)
    w = str(Keypair().pubkey())
    good = w[:10] + "_rig1"
    assert pp.verify_pow_claim_binding(good.lower(), good, w) is None
    assert pp.verify_pow_claim_binding("other_rig", "other_rig", w) is not None
    swapped = w[:10].swapcase() + "_rig1"
    if swapped != good:
        assert pp.verify_pow_claim_binding(swapped.lower(), swapped, w) is not None


def test_exempt_tags_only_for_the_configured_wallet(monkeypatch):
    owner, other = str(Keypair().pubkey()), str(Keypair().pubkey())
    monkeypatch.delenv("CONWAY_POW_EXEMPT_TAGS", raising=False)
    assert pp.verify_pow_claim_binding("conway_agent_01", "conway_agent_01", owner) is not None
    monkeypatch.setenv("CONWAY_POW_EXEMPT_TAGS", "conway_agent_01=" + owner)
    assert pp.verify_pow_claim_binding("conway_agent_01", "conway_agent_01", owner) is None
    assert pp.verify_pow_claim_binding("conway_agent_01", "conway_agent_01", other) is not None
