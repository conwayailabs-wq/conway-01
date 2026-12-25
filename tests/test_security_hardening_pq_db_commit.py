"""Regression tests for Priority 1 (Rust FIPS 204/203), Priority 2 (SQLite AES-GCM + ML-KEM DEK wrap),
and Priority 3 (GPS Auction SHA3-256 Commit-Reveal & Public Gateway allowlist).
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import sqlite3
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography.exceptions import InvalidTag
from fastapi.testclient import TestClient

from api.routes_city import compute_gps_bid_commitment
from main import app
import payment_service.work_orders as work_orders
import scripts.public_gateway as public_gateway
import security.db_crypto as db_crypto
import security.pq_passport as pq_passport

_VERIFIER_PATH = Path(__file__).resolve().parents[1] / "tools" / "verify_passport_offline.py"
_SPEC = importlib.util.spec_from_file_location("verify_passport_offline", _VERIFIER_PATH)
assert _SPEC and _SPEC.loader
offline_verifier = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(offline_verifier)


def test_priority1_native_fips204_mldsa65_and_fips203_mlkem768():
    assert pq_passport.has_native_fips204() is True

    # Real NIST FIPS 204 ML-DSA-65 keygen, sign, verify, and 1-bit tamper fail-closed
    pk_hex, sk_hex = pq_passport.generate_native_mldsa65_keypair()
    assert len(bytes.fromhex(pk_hex)) == 1952
    assert len(bytes.fromhex(sk_hex)) == 4032

    msg = b"CONWAY-01-NATIVE-FIPS204-TEST"
    sig_hex = pq_passport.sign_native_mldsa65(sk_hex, msg)
    assert len(bytes.fromhex(sig_hex)) == 3309
    assert pq_passport.verify_native_mldsa65(pk_hex, msg, sig_hex) is True
    assert pq_passport.verify_mldsa65(pk_hex, msg, sig_hex) is True

    # Flip 1 hex char in signature -> must reject
    flipped = ("0" if sig_hex[10] != "0" else "1")
    tampered_sig = sig_hex[:10] + flipped + sig_hex[11:]
    assert pq_passport.verify_native_mldsa65(pk_hex, msg, tampered_sig) is False
    assert pq_passport.verify_mldsa65(pk_hex, msg, tampered_sig) is False
    assert pq_passport.verify_native_mldsa65(pk_hex, msg + b"!", sig_hex) is False

    # Genesis envelope backward compatibility preserved
    env_pk, env_sk = pq_passport.generate_mldsa65_keypair(b"genesis_compat_seed_32bytes_1234")
    env_sig = pq_passport.sign_mldsa65(env_sk, msg)
    assert pq_passport.verify_mldsa65(env_pk, msg, env_sig) is True

    # Offline verifier supports real native FIPS 204 snapshots cleanly
    snap_base = {
        "schema": "CONWAY-PASSPORT-SNAPSHOT-V1",
        "passport_id": "aac_pass_native_test",
        "agent_id": "conway-native-pq",
        "solana_pubkey": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
        "pq_algorithm": pq_passport.NATIVE_LATTICE_ALGORITHM,
        "pq_public_key_hex": pk_hex,
        "onchain_asset_address": "ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK",
        "collection_address": "BnXXmL9FemLaD1kZWkQTq9EeAPzx2pMqJhfzQzVS871a",
        "status": "ACTIVE",
        "canonical_binding_version": offline_verifier.CANONICAL_BINDING_VERSION,
        "cartorio_seal": pq_passport.compute_cartorio_seal(
            "aac_pass_native_test",
            "conway-native-pq",
            "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
            pk_hex,
        ),
    }
    snap_base["canonical_binding_sha3_256"] = offline_verifier._compute_canonical_binding(snap_base)
    snap_base["content_sha3_256"] = hashlib.sha3_256(
        json.dumps(snap_base, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()

    res_ok = offline_verifier.verify_snapshot_offline(snap_base, message=msg, signature_hex=sig_hex)
    assert res_ok["verified_offline"] is True
    assert res_ok["checks"]["public_key_format"] == "FIPS204_MLDSA65_NATIVE"
    assert res_ok["checks"]["signature_verified"] is True

    res_bad = offline_verifier.verify_snapshot_offline(snap_base, message=msg, signature_hex=tampered_sig)
    assert res_bad["verified_offline"] is False

    # Real NIST FIPS 203 ML-KEM-768 encapsulation & decapsulation
    ek_hex, dk_hex = pq_passport.generate_mlkem768_keypair()
    assert len(bytes.fromhex(ek_hex)) == 1184
    assert len(bytes.fromhex(dk_hex)) == 2400
    ct_hex, ss1_hex = pq_passport.encapsulate_mlkem768(ek_hex)
    assert len(bytes.fromhex(ct_hex)) == 1088
    assert len(bytes.fromhex(ss1_hex)) == 32
    ss2_hex = pq_passport.decapsulate_mlkem768(dk_hex, ct_hex)
    assert ss1_hex == ss2_hex


def test_priority2_db_crypto_aesgcm_mlkem_and_work_orders(tmp_path: Path, monkeypatch):
    dek = os.urandom(32)
    ek_hex, dk_hex = pq_passport.generate_mlkem768_keypair()
    wrapped = db_crypto.seal_dek_with_mlkem768(dek, ek_hex)
    assert db_crypto.open_dek_with_mlkem768(wrapped, dk_hex) == dek

    # Fail-closed when required but unconfigured
    monkeypatch.delenv("CONWAY_DB_ENCRYPTION_KEY_B64", raising=False)
    monkeypatch.setenv("CONWAY_SECRETS_DIR", str(tmp_path / "empty_secrets"))
    monkeypatch.setenv("CONWAY_REQUIRE_DB_ENCRYPTION", "true")
    with pytest.raises(RuntimeError):
        db_crypto.load_db_master_key()

    monkeypatch.setenv("CONWAY_REQUIRE_DB_ENCRYPTION", "false")
    key_b64 = base64.urlsafe_b64encode(dek).decode("ascii")
    monkeypatch.setenv("CONWAY_DB_ENCRYPTION_KEY_B64", key_b64)

    ct = db_crypto.encrypt_field("secret client prompt", aad="work_orders:request:wo_1")
    assert ct.startswith(db_crypto.PREFIX)
    assert "secret client prompt" not in ct
    assert db_crypto.decrypt_field(ct, aad="work_orders:request:wo_1") == "secret client prompt"
    with pytest.raises(InvalidTag):
        db_crypto.decrypt_field(ct, aad="work_orders:request:wo_2")

    # End-to-end work_orders DB encryption at rest (raw SQLite holds ciphertext; getters decrypt cleanly)
    db_file = tmp_path / "wo_enc.db"
    import database as _db

    def _get_test_db():
        c = sqlite3.connect(str(db_file))
        c.row_factory = sqlite3.Row
        return c

    with _get_test_db() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS invoices (invoice_id TEXT PRIMARY KEY, task_id TEXT, amount REAL, currency TEXT, customer_id TEXT, idempotency_key TEXT UNIQUE, status TEXT, created_at REAL, payment_network TEXT, payment_asset TEXT, expected_amount_base_units INTEGER, expected_mint TEXT, payment_signature TEXT)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS audit_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, log_type TEXT, level TEXT, message TEXT, details TEXT, timestamp REAL, previous_hash TEXT, current_hash TEXT)"
        )
        c.commit()

    monkeypatch.setattr(work_orders, "get_db", _get_test_db)
    monkeypatch.setattr(work_orders, "log_audit", lambda *a, **k: None)
    monkeypatch.setattr(_db, "get_db", _get_test_db)
    with patch("economic_core.billing.BillingEngine.create_invoice", return_value={"invoice_id": "inv_test_1"}):
        created = work_orders.create_paid_work_order(
            request="CONFIDENTIAL_SOLANA_AUDIT_TARGET",
            price_usd=0.25,
            payment_signature="sig_" + "a" * 60,
            order_key_hash="k_" + "b" * 30,
        )
        oid = created["id"]
        assert created["request"] == "CONFIDENTIAL_SOLANA_AUDIT_TARGET"

        # Verify raw SQLite storage is encrypted ciphertext (plaintext hidden at rest)
        with _get_test_db() as c:
            raw_row = c.execute("SELECT request FROM work_orders WHERE id = ?", (oid,)).fetchone()
            assert str(raw_row["request"]).startswith(db_crypto.PREFIX)
            assert "CONFIDENTIAL_SOLANA_AUDIT_TARGET" not in str(raw_row["request"])

        # Idempotent duplicate order validation succeeds transparently
        dup = work_orders.create_paid_work_order(
            request="CONFIDENTIAL_SOLANA_AUDIT_TARGET",
            price_usd=0.25,
            payment_signature="sig_" + "a" * 60,
            order_key_hash="k_" + "b" * 30,
        )
        assert dup["id"] == oid

        # Deliver encrypted result while attestation stays bound to plaintext digest
        claimed = work_orders.claim_next_order()
        assert claimed is not None and claimed["request"] == "CONFIDENTIAL_SOLANA_AUDIT_TARGET"
        delivered = work_orders.deliver_work_result(oid, "CONFIDENTIAL_REPORT_OUTPUT_JSON")
        assert delivered["delivery_attestation"]["result_sha256"] == hashlib.sha256(
            b"CONFIDENTIAL_REPORT_OUTPUT_JSON"
        ).hexdigest()

        with _get_test_db() as c:
            raw_res = c.execute("SELECT result FROM work_orders WHERE id = ?", (oid,)).fetchone()
            assert str(raw_res["result"]).startswith(db_crypto.PREFIX)
            assert "CONFIDENTIAL_REPORT_OUTPUT_JSON" not in str(raw_res["result"])

        fetched = work_orders.get_order(oid)
        assert fetched is not None
        assert fetched["request"] == "CONFIDENTIAL_SOLANA_AUDIT_TARGET"
        assert fetched["result"] == "CONFIDENTIAL_REPORT_OUTPUT_JSON"


def test_priority3_gps_auction_commit_reveal_and_gateway_allowlist(tmp_path: Path, monkeypatch, bypass_passport_auth):
    with patch.object(public_gateway, "PAID_ROUTES_ENABLED", False):
        assert not public_gateway._allowed("POST", "/api/city/gps-auctions/commit-bid")
        assert not public_gateway._allowed("POST", "/api/city/gps-auctions/reveal-bid")

    with patch.object(public_gateway, "PAID_ROUTES_ENABLED", True):
        assert public_gateway._allowed("POST", "/api/city/gps-auctions/commit-bid")
        assert public_gateway._allowed("POST", "/api/city/gps-auctions/reveal-bid")

    db_file = tmp_path / "city_commit.db"
    import api.routes_city as routes_city

    def _get_city_db():
        c = sqlite3.connect(str(db_file))
        c.row_factory = sqlite3.Row
        return c

    monkeypatch.setattr(routes_city, "get_db", _get_city_db)
    tg_calls = []
    monkeypatch.setattr(
        "skills.community.telegram_bot.notify_new_gps_auction",
        lambda payload: tg_calls.append(payload) or True,
    )

    seller_wallet = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
    bidder_wallet = "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"
    with _get_city_db() as c:
        routes_city._ensure_city_plots_schema(c)
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                solana_pubkey TEXT NOT NULL,
                card_id TEXT NOT NULL DEFAULT '',
                card_masked_pan TEXT NOT NULL DEFAULT '',
                pq_algorithm TEXT NOT NULL DEFAULT 'ED25519-SHAKE256-FIPS204-ENVELOPE',
                pq_public_key_hex TEXT NOT NULL DEFAULT '',
                attractor_params TEXT NOT NULL DEFAULT '{}',
                poincare_coords TEXT NOT NULL DEFAULT '{}',
                mrz_line1 TEXT NOT NULL DEFAULT '',
                mrz_line2 TEXT NOT NULL DEFAULT '',
                cartorio_seal TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                created_at REAL NOT NULL DEFAULT 0.0,
                expires_at REAL NOT NULL DEFAULT 0.0
            )
            """
        )
        now = time.time()
        c.execute(
            "INSERT INTO sovereign_agent_passports (id, agent_id, solana_pubkey, status, created_at, expires_at) VALUES (?, ?, ?, 'ACTIVE', ?, ?)",
            ("pass_seller_1", "seller_1", seller_wallet, now, now + 86400),
        )
        c.execute(
            "INSERT INTO sovereign_agent_passports (id, agent_id, solana_pubkey, status, created_at, expires_at) VALUES (?, ?, ?, 'ACTIVE', ?, ?)",
            ("pass_bidder_1", "bidder_1", bidder_wallet, now, now + 86400),
        )
        c.commit()

    client = TestClient(app)
    auc_resp = client.post(
        "/api/city/gps-auctions/create",
        json={
            "seller_passport_id": "pass_seller_1",
            "seller_wallet": seller_wallet,
            "seller_contact": "@seller_test",
            "title": "Parcela Commit-Reveal",
            "property_type": "TERRENO",
            "latitude": -23.5505,
            "longitude": -46.6333,
            "registry_number": "REG-998811",
            "area_m2": 500.0,
            "reserve_price_usd": 1000.0,
        },
    )
    assert auc_resp.status_code == 200, auc_resp.text
    auction_id = auc_resp.json()["auction_id"]

    salt = "my_secret_32char_salt_9876543210!"
    commitment = compute_gps_bid_commitment(auction_id, "pass_bidder_1", 1250.0, salt)

    cmt_resp = client.post(
        "/api/city/gps-auctions/commit-bid",
        json={
            "auction_id": auction_id,
            "bidder_passport_id": "pass_bidder_1",
            "bidder_wallet": bidder_wallet,
            "commitment_sha3_256": commitment,
        },
    )
    assert cmt_resp.status_code == 200, cmt_resp.text
    commit_id = cmt_resp.json()["commit_id"]

    # Hidden until reveal: auction highest_bid_usd remains 0.0
    auc_mid = client.get(f"/api/city/gps-auctions/{auction_id}").json()
    assert float(auc_mid.get("highest_bid_usd") or auc_mid.get("auction", {}).get("highest_bid_usd") or 0.0) == 0.0

    # Tampered bid amount on reveal MUST fail closed (403)
    bad_reveal = client.post(
        "/api/city/gps-auctions/reveal-bid",
        json={
            "commit_id": commit_id,
            "auction_id": auction_id,
            "bidder_passport_id": "pass_bidder_1",
            "bidder_wallet": bidder_wallet,
            "bidder_contact": "@bidder_test",
            "bid_usd": 1200.0,
            "salt": salt,
        },
    )
    assert bad_reveal.status_code == 403

    # Valid reveal updates winning bid atomically
    ok_reveal = client.post(
        "/api/city/gps-auctions/reveal-bid",
        json={
            "commit_id": commit_id,
            "auction_id": auction_id,
            "bidder_passport_id": "pass_bidder_1",
            "bidder_wallet": bidder_wallet,
            "bidder_contact": "@bidder_test",
            "bid_usd": 1250.0,
            "salt": salt,
        },
    )
    assert ok_reveal.status_code == 200, ok_reveal.text
    body = ok_reveal.json()
    assert body["status"] == "BID_ACCEPTED"
    assert body["highest_bid_usd"] == 1250.0
    assert body["commit_verified"] is True

    # Replay same commit_id -> 409
    replay = client.post(
        "/api/city/gps-auctions/reveal-bid",
        json={
            "commit_id": commit_id,
            "auction_id": auction_id,
            "bidder_passport_id": "pass_bidder_1",
            "bidder_wallet": bidder_wallet,
            "bidder_contact": "@bidder_test",
            "bid_usd": 1250.0,
            "salt": salt,
        },
    )
    assert replay.status_code == 409
    assert len(tg_calls) == 1

    # Telegram bot helper queries real tables cleanly and suppresses live send under pytest
    import skills.community.telegram_bot as tg_bot
    monkeypatch.setattr("database.get_db", _get_city_db)
    active = tg_bot._active_gps_auctions()
    assert len(active) == 1 and active[0]["auction_id"] == auction_id
    c_info = tg_bot._constituent_info("pass_bidder_1")
    assert c_info.get("passport_id") == "pass_bidder_1"
    assert tg_bot.broadcast("test suppression") is False


