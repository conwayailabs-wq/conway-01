"""Tests for Hybrid Post-Quantum (Ed25519 + Native NIST FIPS 204 ML-DSA-65) Multisig.

Covers:
1. Treasury SQLite multisig (`security/multisig.py`) fail-closed enforcement,
   envelope-key rejection (PQ Turnstile), 1-bit signature tamper rejection, and
   atomic consumption/anti-replay.
2. Remote Signer policy engine (`security/signer_policy.py`) strict schema
   validation, PQ quorum checks, and hybrid `evaluate()` / `verify_approvals()`.
3. Offline air-gapped protocol (`scripts/offline_multisig.py` + `finance/signing.py`)
   end-to-end dual-signing, verification, and persistence.
"""
from __future__ import annotations

import base64
import json
import sqlite3
import tempfile
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from solders.hash import Hash
from solders.keypair import Keypair
from solders.message import Message
from solders.signature import Signature
from solders.system_program import TransferParams, transfer
from solders.transaction import VersionedTransaction

import database
import finance.signing as signing
import scripts.approve_operation as approve_tool
import scripts.offline_multisig as offline_ms
from config import config
from finance.spend_valuation import value_usdc
from security import multisig as ms
from security import pq_passport as pq
from security import signer_policy as pol


def _ed_pub_b64(priv: Ed25519PrivateKey) -> str:
    raw = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def _unsigned_sol_tx(src: Keypair, dst: Keypair, lamports: int = 10_000) -> bytes:
    ix = transfer(TransferParams(from_pubkey=src.pubkey(), to_pubkey=dst.pubkey(), lamports=lamports))
    msg = Message.new_with_blockhash([ix], src.pubkey(), Hash.new_unique())
    return bytes(VersionedTransaction.populate(msg, [Signature.default()] * msg.header.num_required_signatures))


@pytest.fixture()
def isolated_db(monkeypatch, tmp_path: Path):
    db_file = str(tmp_path / "hybrid_multisig.db")

    def _get_db():
        conn = sqlite3.connect(db_file)
        conn.row_factory = sqlite3.Row
        return conn

    monkeypatch.setattr(database, "get_db", _get_db)
    monkeypatch.setattr(ms, "get_db", _get_db)
    monkeypatch.setattr(signing, "get_db", _get_db)
    monkeypatch.setattr(offline_ms, "get_db", _get_db, raising=False)
    monkeypatch.setattr(approve_tool, "get_db", _get_db, raising=False)
    monkeypatch.setattr(database, "log_audit", lambda *a, **k: None)
    monkeypatch.setattr(ms, "log_audit", lambda *a, **k: None)
    monkeypatch.setattr(signing, "log_audit", lambda *a, **k: None)
    return db_file


