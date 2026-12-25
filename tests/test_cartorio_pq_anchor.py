"""Tests for Hash-Based Cartório Merkle Checkpoints & WOTS+ + ML-DSA-65 Dual Anchor."""
from __future__ import annotations

from security import cartorio_pq_anchor as cpa
from security import pq_passport as pq


def test_wots_plus_sha3_256_sign_verify_and_tamper_rejection():
    kp = cpa.wots_keygen()
    msg = b"CONWAY-CARTORIO-WOTS-CHECKPOINT-1"
    sig = cpa.wots_sign(kp["sk_seed_hex"], kp["pub_seed_hex"], msg)
    assert len(bytes.fromhex(sig)) == 67 * 32
    assert cpa.wots_verify(kp["pk_root_hex"], kp["pub_seed_hex"], msg, sig) is True
    assert cpa.wots_verify(kp["pk_root_hex"], kp["pub_seed_hex"], b"FORGED-MESSAGE", sig) is False

    bad_sig = ("0" if sig[0] != "0" else "1") + sig[1:]
    assert cpa.wots_verify(kp["pk_root_hex"], kp["pub_seed_hex"], msg, bad_sig) is False


def test_cartorio_merkle_checkpoint_inclusion_proof_and_dual_anchor():
    entries = [
        {"id": "aac_pass_1", "hash": "11" * 32, "status": "ACTIVE"},
        {"id": "aac_pass_2", "hash": "22" * 32, "status": "ACTIVE"},
        {"id": "aac_pass_3", "hash": "33" * 32, "status": "REVOKED"},
    ]
    chk = cpa.build_cartorio_merkle_checkpoint(entries)
    assert chk["hash_assumptions_only"] is True
    assert chk["leaf_count"] == 3
    root = chk["merkle_root_sha3_256"]
    assert len(root) == 64

    for idx, entry in enumerate(entries):
        leaf = cpa.cartorio_leaf_hash(entry)
        proof = cpa.build_merkle_inclusion_proof(entries, idx)
        assert cpa.verify_merkle_inclusion_proof(leaf, proof, root) is True
        tampered_leaf = ("0" if leaf[0] != "0" else "1") + leaf[1:]
        assert cpa.verify_merkle_inclusion_proof(tampered_leaf, proof, root) is False

    wots_kp = cpa.wots_keygen()
    ml_pk, ml_sk = pq.generate_native_mldsa65_keypair()
    anchor = cpa.sign_dual_cartorio_anchor(
        root,
        wots_key=wots_kp,
        mldsa65_pk_hex=ml_pk,
        mldsa65_sk_hex=ml_sk,
    )
    assert cpa.verify_dual_cartorio_anchor(anchor) == (True, "ok")

    # Tampering WOTS+ half fails even if ML-DSA-65 is intact
    bad_wots_anchor = dict(anchor, wots_sig_hex=("0" if anchor["wots_sig_hex"][0] != "0" else "1") + anchor["wots_sig_hex"][1:])
    assert cpa.verify_dual_cartorio_anchor(bad_wots_anchor) == (False, "invalid_wots_signature")

    # Tampering ML-DSA-65 half fails even if WOTS+ is intact
    bad_ml_anchor = dict(anchor, mldsa65_sig_hex=("0" if anchor["mldsa65_sig_hex"][0] != "0" else "1") + anchor["mldsa65_sig_hex"][1:])
    assert cpa.verify_dual_cartorio_anchor(bad_ml_anchor) == (False, "invalid_mldsa65_signature")

    # Classical envelope key rejected (PQ Turnstile invariant)
    env_pk, _ = pq.generate_mldsa65_keypair(b"anchor_envelope_key_rejected_32b")
    bad_pk_anchor = dict(anchor, mldsa65_pk_hex=env_pk)
    ok_env, reason_env = cpa.verify_dual_cartorio_anchor(bad_pk_anchor)
    assert ok_env is False and "invalid_mldsa65_pk" in reason_env


