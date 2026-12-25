"""Signer SERVER tests (hardening step 1) — no real signer, no real key, no network.

The server module is imported with dotenv disabled so the operator's real
.secrets/.env is never loaded into the test process. All keys are EPHEMERAL,
generated per test; tokens are random per test. Nothing is broadcast.
"""

import base64
import hashlib
import importlib.util
import json
import logging
import re
import secrets
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from solders.address_lookup_table_account import AddressLookupTableAccount
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import Message, MessageV0
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.system_program import TransferParams, transfer
from solders.transaction import VersionedTransaction

from security import signer_policy as pol

ROOT = Path(__file__).resolve().parents[1]
SERVER_PATH = ROOT / "scripts" / "remote_signer_server.py"


@pytest.fixture(scope="module")
def srv():
    """Import the signer server WITHOUT loading the real .secrets/.env."""
    spec = importlib.util.spec_from_file_location("remote_signer_server_under_test", SERVER_PATH)
    mod = importlib.util.module_from_spec(spec)
    with patch("dotenv.load_dotenv", lambda *a, **k: False):
        spec.loader.exec_module(mod)
    return mod


# ── builders (ephemeral keys only) ──────────────────────────────────────────

SPL = Pubkey.from_string(pol.SPL_TOKEN_PROGRAM)
NETWORK = "solana-mainnet"


def honest_claims(tx_bytes, source):
    """What an honest client claims: exactly what the transaction does."""
    try:
        ins = pol.inspect_transaction(tx_bytes)
    except Exception:  # garbage tx: well-formed claims, inspection rejects later
        return {"network": NETWORK, "source": source, "programs": [], "destinations": [],
                "mints": [], "amounts": {}, "fingerprint": "0" * 64, "expires_at": int(time.time()) + 300}
    ixs = ins.instructions
    return {"network": NETWORK, "source": source,
            "programs": sorted({ix.program_id for ix in ixs}),
            "destinations": sorted({ix.destination for ix in ixs if ix.destination}),
            "mints": sorted({ix.mint for ix in ixs if ix.mint}),
            "amounts": pol.amounts_by_asset(ins), "fingerprint": ins.fingerprint,
            "expires_at": int(time.time()) + 300}


def _unsigned(msg) -> bytes:
    n = msg.header.num_required_signatures
    return bytes(VersionedTransaction.populate(msg, [Signature.default()] * n))


def sol_transfer(kp, to, lamports, v0=False, alt=None):
    ix = transfer(TransferParams(from_pubkey=kp.pubkey(), to_pubkey=to, lamports=lamports))
    bh = Hash.new_unique()
    if v0:
        return _unsigned(MessageV0.try_compile(kp.pubkey(), [ix], alt or [], bh))
    return _unsigned(Message.new_with_blockhash([ix], kp.pubkey(), bh))


def spl_transfer_checked(kp, src, mint, dst, amount, decimals=6):
    ix = Instruction(
        SPL,
        bytes([12]) + int(amount).to_bytes(8, "little") + bytes([decimals]),
        [AccountMeta(src, False, True), AccountMeta(mint, False, False),
         AccountMeta(dst, False, True), AccountMeta(kp.pubkey(), True, False)],
    )
    return _unsigned(Message.new_with_blockhash([ix], kp.pubkey(), Hash.new_unique()))


def custom_ix_tx(kp, program_id, data, extra_accounts=()):
    metas = [AccountMeta(kp.pubkey(), True, True)] + [AccountMeta(a, False, True) for a in extra_accounts]
    ix = Instruction(program_id, data, metas)
    return _unsigned(Message.new_with_blockhash([ix], kp.pubkey(), Hash.new_unique()))


