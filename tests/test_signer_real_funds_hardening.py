"""Real-funds hardening of the remote signer: metadata claims verified against
the decoded transaction, replay state machine (PREPARED / SIGNED / BROADCAST /
UNKNOWN_RECOVERY / REJECTED / EXPIRED), signing gate and key ACL evaluation.

No real signer, no real key, no network, no broadcast: ephemeral keys only,
all control-plane files in pytest's tmp dir. The key ACL live check reads ACL
METADATA of the operator's key file only (never its content).
"""

import base64
import json
import os
import secrets
import sys
from pathlib import Path

import pytest
from solders.pubkey import Pubkey

from security import signer_policy as pol
from test_signer_server_policy import (  # noqa: F401  (srv is a fixture)
    NETWORK, Ctx, custom_ix_tx, honest_claims, sol_transfer, spl_transfer_checked, srv,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "security" / "signer_policy.example.json"


class KeySpy:
    """load_keypair stand-in that records whether the key was ever touched."""

    def __init__(self, kp):
        self.kp, self.called = kp, False

    def __call__(self):
        self.called = True
        return self.kp


def body(c, tx, op_id=None, drop=(), **claim_over):
    op_id = op_id or f"op-{secrets.token_hex(6)}"
    meta = {"operation_id": op_id, "operation_type": "transfer", "approvals": c.approvals(tx, op_id),
            **honest_claims(tx, str(c.kp.pubkey()))}
    meta.update(claim_over)
    for k in drop:
        meta.pop(k)
    return json.dumps({"jsonrpc": "2.0", "id": "t", "method": "sign_raw_transaction",
                       "params": [base64.b64encode(tx).decode(), meta]}).encode()


def run(srv, c, raw_body, spy=None, **over):
    spy = spy or KeySpy(c.kp)
    over.setdefault("load_keypair", spy)
    code, raw = srv.process_sign_request(c.headers(), raw_body, "127.0.0.1", c.deps(srv, **over))
    return code, json.loads(raw), spy


def report(srv, c, op_id, fp, outcome, store=None):
    b = json.dumps({"jsonrpc": "2.0", "id": "r", "method": "report_outcome",
                    "params": [{"operation_id": op_id, "fingerprint": fp, "outcome": outcome}]}).encode()
    code, raw = srv.process_sign_request(c.headers(), b, "127.0.0.1", c.deps(srv, **({"replay_store": store} if store else {})))
    return code, json.loads(raw)


# ── policy ──────────────────────────────────────────────────────────────────


def test_policy_missing_rejects(srv, tmp_path):
    c = Ctx()
    code, out, spy = run(srv, c, body(c, sol_transfer(c.kp, c.recipient, 10)),
                         load_policy=lambda: pol.load_policy_config(str(tmp_path / "absent.json")))
    assert (code, out["error"]) == (503, "policy unavailable") and not spy.called


@pytest.mark.parametrize("content", ["{not json", json.dumps({"version": 1, "evil": True}),
                                     json.dumps({"version": 1, "network": 5})])
def test_policy_invalid_rejects(srv, tmp_path, content):
    p = tmp_path / "signer_policy.json"
    p.write_text(content, encoding="utf-8")
    c = Ctx()
    code, out, spy = run(srv, c, body(c, sol_transfer(c.kp, c.recipient, 10)),
                         load_policy=lambda: pol.load_policy_config(str(p)))
    assert (code, out["error"]) == (503, "policy unavailable") and not spy.called


def test_committed_example_policy_denies_everything(srv, tmp_path):
    p = tmp_path / "signer_policy.json"
    p.write_bytes(EXAMPLE.read_bytes())
    c = Ctx()
    code, out, spy = run(srv, c, body(c, sol_transfer(c.kp, c.recipient, 10)),
                         load_policy=lambda: pol.load_policy_config(str(p)))
    assert code == 403 and "signing_disabled_by_policy" in out["reasons"] and not spy.called


# ── replay storage ──────────────────────────────────────────────────────────


def test_replay_storage_unavailable_rejects(srv, tmp_path):
    bad = tmp_path / "replay.db"
    bad.write_bytes(b"not a sqlite database" * 200)
    with pytest.raises(pol.ReplayStoreUnavailable):
        pol.SQLiteReplayStore(str(bad))

    class DownAtHealth(pol.InMemoryReplayStore):
        def health_check(self):
            raise pol.ReplayStoreUnavailable("disk")

    class DownAtReserve(pol.InMemoryReplayStore):
        def reserve(self, *a, **k):
            raise pol.ReplayStoreUnavailable("disk")

    c = Ctx()
    for store in (None, DownAtHealth(), DownAtReserve()):
        code, _, spy = run(srv, c, body(c, sol_transfer(c.kp, c.recipient, 10)), replay_store=store)
        assert code == 503 and not spy.called


def test_legacy_replay_schema_is_refused(tmp_path):
    import sqlite3

    db = tmp_path / "replay.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE operations (fingerprint TEXT PRIMARY KEY, operation_id TEXT, "
                "first_seen REAL, signed_at REAL, status TEXT)")
    con.commit()
    con.close()
    with pytest.raises(pol.ReplayStoreUnavailable, match="incompatible"):
        pol.SQLiteReplayStore(str(db))