def test_btc_monero_inspired_pq_turnstile_p2mr_shrincs_and_hybrid_dek(tmp_path: Path):
    # 1. BIP-360 (P2MR) Merkle commitment & SHRINCS-style hash-only commit-reveal
    root_a = pq_passport.compute_p2mr_merkle_commitment(["pass_1", "agent_1", "sol_pk_hash"])
    root_b = pq_passport.compute_p2mr_merkle_commitment(["pass_1", "agent_1", "sol_pk_hash"])
    root_c = pq_passport.compute_p2mr_merkle_commitment(["pass_1", "agent_2", "sol_pk_hash"])
    assert len(root_a) == 64 and root_a == root_b and root_a != root_c

    ctx = b"CONWAY-SHRINCS-TEST-EPOCH-1"
    commit_hex, reveal_hex = pq_passport.generate_hash_fallback_commitment(os.urandom(32), ctx)
    assert pq_passport.verify_hash_fallback_reveal(commit_hex, reveal_hex, ctx) is True
    assert pq_passport.verify_hash_fallback_reveal(commit_hex, reveal_hex, b"WRONG-EPOCH") is False
    bad_rev = ("0" if reveal_hex[0] != "0" else "1") + reveal_hex[1:]
    assert pq_passport.verify_hash_fallback_reveal(commit_hex, bad_rev, ctx) is False

    # 2. Monero Post-Quantum Turnstile: native FIPS-204 passport rejects Ed25519 envelope downgrade
    db_file = str(tmp_path / "pq_turnstile.db")
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        CREATE TABLE sovereign_agent_passports (
            id TEXT PRIMARY KEY, agent_id TEXT, solana_pubkey TEXT,
            pq_algorithm TEXT, pq_public_key_hex TEXT, cartorio_seal TEXT,
            status TEXT, created_at REAL, expires_at REAL
        )
        """
    )
    nat_pk, nat_sk = pq_passport.generate_native_mldsa65_keypair()
    nat_seal = pq_passport.compute_cartorio_seal("p_native", "agent_nat", "sol1", nat_pk)
    conn.execute(
        "INSERT INTO sovereign_agent_passports VALUES (?,?,?,?,?,?,?,?,?)",
        ("p_native", "agent_nat", "sol1", pq_passport.TURNSTILE_NATIVE_ALGORITHM, nat_pk, nat_seal, "ACTIVE", 1.0, 0.0),
    )
    # Downgrade attack attempt: Turnstile policy set, key swapped to classical envelope
    env_pk, env_sk = pq_passport.generate_mldsa65_keypair(b"turnstile_downgrade_seed_32bytes")
    env_seal = pq_passport.compute_cartorio_seal("p_downgrade", "agent_down", "sol1", env_pk)
    conn.execute(
        "INSERT INTO sovereign_agent_passports VALUES (?,?,?,?,?,?,?,?,?)",
        ("p_downgrade", "agent_down", "sol1", pq_passport.TURNSTILE_NATIVE_ALGORITHM, env_pk, env_seal, "ACTIVE", 1.0, 0.0),
    )
    leg_seal = pq_passport.compute_cartorio_seal("p_downgrade_legacy", "agent_leg", "sol1", env_pk)
    conn.execute(
        "INSERT INTO sovereign_agent_passports VALUES (?,?,?,?,?,?,?,?,?)",
        ("p_downgrade_legacy", "agent_leg", "sol1", pq_passport.NATIVE_LATTICE_ALGORITHM, env_pk, leg_seal, "ACTIVE", 1.0, 0.0),
    )
    conn.commit()
    conn.close()

    msg = b"CONWAY-TURNSTILE-AUTH-CHALLENGE"
    nat_sig = pq_passport.sign_native_mldsa65(nat_sk, msg)
    assert pq_passport.verify_passport_status_and_signature(
        "p_native", message=msg, pq_signature_hex=nat_sig, db_path=db_file, require_signature=True
    ) == (True, "ok")
    assert pq_passport.verify_passport_status_and_signature(
        "p_downgrade", message=msg, pq_signature_hex=pq_passport.sign_mldsa65(env_sk, msg), db_path=db_file, require_signature=True
    ) == (False, "pq_turnstile_downgrade_blocked")
    # Also enforce Turnstile when caller sets require_native_pq=True even on legacy algorithm labels
    assert pq_passport.verify_passport_status_and_signature(
        "p_downgrade_legacy", message=msg, pq_signature_hex=pq_passport.sign_mldsa65(env_sk, msg), db_path=db_file, require_signature=True, require_native_pq=True
    ) == (False, "pq_turnstile_downgrade_blocked")

    # 3. Hybrid X25519 + FIPS-203 ML-KEM-768 DEK wrapping (Monero X448+MIKE principle)
    dek = os.urandom(32)
    (ek1, dk1), (xpk1, xsk1) = db_crypto.generate_hybrid_kem_keypair()
    (_, dk2), (_, xsk2) = db_crypto.generate_hybrid_kem_keypair()
    hybrid_env = db_crypto.seal_dek_hybrid(dek, ek1, xpk1)
    assert db_crypto.open_dek_hybrid(hybrid_env, dk1, xsk1) == dek
    with pytest.raises((InvalidTag, ValueError, Exception)):
        db_crypto.open_dek_hybrid(hybrid_env, dk1, xsk2)
    with pytest.raises((InvalidTag, ValueError, Exception)):
        db_crypto.open_dek_hybrid(hybrid_env, dk2, xsk1)

    # 4. quantum_audit catalog reflects 2026 BTC/Monero/Solana PQ standards
    from api.routes_x402 import WORK_SERVICES_BY_ID
    qa = WORK_SERVICES_BY_ID["quantum_audit"]
    assert "BIP 360" in qa["description"]
    assert "SHRINCS" in qa["description"]
    assert "PQ Turnstile" in qa["description"]

