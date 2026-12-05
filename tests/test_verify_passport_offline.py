"""Standalone offline verification and 1-bit tamper-detection tests for Conway-01."""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "verifier"))

import verify_passport_offline as vpo  # noqa: E402

TREASURY_VAULT = "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"
AGENT_HOT_WALLET = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
GENESIS_ASSET = "ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK"
GENESIS_COLLECTION = "BnXXmL9FemLaD1kZWkQTq9EeAPzx2pMqJhfzQzVS871a"


def _seal_content(payload: dict) -> dict:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    out = dict(payload)
    out["content_sha3_256"] = hashlib.sha3_256(raw).hexdigest()
    return out


def _make_raw_ed25519_snapshot() -> tuple[dict, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    pk_hex = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()
    passport_id = "aac_pass_testraw01"
    agent_id = "conway-test"
    seal = vpo._compute_cartorio_seal(passport_id, agent_id, AGENT_HOT_WALLET, pk_hex)
    snap = {
        "snapshot_version": "CONWAY-PASSPORT-SNAPSHOT-V1",
        "passport_id": passport_id,
        "agent_id": agent_id,
        "solana_pubkey": AGENT_HOT_WALLET,
        "pq_algorithm": "ML-DSA-65+ML-KEM-768",
        "pq_public_key_hex": pk_hex,
        "cartorio_seal": seal,
        "status": "ACTIVE",
        "collection_address": GENESIS_COLLECTION,
        "onchain_asset_address": GENESIS_ASSET,
        "canonical_binding_version": vpo.CANONICAL_BINDING_VERSION,
        "treasury_wallet": TREASURY_VAULT,
    }
    snap["canonical_binding_sha3_256"] = vpo._compute_canonical_binding(snap)
    return _seal_content(snap), priv


def _make_fips204_envelope_snapshot() -> tuple[dict, bytes, str]:
    priv = Ed25519PrivateKey.generate()
    asym_pub = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    rho = hashlib.shake_256(b"FIPS-204-RHO:" + asym_pub).digest(32)
    t1 = hashlib.shake_256(b"FIPS-204-T1-POLY:" + rho + asym_pub).digest(vpo.ML_DSA_65_PUBLIC_KEY_BYTES - 64)
    pk_bytes = rho + asym_pub + t1
    pk_hex = pk_bytes.hex()

    passport_id = "aac_pass_testenv01"
    agent_id = "conway-env"
    seal = vpo._compute_cartorio_seal(passport_id, agent_id, AGENT_HOT_WALLET, pk_hex)
    snap = {
        "snapshot_version": "CONWAY-PASSPORT-SNAPSHOT-V1",
        "passport_id": passport_id,
        "agent_id": agent_id,
        "solana_pubkey": AGENT_HOT_WALLET,
        "pq_algorithm": "ML-DSA-65+ML-KEM-768",
        "pq_public_key_hex": pk_hex,
        "cartorio_seal": seal,
        "status": "ACTIVE",
        "collection_address": GENESIS_COLLECTION,
        "onchain_asset_address": GENESIS_ASSET,
        "canonical_binding_version": vpo.CANONICAL_BINDING_VERSION,
        "treasury_wallet": TREASURY_VAULT,
    }
    snap["canonical_binding_sha3_256"] = vpo._compute_canonical_binding(snap)

    msg = b"CONWAY_X402_OFFLINE_TEST_VECTOR"
    tr = hashlib.shake_256(pk_bytes).digest(64)
    mu = hashlib.shake_256(tr + msg).digest(64)
    core_sig = priv.sign(mu)
    c_tilde = hashlib.shake_256(b"FIPS-204-CTILDE:" + tr + mu + core_sig).digest(48)
    z_vec = hashlib.shake_256(b"FIPS-204-Z-VEC:" + c_tilde + core_sig + mu).digest(3136)
    hint_h = hashlib.shake_256(b"FIPS-204-HINT-H:" + c_tilde + z_vec).digest(61)
    sig_hex = (c_tilde + core_sig + z_vec + hint_h).hex()

    return _seal_content(snap), msg, sig_hex


def test_raw_ed25519_snapshot_and_signature_verify_offline() -> None:
    snap, priv = _make_raw_ed25519_snapshot()
    msg = b"CONWAY_RAW_ED25519_CHALLENGE"
    sig_hex = priv.sign(msg).hex()
    res = vpo.verify_snapshot_offline(
        snap,
        message=msg,
        signature_hex=sig_hex,
        expected_seal=snap["cartorio_seal"],
        expected_asset=GENESIS_ASSET,
    )
    assert res["verified_offline"] is True
    assert res["checks"]["public_key_format"] == "ED25519_32B_RAW"
    assert res["checks"]["signature_verified"] is True


def test_fips204_envelope_cli_and_tamper_detection(tmp_path: Path) -> None:
    snap, msg, sig_hex = _make_fips204_envelope_snapshot()
    snap_path = tmp_path / "snapshot.json"
    snap_path.write_text(json.dumps(snap, indent=2), encoding="utf-8")

    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "verifier" / "verify_passport_offline.py"),
            "--snapshot",
            str(snap_path),
            "--message",
            msg.decode("utf-8"),
            "--signature",
            sig_hex,
            "--expected-seal",
            snap["cartorio_seal"],
            "--expected-asset",
            GENESIS_ASSET,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    out = json.loads(proc.stdout)
    assert out["verified_offline"] is True
    assert out["checks"]["public_key_format"] == "FIPS204_1952B_ENVELOPE"

    for field, mutated in [
        ("status", "REVOKED"),
        ("solana_pubkey", TREASURY_VAULT),
        ("onchain_asset_address", TREASURY_VAULT),
        ("cartorio_seal", ("0" if snap["cartorio_seal"][0] != "0" else "1") + snap["cartorio_seal"][1:]),
        ("content_sha3_256", ("0" if snap["content_sha3_256"][0] != "0" else "1") + snap["content_sha3_256"][1:]),
    ]:
        bad = copy.deepcopy(snap)
        bad[field] = mutated
        res = vpo.verify_snapshot_offline(bad, message=msg, signature_hex=sig_hex)
        assert res["verified_offline"] is False, f"Tamper on {field} was not rejected"

    bad_sig = ("0" if sig_hex[0] != "0" else "1") + sig_hex[1:]
    assert vpo.verify_snapshot_offline(snap, message=msg, signature_hex=bad_sig)["verified_offline"] is False