def test_replay_rejected_even_after_restart(srv, tmp_path):
    c = Ctx()
    db = str(tmp_path / "replay.db")
    tx = sol_transfer(c.kp, c.recipient, 10)
    b = body(c, tx, op_id="op-1")
    assert run(srv, c, b, replay_store=pol.SQLiteReplayStore(db))[0] == 200
    code, _, spy = run(srv, c, b, replay_store=pol.SQLiteReplayStore(db))  # "restart"
    assert code == 409 and not spy.called


def test_prepared_is_recorded_before_the_key_is_touched(srv, tmp_path):
    c = Ctx()
    store = pol.SQLiteReplayStore(str(tmp_path / "replay.db"))
    tx = sol_transfer(c.kp, c.recipient, 10)
    fp = pol.inspect_transaction(tx).fingerprint
    seen = {}

    def load_key():
        seen["state_when_key_loaded"] = store.get_state(fp)
        return c.kp

    assert run(srv, c, body(c, tx), replay_store=store, load_keypair=load_key)[0] == 200
    assert seen["state_when_key_loaded"] == pol.PREPARED and store.get_state(fp) == pol.SIGNED


# ── metadata ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("key", pol.REQUIRED_META_KEYS)
def test_metadata_missing_rejects(srv, key):
    c = Ctx()
    code, out, spy = run(srv, c, body(c, sol_transfer(c.kp, c.recipient, 10), drop=(key,)))
    assert (code, out["error"]) == (400, "missing operation metadata") and not spy.called


@pytest.mark.parametrize("over", [{"amounts": "10"}, {"programs": "x"}, {"network": ""}, {"amounts": {"SOL": -1}}])
def test_metadata_malformed_rejects(srv, over):
    c = Ctx()
    code, out, spy = run(srv, c, body(c, sol_transfer(c.kp, c.recipient, 10), **over))
    assert (code, out["error"]) == (400, "invalid operation metadata") and not spy.called


@pytest.mark.parametrize("over,reason", [
    ({"amounts": {"SOL": 9}}, "amounts_mismatch"),
    ({"destinations": [str(Pubkey.new_unique())]}, "destinations_mismatch"),
    ({"programs": [pol.SPL_TOKEN_PROGRAM]}, "programs_mismatch"),
    ({"mints": [str(Pubkey.new_unique())]}, "mints_mismatch"),
    ({"network": "solana-devnet"}, "network_mismatch"),
    ({"source": str(Pubkey.new_unique())}, "source_mismatch"),
])
def test_metadata_inconsistent_with_transaction_rejects(srv, over, reason):
    c = Ctx()
    code, out, spy = run(srv, c, body(c, sol_transfer(c.kp, c.recipient, 10), **over))
    assert code == 403 and reason in out["reasons"] and not spy.called


