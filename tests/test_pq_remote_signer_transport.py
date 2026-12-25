"""Tests for CONWAY-PQ-RPC-V1 hybrid post-quantum remote signer transport."""
from __future__ import annotations

import base64
import copy
import json
import secrets
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from solders.hash import Hash
from solders.keypair import Keypair
from solders.message import Message
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.system_program import TransferParams, transfer
from solders.transaction import VersionedTransaction

import scripts.remote_signer_server as rss
from config import config
from security import pq_passport as pqp
from security import pq_transport as pqt
from security import signer_policy as pol
from security.remote_signer import RemoteSignerClient, RemoteSignerError, SignOperation

pytestmark = pytest.mark.skipif(not pqp.has_native_fips204(), reason="native Rust FIPS 203/204 unavailable")


@pytest.fixture(autouse=True)
def _clear_pq_transport_env(monkeypatch):
    for var in (
        "MAINNET_SIGNER_PQ_TRANSPORT_REQUIRED",
        "MAINNET_SIGNER_PQ_PUB_FILE",
        "MAINNET_SIGNER_PQ_MLDSA65_PUBKEY",
        "MAINNET_SIGNER_PQ_FINGERPRINT",
    ):
        monkeypatch.delenv(var, raising=False)


def _flip_hex_char(h: str, idx: int = 10) -> str:
    ch = h[idx]
    repl = "0" if ch != "0" else "1"
    return h[:idx] + repl + h[idx + 1 :]


