import base64
import time

from solders.keypair import Keypair

from chain.conway_pay_pass import register_proof_message, verify_register_proof


def _sign(kp, label, limit, ts):
    w = str(kp.pubkey())
    sig = kp.sign_message(register_proof_message(w, label, limit, ts))
    return w, base64.b64encode(bytes(sig)).decode()


def test_valid_signature_accepted():
    kp = Keypair(); ts = int(time.time())
    w, sig = _sign(kp, "Joao", 100.0, ts)
    assert verify_register_proof(w, "Joao", 100.0, ts, sig) is None


def test_missing_signature_rejected():
    kp = Keypair()
    assert verify_register_proof(str(kp.pubkey()), "Joao", 100.0, 0, "") is not None


def test_signature_from_another_wallet_rejected():
    owner, attacker = Keypair(), Keypair(); ts = int(time.time())
    _, sig = _sign(attacker, "Joao", 100.0, ts)
    assert "does not verify" in verify_register_proof(str(owner.pubkey()), "Joao", 100.0, ts, sig)


def test_expired_signature_rejected():
    kp = Keypair(); ts = int(time.time()) - 1000
    w, sig = _sign(kp, "Joao", 100.0, ts)
    assert "expired" in verify_register_proof(w, "Joao", 100.0, ts, sig)


def test_tampered_label_or_limit_rejected():
    kp = Keypair(); ts = int(time.time())
    w, sig = _sign(kp, "Joao", 100.0, ts)
    assert verify_register_proof(w, "Maria", 100.0, ts, sig) is not None
    assert verify_register_proof(w, "Joao", 5000.0, ts, sig) is not None