class Ctx:
    """Signer-side world for one test: ephemeral wallet, recipient, mint, 2 operators."""

    def __init__(self):
        self.kp = Keypair()
        self.recipient = Pubkey.new_unique()
        self.src_token = Pubkey.new_unique()
        self.dst_token = Pubkey.new_unique()
        self.mint = Pubkey.new_unique()
        self.ops = [Ed25519PrivateKey.generate() for _ in range(2)]
        self.ops_b64 = [
            base64.b64encode(o.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
            for o in self.ops
        ]
        self.token = secrets.token_hex(32)
        self.store = pol.InMemoryReplayStore()
        self.cfg = pol.SignerPolicyConfig(
            signer_pubkey=str(self.kp.pubkey()),
            signing_enabled=True,
            network=NETWORK,
            allowed_programs=frozenset({pol.SYSTEM_PROGRAM, pol.SPL_TOKEN_PROGRAM}),
            allowed_instruction_kinds=frozenset({"system.transfer", "token.transfer_checked"}),
            allowed_recipients=frozenset({str(self.recipient), str(self.dst_token)}),
            allowed_source_accounts=frozenset({str(self.kp.pubkey()), str(self.src_token)}),
            allowed_mints=frozenset({str(self.mint)}),
            allowed_operation_types=frozenset({"transfer"}),
            # H-2: SOL caps cover transfers + the one-signature base fee the signer pays.
            max_amount_per_tx={"SOL": 1_000 + pol.LAMPORTS_PER_SIGNATURE, str(self.mint): 500},
            max_amount_per_window={"SOL": 10 * (1_000 + pol.LAMPORTS_PER_SIGNATURE), str(self.mint): 5_000},
            window_seconds=3_600,
            approval_threshold=2,
            operator_pubkeys_b64=frozenset(self.ops_b64),
            approval_max_ttl_seconds=600,
        )

    def deps(self, srv, **over):
        base = dict(auth_token=self.token, load_policy=lambda: self.cfg, replay_store=self.store,
                    load_keypair=lambda: self.kp, rate_limited=lambda ip: False, key_acl_ok=lambda: True)
        base.update(over)
        return srv.SignerDeps(**base)

    def approvals(self, tx_bytes, op_id, n=2, op_type="transfer"):
        ins = pol.inspect_transaction(tx_bytes)
        digest = pol.intent_digest(ins, op_id, op_type, NETWORK)
        exp = int(time.time()) + 300
        out = []
        for o, pub in list(zip(self.ops, self.ops_b64))[:n]:
            sig = o.sign(pol.approval_payload(digest, op_id, exp, ins.fingerprint))
            out.append({"operator_pubkey": pub, "expires_at": exp, "signature": base64.b64encode(sig).decode()})
        return out

    def body(self, tx_bytes, op_id=None, op_type="transfer", approvals=None, meta=True):
        op_id = op_id or f"op-{secrets.token_hex(6)}"
        params = [base64.b64encode(tx_bytes).decode()]
        if meta:
            params.append({"operation_id": op_id, "operation_type": op_type,
                           "approvals": self.approvals(tx_bytes, op_id, op_type=op_type) if approvals is None else approvals,
                           **honest_claims(tx_bytes, str(self.kp.pubkey()))})
        return json.dumps({"jsonrpc": "2.0", "id": "t", "method": "sign_raw_transaction", "params": params}).encode()

    def headers(self, token=None):
        return {"Authorization": f"Bearer {self.token if token is None else token}"}


def call(srv, ctx, body, headers=None, **dep_over):
    code, raw = srv.process_sign_request(headers if headers is not None else ctx.headers(), body, "127.0.0.1",
                                         ctx.deps(srv, **dep_over))
    return code, json.loads(raw)


# ── authentication ──────────────────────────────────────────────────────────


def test_key_acl_status_is_rechecked_on_each_call(srv, monkeypatch, tmp_path):
    """A once-positive ACL must not remain cached after permissions are revoked."""
    observed = iter([True, False])
    monkeypatch.setattr(pol, "key_acl_status", lambda _path: (next(observed), []))

    assert srv._live_key_acl_ok(False, str(tmp_path / "signer.key")) is True
    assert srv._live_key_acl_ok(False, str(tmp_path / "signer.key")) is False
    # Environment-sourced private keys can never pass the filesystem-ACL gate.
    assert srv._live_key_acl_ok(True, str(tmp_path / "signer.key")) is False


def test_auth_valid(srv):
    c = Ctx()
    code, out = call(srv, c, c.body(sol_transfer(c.kp, c.recipient, 10)))
    assert code == 200 and out["result"]["signature"]


def test_auth_invalid(srv):
    c = Ctx()
    body = c.body(sol_transfer(c.kp, c.recipient, 10))
    assert call(srv, c, body, headers=c.headers(secrets.token_hex(32)))[0] == 401
    assert call(srv, c, body, headers={})[0] == 401
    assert call(srv, c, body, auth_token="")[0] == 503  # no token configured => refuse


def test_no_partial_token_logging(srv, tmp_path, monkeypatch, caplog):
    env_tok, file_tok = secrets.token_hex(32), secrets.token_hex(32)
    (tmp_path / "signer_auth_token").write_text(file_tok, encoding="utf-8")
    monkeypatch.setenv("CONWAY_SECRETS_DIR", str(tmp_path))
    monkeypatch.setenv("SIGNER_AUTH_TOKEN", env_tok)
    with caplog.at_level(logging.DEBUG):
        srv._resolve_auth_token()  # drift path
        c = Ctx()
        call(srv, c, c.body(sol_transfer(c.kp, c.recipient, 10)), headers=c.headers(env_tok))
    text = caplog.text
    assert "DRIFT" in text
    for tok in (env_tok, file_tok, c.token):
        for k in (4, 6, 8):
            assert tok[:k] not in text
    launcher = (ROOT / "scripts" / "start_mainnet_signer.ps1").read_text(encoding="utf-8")
    assert "MAINNET_SIGNER_TOKEN=$AuthToken" not in launcher
    assert not re.search(r"(env_token|file_token|_AUTH_TOKEN)\[:\d+\]", SERVER_PATH.read_text(encoding="utf-8"))


# ── parsing ─────────────────────────────────────────────────────────────────


def test_transaction_parse(srv):
    c = Ctx()
    legacy = pol.inspect_transaction(sol_transfer(c.kp, c.recipient, 7))
    v0 = pol.inspect_transaction(sol_transfer(c.kp, c.recipient, 7, v0=True))
    assert legacy.version == "legacy" and v0.version == "v0"
    assert v0.message_bytes[0] == 0x80  # on-wire V0 prefix is part of what is signed
    for ins in (legacy, v0):
        assert ins.fingerprint == hashlib.sha256(ins.message_bytes).hexdigest()
        assert ins.fee_payer == str(c.kp.pubkey())
        ix = ins.instructions[0]
        assert (ix.kind, ix.amount, ix.destination) == ("system.transfer", 7, str(c.recipient))
    code, out = call(srv, c, c.body(b"\x01\x02\x03not-a-transaction", approvals=[]))
    assert (code, out["error"]) == (400, "malformed transaction")


def test_raw_serialized_transaction_without_metadata_rejected(srv):
    c = Ctx()
    code, out = call(srv, c, c.body(sol_transfer(c.kp, c.recipient, 10), meta=False))
    assert (code, out["error"]) == (400, "missing operation metadata")


def test_versioned_v0_transaction_signed_when_allowed(srv):
    c = Ctx()
    tx = sol_transfer(c.kp, c.recipient, 10, v0=True)
    code, out = call(srv, c, c.body(tx))
    assert code == 200
    sig = Signature.from_bytes(base64.b64decode(out["result"]["signature"]))
    assert sig.verify(c.kp.pubkey(), pol.inspect_transaction(tx).message_bytes)


def test_address_lookup_table_rejected_by_default(srv):
    c = Ctx()
    alt = AddressLookupTableAccount(key=Pubkey.new_unique(), addresses=[c.recipient])
    tx = sol_transfer(c.kp, c.recipient, 10, v0=True, alt=[alt])
    ins = pol.inspect_transaction(tx)
    assert ins.uses_address_lookup_tables and ins.unresolved_accounts
    code, out = call(srv, c, c.body(tx))
    assert code == 403
    assert "address_lookup_table_not_allowed" in out["reasons"] and "unresolved_accounts" in out["reasons"]


# ── policy ──────────────────────────────────────────────────────────────────


def _reasons(srv, c, tx, **kw):
    code, out = call(srv, c, c.body(tx, **kw))
    assert code == 403, out
    return out["reasons"]


def test_unsupported_program(srv):
    c = Ctx()
    assert "program_not_allowed" in _reasons(srv, c, custom_ix_tx(c.kp, Pubkey.new_unique(), b"\x01"))


def test_unsupported_instruction(srv):
    c = Ctx()
    allocate = (8).to_bytes(4, "little") + (0).to_bytes(8, "little")  # system.allocate
    r = _reasons(srv, c, custom_ix_tx(c.kp, Pubkey.from_string(pol.SYSTEM_PROGRAM), allocate))
    assert "instruction_not_allowed:system.allocate" in r


def test_unauthorized_recipient(srv):
    c = Ctx()
    assert "recipient_not_allowed" in _reasons(srv, c, sol_transfer(c.kp, Pubkey.new_unique(), 10))


def test_unauthorized_mint(srv):
    c = Ctx()
    tx = spl_transfer_checked(c.kp, c.src_token, Pubkey.new_unique(), c.dst_token, 10)
    assert "mint_not_allowed" in _reasons(srv, c, tx)


def test_amount_limit(srv):
    c = Ctx()
    assert "amount_over_limit" in _reasons(srv, c, sol_transfer(c.kp, c.recipient, 1_001))
    assert "amount_over_limit" in _reasons(srv, c, spl_transfer_checked(c.kp, c.src_token, c.mint, c.dst_token, 501))
    ok = spl_transfer_checked(c.kp, c.src_token, c.mint, c.dst_token, 500)
    assert call(srv, c, c.body(ok))[0] == 200


def test_authority_change_block(srv):
    c = Ctx()
    set_auth = bytes([6, 2, 1]) + bytes(Pubkey.new_unique())  # token.set_authority -> new owner
    tx = custom_ix_tx(c.kp, SPL, set_auth, extra_accounts=[c.src_token])
    assert any(r.startswith("authority_or_custody_change:token.set_authority") for r in _reasons(srv, c, tx))
    approve = bytes([4]) + (1).to_bytes(8, "little")  # token.approve (delegate)
    tx2 = custom_ix_tx(c.kp, SPL, approve, extra_accounts=[c.src_token, Pubkey.new_unique()])
    assert any("token.approve" in r for r in _reasons(srv, c, tx2))


def test_operation_type_not_allowed(srv):
    c = Ctx()
    assert "operation_type_not_allowed" in _reasons(srv, c, sol_transfer(c.kp, c.recipient, 10), op_type="swap")


def test_empty_default_policy_denies_everything(srv):
    c = Ctx()
    code, out = call(srv, c, c.body(sol_transfer(c.kp, c.recipient, 1)), load_policy=lambda: pol.SignerPolicyConfig())
    assert code == 403 and out["reasons"]


# ── replay ──────────────────────────────────────────────────────────────────


def test_duplicate_message_rejected(srv):
    c = Ctx()
    tx = sol_transfer(c.kp, c.recipient, 10)
    assert call(srv, c, c.body(tx, op_id="op-a"))[0] == 200
    code, out = call(srv, c, c.body(tx, op_id="op-b"))  # same message, new op id
    assert code == 409


def test_duplicate_operation_rejected(srv):
    c = Ctx()
    assert call(srv, c, c.body(sol_transfer(c.kp, c.recipient, 10), op_id="op-same"))[0] == 200
    code, _ = call(srv, c, c.body(sol_transfer(c.kp, c.recipient, 11), op_id="op-same"))  # new message, same op
    assert code == 409


# ── independent multisig ────────────────────────────────────────────────────


def test_multisig_missing(srv):
    c = Ctx()
    assert "multisig_missing" in _reasons(srv, c, sol_transfer(c.kp, c.recipient, 10), approvals=[])


def test_multisig_insufficient(srv):
    c = Ctx()
    tx = sol_transfer(c.kp, c.recipient, 10)
    one = c.approvals(tx, "op-x", n=1)
    assert "multisig_insufficient" in _reasons(srv, c, tx, op_id="op-x", approvals=one)


def test_multisig_approval_bound_to_exact_intent(srv):
    """Approvals bind the operation's EFFECT and the EXACT message (both decoded
    by the signer from the real bytes): the approved message passes; the same
    intent rebuilt with a fresh blockhash, or any other amount, recipient or
    operation id, does not."""
    c = Ctx()
    approved = sol_transfer(c.kp, c.recipient, 10)
    appr = c.approvals(approved, "op-y")
    other_amount = sol_transfer(c.kp, c.recipient, 11)
    assert "multisig_insufficient" in _reasons(srv, c, other_amount, op_id="op-y", approvals=appr)
    other_recipient = sol_transfer(c.kp, c.dst_token, 10)
    assert "multisig_insufficient" in _reasons(srv, c, other_recipient, op_id="op-y", approvals=appr)
    rebuilt = sol_transfer(c.kp, c.recipient, 10)           # new blockhash, same effect
    assert "multisig_insufficient" in _reasons(srv, c, rebuilt, op_id="op-y", approvals=appr)
    assert call(srv, c, c.body(approved, op_id="op-y", approvals=appr))[0] == 200   # the exact message
    assert "multisig_insufficient" in _reasons(srv, c, sol_transfer(c.kp, c.recipient, 10),
                                               op_id="op-z", approvals=appr)   # bound to the op id too


# ── fail-closed dependencies ────────────────────────────────────────────────


def test_policy_unavailable_fail_closed(srv):
    c = Ctx()

    def broken():
        raise pol.PolicyUnavailable("missing")

    code, out = call(srv, c, c.body(sol_transfer(c.kp, c.recipient, 10)), load_policy=broken)
    assert (code, out["error"]) == (503, "policy unavailable")
    with pytest.raises(pol.PolicyUnavailable):
        pol.load_policy_config(None)  # no SIGNER_POLICY_FILE configured => unavailable


def test_storage_unavailable_fail_closed(srv):
    c = Ctx()
    body = c.body(sol_transfer(c.kp, c.recipient, 10))
    assert call(srv, c, body, replay_store=None)[0] == 503

    class Broken(pol.ReplayStore):
        def reserve(self, fingerprint, operation_id, **kwargs):
            raise pol.ReplayStoreUnavailable("disk")

    assert call(srv, c, body, replay_store=Broken())[0] == 503


def test_real_server_dependencies_reject_every_request(srv):
    """The deps run() builds today: production policy loader + no replay store."""
    c = Ctx()
    code, _ = call(srv, c, c.body(sol_transfer(c.kp, c.recipient, 1)),
                   load_policy=lambda: pol.load_policy_config(None), replay_store=None)
    assert code == 503


def test_signer_not_a_required_signer_is_rejected(srv):
    c = Ctx()
    other = Keypair()
    tx = sol_transfer(other, c.recipient, 10)  # fee payer/signer is someone else
    assert "signer_not_required_signer" in _reasons(srv, c, tx)


# ── static security of the new code ─────────────────────────────────────────


def test_new_signer_code_has_no_network_broadcast_or_secret_output():
    import ast

    for path in (ROOT / "security" / "signer_policy.py", SERVER_PATH):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        imports = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        imports |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        # no network / RPC / broadcast / swap / hosted-LLM code paths
        assert not {"urlopen", "sendTransaction", "send_transaction", "send_raw_transaction"} & (names | attrs)
        assert not {m for m in imports if re.search(r"requests|httpx|urllib\.request|jupiter|solana\.rpc|openai", m)}
        assert not any("api.openai.com" in s or "OPENAI_API_KEY" in s for s in strings)
        # no print() / logging call may receive a token variable
        for call_node in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            fn = call_node.func
            is_log = isinstance(fn, ast.Attribute) and fn.attr in {"debug", "info", "warning", "error", "critical", "exception"}
            is_print = isinstance(fn, ast.Name) and fn.id == "print"
            if is_log or is_print:
                arg_names = {a.id for a in ast.walk(call_node) if isinstance(a, ast.Name)}
                assert not arg_names & {"_AUTH_TOKEN", "auth_token", "env_token", "file_token", "token"}, path.name

def test_signer_refuses_startup_when_sandbox_profile_is_present(srv, monkeypatch, caplog):
    monkeypatch.setattr(srv, "_sandbox_profile_present", lambda: True)
    assert srv.run() is False
    assert "sandbox.env is present" in caplog.text

def test_signer_bind_accepts_only_loopback_ip_literals(srv):
    assert srv._is_loopback_bind("127.0.0.1")
    assert srv._is_loopback_bind("127.0.0.2")
    for bind in ("0.0.0.0", "::", "::1", "[::1]", "localhost", "192.0.2.1", ""):
        assert not srv._is_loopback_bind(bind)


def test_signer_refuses_non_loopback_bind_before_loading_credentials(srv, monkeypatch, caplog):
    touched = []
    monkeypatch.setattr(srv, "_sandbox_profile_present", lambda: False)
    monkeypatch.setenv("SIGNER_BIND", "0.0.0.0")
    monkeypatch.setattr(srv, "_load_auth_token", lambda: touched.append("token"))
    monkeypatch.setattr(srv, "get_keypair", lambda: touched.append("key"))

    assert srv.run() is False
    assert touched == []
    assert "refusing startup before loading signer credentials" in caplog.text