class _FakeHttpResponse:
    def __init__(self, status: int, body: bytes):
        self.status = status
        self._body = body

    def read(self, n: int = -1) -> bytes:
        return self._body if n < 0 else self._body[:n]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _make_server_world(tmp_path: Path, *, pq_required: bool = True):
    signer_kp = Keypair()
    recipient = Pubkey.new_unique()
    ops = [Ed25519PrivateKey.generate() for _ in range(2)]
    ops_b64 = [
        base64.b64encode(o.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
        for o in ops
    ]
    cfg = pol.SignerPolicyConfig(
        signer_pubkey=str(signer_kp.pubkey()),
        signing_enabled=True,
        network="solana-mainnet",
        allowed_programs=frozenset({pol.SYSTEM_PROGRAM}),
        allowed_instruction_kinds=frozenset({"system.transfer"}),
        allowed_recipients=frozenset({str(recipient)}),
        allowed_source_accounts=frozenset({str(signer_kp.pubkey())}),
        allowed_mints=frozenset(),
        allowed_operation_types=frozenset({"transfer"}),
        max_amount_per_tx={"SOL": 1_000_000 + pol.LAMPORTS_PER_SIGNATURE},
        max_amount_per_window={"SOL": 5_000_000 + pol.LAMPORTS_PER_SIGNATURE * 5},
        window_seconds=3600,
        approval_threshold=2,
        operator_pubkeys_b64=frozenset(ops_b64),
        approval_max_ttl_seconds=900,
    )
    replay_db = tmp_path / "replay.db"
    replay = pol.SQLiteReplayStore(str(replay_db))
    pq_id = pqt.generate_server_transport_identity(key_id="sigpq1", include_mldsa65=True)
    bearer_secret = secrets.token_hex(24)
    deps = rss.SignerDeps(
        auth_token=bearer_secret,
        load_policy=lambda: cfg,
        replay_store=replay,
        load_keypair=lambda: signer_kp,
        rate_limited=lambda _ip: False,
        key_acl_ok=lambda: True,
        pq_identity=pq_id,
        pq_transport_required=pq_required,
        pq_nonce_cache=pqt.PQNonceReplayCache(),
    )
    return {
        "signer_kp": signer_kp,
        "recipient": recipient,
        "ops": ops,
        "ops_b64": ops_b64,
        "pq_id": pq_id,
        "pub_bundle": pqt.export_public_transport_bundle(pq_id),
        "token": bearer_secret,
        "deps": deps,
    }


def _build_signed_approval_tx(world):
    kp = world["signer_kp"]
    ix = transfer(TransferParams(from_pubkey=kp.pubkey(), to_pubkey=world["recipient"], lamports=250_000))
    msg = Message.new_with_blockhash([ix], kp.pubkey(), Hash.new_unique())
    tx_bytes = bytes(VersionedTransaction.populate(msg, [Signature.default()]))
    op_id = "op-pq-transport-1"
    ins = pol.inspect_transaction(tx_bytes)
    digest = pol.intent_digest(ins, op_id, "transfer", "solana-mainnet")
    exp = int(time.time()) + 300
    payload = pol.approval_payload(digest, op_id, exp, ins.fingerprint)
    approvals = tuple(
        {
            "operator_pubkey": pub,
            "expires_at": exp,
            "signature": base64.b64encode(o.sign(payload)).decode(),
        }
        for o, pub in zip(world["ops"], world["ops_b64"])
    )
    op = SignOperation.from_transaction(
        tx_bytes,
        operation_id=op_id,
        operation_type="transfer",
        network="solana-mainnet",
        approvals=approvals,
    )
    return tx_bytes, op


def test_bundle_export_strips_secrets_and_blocks_turnstile_downgrade():
    ident = pqt.generate_server_transport_identity("sigpq1", include_mldsa65=True)
    pub = pqt.export_public_transport_bundle(ident)

    for priv_key in ("mlkem_dk_hex", "x25519_sk_hex", "mldsa65_sk_hex"):
        assert priv_key not in pub

    verified = pqt.verify_server_transport_bundle(
        pub,
        expected_mldsa65_pk_hex=ident["mldsa65_pk_hex"],
        expected_fingerprint=ident["fingerprint_sha3_256"],
    )
    assert verified["fingerprint_sha3_256"] == ident["fingerprint_sha3_256"]

    tampered = copy.deepcopy(pub)
    tampered["mlkem_ek_hex"] = _flip_hex_char(tampered["mlkem_ek_hex"], 20)
    with pytest.raises(pqt.PQTransportError):
        pqt.verify_server_transport_bundle(tampered)

    # PQ Turnstile: classical SHAKE256 envelope public key must be rejected for transport identity
    env_pk, _ = pqp.generate_mldsa65_keypair(b"T" * 32)
    downgraded = copy.deepcopy(pub)
    downgraded["mldsa65_pk_hex"] = env_pk
    with pytest.raises(pqt.PQTransportError, match="Turnstile"):
        pqt.verify_server_transport_bundle(downgraded)


def test_pq_envelope_crypto_binds_auth_nonce_skew_and_status():
    ident = pqt.generate_server_transport_identity("sigpq1", include_mldsa65=True)
    pub = pqt.export_public_transport_bundle(ident)
    cache = pqt.PQNonceReplayCache(ttl_seconds=60.0)
    payload = b'{"jsonrpc":"2.0","id":"1","method":"health","params":[]}'

    outer, sess = pqt.encrypt_rpc_request(
        pub,
        payload,
        auth_token="secret-bearer",
        request_id="req-1",
        expected_mldsa65_pk_hex=ident["mldsa65_pk_hex"],
    )
    env = outer["params"][0]

    # Wrong bearer token breaks key schedule binding
    with pytest.raises(pqt.PQTransportError):
        pqt.decrypt_rpc_request(ident, env, auth_token="wrong-bearer", nonce_cache=cache)

    # Fresh decrypt succeeds
    plain, resp_ctx = pqt.decrypt_rpc_request(ident, env, auth_token="secret-bearer", nonce_cache=cache)
    assert plain == payload

    # Replay fails closed
    with pytest.raises(pqt.PQTransportError, match="Replayed"):
        pqt.decrypt_rpc_request(ident, env, auth_token="secret-bearer", nonce_cache=cache)

    # Stale timestamp fails closed
    outer2, _ = pqt.encrypt_rpc_request(pub, payload, auth_token="secret-bearer", request_id="req-2")
    with pytest.raises(pqt.PQTransportError, match="timestamp"):
        pqt.decrypt_rpc_request(ident, outer2["params"][0], auth_token="secret-bearer", now=time.time() + 120.0)

    # Tampered http_status in response AAD fails closed
    resp_obj = pqt.encrypt_rpc_response(resp_ctx, 200, b'{"result":"ok"}')
    resp_obj["result"]["http_status"] = 500
    with pytest.raises(pqt.PQTransportError):
        pqt.decrypt_rpc_response(sess, resp_obj)


def test_remote_signer_client_and_server_e2e_pq_and_anti_downgrade(tmp_path, monkeypatch):
    world = _make_server_world(tmp_path, pq_required=True)
    monkeypatch.setenv("MAINNET_SIGNER_ALLOW_HTTP", "true")
    monkeypatch.setenv("MAINNET_SIGNER_EXPLICIT_LOOPBACK", "true")
    monkeypatch.setenv("MAINNET_SIGNER_TOKEN", world["token"])
    monkeypatch.setattr(config, "MAINNET_SIGNER_TOKEN", world["token"])

    # Mock urlopen_no_redirect to dispatch directly to rss.process_sign_request in memory (no sockets needed)
    captured_wire = []

    def _mock_urlopen(req, timeout=15.0):
        raw_req = req.data or b""
        captured_wire.append(json.loads(raw_req.decode("utf-8")))
        hdrs = {k: v for k, v in req.header_items()}
        status, body = rss.process_sign_request(hdrs, raw_req, "127.0.0.1", world["deps"], path="/")
        if status >= 400:
            import urllib.error
            raise urllib.error.HTTPError(req.full_url, status, "err", hdrs, None)
        return _FakeHttpResponse(status, body)

    # Fail-closed init when pq_required=True without any bundle or pin
    with pytest.raises(RemoteSignerError):
        RemoteSignerClient("http://127.0.0.1:8443", str(world["signer_kp"].pubkey()), pq_required=True)

    client = RemoteSignerClient(
        "http://127.0.0.1:8443",
        str(world["signer_kp"].pubkey()),
        pq_mldsa65_pubkey=world["pq_id"]["mldsa65_pk_hex"],
        pq_required=True,
    )

    with patch("security.remote_signer.urlopen_no_redirect", side_effect=_mock_urlopen):
        hc = client.health()
        assert hc["gate"] == "OPEN"

        tx_bytes, op = _build_signed_approval_tx(world)
        signed_bytes = client.sign_transaction(tx_bytes, operation=op)

    # Outer wire payloads were pq_identity bootstrap + CONWAY-PQ-RPC-V1 encrypted pq_envelope (no plaintext tx/health)
    assert [w["method"] for w in captured_wire] == ["pq_identity", "pq_envelope", "pq_envelope"]
    for w in captured_wire[1:]:
        assert w["params"][0]["scheme"] == pqt.SCHEME
        assert "sign_raw_transaction" not in json.dumps(w)
        assert op.operation_id not in json.dumps(w)

    # Re-parse signed transaction and check Ed25519 signature slot is non-default and valid
    parsed = VersionedTransaction.from_bytes(signed_bytes)
    assert parsed.signatures[0] != Signature.default()

    # Plaintext downgrade attempt directly to server must be rejected with 426 before touching policy/keypair
    st_plain, raw_plain = rss.process_sign_request(
        headers={"Authorization": f"Bearer {world['token']}"},
        body=json.dumps({"jsonrpc": "2.0", "id": "p1", "method": "health", "params": []}).encode("utf-8"),
        client_ip="127.0.0.1",
        deps=world["deps"],
        path="/",
    )
    assert st_plain == 426
    assert json.loads(raw_plain) == {"error": "pq_transport_required"}

    # Client with pq_required=True rejects unencrypted server response (downgrade block)
    client_pinned = RemoteSignerClient(
        "http://127.0.0.1:8443",
        str(world["signer_kp"].pubkey()),
        pq_bundle=world["pub_bundle"],
        pq_mldsa65_pubkey=world["pq_id"]["mldsa65_pk_hex"],
        pq_required=True,
    )
    with patch(
        "security.remote_signer.urlopen_no_redirect",
        return_value=_FakeHttpResponse(200, b'{"jsonrpc":"2.0","id":"1","result":{"gate":"OPEN"}}'),
    ):
        with pytest.raises(RemoteSignerError, match="PQ response decryption failed"):
            client_pinned.health()


def test_mitm_mldsa65_pin_mismatch_rejected(monkeypatch):
    ident_attacker = pqt.generate_server_transport_identity("sigpq1", include_mldsa65=True)
    ident_pinned = pqt.generate_server_transport_identity("sigpq1", include_mldsa65=True)
    pub_attacker = pqt.export_public_transport_bundle(ident_attacker)

    monkeypatch.setenv("MAINNET_SIGNER_ALLOW_HTTP", "true")
    monkeypatch.setenv("MAINNET_SIGNER_EXPLICIT_LOOPBACK", "true")
    client = RemoteSignerClient(
        "http://127.0.0.1:8443",
        str(Keypair().pubkey()),
        pq_mldsa65_pubkey=ident_pinned["mldsa65_pk_hex"],
        pq_required=True,
    )
    with patch(
        "security.remote_signer.urlopen_no_redirect",
        return_value=_FakeHttpResponse(200, json.dumps({"jsonrpc": "2.0", "id": "x", "result": pub_attacker}).encode("utf-8")),
    ):
        with pytest.raises(RemoteSignerError, match="pin mismatch"):
            client.health()


def test_cli_init_pq_transport_writes_files_without_exposing_secrets(tmp_path, capsys):
    import scripts.signer_control_plane as scp

    id_file = tmp_path / "signer_pq_transport.json"
    pub_file = tmp_path / "signer_pq_transport_pub.json"
    rc = scp.main(["init-pq-transport", "--identity-out", str(id_file), "--pub-out", str(pub_file), "--key-id", "sigpq7"])
    assert rc == 0
    out = capsys.readouterr().out
    ident = json.loads(id_file.read_text(encoding="utf-8"))
    pub = json.loads(pub_file.read_text(encoding="utf-8"))
    assert ident["mlkem_dk_hex"] not in out
    assert ident["x25519_sk_hex"] not in out
    assert ident["mldsa65_sk_hex"] not in out
    assert "mlkem_dk_hex" not in pub
    assert pqt.verify_server_transport_bundle(pub, expected_mldsa65_pk_hex=ident["mldsa65_pk_hex"])["key_id"] == "sigpq7"


def test_verify_signer_path_passes_with_pq_transport(tmp_path, monkeypatch):
    import scripts.verify_signer_path as vsp

    world = _make_server_world(tmp_path, pq_required=True)
    pub_file = tmp_path / "signer_pq_pub.json"
    pub_file.write_text(json.dumps(world["pub_bundle"]), encoding="utf-8")

    monkeypatch.setenv("MAINNET_SIGNER_ALLOW_HTTP", "true")
    monkeypatch.setenv("MAINNET_SIGNER_EXPLICIT_LOOPBACK", "true")
    monkeypatch.setenv("MAINNET_SIGNER_PQ_TRANSPORT_REQUIRED", "true")
    monkeypatch.setenv("MAINNET_SIGNER_PQ_PUB_FILE", str(pub_file))
    monkeypatch.setenv("MAINNET_SIGNER_PQ_MLDSA65_PUBKEY", world["pq_id"]["mldsa65_pk_hex"])
    monkeypatch.setattr(config, "MAINNET_SIGNER_URL", "http://127.0.0.1:8443", raising=False)
    monkeypatch.setattr(config, "MAINNET_SIGNER_PUBKEY", str(world["signer_kp"].pubkey()), raising=False)
    monkeypatch.setattr(config, "MAINNET_SIGNER_TOKEN", world["token"], raising=False)

    def _mock_urlopen(req, timeout=15.0):
        raw_req = req.data or b""
        hdrs = {k: v for k, v in req.header_items()}
        status, body = rss.process_sign_request(hdrs, raw_req, "127.0.0.1", world["deps"], path="/")
        if status >= 400:
            import urllib.error
            raise urllib.error.HTTPError(req.full_url, status, "err", hdrs, None)
        return _FakeHttpResponse(status, body)

    with patch("security.remote_signer.urlopen_no_redirect", side_effect=_mock_urlopen):
        assert vsp.main() == 0


def test_missing_pub_file_fails_without_pin_but_bootstraps_with_fingerprint_pin(tmp_path, monkeypatch):
    import security.remote_signer as rs_mod

    world = _make_server_world(tmp_path, pq_required=True)
    monkeypatch.setenv("MAINNET_SIGNER_ALLOW_HTTP", "true")
    monkeypatch.setenv("MAINNET_SIGNER_EXPLICIT_LOOPBACK", "true")
    monkeypatch.setenv("MAINNET_SIGNER_PQ_TRANSPORT_REQUIRED", "true")
    monkeypatch.setenv("MAINNET_SIGNER_PQ_PUB_FILE", str(tmp_path / "restricted_dir" / "signer_pq_transport_pub.json"))
    monkeypatch.setattr(config, "MAINNET_SIGNER_TOKEN", world["token"], raising=False)
    monkeypatch.setattr(rs_mod, "_default_agent_pq_pub_path", lambda: tmp_path / "absent_repo_pub.json")

    # Without a pin or local fallback file, inaccessible MAINNET_SIGNER_PQ_PUB_FILE must still fail closed
    with pytest.raises(RemoteSignerError, match="not found"):
        RemoteSignerClient("http://127.0.0.1:8443", str(world["signer_kp"].pubkey()))

    # With MAINNET_SIGNER_PQ_FINGERPRINT pinned, Option B non-admin client bootstraps cleanly via pq_identity
    monkeypatch.setenv("MAINNET_SIGNER_PQ_FINGERPRINT", world["pub_bundle"]["fingerprint_sha3_256"])
    client = RemoteSignerClient("http://127.0.0.1:8443", str(world["signer_kp"].pubkey()))

    def _mock_urlopen(req, timeout=15.0):
        raw_req = req.data or b""
        hdrs = {k: v for k, v in req.header_items()}
        status, body = rss.process_sign_request(hdrs, raw_req, "127.0.0.1", world["deps"], path="/")
        return _FakeHttpResponse(status, body)

    with patch("security.remote_signer.urlopen_no_redirect", side_effect=_mock_urlopen):
        hc = client.health()
    assert hc["gate"] == "OPEN"

    # Also verifies loading directly from agent-readable .secrets/signer_pq_transport_pub.json fallback
    fallback_pub = tmp_path / "agent_pub.json"
    fallback_pub.write_text(json.dumps(world["pub_bundle"]), encoding="utf-8")
    monkeypatch.delenv("MAINNET_SIGNER_PQ_FINGERPRINT", raising=False)
    monkeypatch.setattr(rs_mod, "_default_agent_pq_pub_path", lambda: fallback_pub)
    client_fb = RemoteSignerClient("http://127.0.0.1:8443", str(world["signer_kp"].pubkey()))
    assert client_fb.pq_bundle["fingerprint_sha3_256"] == world["pub_bundle"]["fingerprint_sha3_256"]



