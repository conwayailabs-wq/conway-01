"""Unit, tamper-detection, and live-genesis offline verification tests."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import api.routes_city as routes_city  # noqa: E402
import chain.metaplex_core_registry as mcr  # noqa: E402
import scripts.public_gateway as gw  # noqa: E402
import security.pq_passport as pq  # noqa: E402

_vpo_spec = importlib.util.spec_from_file_location(
    "verify_passport_offline",
    REPO_ROOT / "tools" / "verify_passport_offline.py",
)
assert _vpo_spec is not None and _vpo_spec.loader is not None
vpo = importlib.util.module_from_spec(_vpo_spec)
_vpo_spec.loader.exec_module(vpo)

_TREASURY = "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"
_WALLET = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"


def _make_signed_snapshot() -> tuple[dict, bytes, str]:
    pk_hex, sk_hex = pq.generate_mldsa65_keypair(b"conway_offline_verifier_test_seed_32b!")
    pid = "aac_pass_testoff01"
    aid = "agent_offline_01"
    seal = pq.compute_cartorio_seal(pid, aid, _WALLET, pk_hex)
    row = {
        "id": pid,
        "agent_id": aid,
        "solana_pubkey": _WALLET,
        "pq_algorithm": pq.ML_DSA_65_ALGORITHM,
        "pq_public_key_hex": pk_hex,
        "cartorio_seal": seal,
        "status": "ACTIVE",
        "onchain_asset_address": "11111111111111111111111111111111",
    }
    snap = mcr.build_passport_immutable_snapshot(row, _TREASURY)
    msg = b"CONWAY_X402_OFFLINE_CHALLENGE_01"
    sig_hex = pq.sign_mldsa65(sk_hex, msg)
    return snap, msg, sig_hex


def test_offline_verifier_cli_succeeds_and_rejects_any_1bit_tamper(tmp_path: Path) -> None:
    snap, msg, sig_hex = _make_signed_snapshot()
    snap_path = tmp_path / "snapshot.json"
    snap_path.write_text(json.dumps(snap, indent=2), encoding="utf-8")

    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "verify_passport_offline.py"),
            "--snapshot",
            str(snap_path),
            "--message",
            msg.decode("utf-8"),
            "--signature",
            sig_hex,
            "--expected-seal",
            snap["cartorio_seal"],
            "--expected-asset",
            snap["onchain_asset_address"],
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    out = json.loads(proc.stdout)
    assert out["verified_offline"] is True
    assert out["checks"]["content_sha3_256"] is True
    assert out["checks"]["cartorio_seal"] is True
    assert out["checks"]["canonical_binding_sha3_256"] is True
    assert out["checks"]["public_key_valid"] is True
    assert out["checks"]["public_key_format"] == "FIPS204_1952B_ENVELOPE"
    assert out["checks"]["signature_verified"] is True

    # Any 1-char tamper must fail closed
    tamper_fields = [
        ("cartorio_seal", "f" if snap["cartorio_seal"][0] != "f" else "0"),
        ("canonical_binding_sha3_256", "a" if snap["canonical_binding_sha3_256"][0] != "a" else "0"),
        ("content_sha3_256", "b" if snap["content_sha3_256"][0] != "b" else "0"),
        ("solana_pubkey", _TREASURY),
        ("onchain_asset_address", _TREASURY),
        ("status", "REVOKED"),
    ]
    for field, mutated in tamper_fields:
        bad_snap = copy.deepcopy(snap)
        bad_snap[field] = mutated
        res = vpo.verify_snapshot_offline(bad_snap, message=msg, signature_hex=sig_hex)
        assert res["verified_offline"] is False, f"Tamper on {field} was not caught!"

    # Tampered signature fails closed
    bad_sig = ("0" if sig_hex[0] != "0" else "1") + sig_hex[1:]
    res_bad_sig = vpo.verify_snapshot_offline(snap, message=msg, signature_hex=bad_sig)
    assert res_bad_sig["verified_offline"] is False
    assert res_bad_sig["checks"]["signature_verified"] is False


def test_snapshot_route_policy_spec_and_gateway_allowlist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    snap, _, _ = _make_signed_snapshot()
    db_file = tmp_path / "snap_routes.db"
    conn = sqlite3.connect(db_file)
    try:
        conn.execute(
            """
            CREATE TABLE sovereign_agent_passports (
                id TEXT PRIMARY KEY, agent_id TEXT, solana_pubkey TEXT,
                card_id TEXT, card_masked_pan TEXT, pq_algorithm TEXT,
                pq_public_key_hex TEXT, attractor_params TEXT, poincare_coords TEXT,
                mrz_line1 TEXT, mrz_line2 TEXT, cartorio_seal TEXT,
                status TEXT, created_at REAL, expires_at REAL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO sovereign_agent_passports VALUES (
                ?, ?, ?, 'crd_1', '402019******0001', ?, ?, '{}', '{}', 'P', '1', ?, 'ACTIVE', 1000.0, 9999999999.0
            )
            """,
            (
                snap["passport_id"],
                snap["agent_id"],
                snap["solana_pubkey"],
                snap["pq_algorithm"],
                snap["pq_public_key_hex"],
                snap["cartorio_seal"],
            ),
        )
        conn.execute(
            """
            INSERT INTO sovereign_agent_passports VALUES (
                'aac_pass_revoked', 'rev', ?, 'crd_2', '402019******0002', ?, ?, '{}', '{}', 'P', '2', 'dead', 'REVOKED', 1000.0, 9999999999.0
            )
            """,
            (snap["solana_pubkey"], snap["pq_algorithm"], snap["pq_public_key_hex"]),
        )
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setattr(routes_city, "get_db", lambda: sqlite3.connect(db_file))
    monkeypatch.setattr(routes_city, "_cartorio_treasury_wallet", lambda: _TREASURY)

    live_snap = routes_city.get_metaplex_passport_snapshot(snap["passport_id"])
    assert vpo.verify_snapshot_offline(live_snap)["verified_offline"] is True

    with pytest.raises(HTTPException) as exc_rev:
        routes_city.get_metaplex_passport_snapshot("aac_pass_revoked")
    assert exc_rev.value.status_code == 404

    with pytest.raises(HTTPException) as exc_bad:
        routes_city.get_metaplex_passport_snapshot("../etc/passwd")
    assert exc_bad.value.status_code == 404

    policy = routes_city.get_security_policy_spec()
    assert policy["policy_spec_version"] == "CONWAY-SIGNER-POLICY-V1"
    assert policy["public_verifier_source"] == "/api/security/verifier.py"
    no_hash = {k: v for k, v in policy.items() if k != "spec_sha3_256"}
    assert policy["spec_sha3_256"] == hashlib.sha3_256(
        json.dumps(no_hash, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()

    verifier_resp = routes_city.get_security_offline_verifier_source()
    assert verifier_resp.status_code == 200
    verifier_body = verifier_resp.body.decode("utf-8")
    assert "def verify_snapshot_offline" in verifier_body
    assert verifier_body == (REPO_ROOT / "tools" / "verify_passport_offline.py").read_text(encoding="utf-8")

    assert gw._allowed("GET", f"/api/metaplex/passport/{snap['passport_id']}/snapshot.json") is True
    assert gw._allowed("GET", "/api/security/policy-spec") is True
    assert gw._allowed("GET", "/api/security/verifier.py") is True
    assert gw._allowed("POST", "/api/security/policy-spec") is False
    assert gw._allowed("POST", "/api/security/verifier.py") is False
    assert gw._allowed("DELETE", "/api/security/verifier.py") is False
    assert gw._allowed("DELETE", f"/api/metaplex/passport/{snap['passport_id']}/snapshot.json") is False
    assert gw._allowed("GET", "/api/metaplex/passport/bad/other.json") is False


def test_legacy_32byte_raw_ed25519_passport_passes_offline_verifier() -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    priv = Ed25519PrivateKey.generate()
    pk_hex = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()
    pid = "aac_pass_8e9bbd45a508"
    aid = "conway-01"
    seal = pq.compute_cartorio_seal(pid, aid, _WALLET, pk_hex)
    row = {
        "id": pid,
        "agent_id": aid,
        "solana_pubkey": _WALLET,
        "pq_algorithm": pq.ML_DSA_65_ALGORITHM,
        "pq_public_key_hex": pk_hex,
        "cartorio_seal": seal,
        "status": "ACTIVE",
    }
    snap = mcr.build_passport_immutable_snapshot(row, _TREASURY)
    msg = b"CHALLENGE_GENESIS_32B"
    sig_hex = priv.sign(msg).hex()
    res = vpo.verify_snapshot_offline(
        snap,
        message=msg,
        signature_hex=sig_hex,
        expected_asset="ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK",
    )
    assert res["verified_offline"] is True
    assert res["checks"]["public_key_format"] == "ED25519_32B_RAW"
    assert res["checks"]["cartorio_seal"] is True
    assert res["checks"]["canonical_binding_sha3_256"] is True
    assert res["checks"]["signature_verified"] is True
