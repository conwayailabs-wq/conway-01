"""Signer production policy infrastructure — control plane, persistent replay,
cumulative limits. No real signer, no real key, no network: ephemeral keys only,
all files in pytest's tmp dir (outside the repo = a valid control-plane location).
"""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from security import signer_policy as pol

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "security" / "signer_policy.example.json"


def _write_policy(dirpath: Path, **over) -> Path:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data.update(over)
    p = dirpath / "signer_policy.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


# ── policy loader (control plane) ───────────────────────────────────────────


def test_loader_requires_configured_absolute_path(tmp_path):
    with pytest.raises(pol.PolicyUnavailable):
        pol.load_policy_config(None)
    with pytest.raises(pol.PolicyUnavailable):
        pol.load_policy_config("relative/policy.json")
    with pytest.raises(pol.PolicyUnavailable):
        pol.load_policy_config(str(tmp_path / "missing.json"))


def test_loader_refuses_files_inside_agent_repo_or_secrets(tmp_path):
    # the example lives in the repo: it can never be loaded in place
    with pytest.raises(pol.PolicyUnavailable, match="inside the agent repository"):
        pol.load_policy_config(str(EXAMPLE))
    sec = tmp_path / ".secrets"
    sec.mkdir()
    p = _write_policy(sec)
    with pytest.raises(pol.PolicyUnavailable, match=".secrets"):
        pol.load_policy_config(str(p))


def test_example_policy_is_safe_by_default(tmp_path):
    cfg = pol.load_policy_config(str(_write_policy(tmp_path)))
    assert cfg.signing_enabled is False
    assert not cfg.allowed_programs and not cfg.allowed_recipients and not cfg.allowed_mints
    assert cfg.approval_threshold == 0 and cfg.window_seconds == 0


@pytest.mark.parametrize("over", [
    {"unexpected_key": True},
    {"window_seconds": True},          # bool is not int
    {"window_seconds": -1},
    {"max_amount_per_tx": {"SOL": -5}},
    {"max_amount_per_tx": {"SOL": 1.5}},
    {"allowed_programs": "11111111111111111111111111111111"},  # must be a list
    {"version": 2},
])
def test_loader_is_strict(tmp_path, over):
    with pytest.raises(pol.PolicyUnavailable):
        pol.load_policy_config(str(_write_policy(tmp_path, **over)))


def test_loader_integrity_pin(tmp_path):
    p = _write_policy(tmp_path)
    good = hashlib.sha256(p.read_bytes()).hexdigest()
    assert pol.load_policy_config(str(p), expected_sha256=good).signing_enabled is False
    with pytest.raises(pol.PolicyUnavailable, match="integrity"):
        pol.load_policy_config(str(p), expected_sha256="0" * 64)


# ── end-to-end through the server pipeline (file policy + SQLite replay) ────

import base64  # noqa: E402
import importlib.util  # noqa: E402
import secrets  # noqa: E402
import time  # noqa: E402
from unittest.mock import patch  # noqa: E402

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from solders.hash import Hash  # noqa: E402
from solders.keypair import Keypair  # noqa: E402
from solders.message import Message  # noqa: E402
from solders.pubkey import Pubkey  # noqa: E402
from solders.signature import Signature  # noqa: E402
from solders.system_program import TransferParams, transfer  # noqa: E402
from solders.transaction import VersionedTransaction  # noqa: E402


@pytest.fixture(scope="module")
def srv():
    spec = importlib.util.spec_from_file_location("rss_prod_ut", ROOT / "scripts" / "remote_signer_server.py")
    mod = importlib.util.module_from_spec(spec)
    with patch("dotenv.load_dotenv", lambda *a, **k: False):
        spec.loader.exec_module(mod)
    return mod


def _claims(tx, source):
    ins = pol.inspect_transaction(tx)
    return {"network": "solana-mainnet", "source": source,
            "programs": sorted({ix.program_id for ix in ins.instructions}),
            "destinations": sorted({ix.destination for ix in ins.instructions if ix.destination}),
            "mints": [], "amounts": pol.amounts_by_asset(ins), "fingerprint": ins.fingerprint,
            "expires_at": int(time.time()) + 300}


