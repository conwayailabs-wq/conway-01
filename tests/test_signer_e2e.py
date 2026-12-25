"""Block 2 — signer END-TO-END, in-process, no network, ephemeral keys only.

agent (solana_adapter.confirm_transfer) -> finance.signing boundary -> approval
request -> operator approval tool -> RemoteSignerClient -> REAL signer pipeline
(inspection, claims, policy, multisig, replay) -> fake RPC broadcast -> states.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import secrets
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from solders.hash import Hash
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.system_program import TransferParams, transfer
from solders.message import Message, MessageV0
from solders.transaction import VersionedTransaction

from security import signer_policy as pol

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    with patch("dotenv.load_dotenv", lambda *a, **k: False):
        spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def srv():
    return _load("rss_e2e", "scripts/remote_signer_server.py")


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    import database

    db = tmp_path / "e2e.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    database.init_db()
    yield db


def _unsigned(msg):
    return bytes(VersionedTransaction.populate(msg, [Signature.default()] * msg.header.num_required_signatures))


# ── parity: the client and the signer compute the same intent ─────────────


def test_client_and_signer_agree_on_intent_digest():
    from security.remote_signer import describe_transaction, intent_digest_for

    kp, to = Keypair(), Pubkey.new_unique()
    ix = transfer(TransferParams(from_pubkey=kp.pubkey(), to_pubkey=to, lamports=12345))
    for msg in (Message.new_with_blockhash([ix], kp.pubkey(), Hash.new_unique()),
                MessageV0.try_compile(kp.pubkey(), [ix], [], Hash.new_unique())):
        tx = _unsigned(msg)
        ins = pol.inspect_transaction(tx)
        assert intent_digest_for(tx, "op", "transfer", "solana-devnet") == pol.intent_digest(ins, "op", "transfer", "solana-devnet")
        assert describe_transaction(tx)["amounts"] == pol.amounts_by_asset(ins)
    # blockhash does not change the intent; the amount does
    a = _unsigned(Message.new_with_blockhash([ix], kp.pubkey(), Hash.new_unique()))
    b = _unsigned(Message.new_with_blockhash([ix], kp.pubkey(), Hash.new_unique()))
    c = _unsigned(Message.new_with_blockhash([transfer(TransferParams(from_pubkey=kp.pubkey(), to_pubkey=to, lamports=1))],
                                             kp.pubkey(), Hash.new_unique()))
    assert intent_digest_for(a, "op", "t", "n") == intent_digest_for(b, "op", "t", "n") != intent_digest_for(c, "op", "t", "n")


# ── full chain ─────────────────────────────────────────────────────────────


class World:
    """Ephemeral treasury key, 2 ephemeral operators, a signer policy that
    allows ONE thing: a USDC transferChecked from the treasury ATA to the
    recipient ATA, within caps."""

    def __init__(self, monkeypatch):
        from config import config
        from finance import solana_adapter as sa

        self.kp = Keypair()
        self.recipient = Pubkey.new_unique()
        self.mint = Pubkey.from_string(config.USDC_MINT)
        self.src_ata = sa.get_associated_token_address(self.kp.pubkey(), self.mint)
        self.dst_ata = sa.get_associated_token_address(self.recipient, self.mint)
        self.ops = [Ed25519PrivateKey.generate() for _ in range(2)]
        self.ops_b64 = [base64.b64encode(o.public_key().public_bytes(serialization.Encoding.Raw,
                                                                      serialization.PublicFormat.Raw)).decode() for o in self.ops]
        self.token = secrets.token_hex(32)
        self.store = pol.InMemoryReplayStore()
        self.cfg = pol.SignerPolicyConfig(
            signer_pubkey=str(self.kp.pubkey()), signing_enabled=True, network=config.NETWORK,
            allowed_programs=frozenset({pol.SPL_TOKEN_PROGRAM}),
            allowed_instruction_kinds=frozenset({"token.transfer_checked"}),
            allowed_recipients=frozenset({str(self.dst_ata)}), allowed_source_accounts=frozenset({str(self.src_ata)}),
            allowed_mints=frozenset({str(self.mint)}), allowed_operation_types=frozenset({"usdc_transfer"}),
            # H-2: a token transfer still costs the signer its SOL fee (one signature).
            max_amount_per_tx={str(self.mint): 5_000_000, "SOL": pol.LAMPORTS_PER_SIGNATURE},
            max_amount_per_window={str(self.mint): 20_000_000, "SOL": 100 * pol.LAMPORTS_PER_SIGNATURE},
            window_seconds=3600, approval_threshold=2, operator_pubkeys_b64=frozenset(self.ops_b64),
            approval_max_ttl_seconds=900)
        self.sent = []
        for k, v in {"MAINNET_SIGNER_URL": "https://signer.example.com", "MAINNET_SIGNER_PUBKEY": str(self.kp.pubkey()),
                     "MAINNET_SIGNER_TOKEN": self.token, "ALLOW_ONCHAIN_BROADCAST": True}.items():
            monkeypatch.setattr(config, k, v, raising=False)
        monkeypatch.setattr("security.remote_signer.is_internal_network_url", lambda url: False)

    def deps(self, srv):
        return srv.SignerDeps(auth_token=self.token, load_policy=lambda: self.cfg, replay_store=self.store,
                              load_keypair=lambda: self.kp, rate_limited=lambda ip: False, key_acl_ok=lambda: True)

    def wire(self, srv, monkeypatch, send_raises=None, blockhash_valid=None, block_height=None,
             first_block=0, history="absent"):
        """blockhash_valid: isBlockhashValid value (None = RPC error);
        block_height: finalized height (None = RPC error); first_block: first
        available block (None = RPC error); history: absent | found | error | malformed.
        Every getLatestBlockhash returns a NEW lastValidBlockHeight (1000, 1001, ...)."""
        world = self
        world.rpc_log = []

        class Resp:
            def __init__(self, d): self.d = d
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return self.d

        def fake_urlopen(req, timeout=0):
            code, raw = srv.process_sign_request(dict(req.headers), req.data, "127.0.0.1", world.deps(srv))
            if code != 200:
                import urllib.error
                raise urllib.error.HTTPError(req.full_url, code, raw.decode(), {}, None)
            return Resp(raw)

        class FakeClient:
            def __init__(self, *a, **k): pass
            async def get_account_info(self, *a, **k):
                return type("R", (), {"value": object()})()      # recipient ATA exists
            async def get_latest_blockhash(self, *a, **k):
                world.issued_heights = getattr(world, "issued_heights", [])
                lvbh = 1000 + len(world.issued_heights)
                world.issued_heights.append(lvbh)
                return type("R", (), {"value": type("V", (), {"blockhash": Hash.new_unique(),
                                                              "last_valid_block_height": lvbh})()})()
            async def send_transaction(self, tx, *a, **k):
                if send_raises:
                    raise send_raises
                world.sent.append(tx)
                return type("R", (), {"value": tx.signatures[0]})()
            async def send_rpc_request(self, request, result_type, **k):   # real AsyncClient API
                assert request.method == "isBlockhashValid"
                if blockhash_valid is None:
                    raise RuntimeError("rpc unavailable")
                return {"context": {"slot": 1}, "value": blockhash_valid}
            async def get_block_height(self, commitment=None):
                world.rpc_log.append(("get_block_height", str(commitment)))
                if block_height is None:
                    raise RuntimeError("rpc unavailable")
                return type("R", (), {"value": block_height})()
            async def get_first_available_block(self):
                world.rpc_log.append(("get_first_available_block",))
                if first_block is None:
                    raise RuntimeError("rpc unavailable")
                return type("R", (), {"value": first_block})()
            async def get_signature_statuses(self, sigs, search_transaction_history=False):
                world.rpc_log.append(("get_signature_statuses", search_transaction_history))
                if history == "error":
                    raise RuntimeError("history unavailable")
                if history == "malformed":
                    return type("R", (), {"value": "not-a-list"})()
                status = object() if history == "found" else None
                return type("R", (), {"value": [status]})()
            async def close(self): pass

        monkeypatch.setattr("security.remote_signer.urlopen_no_redirect", fake_urlopen)
        monkeypatch.setattr("solana.rpc.async_api.AsyncClient", FakeClient)

    def adapter(self):
        from finance.solana_adapter import SolanaAdapter
        from security.remote_signer import RemoteSignerClient

        a = SolanaAdapter()
        a._key_manager = RemoteSignerClient()
        return a

    def approve_all(self, op_id):
        from config import config

        approve = _load("approve_tool", "scripts/approve_operation.py").approve
        for o in self.ops:
            approve(op_id, o, ttl=600, network=config.NETWORK)


def test_end_to_end_transfer_requires_approval_then_signs_and_records(srv, fresh_db, monkeypatch):
    from finance import signing

    w = World(monkeypatch)
    w.wire(srv, monkeypatch)
    ad = w.adapter()
    with pytest.raises(signing.ApprovalRequired):
        ad.confirm_transfer(1.5, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_e2e_1")
    assert w.sent == [] and signing.operation_state("tx_e2e_1") == "AWAITING_APPROVAL"

    w.approve_all("tx_e2e_1")                       # operators approve the INTENT
    sig = ad.confirm_transfer(1.5, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_e2e_1")  # fresh blockhash
    assert len(w.sent) == 1 and sig == str(w.sent[0].signatures[0])
    tx = w.sent[0]
    assert tx.signatures[0].verify(w.kp.pubkey(), bytes(tx.message))   # legacy message: signed bytes = message
    assert signing.operation_state("tx_e2e_1") == "BROADCAST"
    fp = pol.inspect_transaction(bytes(tx)).fingerprint
    assert w.store.get_state(fp) == pol.BROADCAST    # signer replay state followed the report

    with pytest.raises(signing.SigningRefused, match="replay prevented"):
        ad.confirm_transfer(1.5, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_e2e_1")
    assert len(w.sent) == 1


def test_approval_for_one_amount_cannot_authorize_another(srv, fresh_db, monkeypatch):
    from finance import signing

    w = World(monkeypatch)
    w.wire(srv, monkeypatch)
    ad = w.adapter()
    with pytest.raises(signing.ApprovalRequired):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_amt")
    w.approve_all("tx_amt")
    with pytest.raises(signing.SigningRefused):
        ad.confirm_transfer(2.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_amt")
    assert w.sent == []


def test_intent_mismatch_is_refused_before_the_signer(srv, fresh_db, monkeypatch):
    from finance import signing
    from security.remote_signer import RemoteSignerClient

    w = World(monkeypatch)
    calls = []
    monkeypatch.setattr("security.remote_signer.urlopen_no_redirect", lambda *a, **k: calls.append(1))
    kp = w.kp
    ix = transfer(TransferParams(from_pubkey=kp.pubkey(), to_pubkey=Pubkey.new_unique(), lamports=10))
    tx = _unsigned(Message.new_with_blockhash([ix], kp.pubkey(), Hash.new_unique()))
    with pytest.raises(signing.SigningRefused, match="intent mismatch"):
        signing.sign_for_operation(RemoteSignerClient(), tx, operation_type="sol_transfer",
                                   expected={"destinations": [str(w.recipient)], "amounts": {"SOL": 10}})
    assert calls == []


def test_ambiguous_broadcast_becomes_unknown_and_is_never_retried(srv, fresh_db, monkeypatch):
    from finance import signing

    w = World(monkeypatch)
    w.wire(srv, monkeypatch, send_raises=TimeoutError("rpc timeout after send"))
    ad = w.adapter()
    with pytest.raises(signing.ApprovalRequired):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_unk")
    w.approve_all("tx_unk")
    with pytest.raises(TimeoutError):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_unk")
    assert signing.operation_state("tx_unk") == "UNKNOWN"
    with pytest.raises(signing.SigningRefused, match="replay prevented"):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_unk")
    # the signer also halts everything until an operator resolves the UNKNOWN
    assert w.store.recovery_pending()


_EXPIRED_PREFLIGHT = ("SendTransactionPreflightFailureMessage { message: \"Transaction simulation failed: "
                      "Blockhash not found\", data: RpcSimulateTransactionResult { err: Some(BlockhashNotFound) } }")


def _row(op_id, table="signer_operations", col="last_valid_block_height"):
    from database import get_db
    with get_db() as conn:
        r = conn.execute(f"SELECT {col} FROM {table} WHERE operation_id = ?", (op_id,)).fetchone()
    return r[0] if r else None


def test_late_approval_with_expired_blockhash_is_expired_not_unknown(srv, fresh_db, monkeypatch):
    """Approvals bind the exact message, blockhash included. An approval that
    arrives after the blockhash died ends as EXPIRED ONLY with the full proof
    (height of THAT message, finalized height past it, invalid at node, usable
    history without the signature) -- and then it does not halt the signer."""
    from finance import signing

    w = World(monkeypatch)
    w.wire(srv, monkeypatch, send_raises=RuntimeError(_EXPIRED_PREFLIGHT), blockhash_valid=False,
           block_height=5000, first_block=0, history="absent")
    ad = w.adapter()
    with pytest.raises(signing.ApprovalRequired):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_late")
    w.approve_all("tx_late")
    with pytest.raises(RuntimeError, match="BlockhashNotFound"):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_late")
    assert signing.operation_state("tx_late") == "EXPIRED"
    assert not w.store.recovery_pending()                     # the signer is NOT halted
    # The height used is the one filed WITH the approved bytes (first build),
    # never the one returned for the rebuilt transaction.
    assert w.issued_heights[:2] == [1000, 1001]
    assert _row("tx_late", "signer_approval_requests") == 1000 == _row("tx_late")
    assert ("get_block_height", "finalized") in w.rpc_log
    assert ("get_signature_statuses", True) in w.rpc_log      # searchTransactionHistory=true
    with pytest.raises(signing.SigningRefused, match="replay prevented"):   # never re-signed
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_late")

    # A new operation still goes through end to end.
    w.wire(srv, monkeypatch)
    with pytest.raises(signing.ApprovalRequired):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_after")
    w.approve_all("tx_after")
    ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_after")
    assert len(w.sent) == 1 and signing.operation_state("tx_after") == "BROADCAST"


_FULL_PROOF = dict(blockhash_valid=False, block_height=5000, first_block=0, history="absent")


@pytest.mark.parametrize("missing", [
    dict(blockhash_valid=True),            # node says VALID
    dict(blockhash_valid=None),            # isBlockhashValid RPC error
    dict(blockhash_valid="yes"),           # malformed answer
    dict(block_height=1000),               # height == lastValidBlockHeight
    dict(block_height=999),                # height below the limit
    dict(block_height=None),               # getBlockHeight RPC error
    dict(first_block=900),                 # history does not cover the validity window
    dict(first_block=None),                # getFirstAvailableBlock RPC error
    dict(history="found"),                 # signature present in history
    dict(history="error"),                 # history query failed
    dict(history="malformed"),             # malformed status answer
], ids=["valid", "validity_rpc_error", "validity_malformed", "height_equal", "height_below",
        "height_rpc_error", "history_not_covering", "first_block_rpc_error", "signature_found",
        "history_error", "history_malformed"])
def test_any_missing_expiry_evidence_keeps_unknown(srv, fresh_db, monkeypatch, missing):
    """No RPC failure and no partial evidence (BlockhashNotFound + false alone,
    height not past the limit, unusable history, signature seen) ever yields
    EXPIRED: the operation stays UNKNOWN for reconciliation, signer in recovery."""
    from finance import signing

    w = World(monkeypatch)
    w.wire(srv, monkeypatch, send_raises=RuntimeError(_EXPIRED_PREFLIGHT), **{**_FULL_PROOF, **missing})
    ad = w.adapter()
    with pytest.raises(signing.ApprovalRequired):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_amb")
    w.approve_all("tx_amb")
    with pytest.raises(RuntimeError):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_amb")
    assert signing.operation_state("tx_amb") == "UNKNOWN"
    assert w.store.recovery_pending()


def test_old_request_without_last_valid_height_stays_unknown(srv, fresh_db, monkeypatch):
    """A request filed before heights were recorded has NULL: never inferred from
    a different blockhash (e.g. the rebuild's), so EXPIRED cannot be proven."""
    from database import get_db
    from finance import signing

    w = World(monkeypatch)
    w.wire(srv, monkeypatch, send_raises=RuntimeError(_EXPIRED_PREFLIGHT), **_FULL_PROOF)
    ad = w.adapter()
    with pytest.raises(signing.ApprovalRequired):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_old")
    with get_db() as conn:                                     # simulate a pre-change request
        conn.execute("UPDATE signer_approval_requests SET last_valid_block_height = NULL "
                     "WHERE operation_id = 'tx_old'")
        conn.commit()
    w.approve_all("tx_old")
    with pytest.raises(RuntimeError):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_old")
    assert _row("tx_old") is None                              # nothing invented
    assert signing.operation_state("tx_old") == "UNKNOWN"
    assert not any(e[0] == "get_block_height" for e in w.rpc_log)   # no proof attempted without it


def test_schema_upgrade_keeps_existing_records(tmp_path, monkeypatch):
    """Existing DBs: new nullable columns are added; rows are kept as they were
    (no bulk EXPIRED, no invented heights)."""
    import sqlite3

    import database
    from finance import signing

    db = tmp_path / "old.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE signer_operations (operation_id TEXT PRIMARY KEY, operation_type TEXT NOT NULL,"
                " network TEXT NOT NULL, intent_digest TEXT NOT NULL, fingerprint TEXT, signature TEXT,"
                " state TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,"
                " detail TEXT NOT NULL DEFAULT '')")
    con.execute("CREATE TABLE signer_approval_requests (operation_id TEXT PRIMARY KEY, intent_digest TEXT NOT NULL,"
                " intent_json TEXT NOT NULL, created_at REAL NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING')")
    con.execute("INSERT INTO signer_operations VALUES ('op_old','t','n','d','fp','sig','UNKNOWN',1,1,'x')")
    con.execute("INSERT INTO signer_approval_requests VALUES ('op_old','d','{}',1,'PENDING')")
    con.commit()
    con.close()
    signing.ensure_schema()
    signing.ensure_schema()                                    # idempotent
    con = sqlite3.connect(db)
    ops = {r[1] for r in con.execute("PRAGMA table_info(signer_operations)")}
    reqs = {r[1] for r in con.execute("PRAGMA table_info(signer_approval_requests)")}
    assert "last_valid_block_height" in ops
    assert {"tx_b64", "message_fingerprint", "last_valid_block_height"} <= reqs
    assert con.execute("SELECT state, detail, last_valid_block_height FROM signer_operations").fetchall() \
        == [("UNKNOWN", "x", None)]
    assert con.execute("SELECT status, tx_b64, last_valid_block_height FROM signer_approval_requests").fetchall() \
        == [("PENDING", None, None)]