def test_treasury_hybrid_multisig_enforces_both_ed25519_and_mldsa65(monkeypatch, isolated_db):
    ed1, ed2 = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    pub1, pub2 = _ed_pub_b64(ed1), _ed_pub_b64(ed2)
    pq_pk1, pq_sk1 = pq.generate_native_mldsa65_keypair()
    pq_pk2, pq_sk2 = pq.generate_native_mldsa65_keypair()

    monkeypatch.setattr(config, "MT_OPERATOR_PUBKEYS", f"{pub1},{pub2}", raising=False)
    monkeypatch.setattr(config, "MT_MULTISIG_REQUIRED", 2, raising=False)
    monkeypatch.setattr(config, "MT_MULTISIG_THRESHOLD_USD", 1.0, raising=False)
    monkeypatch.setattr(config, "MT_REQUIRE_PQ_MULTISIG", True, raising=False)

    # Missing PQ keys while MT_REQUIRE_PQ_MULTISIG=True -> fail-closed
    monkeypatch.setattr(config, "MT_OPERATOR_PQ_PUBKEYS", "", raising=False)
    assert ms.is_multisig_enabled() is False

    # Classical envelope key disguised as native ML-DSA-65 -> rejected (PQ Turnstile invariant)
    env_pk, _ = pq.generate_mldsa65_keypair(b"envelope_key_rejected_by_multisig_")
    monkeypatch.setattr(
        config,
        "MT_OPERATOR_PQ_PUBKEYS",
        json.dumps({pub1: env_pk, pub2: pq_pk2}),
        raising=False,
    )
    assert ms.is_multisig_enabled() is False

    # Valid native ML-DSA-65 mapping -> enabled
    monkeypatch.setattr(
        config,
        "MT_OPERATOR_PQ_PUBKEYS",
        json.dumps({pub1: pq_pk1, pub2: pq_pk2}),
        raising=False,
    )
    assert ms.is_multisig_enabled() is True

    tx_id = "hybrid_treasury_tx_01"
    rcpt = "TreasuryDestWallet1111111111111111111111111"
    amount = 5.0
    payload = ms._canonical_payload(tx_id, amount, rcpt, time.time())
    payload_b64 = base64.b64encode(payload.encode("utf-8")).decode("ascii")
    ed_sig1 = base64.b64encode(ed1.sign(payload.encode("utf-8"))).decode("ascii")
    ed_sig2 = base64.b64encode(ed2.sign(payload.encode("utf-8"))).decode("ascii")
    pq_sig1 = pq.sign_native_mldsa65(pq_sk1, payload.encode("utf-8"))
    pq_sig2 = pq.sign_native_mldsa65(pq_sk2, payload.encode("utf-8"))

    # Ed25519 alone must fail
    with pytest.raises(ValueError, match="requires ML-DSA-65"):
        ms.add_approval(
            tx_id=tx_id,
            operator_id=pub1,
            payload_b64=payload_b64,
            signature_b64=ed_sig1,
            recipient=rcpt,
            amount_usd=amount,
        )

    # 1-nibble tampered PQ signature must fail
    bad_pq_sig1 = ("0" if pq_sig1[0] != "0" else "1") + pq_sig1[1:]
    with pytest.raises(ValueError, match="invalid ML-DSA-65"):
        ms.add_approval(
            tx_id=tx_id,
            operator_id=pub1,
            payload_b64=payload_b64,
            signature_b64=ed_sig1,
            recipient=rcpt,
            amount_usd=amount,
            pq_signature_hex=bad_pq_sig1,
        )

    # Valid hybrid approvals (1 via hex, 1 via base64)
    r1 = ms.add_approval(
        tx_id=tx_id,
        operator_id=pub1,
        payload_b64=payload_b64,
        signature_b64=ed_sig1,
        recipient=rcpt,
        amount_usd=amount,
        pq_signature_hex=pq_sig1,
    )
    r2 = ms.add_approval(
        tx_id=tx_id,
        operator_id=pub2,
        payload_b64=payload_b64,
        signature_b64=ed_sig2,
        recipient=rcpt,
        amount_usd=amount,
        pq_signature_b64=base64.b64encode(bytes.fromhex(pq_sig2)).decode("ascii"),
    )
    assert r1["pq_verified"] is True and r2["pq_verified"] is True

    ok, info = ms.check_approvals(tx_id, amount_usd=amount, recipient=rcpt)
    assert ok is True
    assert info["pq_required"] is True
    assert set(info["pq_verified_operators"]) == {pub1, pub2}

    # DB tampering of stored pq_signature_hex invalidates quorum even with valid Ed25519
    with sqlite3.connect(isolated_db) as conn:
        conn.execute(
            "UPDATE approval_sigs SET pq_signature_hex = ? WHERE tx_id = ? AND operator_id = ?",
            (bad_pq_sig1, tx_id, pub1),
        )
        conn.commit()
    ok_bad, info_bad = ms.check_approvals(tx_id, amount_usd=amount, recipient=rcpt)
    assert ok_bad is False and info_bad["collected"] == 1

    # Restore valid signature and consume via require_multisig (single-use)
    with sqlite3.connect(isolated_db) as conn:
        conn.execute(
            "UPDATE approval_sigs SET pq_signature_hex = ? WHERE tx_id = ? AND operator_id = ?",
            (pq_sig1, tx_id, pub1),
        )
        conn.commit()
    ms.require_multisig(tx_id, value_usdc(amount), recipient=rcpt)
    with pytest.raises(PermissionError):
        ms.require_multisig(tx_id, value_usdc(amount), recipient=rcpt)