def test_fingerprint_mismatch_rejects(srv):
    c = Ctx()
    tx, other = sol_transfer(c.kp, c.recipient, 10), sol_transfer(c.kp, c.recipient, 10)
    code, out, spy = run(srv, c, body(c, tx, fingerprint=pol.inspect_transaction(other).fingerprint))
    assert code == 403 and "fingerprint_mismatch" in out["reasons"] and not spy.called


def test_signer_does_not_trust_claims_that_hide_the_real_recipient(srv):
    """Client claims an allowed recipient; the real tx pays someone else."""
    c = Ctx()
    thief = Pubkey.new_unique()
    code, out, spy = run(srv, c, body(c, sol_transfer(c.kp, thief, 10), destinations=[str(c.recipient)]))
    assert code == 403 and {"destinations_mismatch", "recipient_not_allowed"} <= set(out["reasons"])
    assert not spy.called


# ── allowlists and limits (with honest metadata) ────────────────────────────


def test_program_destination_mint_and_limit_rejections(srv):
    c = Ctx()
    cases = [
        (custom_ix_tx(c.kp, Pubkey.new_unique(), b"\x01"), "program_not_allowed"),
        (sol_transfer(c.kp, Pubkey.new_unique(), 10), "recipient_not_allowed"),
        (spl_transfer_checked(c.kp, c.src_token, Pubkey.new_unique(), c.dst_token, 10), "mint_not_allowed"),
        (sol_transfer(c.kp, c.recipient, 1_001), "amount_over_limit"),
    ]
    for tx, reason in cases:
        code, out, spy = run(srv, c, body(c, tx))
        assert code == 403 and reason in out["reasons"] and not spy.called, reason


def test_cumulative_limit_rejects(srv):
    c = Ctx()
    for _ in range(10):  # 10 x 1000 = the 10_000 window cap
        assert run(srv, c, body(c, sol_transfer(c.kp, c.recipient, 1_000)))[0] == 200
    code, out, spy = run(srv, c, body(c, sol_transfer(c.kp, c.recipient, 1)))
    assert code == 403 and out["reasons"] == ["cumulative_limit_exceeded"] and not spy.called


# ── UNKNOWN_RECOVERY ────────────────────────────────────────────────────────


def test_unknown_recovery_is_never_reexecuted(srv, tmp_path):
    db = str(tmp_path / "replay.db")
    s1 = pol.SQLiteReplayStore(db)
    assert s1.reserve("fp-1", "op-1") == "ok"          # crash before signing completed
    s2 = pol.SQLiteReplayStore(db)                      # restart
    assert s2.recover_interrupted() == 1
    assert s2.get_state("fp-1") == pol.UNKNOWN_RECOVERY
    # halts ALL new signing, and the same op can never be reserved again
    assert s2.reserve("fp-2", "op-2") == "recovery_pending"
    for bad in (pol.PREPARED, pol.SIGNED, pol.BROADCAST):
        with pytest.raises(pol.InvalidTransition):
            s2.transition("fp-1", bad)                  # no automatic way out
    with pytest.raises(pol.InvalidTransition):
        s2.resolve_unknown("fp-1", pol.EXPIRED, "  ")   # operator must give a note
    with pytest.raises(pol.InvalidTransition):
        s2.resolve_unknown("fp-1", pol.SIGNED, "x")     # only terminal states
    s2.resolve_unknown("fp-1", pol.EXPIRED, "checked explorer: never landed")
    assert s2.reserve("fp-1", "op-1") == "duplicate"    # resolved != retryable
    assert s2.reserve("fp-1", "op-9") == "duplicate"
    assert s2.reserve("fp-3", "op-3") == "ok"