def test_cartorio_signed_checkpoint_db_and_cli_fail_closed(tmp_path, capsys):
    import json
    import sqlite3
    import scripts.cartorio_checkpoint as cc

    db_file = tmp_path / "cartorio.db"
    notary_file = tmp_path / "notary.json"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        """
        CREATE TABLE sovereign_agent_passports (
            id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, solana_pubkey TEXT NOT NULL,
            card_id TEXT, card_masked_pan TEXT, pq_algorithm TEXT NOT NULL,
            pq_public_key_hex TEXT NOT NULL, attractor_params TEXT NOT NULL,
            poincare_coords TEXT NOT NULL, mrz_line1 TEXT NOT NULL, mrz_line2 TEXT NOT NULL,
            cartorio_seal TEXT NOT NULL, status TEXT DEFAULT 'ACTIVE',
            created_at REAL NOT NULL, expires_at REAL NOT NULL
        )
        """
    )
    seal = "ab" * 32
    conn.execute(
        "INSERT INTO sovereign_agent_passports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("aac_p1", "Conway-01", "6xdrhY", "crd_1", "", "FIPS-204", "00" * 1952, "{}", "{}", "m1", "m2", seal, "ACTIVE", 1700000000.0, 0.0),
    )
    conn.commit()
    conn.close()

    # Unsigned verify returns verified=False (exit 2)
    assert cc.main(["verify", "--db-path", str(db_file)]) == 2
    assert json.loads(capsys.readouterr().out)["verified"] is False

    # Init notary without leaking secret key to stdout
    assert cc.main(["init-notary", "--notary-file", str(notary_file)]) == 0
    out_init = capsys.readouterr().out
    notary = json.loads(notary_file.read_text(encoding="utf-8"))
    assert notary["mldsa65_sk_hex"] not in out_init

    # Sign + verify passes cleanly
    assert cc.main(["sign-ledger", "--db-path", str(db_file), "--notary-file", str(notary_file)]) == 0
    signed_res = json.loads(capsys.readouterr().out)
    assert signed_res["status"] == "signed"
    assert cc.main(["verify", "--db-path", str(db_file)]) == 0
    assert json.loads(capsys.readouterr().out)["verified"] is True

    # Tampering persisted WOTS signature in DB fails closed (verified=False)
    conn = sqlite3.connect(str(db_file))
    row = conn.execute("SELECT merkle_root_sha3_256, anchor_json FROM cartorio_pq_checkpoints").fetchone()
    tampered = json.loads(row[1])
    tampered["wots_sig_hex"] = ("0" if tampered["wots_sig_hex"][0] != "0" else "1") + tampered["wots_sig_hex"][1:]
    conn.execute("UPDATE cartorio_pq_checkpoints SET anchor_json=? WHERE merkle_root_sha3_256=?", (json.dumps(tampered), row[0]))
    conn.commit()
    conn.close()
    assert cc.main(["verify", "--db-path", str(db_file)]) == 2


def test_auto_refresh_checkpoint_generates_fresh_single_use_wots(tmp_path, monkeypatch):
    import sqlite3
    import scripts.cartorio_checkpoint as cc

    sec_dir = tmp_path / "sec"
    monkeypatch.setenv("CONWAY_SECRETS_DIR", str(sec_dir))
    notary_file = sec_dir / "cartorio_notary_mldsa65.json"

    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE sovereign_agent_passports (
            id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, solana_pubkey TEXT NOT NULL,
            card_id TEXT, card_masked_pan TEXT, pq_algorithm TEXT NOT NULL,
            pq_public_key_hex TEXT NOT NULL, attractor_params TEXT NOT NULL,
            poincare_coords TEXT NOT NULL, mrz_line1 TEXT NOT NULL, mrz_line2 TEXT NOT NULL,
            cartorio_seal TEXT NOT NULL, status TEXT DEFAULT 'ACTIVE',
            created_at REAL NOT NULL, expires_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO sovereign_agent_passports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("aac_p1", "Agent-1", "pk1", "", "", "FIPS-204", "00" * 1952, "{}", "{}", "m1", "m2", "aa" * 32, "ACTIVE", 1700000001.0, 0.0),
    )

    # Without notary key -> no-op returning None
    assert cpa.refresh_cartorio_checkpoint_if_configured(conn) is None

    assert cc.main(["init-notary", "--notary-file", str(notary_file)]) == 0
    b1 = cpa.refresh_cartorio_checkpoint_if_configured(conn)
    assert b1 is not None
    wots1 = b1["dual_anchor"]["wots_pk_root_hex"]

    # Insert a 2nd passport -> live root changes and must invalidate old checkpoint lookup until refreshed
    conn.execute(
        "INSERT INTO sovereign_agent_passports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("aac_p2", "Agent-2", "pk2", "", "", "FIPS-204", "00" * 1952, "{}", "{}", "m1", "m2", "bb" * 32, "ACTIVE", 1700000002.0, 0.0),
    )
    entries2 = cpa.extract_cartorio_ledger_entries(conn)
    root2 = cpa.build_cartorio_merkle_checkpoint(entries2)["merkle_root_sha3_256"]
    assert cpa.load_verified_signed_checkpoint(conn, root2) is None

    # Auto-refresh signs the new Merkle root using a brand-new single-use WOTS+ public root
    b2 = cpa.refresh_cartorio_checkpoint_if_configured(conn)
    assert b2 is not None
    assert b2["dual_anchor"]["wots_pk_root_hex"] != wots1
    loaded = cpa.load_verified_signed_checkpoint(conn, root2)
    assert loaded is not None and loaded["leaf_count"] == 2
    conn.close()