def test_signer_policy_hybrid_pq_schema_validation_and_evaluate(monkeypatch):
    # Ensure external policy path guard allows tempfile inside system temp for unit test
    ed1, ed2 = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    pub1, pub2 = _ed_pub_b64(ed1), _ed_pub_b64(ed2)
    pq_pk1, pq_sk1 = pq.generate_native_mldsa65_keypair()
    pq_pk2, pq_sk2 = pq.generate_native_mldsa65_keypair()
    env_pk, _ = pq.generate_mldsa65_keypair(b"envelope_rejected_by_signer_policy")

    src, dst = Keypair(), Keypair()
    tx_bytes = _unsigned_sol_tx(src, dst, 25_000)
    ins = pol.inspect_transaction(tx_bytes)

    base_policy = {
        "version": 1,
        "signing_enabled": True,
        "signer_pubkey": str(src.pubkey()),
        "network": "solana-mainnet",
        "allowed_programs": [pol.SYSTEM_PROGRAM],
        "allowed_instruction_kinds": ["system.transfer"],
        "allowed_recipients": [str(dst.pubkey())],
        "allowed_source_accounts": [str(src.pubkey())],
        "allowed_mints": [],
        "allowed_operation_types": ["sol_transfer"],
        "max_amount_per_tx": {"SOL": 1_000_000},
        "max_amount_per_window": {"SOL": 5_000_000},
        "window_seconds": 3600,
        "allow_address_lookup_tables": False,
        "allowed_lookup_tables": [],
        "approval_threshold": 2,
        "operator_pubkeys_b64": [pub1, pub2],
        "approval_max_ttl_seconds": 600,
        "require_pq_approvals": True,
        "operator_pq_pubkeys_hex": {pub1: pq_pk1, pub2: pq_pk2},
    }

    with tempfile.TemporaryDirectory() as td:
        pfile = Path(td) / "policy.json"

        # 1. Missing PQ key when require_pq_approvals=True -> PolicyUnavailable
        bad1 = dict(base_policy, operator_pq_pubkeys_hex={pub1: pq_pk1})
        pfile.write_text(json.dumps(bad1), encoding="utf-8")
        with pytest.raises(pol.PolicyUnavailable, match="require_pq_approvals"):
            pol.load_policy_config(str(pfile))

        # 2. Envelope key masquerading as native ML-DSA-65 -> PolicyUnavailable
        bad2 = dict(base_policy, operator_pq_pubkeys_hex={pub1: env_pk, pub2: pq_pk2})
        pfile.write_text(json.dumps(bad2), encoding="utf-8")
        with pytest.raises(pol.PolicyUnavailable, match="operator_pq_pubkeys_hex invalid"):
            pol.load_policy_config(str(pfile))

        # 3. Valid hybrid policy loads cleanly
        pfile.write_text(json.dumps(base_policy), encoding="utf-8")
        cfg = pol.load_policy_config(str(pfile))
        assert pol.multisig_config_problems(cfg) == ()

    now = int(time.time())
    exp = now + 300
    op_id = "op_hybrid_policy_1"
    digest = pol.intent_digest(ins, op_id, "sol_transfer", "solana-mainnet")
    msg = pol.approval_payload(digest, op_id, exp, ins.fingerprint)

    ed_sig1 = base64.b64encode(ed1.sign(msg)).decode("ascii")
    ed_sig2 = base64.b64encode(ed2.sign(msg)).decode("ascii")
    pq_sig1 = pq.sign_native_mldsa65(pq_sk1, msg)
    pq_sig2 = pq.sign_native_mldsa65(pq_sk2, msg)

    def _meta(approvals):
        return pol.SignRequestMeta(
            operation_id=op_id,
            operation_type="sol_transfer",
            approvals=tuple(approvals),
            network="solana-mainnet",
            source=str(src.pubkey()),
            programs=(pol.SYSTEM_PROGRAM,),
            destinations=(str(dst.pubkey()),),
            mints=(),
            amounts={"SOL": 25_000},
            fingerprint=ins.fingerprint,
            expires_at=exp,
        )

    # Ed25519-only approvals must be denied under hybrid policy
    dec_no_pq = pol.evaluate(
        ins,
        _meta([
            {"operator_pubkey": pub1, "expires_at": exp, "signature": ed_sig1},
            {"operator_pubkey": pub2, "expires_at": exp, "signature": ed_sig2},
        ]),
        cfg,
        now=now,
    )
    assert dec_no_pq.allow is False and "multisig_insufficient" in dec_no_pq.reasons

    # Bad PQ sig on one operator -> denied
    bad_pq_sig2 = ("0" if pq_sig2[0] != "0" else "1") + pq_sig2[1:]
    dec_bad_pq = pol.evaluate(
        ins,
        _meta([
            {"operator_pubkey": pub1, "expires_at": exp, "signature": ed_sig1, "pq_signature": pq_sig1},
            {"operator_pubkey": pub2, "expires_at": exp, "signature": ed_sig2, "pq_signature": bad_pq_sig2},
        ]),
        cfg,
        now=now,
    )
    assert dec_bad_pq.allow is False and "multisig_insufficient" in dec_bad_pq.reasons

    # Valid hybrid dual signatures from both operators -> ALLOW
    dec_ok = pol.evaluate(
        ins,
        _meta([
            {"operator_pubkey": pub1, "expires_at": exp, "signature": ed_sig1, "pq_signature": pq_sig1},
            {"operator_pubkey": pub2, "expires_at": exp, "signature": ed_sig2, "pq_signature": pq_sig2},
        ]),
        cfg,
        now=now,
    )
    assert dec_ok.allow is True and dec_ok.reasons == ()