def test_policy_refusal_is_recorded_and_nothing_is_broadcast(srv, fresh_db, monkeypatch):
    from finance import signing

    w = World(monkeypatch)
    w.wire(srv, monkeypatch)
    w.cfg = pol.SignerPolicyConfig(**{**w.cfg.__dict__, "allowed_recipients": frozenset()})   # recipient not allowed
    ad = w.adapter()
    with pytest.raises(signing.ApprovalRequired):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_pol")
    w.approve_all("tx_pol")
    with pytest.raises(signing.SigningRefused):
        ad.confirm_transfer(1.0, str(w.recipient), tx_type="USDC_TRANSFER", operation_id="tx_pol")
    assert w.sent == [] and signing.operation_state("tx_pol") == "REJECTED"


def test_signer_health_reports_gate_without_secrets(srv, monkeypatch):
    w = World(monkeypatch)
    w.wire(srv, monkeypatch)
    from security.remote_signer import RemoteSignerClient

    h = RemoteSignerClient().health()
    assert h["gate"] == "OPEN" and h["reasons"] == [] and h["network"] == w.cfg.network
    w.cfg = pol.SignerPolicyConfig(**{**w.cfg.__dict__, "signing_enabled": False})
    h = RemoteSignerClient().health()
    assert h["gate"] == "CLOSED" and "signing_disabled_by_policy" in h["reasons"]
    assert w.token not in json.dumps(h)


