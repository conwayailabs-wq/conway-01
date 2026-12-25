"""Proof-of-possession tests for Conway City passports (security/passport_auth.py)."""
import sqlite3
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from solders.keypair import Keypair

from security.passport_auth import (
    auth_message,
    passport_owner_verified,
    require_passport_owner,
)


@pytest.fixture()
def conn_kp():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE sovereign_agent_passports (id TEXT PRIMARY KEY, solana_pubkey TEXT, status TEXT)")
    kp = Keypair()
    conn.execute("INSERT INTO sovereign_agent_passports VALUES ('pp_owner', ?, 'ACTIVE')", (str(kp.pubkey()),))
    conn.execute("INSERT INTO sovereign_agent_passports VALUES ('pp_revoked', ?, 'REVOKED')", (str(kp.pubkey()),))
    return conn, kp


def _req(kp, action, pid, ts=None):
    ts = int(time.time()) if ts is None else ts
    sig = kp.sign_message(auth_message(action, pid, ts))
    return SimpleNamespace(headers={"X-Passport-Timestamp": str(ts), "X-Passport-Signature": str(sig)})


def test_valid_proof_accepted_once(conn_kp):
    conn, kp = conn_kp
    req = _req(kp, "auction-list", "pp_owner")
    require_passport_owner(conn, "pp_owner", req, "auction-list")
    with pytest.raises(HTTPException) as exc:  # replay of the same signature
        require_passport_owner(conn, "pp_owner", req, "auction-list")
    assert exc.value.status_code == 401 and "replay" in exc.value.detail


def test_knowing_the_public_id_is_not_enough(conn_kp):
    conn, _ = conn_kp
    with pytest.raises(HTTPException) as exc:
        require_passport_owner(conn, "pp_owner", SimpleNamespace(headers={}), "auction-list")
    assert exc.value.status_code == 401
    with pytest.raises(HTTPException):
        require_passport_owner(conn, "pp_owner", None, "auction-list")


def test_signature_from_another_wallet_rejected(conn_kp):
    conn, _ = conn_kp
    attacker = Keypair()
    with pytest.raises(HTTPException) as exc:
        require_passport_owner(conn, "pp_owner", _req(attacker, "auction-list", "pp_owner"), "auction-list")
    assert "does not verify" in exc.value.detail


def test_signature_bound_to_action_and_passport(conn_kp):
    conn, kp = conn_kp
    with pytest.raises(HTTPException):  # signed for a different action
        require_passport_owner(conn, "pp_owner", _req(kp, "vote", "pp_owner"), "auction-list")


def test_expired_and_inactive_rejected(conn_kp):
    conn, kp = conn_kp
    old = int(time.time()) - 3600
    with pytest.raises(HTTPException) as exc:
        require_passport_owner(conn, "pp_owner", _req(kp, "x", "pp_owner", ts=old), "x")
    assert "expired" in exc.value.detail
    with pytest.raises(HTTPException) as exc2:
        require_passport_owner(conn, "pp_revoked", _req(kp, "x", "pp_revoked"), "x")
    assert "not ACTIVE" in exc2.value.detail


def test_soft_variant_never_raises(conn_kp):
    conn, kp = conn_kp
    assert passport_owner_verified(conn, "pp_owner", SimpleNamespace(headers={}), "vote") is False
    assert passport_owner_verified(conn, "", None, "vote") is False
    assert passport_owner_verified(conn, "pp_owner", _req(kp, "vote", "pp_owner"), "vote") is True