def test_unknown_recovery_blocks_the_pipeline(srv, tmp_path):
    c = Ctx()
    store = pol.SQLiteReplayStore(str(tmp_path / "replay.db"))
    assert store.reserve("fp-x", "op-x") == "ok"
    store.transition("fp-x", pol.UNKNOWN_RECOVERY)
    code, out, spy = run(srv, c, body(c, sol_transfer(c.kp, c.recipient, 10)), replay_store=store)
    assert code == 503 and "unknown_recovery_pending" in out["reasons"] and not spy.called


def test_signing_exception_goes_to_unknown_recovery(srv, tmp_path, monkeypatch):
    c = Ctx()
    store = pol.SQLiteReplayStore(str(tmp_path / "replay.db"))
    tx = sol_transfer(c.kp, c.recipient, 10)

    def boom(kp, msg):
        raise RuntimeError("hsm glitch")

    monkeypatch.setattr(srv, "sign_message_bytes", boom)
    code, out, _ = run(srv, c, body(c, tx), replay_store=store)
    assert code == 500 and "result" not in out
    assert store.get_state(pol.inspect_transaction(tx).fingerprint) == pol.UNKNOWN_RECOVERY


def test_signature_withheld_when_signed_state_cannot_be_recorded(srv):
    c = Ctx()

    class NoDurableSigned(pol.InMemoryReplayStore):
        def transition(self, fingerprint, new_state, **kw):
            if new_state == pol.SIGNED:
                raise pol.ReplayStoreUnavailable("disk full")
            return super().transition(fingerprint, new_state, **kw)

    store = NoDurableSigned()
    tx = sol_transfer(c.kp, c.recipient, 10)
    code, out, _ = run(srv, c, body(c, tx), replay_store=store)
    assert code == 500 and "result" not in out and "signature" not in json.dumps(out)
    assert store.get_state(pol.inspect_transaction(tx).fingerprint) == pol.UNKNOWN_RECOVERY


def test_report_outcome_moves_forward_only(srv):
    c = Ctx()
    tx = sol_transfer(c.kp, c.recipient, 10)
    fp = pol.inspect_transaction(tx).fingerprint
    assert run(srv, c, body(c, tx, op_id="op-r"))[0] == 200
    assert report(srv, c, "op-other", fp, "BROADCAST")[0] == 409   # wrong op id
    assert report(srv, c, "op-r", fp, "SIGNED")[0] == 400          # not reportable
    assert report(srv, c, "op-r", fp, "BROADCAST")[0] == 200
    assert c.store.get_state(fp) == pol.BROADCAST
    assert report(srv, c, "op-r", fp, "EXPIRED")[0] == 409         # terminal
    assert run(srv, c, body(c, tx, op_id="op-r2"))[0] == 409        # never re-signed


# ── signing gate: OFF unless EVERY precondition holds ───────────────────────


def _cfg(c, **over):
    from dataclasses import replace

    return lambda: replace(c.cfg, **over)


@pytest.mark.parametrize("label", [
    "acl_false", "acl_raises", "no_auth", "no_store", "signing_disabled",
    "no_network", "no_multisig", "no_limits", "policy_unavailable", "acl_default",
])
def test_signing_stays_off_when_any_precondition_fails(srv, label):
    c = Ctx()

    def raise_():
        raise RuntimeError("acl probe failed")

    def no_policy():
        raise pol.PolicyUnavailable("missing")

    over = {
        "acl_false": {"key_acl_ok": lambda: False},
        "acl_raises": {"key_acl_ok": raise_},
        "no_auth": {"auth_token": ""},
        "no_store": {"replay_store": None},
        "signing_disabled": {"load_policy": _cfg(c, signing_enabled=False)},
        "no_network": {"load_policy": _cfg(c, network="")},
        "no_multisig": {"load_policy": _cfg(c, approval_threshold=0)},
        "no_limits": {"load_policy": _cfg(c, max_amount_per_window={})},
        "policy_unavailable": {"load_policy": no_policy},
        "acl_default": {},
    }[label]
    spy = KeySpy(c.kp)
    b = body(c, sol_transfer(c.kp, c.recipient, 10))
    if label == "acl_default":  # SignerDeps built WITHOUT key_acl_ok => closed
        deps = srv.SignerDeps(auth_token=c.token, load_policy=lambda: c.cfg, replay_store=c.store,
                              load_keypair=spy, rate_limited=lambda ip: False)
        code, raw = srv.process_sign_request(c.headers(), b, "127.0.0.1", deps)
        out = json.loads(raw)
    else:
        code, out, _ = run(srv, c, b, spy=spy, **over)
    assert code != 200 and "result" not in out and not spy.called, (label, code, out)