def test_swaps_are_refused_by_the_signer_until_a_decoder_exists(srv, fresh_db, monkeypatch):
    """Jupiter/AMM programs are not decodable by the signer -> refused (fail-closed)."""
    from finance import signing
    from security.remote_signer import RemoteSignerClient

    w = World(monkeypatch)
    w.wire(srv, monkeypatch)
    from solders.instruction import AccountMeta, Instruction

    jup = Pubkey.from_string("JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4")
    ix = Instruction(jup, b"\x01\x02", [AccountMeta(w.kp.pubkey(), True, True)])
    tx = _unsigned(Message.new_with_blockhash([ix], w.kp.pubkey(), Hash.new_unique()))
    with pytest.raises(signing.ApprovalRequired):
        signing.sign_for_operation(RemoteSignerClient(), tx, operation_type="swap", operation_id="swap_1")
    from config import config

    tool = _load("approve_tool2", "scripts/approve_operation.py")
    for o in w.ops:   # the operator tool cannot interpret the program: nothing to approve
        with pytest.raises(tool.IntentMismatch, match="cannot be interpreted safely"):
            tool.approve("swap_1", o, network=config.NETWORK)
    with pytest.raises(signing.ApprovalRequired):
        signing.sign_for_operation(RemoteSignerClient(), tx, operation_type="swap", operation_id="swap_1")
    assert w.sent == []


