"""Tests for offline multi-sig approval protocol (scripts/offline_multisig.py).

Verifies the entire lifecycle of exporting intent, signing on an isolated/air-gapped
device, and importing/verifying signatures back into the central server, including
adversarial tampering, replay, network mismatch and multi-operator quorum verification.
"""
import base64
import importlib.util
from pathlib import Path
import time
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import Message
from solders.pubkey import Pubkey
from solders.system_program import transfer, TransferParams
from solders.transaction import VersionedTransaction

import security.signer_policy as pol
from database import get_db

ROOT = Path(__file__).resolve().parents[1]
NET = "solana-devnet"


def _tool():
    import scripts.approve_operation as mod
    return mod


def _offline():
    import scripts.offline_multisig as mod
    return mod


from solders.signature import Signature

def _tx(msg: Message) -> bytes:
    return bytes(VersionedTransaction.populate(msg, [Signature.default()] * msg.header.num_required_signatures))


def _sol_tx(lamports: int = 10_000) -> bytes:
    src, dst = Keypair(), Keypair()
    ix = transfer(TransferParams(from_pubkey=src.pubkey(), to_pubkey=dst.pubkey(), lamports=lamports))
    return _tx(Message.new_with_blockhash([ix], src.pubkey(), Hash.new_unique()))


def _file_honest(op_id: str, tx_bytes: bytes, network: str = NET, op_type: str = "sol_transfer"):
    from finance.signing import ensure_schema
    tool = _tool()
    ensure_schema()
    dec = tool.decode_transaction(tx_bytes)
    canon = tool.intent_from_transaction(dec, op_id, op_type, network)
    digest = tool.intent_digest(canon)
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO signer_approval_requests "
            "(operation_id, intent_digest, intent_json, created_at, status, tx_b64, message_fingerprint) "
            "VALUES (?, ?, ?, ?, 'PENDING', ?, ?)",
            (op_id, digest, tool.json.dumps(canon), time.time(), base64.b64encode(tx_bytes).decode(), dec["message_fingerprint"]),
        )
        conn.commit()