class World:
    def __init__(self, tmp_path, signing_enabled=True, window_cap=1_000):
        self.kp, self.to = Keypair(), Pubkey.new_unique()
        self.ops = [Ed25519PrivateKey.generate() for _ in range(2)]
        self.ops_b64 = [base64.b64encode(o.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode() for o in self.ops]
        self.policy = _write_policy(
            tmp_path, signing_enabled=signing_enabled, signer_pubkey=str(self.kp.pubkey()), network="solana-mainnet",
            allowed_programs=[pol.SYSTEM_PROGRAM], allowed_instruction_kinds=["system.transfer"],
            allowed_recipients=[str(self.to)], allowed_source_accounts=[str(self.kp.pubkey())],
            # H-2: SOL caps cover transfers + the one-signature base fee. The window
            # gets room for the fees of the two transfers that are meant to fit.
            allowed_operation_types=["transfer"], max_amount_per_tx={"SOL": 600 + pol.LAMPORTS_PER_SIGNATURE},
            max_amount_per_window={"SOL": window_cap + 2 * pol.LAMPORTS_PER_SIGNATURE}, window_seconds=3600,
            approval_threshold=2, operator_pubkeys_b64=self.ops_b64, approval_max_ttl_seconds=600)
        self.db = str(tmp_path / "replay.db")
        self.token = secrets.token_hex(32)

    def deps(self, srv):
        return srv.SignerDeps(auth_token=self.token,
                              load_policy=lambda: pol.load_policy_config(str(self.policy)),
                              replay_store=pol.SQLiteReplayStore(self.db),   # fresh instance = "restart"
                              load_keypair=lambda: self.kp, rate_limited=lambda ip: False,
                              key_acl_ok=lambda: True)

    def tx(self, lamports):
        ix = transfer(TransferParams(from_pubkey=self.kp.pubkey(), to_pubkey=self.to, lamports=lamports))
        msg = Message.new_with_blockhash([ix], self.kp.pubkey(), Hash.new_unique())
        return bytes(VersionedTransaction.populate(msg, [Signature.default()]))

    def call(self, srv, tx, op_id):
        ins = pol.inspect_transaction(tx)
        digest = pol.intent_digest(ins, op_id, "transfer", "solana-mainnet")
        exp = int(time.time()) + 300
        approvals = [{"operator_pubkey": pub, "expires_at": exp,
                      "signature": base64.b64encode(o.sign(pol.approval_payload(digest, op_id, exp, ins.fingerprint))).decode()}
                     for o, pub in zip(self.ops, self.ops_b64)]
        body = json.dumps({"jsonrpc": "2.0", "id": "t", "method": "sign_raw_transaction",
                           "params": [base64.b64encode(tx).decode(),
                                      {"operation_id": op_id, "operation_type": "transfer", "approvals": approvals,
                                       **_claims(tx, str(self.kp.pubkey()))}]}).encode()
        code, raw = srv.process_sign_request({"Authorization": f"Bearer {self.token}"}, body, "127.0.0.1", self.deps(srv))
        return code, json.loads(raw)


def test_signing_disabled_by_policy_denies_even_a_fully_allowed_tx(srv, tmp_path):
    w = World(tmp_path, signing_enabled=False)
    code, out = w.call(srv, w.tx(100), "op-1")
    assert code == 403 and out["reasons"] == ["signing_disabled_by_policy"]


def test_end_to_end_sign_then_persistent_replay_and_cumulative_limit(srv, tmp_path):
    w = World(tmp_path, window_cap=1_000)
    tx1 = w.tx(500)
    code, out = w.call(srv, tx1, "op-1")
    assert code == 200
    sig = Signature.from_bytes(base64.b64decode(out["result"]["signature"]))
    assert sig.verify(w.kp.pubkey(), pol.inspect_transaction(tx1).message_bytes)
    assert w.call(srv, tx1, "op-2")[0] == 409                 # same message after "restart"
    assert w.call(srv, w.tx(400), "op-1")[0] == 409           # same operation id
    assert w.call(srv, w.tx(400), "op-3")[0] == 200           # 900 of 1000 in window
    code, out = w.call(srv, w.tx(200), "op-4")                # would reach 1100
    assert code == 403 and out["reasons"] == ["cumulative_limit_exceeded"]


def test_missing_cumulative_config_is_denied(srv, tmp_path):
    w = World(tmp_path)
    data = json.loads(w.policy.read_text())
    data["max_amount_per_window"] = {}
    w.policy.write_text(json.dumps(data))
    code, out = w.call(srv, w.tx(10), "op-1")
    assert code == 403 and "cumulative_limit_not_configured" in out["reasons"]


# ── persistent replay store ─────────────────────────────────────────────────


def test_replay_store_refuses_repo_or_secrets_location(tmp_path):
    with pytest.raises(pol.PolicyUnavailable):
        pol.SQLiteReplayStore(str(ROOT / "data" / "replay.db"))
    (tmp_path / ".secrets").mkdir()
    with pytest.raises(pol.PolicyUnavailable):
        pol.SQLiteReplayStore(str(tmp_path / ".secrets" / "replay.db"))
    with pytest.raises(pol.PolicyUnavailable):
        pol.SQLiteReplayStore(str(tmp_path / "no_such_dir" / "replay.db"))


def test_replay_is_persistent_across_restarts(tmp_path):
    db = str(tmp_path / "replay.db")
    s1 = pol.SQLiteReplayStore(db)
    assert s1.reserve("fp-1", "op-1") == "ok"
    s1.mark_signed("fp-1")
    s2 = pol.SQLiteReplayStore(db)                  # "restart"
    assert s2.reserve("fp-1", "op-2") == "duplicate"  # same message
    assert s2.reserve("fp-2", "op-1") == "duplicate"  # same operation id
    assert s2.reserve("fp-3", "op-3") == "ok"


def test_cumulative_window_limit(tmp_path):
    s = pol.SQLiteReplayStore(str(tmp_path / "replay.db"))
    caps = {"SOL": 100}
    assert s.reserve("a", "1", {"SOL": 60}, caps, 3600, now=1000.0) == "ok"
    assert s.reserve("b", "2", {"SOL": 50}, caps, 3600, now=1001.0) == "cumulative_limit"
    assert s.reserve("c", "3", {"SOL": 40}, caps, 3600, now=1002.0) == "ok"       # exactly 100
    assert s.reserve("d", "4", {"SOL": 1}, caps, 3600, now=1003.0) == "cumulative_limit"
    # at t=4601 the window (t > 1001) still holds the 40 reserved at t=1002 -> 40+90 > 100
    assert s.reserve("e", "5", {"SOL": 90}, caps, 3600, now=1000.0 + 3601) == "cumulative_limit"
    assert s.reserve("e", "5", {"SOL": 90}, caps, 3600, now=1002.0 + 3601) == "ok"  # window fully rolled
    assert s.reserve("f", "6", {"USDC": 1}, caps, 3600, now=5000.0) == "cumulative_limit"  # no cap => deny


def test_replay_storage_unavailable_raises(tmp_path):
    db = tmp_path / "replay.db"
    db.write_bytes(b"this is not a sqlite database" * 100)
    with pytest.raises(pol.ReplayStoreUnavailable):
        pol.SQLiteReplayStore(str(db))


# ── control-plane separation ────────────────────────────────────────────────


def test_agent_runtime_never_imports_signer_policy():
    out = subprocess.run(["git", "grep", "-l", "-E", r"signer_policy", "--", "*.py"],
                         cwd=ROOT, capture_output=True, text=True).stdout.split()
    importers = {p for p in out if not p.startswith("tests/")}
    operator_and_signer_tools = {
        "security/signer_policy.py",
        "scripts/remote_signer_server.py",
        "scripts/signer_control_plane.py",
        "scripts/approve_operation.py",
        # Operator tool behind approve_operation --import-approval: it applies
        # the signer's own quorum rules (MIN_APPROVAL_THRESHOLD, operator keys).
        "scripts/offline_multisig.py",
        # Supervisor only passes the signer_policy.json file path via SIGNER_POLICY_FILE
        # env var when spawning remote_signer_server.py (must never import signer_policy).
        "scripts/watchdog.py",
    }
    assert importers <= operator_and_signer_tools, importers

    import ast
    watchdog_tree = ast.parse((ROOT / "scripts" / "watchdog.py").read_text(encoding="utf-8"))
    for node in ast.walk(watchdog_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert "signer_policy" not in alias.name, f"watchdog must not import signer_policy: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            names = [alias.name for alias in node.names]
            assert "signer_policy" not in mod and "signer_policy" not in names, (
                f"watchdog must not import signer_policy: from {mod} import {names}"
            )

    # Core agent runtime modules must NEVER import signer_policy
    agent_runtime_importers = {
        p for p in importers
        if not p.startswith("scripts/") and p != "security/signer_policy.py"
    }
    assert not agent_runtime_importers, f"Agent runtime must not import signer_policy: {agent_runtime_importers}"

    # Agent runtime modules and entrypoints must NEVER import approve_operation
    approve_importers = subprocess.run(
        ["git", "grep", "-l", "-E", r"approve_operation", "--", "*.py"],
        cwd=ROOT, capture_output=True, text=True
    ).stdout.split()
    agent_approve_offenders = {
        p for p in approve_importers
        if not p.startswith(("tests/", "scripts/"))
    }
    assert not agent_approve_offenders, f"Agent runtime must not import approve_operation: {agent_approve_offenders}"


def test_llm_self_coding_cannot_touch_the_policy():
    import agent_core.self_coding as sc

    for target in ("security/signer_policy.py", "security/signer_policy.example.json",
                   "scripts/remote_signer_server.py"):
        assert sc.is_financially_protected(target)