_ISVALID_RAW = {
    True: '{"jsonrpc":"2.0","id":"1","result":{"context":{"slot":5},"value":true}}',
    False: '{"jsonrpc":"2.0","id":"1","result":{"context":{"slot":5},"value":false}}',
    "rpc_error": '{"jsonrpc":"2.0","id":"1","error":{"code":-32601,"message":"Method not found"}}',
    "invalid": '{"jsonrpc":"2.0","id":"1","result":{"context":{"slot":5},"value":"yes"}}',
    "no_value": '{"jsonrpc":"2.0","id":"1","result":{"context":{"slot":5}}}',
}
_ISVALID_EXPECTED = {True: "VALID", False: "INVALID_AT_NODE", "rpc_error": "UNKNOWN", "invalid": "UNKNOWN",
                     "no_value": "UNKNOWN"}


def _real_client_answering(raw):
    """A REAL solana-py AsyncClient whose HTTP transport returns `raw` (no network):
    request building, envelope parsing and JSON-RPC errors are solana-py's own."""
    from unittest.mock import AsyncMock

    from solana.rpc.async_api import AsyncClient

    client = AsyncClient("http://127.0.0.1:1")
    client._provider.make_request_unparsed = AsyncMock(return_value=raw)
    return client


def _sent_body(client):
    req = client._provider.make_request_unparsed.call_args.args[0]
    return json.loads(req.to_json())