def test_gate_reports_every_missing_precondition():
    reasons = set(pol.signing_gate("", pol.SignerPolicyConfig(), None, False))
    assert {"auth_not_configured", "signing_disabled_by_policy", "network_not_configured",
            "signer_pubkey_not_configured", "multisig_not_configured",
            "allowlists_or_limits_not_configured", "replay_store_unavailable",
            "key_acl_not_hardened"} <= reasons
    assert "policy_unavailable" in pol.signing_gate("t", None, pol.InMemoryReplayStore(), True)


# ── key ACL (Option B) ──────────────────────────────────────────────────────

SIGNER_SID = "S-1-5-21-1-2-3-1010"
HARDENED = {
    "process_sid": SIGNER_SID, "process_is_admin": False,
    "objects": [
        {"name": d, "owner_sid": pol.SID_ADMINISTRATORS, "entries": [
            {"sid": pol.SID_SYSTEM, "type": "Allow", "rights": "FullControl"},
            {"sid": pol.SID_ADMINISTRATORS, "type": "Allow", "rights": "FullControl"},
            {"sid": SIGNER_SID, "type": "Allow", "rights": "ReadAndExecute, Synchronize"}]}
        for d in ("conway-secrets", "signer.key")],
}


def _mut(fn):
    facts = json.loads(json.dumps(HARDENED))
    fn(facts)
    return pol.evaluate_key_acl(facts)


def test_key_acl_evaluation():
    assert pol.evaluate_key_acl(HARDENED) == ()
    assert any("grants_other_principal:S-1-5-11" in r for r in _mut(
        lambda f: f["objects"][1]["entries"].append({"sid": "S-1-5-11", "type": "Allow", "rights": "Modify"})))
    assert "signer_process_is_administrator" in _mut(lambda f: f.update(process_is_admin=True))
    assert any("owner_not_system_or_administrators" in r for r in _mut(
        lambda f: f["objects"][1].update(owner_sid="S-1-5-21-9-9-9-1001")))
    assert any("signer_account_can_modify" in r for r in _mut(
        lambda f: f["objects"][1]["entries"][2].update(rights="Modify, Synchronize")))
    assert any("signer_account_has_no_access" in r for r in _mut(
        lambda f: f["objects"][1]["entries"].pop(2)))
    assert "acl_facts_missing" in _mut(lambda f: f.update(objects=[]))