def test_offline_multisig_hybrid_export_sign_import_and_verify(isolated_db):
    ed1, ed2 = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    pub1, pub2 = _ed_pub_b64(ed1), _ed_pub_b64(ed2)
    pq_pk1, pq_sk1 = pq.generate_native_mldsa65_keypair()
    pq_pk2, pq_sk2 = pq.generate_native_mldsa65_keypair()

    src, dst = Keypair(), Keypair()
    tx_bytes = _unsigned_sol_tx(src, dst, 42_000)
    op_id = "op_offline_hybrid_1"
    network = "solana-mainnet"

    signing.ensure_schema()
    dec = approve_tool.decode_transaction(tx_bytes)
    canon = approve_tool.intent_from_transaction(dec, op_id, "sol_transfer", network)
    digest = approve_tool.intent_digest(canon)
    with database.get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO signer_approval_requests "
            "(operation_id, intent_digest, intent_json, created_at, status, tx_b64, message_fingerprint) "
            "VALUES (?, ?, ?, ?, 'PENDING', ?, ?)",
            (op_id, digest, json.dumps(canon), time.time(), base64.b64encode(tx_bytes).decode(), dec["message_fingerprint"]),
        )
        conn.commit()

    cfg = pol.SignerPolicyConfig(
        signer_pubkey=str(src.pubkey()),
        signing_enabled=True,
        network=network,
        allowed_programs=frozenset({pol.SYSTEM_PROGRAM}),
        allowed_instruction_kinds=frozenset({"system.transfer"}),
        allowed_recipients=frozenset({str(dst.pubkey())}),
        allowed_source_accounts=frozenset({str(src.pubkey())}),
        allowed_operation_types=frozenset({"sol_transfer"}),
        max_amount_per_tx={"SOL": 1_000_000},
        max_amount_per_window={"SOL": 5_000_000},
        window_seconds=3600,
        approval_threshold=2,
        operator_pubkeys_b64=frozenset({pub1, pub2}),
        approval_max_ttl_seconds=600,
        require_pq_approvals=True,
        operator_pq_pubkeys_hex={pub1: pq_pk1, pub2: pq_pk2},
    )

    intent_pkg = offline_ms.export_intent(op_id, network)

    # Missing pq_secret_key_hex refuses import under hybrid policy
    pkg_no_pq = offline_ms.sign_offline(intent_pkg, ed1, ttl=300, expected_network=network)
    with pytest.raises(approve_tool.IntentMismatch, match="ML-DSA-65"):
        offline_ms.import_approval(pkg_no_pq, policy_cfg=cfg)

    pkg1 = offline_ms.sign_offline(intent_pkg, ed1, ttl=300, expected_network=network, pq_secret_key_hex=pq_sk1)
    pkg2 = offline_ms.sign_offline(intent_pkg, ed2, ttl=300, expected_network=network, pq_secret_key_hex=pq_sk2)
    res1 = offline_ms.import_approval(pkg1, policy_cfg=cfg)
    res2 = offline_ms.import_approval(pkg2, policy_cfg=cfg)
    assert res1["pq_verified"] is True and res2["pq_verified"] is True

    approved_bytes, approvals, _ = signing.load_approved_message(op_id, digest)
    assert approved_bytes == tx_bytes
    assert len(approvals) == 2 and all("pq_signature" in a for a in approvals)

    ins = pol.inspect_transaction(approved_bytes)
    ok, why = pol.verify_approvals(
        ins,
        pol.SignRequestMeta(operation_id=op_id, operation_type="sol_transfer", approvals=tuple(approvals), network=network),
        cfg,
        now=time.time(),
    )
    assert ok is True and why == "multisig_ok"