@pytest.mark.parametrize("case", list(_ISVALID_RAW))
def test_blockhash_validity_true_false_error_invalid(case):
    """isBlockhashValid through the real client, three distinct outcomes:
    VALID (true), INVALID_AT_NODE (false: invalid OR unknown to the node, never
    proof of expiry), UNKNOWN (RPC error / malformed / missing value)."""
    import asyncio

    from finance.solana_adapter import _blockhash_validity

    kp = Keypair()
    tx = VersionedTransaction.from_bytes(_unsigned(Message.new_with_blockhash(
        [transfer(TransferParams(from_pubkey=kp.pubkey(), to_pubkey=Pubkey.new_unique(), lamports=1))],
        kp.pubkey(), Hash.new_unique())))
    client = _real_client_answering(_ISVALID_RAW[case])
    got = asyncio.run(_blockhash_validity(client, tx.message.recent_blockhash))
    assert got == _ISVALID_EXPECTED[case]
    body = _sent_body(client)
    assert body["method"] == "isBlockhashValid"
    assert body["params"] == [str(tx.message.recent_blockhash), {"commitment": "processed"}]


def test_expiry_evidence_not_gathered_for_other_errors():
    import asyncio

    from finance.solana_adapter import _expiry_evidence

    kp = Keypair()
    tx = VersionedTransaction.from_bytes(_unsigned(Message.new_with_blockhash(
        [transfer(TransferParams(from_pubkey=kp.pubkey(), to_pubkey=Pubkey.new_unique(), lamports=1))],
        kp.pubkey(), Hash.new_unique())))
    client = _real_client_answering(_ISVALID_RAW[False])
    assert asyncio.run(_expiry_evidence(client, tx, TimeoutError("rpc timeout"))) is None
    client._provider.make_request_unparsed.assert_not_called()