def test_hybrid_pq_turnstile_passport_proof_and_downgrade_rejection(monkeypatch):
    from security import pq_passport as pq

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE sovereign_agent_passports "
        "(id TEXT PRIMARY KEY, solana_pubkey TEXT, pq_algorithm TEXT, pq_public_key_hex TEXT, status TEXT)"
    )
    kp = Keypair()
    nat_pk, nat_sk = pq.generate_native_mldsa65_keypair()
    env_pk, env_sk = pq.generate_mldsa65_keypair(b"passport_auth_envelope_downgrade")

    conn.execute(
        "INSERT INTO sovereign_agent_passports VALUES (?, ?, ?, ?, 'ACTIVE')",
        ("pp_turnstile", str(kp.pubkey()), pq.TURNSTILE_NATIVE_ALGORITHM, nat_pk),
    )
    conn.execute(
        "INSERT INTO sovereign_agent_passports VALUES (?, ?, ?, ?, 'ACTIVE')",
        ("pp_downgrade", str(kp.pubkey()), pq.TURNSTILE_NATIVE_ALGORITHM, env_pk),
    )

    # 1. Classical Ed25519 alone rejected under Turnstile policy
    with pytest.raises(HTTPException) as exc_missing:
        require_passport_owner(conn, "pp_turnstile", _req(kp, "auction-list", "pp_turnstile"), "auction-list")
    assert exc_missing.value.status_code == 401 and "X-Passport-PQ-Signature" in exc_missing.value.detail

    # 2. Envelope key under Turnstile policy blocked
    ts = int(time.time())
    msg = auth_message("auction-list", "pp_downgrade", ts)
    req_down = SimpleNamespace(
        headers={
            "X-Passport-Timestamp": str(ts),
            "X-Passport-Signature": str(kp.sign_message(msg)),
            "X-Passport-PQ-Signature": pq.sign_mldsa65(env_sk, msg),
        }
    )
    with pytest.raises(HTTPException) as exc_down:
        require_passport_owner(conn, "pp_downgrade", req_down, "auction-list")
    assert exc_down.value.status_code == 401 and "pq_turnstile_downgrade_blocked" in exc_down.value.detail

    # 3. Valid Ed25519 + tampered 1-nibble ML-DSA-65 rejected
    msg_ok = auth_message("auction-list", "pp_turnstile", ts)
    nat_sig = pq.sign_native_mldsa65(nat_sk, msg_ok)
    bad_sig = ("0" if nat_sig[0] != "0" else "1") + nat_sig[1:]
    req_bad_pq = SimpleNamespace(
        headers={
            "X-Passport-Timestamp": str(ts),
            "X-Passport-Signature": str(kp.sign_message(msg_ok)),
            "X-Passport-PQ-Signature": bad_sig,
        }
    )
    with pytest.raises(HTTPException) as exc_bad:
        require_passport_owner(conn, "pp_turnstile", req_bad_pq, "auction-list")
    assert exc_bad.value.status_code == 401 and "PQ signature" in exc_bad.value.detail

    # 4. Valid dual Ed25519 + native ML-DSA-65 accepted once, replay rejected
    req_ok = SimpleNamespace(
        headers={
            "X-Passport-Timestamp": str(ts),
            "X-Passport-Signature": str(kp.sign_message(msg_ok)),
            "X-Passport-PQ-Signature": nat_sig,
        }
    )
    require_passport_owner(conn, "pp_turnstile", req_ok, "auction-list")
    with pytest.raises(HTTPException) as exc_rep:
        require_passport_owner(conn, "pp_turnstile", req_ok, "auction-list")
    assert exc_rep.value.status_code == 401 and "replay" in exc_rep.value.detail

    # 5. Global flag CONWAY_REQUIRE_PQ_PASSPORT_AUTH enforces PQ even on legacy algorithm rows
    conn.execute(
        "INSERT INTO sovereign_agent_passports VALUES (?, ?, ?, ?, 'ACTIVE')",
        ("pp_legacy_row", str(kp.pubkey()), pq.ML_DSA_65_ALGORITHM, env_pk),
    )
    monkeypatch.setenv("CONWAY_REQUIRE_PQ_PASSPORT_AUTH", "true")
    with pytest.raises(HTTPException) as exc_glob:
        require_passport_owner(conn, "pp_legacy_row", _req(kp, "vote", "pp_legacy_row"), "vote")
    assert exc_glob.value.status_code == 401 and "pq_turnstile_downgrade_blocked" in exc_glob.value.detail