LIVE_KEY = Path(os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets") / "signer.key"


@pytest.mark.skipif(sys.platform != "win32" or not LIVE_KEY.exists(), reason="operator machine only")
def test_live_key_acl_is_not_hardened_for_this_account():
    """Metadata only. The test process runs as the agent/IDE account: the gate
    must stay closed for it, before AND after Option B."""
    ok, reasons = pol.key_acl_status(str(LIVE_KEY))
    assert ok is False and reasons


# ── the agent / self-coding cannot touch the policy ─────────────────────────


def test_agent_and_self_coding_cannot_modify_the_policy():
    import agent_core.self_coding as sc
    from config import config

    for target in ("security/signer_policy.py", "security/signer_policy.example.json",
                   "security/remote_signer.py", "scripts/remote_signer_server.py",
                   "scripts/signer_control_plane.py"):
        assert sc.is_financially_protected(target), target
    for attr in ("SIGNER_POLICY_FILE", "SIGNER_REPLAY_DB", "SIGNER_POLICY_SHA256"):
        assert not hasattr(config, attr), attr
    # outside the signer process and isolated operator tools, no agent code even names the control-plane settings
    allowed = {
        "scripts/remote_signer_server.py",
        "scripts/signer_control_plane.py",
        "security/signer_policy.py",
        "scripts/approve_operation.py",
        "scripts/watchdog.py",
    }
    offenders = []
    skip_dirs = {
        "venv", ".venv", "tests", ".git", "__pycache__", "node_modules",
        ".pytest_cache", ".pytest_tmp", "backups", "backup_12b5",
        "solana-release", "native", "temp_automaton", "archive", "reports",
    }
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        for fname in filenames:
            if not fname.endswith(".py"):
                continue
            p = Path(dirpath) / fname
            rel = p.relative_to(ROOT).as_posix()
            if rel.startswith(("venv/", ".venv/", "tests/", ".git/")) or rel in allowed:
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
            if any(k in text for k in ("SIGNER_POLICY_FILE", "SIGNER_REPLAY_DB", "SIGNER_POLICY_SHA256")):
                offenders.append(rel)
    assert not offenders, offenders

    # Confirm that agent runtime entrypoints and modules never import scripts/approve_operation.py
    import subprocess
    approve_importers = subprocess.run(
        ["git", "grep", "-l", "-E", r"approve_operation", "--", "*.py"],
        cwd=ROOT, capture_output=True, text=True
    ).stdout.split()
    agent_approve_offenders = {
        p for p in approve_importers
        if not p.startswith(("tests/", "scripts/"))
    }
    assert not agent_approve_offenders, f"Agent runtime must not import approve_operation: {agent_approve_offenders}"
    # the loader refuses any policy file inside the agent repo
    with pytest.raises(pol.PolicyUnavailable, match="inside the agent repository"):
        pol.load_policy_config(str(EXAMPLE))


# ── client <-> signer agreement ─────────────────────────────────────────────


def test_client_fingerprint_matches_signer_decoding():
    from security.remote_signer import message_fingerprint

    c = Ctx()
    for tx in (sol_transfer(c.kp, c.recipient, 7), sol_transfer(c.kp, c.recipient, 7, v0=True)):
        assert message_fingerprint(tx) == pol.inspect_transaction(tx).fingerprint


def test_client_metadata_is_accepted_by_the_signer_end_to_end(srv, monkeypatch):
    """The client's real payload, fed to the real pipeline (no network)."""
    from config import config
    from security.remote_signer import RemoteSignerClient, SignOperation

    c = Ctx()
    tx = sol_transfer(c.kp, c.recipient, 10)
    monkeypatch.setattr(config, "MAINNET_SIGNER_URL", "https://signer.example.com")
    monkeypatch.setattr(config, "MAINNET_SIGNER_PUBKEY", str(c.kp.pubkey()))
    monkeypatch.setattr(config, "MAINNET_SIGNER_TOKEN", c.token, raising=False)
    monkeypatch.setattr("security.remote_signer.is_internal_network_url", lambda url: False)

    class Resp:
        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self.data

    def fake_urlopen(req, timeout=0):
        code, raw = srv.process_sign_request(dict(req.headers), req.data, "127.0.0.1", c.deps(srv))
        assert code == 200, raw
        return Resp(raw)

    monkeypatch.setattr("security.remote_signer.urlopen_no_redirect", fake_urlopen)
    fp = pol.inspect_transaction(tx).fingerprint
    op = SignOperation(operation_id="op-e2e", operation_type="transfer", network=NETWORK,
                       source=str(c.kp.pubkey()), programs=(pol.SYSTEM_PROGRAM,),
                       destinations=(str(c.recipient),), mints=(), amounts={"SOL": 10},
                       approvals=tuple(c.approvals(tx, "op-e2e")))
    signed = RemoteSignerClient().sign_transaction(tx, operation=op)
    from solders.transaction import VersionedTransaction

    assert VersionedTransaction.from_bytes(signed).signatures[0].verify(
        c.kp.pubkey(), pol.inspect_transaction(tx).message_bytes)
    assert c.store.get_state(fp) == pol.SIGNED