def _pub(k: Ed25519PrivateKey) -> str:
    return base64.b64encode(k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()


def test_offline_export_sign_import_full_lifecycle():
    tool = _tool()
    off = _offline()
    op = "op_offline_1"
    tx = _sol_tx(50_000)
    _file_honest(op, tx)

    # 1. Export intent
    pkg = off.export_intent(op, NET)
    assert pkg["version"] == 1
    assert pkg["operation_id"] == op
    assert pkg["network"] == NET
    assert "tx_b64" in pkg and "intent_digest" in pkg and "message_fingerprint" in pkg

    # 2. Offline sign with operator key
    op_key = Ed25519PrivateKey.generate()
    app_pkg = off.sign_offline(pkg, op_key, ttl=300, expected_network=NET)
    assert app_pkg["version"] == 1
    assert app_pkg["operation_id"] == op
    assert app_pkg["operator_pubkey"] == _pub(op_key)
    assert app_pkg["expires_at"] > time.time()
    assert "signature" in app_pkg

    # 3. Import approval back into server
    policy_cfg = pol.SignerPolicyConfig(network=NET, approval_threshold=2, operator_pubkeys_b64=frozenset([_pub(op_key), _pub(Ed25519PrivateKey.generate())]), approval_max_ttl_seconds=600)
    res = off.import_approval(app_pkg, policy_cfg=policy_cfg)
    assert res["status"] == "STORED"
    assert res["operation_id"] == op

    # 4. Verify stored in DB
    with get_db() as conn:
        rows = conn.execute("SELECT operator_pubkey, signature FROM signer_approvals WHERE operation_id = ?", (op,)).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == _pub(op_key)


def test_offline_sign_rejects_tampered_transaction_bytes():
    tool = _tool()
    off = _offline()
    op = "op_tamper_tx"
    tx1 = _sol_tx(10_000)
    tx2 = _sol_tx(99_999)
    _file_honest(op, tx1)

    pkg = off.export_intent(op, NET)
    # Adversary swaps transaction bytes in package
    pkg["tx_b64"] = base64.b64encode(tx2).decode()

    op_key = Ed25519PrivateKey.generate()
    with pytest.raises(tool.IntentMismatch, match="package intent_digest does not match real transaction bytes"):
        off.sign_offline(pkg, op_key)


def test_offline_sign_rejects_network_mismatch():
    tool = _tool()
    off = _offline()
    op = "op_net_mismatch"
    _file_honest(op, _sol_tx())

    pkg = off.export_intent(op, NET)
    op_key = Ed25519PrivateKey.generate()
    with pytest.raises(tool.IntentMismatch, match="intent network is"):
        off.sign_offline(pkg, op_key, expected_network="solana-mainnet")


def test_import_approval_rejects_expired_signature():
    tool = _tool()
    off = _offline()
    op = "op_expired"
    _file_honest(op, _sol_tx())

    pkg = off.export_intent(op, NET)
    op_key = Ed25519PrivateKey.generate()
    app_pkg = off.sign_offline(pkg, op_key, ttl=10)
    # Manually expire the package
    app_pkg["expires_at"] = int(time.time()) - 100

    policy_cfg = pol.SignerPolicyConfig(network=NET, approval_threshold=2, operator_pubkeys_b64=frozenset([_pub(op_key), _pub(Ed25519PrivateKey.generate())]), approval_max_ttl_seconds=600)
    with pytest.raises(tool.IntentMismatch, match="expired"):
        off.import_approval(app_pkg, policy_cfg=policy_cfg)


def test_import_approval_rejects_forged_signature():
    tool = _tool()
    off = _offline()
    op = "op_forged"
    _file_honest(op, _sol_tx())

    pkg = off.export_intent(op, NET)
    op_key = Ed25519PrivateKey.generate()
    app_pkg = off.sign_offline(pkg, op_key, ttl=300)
    # Tamper with the signature bytes
    sig_raw = bytearray(base64.b64decode(app_pkg["signature"]))
    sig_raw[0] ^= 0xFF
    app_pkg["signature"] = base64.b64encode(bytes(sig_raw)).decode()

    policy_cfg = pol.SignerPolicyConfig(network=NET, approval_threshold=2, operator_pubkeys_b64=frozenset([_pub(op_key), _pub(Ed25519PrivateKey.generate())]), approval_max_ttl_seconds=600)
    with pytest.raises(tool.IntentMismatch, match="invalid Ed25519 approval signature"):
        off.import_approval(app_pkg, policy_cfg=policy_cfg)


def test_import_approval_rejects_unauthorized_operator_policy():
    tool = _tool()
    off = _offline()
    op = "op_unauthorized"
    _file_honest(op, _sol_tx())

    pkg = off.export_intent(op, NET)
    op_key = Ed25519PrivateKey.generate()
    authorized_key = Ed25519PrivateKey.generate()
    app_pkg = off.sign_offline(pkg, op_key, ttl=300)

    policy_cfg = pol.SignerPolicyConfig(
        approval_threshold=2,
        operator_pubkeys_b64=frozenset([_pub(authorized_key), _pub(Ed25519PrivateKey.generate())]),
        approval_max_ttl_seconds=600,
    )

    with pytest.raises(tool.IntentMismatch, match="not authorized in signer policy"):
        off.import_approval(app_pkg, policy_cfg=policy_cfg)


def test_offline_multisig_quorum_satisfies_signer_policy():
    """Verify that 2 independent offline approvals satisfy approval_threshold=2 on the signer."""
    tool = _tool()
    off = _offline()
    op = "op_quorum_2"
    tx = _sol_tx(25_000)
    _file_honest(op, tx)

    op1_key = Ed25519PrivateKey.generate()
    op2_key = Ed25519PrivateKey.generate()

    # 1. Export intent once
    pkg = off.export_intent(op, NET)

    # 2. Both operators sign on independent devices
    app1 = off.sign_offline(pkg, op1_key, ttl=600)
    app2 = off.sign_offline(pkg, op2_key, ttl=600)

    policy_cfg = pol.SignerPolicyConfig(
        network=NET,
        approval_threshold=2,
        operator_pubkeys_b64=frozenset([_pub(op1_key), _pub(op2_key)]),
        approval_max_ttl_seconds=900,
    )

    # 3. Import first approval
    off.import_approval(app1, policy_cfg=policy_cfg)

    with get_db() as conn:
        rows = conn.execute("SELECT operator_pubkey, expires_at, signature FROM signer_approvals WHERE operation_id = ?", (op,)).fetchall()
    approvals_meta = tuple({"operator_pubkey": r[0], "expires_at": int(r[1]), "signature": r[2]} for r in rows)

    meta1 = pol.SignRequestMeta(operation_id=op, operation_type="sol_transfer", approvals=approvals_meta)
    inspection = pol.inspect_transaction(tx)
    ok1, reason1 = pol.verify_approvals(inspection, meta1, policy_cfg, time.time())
    assert ok1 is False
    assert reason1 == "multisig_insufficient"

    # 4. Import second approval
    off.import_approval(app2, policy_cfg=policy_cfg)

    with get_db() as conn:
        rows2 = conn.execute("SELECT operator_pubkey, expires_at, signature FROM signer_approvals WHERE operation_id = ?", (op,)).fetchall()
    approvals_meta2 = tuple({"operator_pubkey": r[0], "expires_at": int(r[1]), "signature": r[2]} for r in rows2)

    meta2 = pol.SignRequestMeta(operation_id=op, operation_type="sol_transfer", approvals=approvals_meta2)
    ok2, reason2 = pol.verify_approvals(inspection, meta2, policy_cfg, time.time())
    assert ok2 is True
    assert reason2 == "multisig_ok"

def test_import_approval_def01_rejects_none_policy():
    tool = _tool()
    off = _offline()
    op = 'op_def01_none'
    _file_honest(op, _sol_tx())

    pkg = off.export_intent(op, NET)
    op_key = Ed25519PrivateKey.generate()
    app_pkg = off.sign_offline(pkg, op_key, ttl=300)

    with pytest.raises(tool.IntentMismatch, match='authoritative signer policy is required'):
        off.import_approval(app_pkg, policy_cfg=None)

    with get_db() as conn:
        rows = conn.execute('SELECT * FROM signer_approvals WHERE operation_id = ?', (op,)).fetchall()
    assert len(rows) == 0


def test_import_approval_def01_rejects_empty_or_sub_threshold_allowlist():
    tool = _tool()
    off = _offline()
    op = 'op_def01_empty'
    _file_honest(op, _sol_tx())

    pkg = off.export_intent(op, NET)
    op_key = Ed25519PrivateKey.generate()
    app_pkg = off.sign_offline(pkg, op_key, ttl=300)

    # Empty allowlist
    cfg_empty = pol.SignerPolicyConfig(approval_threshold=1, operator_pubkeys_b64=frozenset())
    with pytest.raises(tool.IntentMismatch, match='operator_pubkeys_b64 in signer policy is missing, empty or below threshold'):
        off.import_approval(app_pkg, policy_cfg=cfg_empty)

    # Sub-threshold allowlist
    cfg_sub = pol.SignerPolicyConfig(approval_threshold=2, operator_pubkeys_b64=frozenset([_pub(op_key)]))
    with pytest.raises(tool.IntentMismatch, match='operator_pubkeys_b64 in signer policy is missing, empty or below threshold'):
        off.import_approval(app_pkg, policy_cfg=cfg_sub)

    # Threshold 0 (unconfigured)
    cfg_zero = pol.SignerPolicyConfig(approval_threshold=0, operator_pubkeys_b64=frozenset([_pub(op_key)]))
    with pytest.raises(tool.IntentMismatch, match='invalid or unconfigured approval threshold'):
        off.import_approval(app_pkg, policy_cfg=cfg_zero)


def test_import_approval_def01_rejects_malformed_pubkey_in_policy():
    tool = _tool()
    off = _offline()
    op = 'op_def01_malformed'
    _file_honest(op, _sol_tx())

    pkg = off.export_intent(op, NET)
    op_key = Ed25519PrivateKey.generate()
    app_pkg = off.sign_offline(pkg, op_key, ttl=300)

    cfg_bad_key = pol.SignerPolicyConfig(
        approval_threshold=1,
        operator_pubkeys_b64=frozenset(['not-a-valid-b64-key!']),
    )
    with pytest.raises(tool.IntentMismatch, match='malformed operator pubkey in signer policy'):
        off.import_approval(app_pkg, policy_cfg=cfg_bad_key)


def test_cli_import_approval_def02_fails_closed_when_operational_policy_missing(tmp_path, monkeypatch):
    import json
    tool = _tool()
    off = _offline()
    op = 'op_def02_cli_missing'
    _file_honest(op, _sol_tx())

    pkg = off.export_intent(op, NET)
    op_key = Ed25519PrivateKey.generate()
    app_pkg = off.sign_offline(pkg, op_key, ttl=300)

    app_file = tmp_path / 'approval.json'
    app_file.write_text(json.dumps(app_pkg), encoding='utf-8')

    monkeypatch.delenv('SIGNER_POLICY_FILE', raising=False)
    rc = tool.main(['--import-approval', str(app_file)])
    assert rc == 2

    monkeypatch.setenv('SIGNER_POLICY_FILE', 'C:/conway-secrets/non_existent_policy.json')
    rc2 = tool.main(['--import-approval', str(app_file)])
    assert rc2 == 2

    with get_db() as conn:
        rows = conn.execute('SELECT * FROM signer_approvals WHERE operation_id = ?', (op,)).fetchall()
    assert len(rows) == 0


def test_cli_import_approval_def02_does_not_fallback_to_staging(tmp_path, monkeypatch):
    import json
    tool = _tool()
    off = _offline()
    op = 'op_def02_staging_no_fallback'
    _file_honest(op, _sol_tx())

    pkg = off.export_intent(op, NET)
    op_key = Ed25519PrivateKey.generate()
    app_pkg = off.sign_offline(pkg, op_key, ttl=300)

    app_file = tmp_path / 'approval.json'
    app_file.write_text(json.dumps(app_pkg), encoding='utf-8')

    staged_path = str(ROOT / '.secrets' / 'signer_policy.staged.json')
    monkeypatch.setenv('SIGNER_POLICY_FILE', staged_path)

    rc = tool.main(['--import-approval', str(app_file)])
    assert rc == 2

    with get_db() as conn:
        rows = conn.execute('SELECT * FROM signer_approvals WHERE operation_id = ?', (op,)).fetchall()
    assert len(rows) == 0


def test_two_approvals_same_operator_key_cannot_satisfy_quorum():
    tool = _tool()
    off = _offline()
    op = 'op_same_key_quorum'
    tx = _sol_tx(25_000)
    _file_honest(op, tx)

    op_key = Ed25519PrivateKey.generate()
    pkg = off.export_intent(op, NET)
    app1 = off.sign_offline(pkg, op_key, ttl=300)
    app2 = off.sign_offline(pkg, op_key, ttl=600)

    op_dummy = Ed25519PrivateKey.generate()
    policy_cfg = pol.SignerPolicyConfig(
        network=NET,
        approval_threshold=2,
        operator_pubkeys_b64=frozenset([_pub(op_key), _pub(op_dummy)]),
        approval_max_ttl_seconds=900,
    )

    off.import_approval(app1, policy_cfg=policy_cfg)
    off.import_approval(app2, policy_cfg=policy_cfg)

    with get_db() as conn:
        rows = conn.execute('SELECT operator_pubkey, expires_at, signature FROM signer_approvals WHERE operation_id = ?', (op,)).fetchall()
    assert len(rows) == 1

    approvals_meta = tuple({'operator_pubkey': r[0], 'expires_at': int(r[1]), 'signature': r[2]} for r in rows)
    meta = pol.SignRequestMeta(operation_id=op, operation_type='sol_transfer', approvals=approvals_meta)
    inspection = pol.inspect_transaction(tx)
    ok, reason = pol.verify_approvals(inspection, meta, policy_cfg, time.time())
    assert ok is False
    assert reason == 'multisig_insufficient'