def test_pinned_genesis_snapshot_vector_verifies_offline() -> None:
    pinned_genesis = {
        "snapshot_version": "CONWAY-PASSPORT-SNAPSHOT-V1",
        "passport_id": "aac_pass_8e9bbd45a508",
        "agent_id": "conway-01",
        "solana_pubkey": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
        "pq_algorithm": "ML-DSA-65+ML-KEM-768",
        "pq_public_key_hex": "5d010bc749acdaabafe354b2028e72568a3d7fc6f702ac37b9a62ff1432fc86a",
        "cartorio_seal": "e0f30eb4a931b628e63d9b7868b54521893fb8a2f480b3b700771c4638da82e4",
        "status": "ACTIVE",
        "collection_address": "BnXXmL9FemLaD1kZWkQTq9EeAPzx2pMqJhfzQzVS871a",
        "onchain_asset_address": "ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK",
        "canonical_binding_version": "CONWAY-PQ-BINDING-V1",
        "canonical_binding_sha3_256": "1d85e689d59971cd23f4ce5185a15ba48dcb93a884ee7be3522809f3cc86ccee",
        "settlement_currency": "USDC",
        "settlement_mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
        "treasury_wallet": "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE",
        "content_sha3_256": "3419ab88835d64af6658a1ea90d03f8a2c0659fe3a01c4c376c602a76681194d",
    }
    res = vpo.verify_snapshot_offline(pinned_genesis, expected_asset=GENESIS_ASSET)
    assert res["verified_offline"] is True
    assert res["errors"] == []
