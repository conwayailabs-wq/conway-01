"""L-5 regressions (2026-10): an ambiguous devnet send stays UNKNOWN.

Before: chain.devnet_tx signed and sent, and when the send raised (timeout,
lost answer) the row stayed PENDING_APPROVAL, so the next attempt rebuilt the
transfer with a NEW blockhash and could pay twice. Now the exact signed bytes,
signature and expiry height are reserved (SENDING) before the network sees
anything; a failure after that is UNKNOWN_RECOVERY, counted, never re-sent,
and resolved only by on-chain evidence or an explicit operator decision.

Hermetic: fake KMS (throwaway keypair), stubbed RPC, no network, no funds.
"""
import base64
import threading
import time
import uuid

import pytest
from solders.hash import Hash
from solders.keypair import Keypair
from solders.message import to_bytes_versioned
from solders.pubkey import Pubkey
from solders.transaction import VersionedTransaction

import chain.devnet_tx as dt
import chain.rpc as rpc
from config import config
from database import get_db
from guardrails import SPEND_COUNTED_STATUSES

RCPT = str(Pubkey.new_unique())


class FakeKMS:
    def __init__(self, barrier=None):
        self.kp, self.barrier, self.signed = Keypair(), barrier, 0

    def get_public_key(self):
        return str(self.kp.pubkey())

    def sign_transaction(self, tx_bytes):
        tx = VersionedTransaction.from_bytes(tx_bytes)
        sig = self.kp.sign_message(to_bytes_versioned(tx.message))
        self.signed += 1
        if self.barrier:
            self.barrier.wait(10)
        return bytes(VersionedTransaction.populate(tx.message, [sig]))


@pytest.fixture
def world(monkeypatch):
    w = {"kms": FakeKMS(), "sends": [], "blockhashes": 0, "send": None, "rpc": {}}

    def blockhash_info():
        w["blockhashes"] += 1
        return str(Hash.new_unique()), 1_000

    def send(signed):
        w["sends"].append(bytes(signed))
        if w["send"]:
            return w["send"](signed)
        return dt._first_signature(signed)

    def fake_rpc(url, method, params=None, timeout=8.0):
        answer = w["rpc"].get(method)
        if callable(answer):
            return answer(params)
        if answer is None:
            return {"ok": False, "error": "unreachable"}
        return answer

    monkeypatch.setattr(dt, "_require_devnet", lambda: None)
    monkeypatch.setattr(dt, "_kms", lambda: w["kms"])
    monkeypatch.setattr(dt, "_latest_blockhash_info", blockhash_info)
    monkeypatch.setattr(dt, "_send_raw_tx", send)
    monkeypatch.setattr(rpc, "rpc_call", fake_rpc)
    monkeypatch.setattr(config, "TX_CONFIRM_MAX_ATTEMPTS", 0)
    return w


def _staged():
    tx_id = f"l5_{uuid.uuid4().hex[:12]}"
    with get_db() as conn:
        conn.execute("INSERT INTO transactions (id, tx_type, amount, recipient, token, status, timestamp)"
                     " VALUES (?, 'SOL_TRANSFER', 0.01, ?, 'SOL', 'PENDING_APPROVAL', ?)", (tx_id, RCPT, time.time()))
        conn.commit()
    return tx_id


def _row(tx_id):
    with get_db() as conn:
        r = conn.execute("SELECT status, status_onchain, solana_signature, signed_tx_b64, last_valid_block_height,"
                         " tx_hash FROM transactions WHERE id = ?", (tx_id,)).fetchone()
    return dict(zip(("status", "onchain", "sig", "signed", "lvbh", "hash"), tuple(r)))


def _unknown(world, exc=TimeoutError("read timed out")):
    tx_id = _staged()

    def boom(signed):
        raise exc

    world["send"] = boom
    with pytest.raises(dt.DevnetSendOutcomeUnknown):
        dt.broadcast_transaction(tx_id)
    world["send"] = None
    return tx_id


# ── before / during / after the send ──────────────────────────────────────


def test_failure_before_any_send_leaves_the_row_untouched(world, monkeypatch):
    tx_id = _staged()
    monkeypatch.setattr(dt, "_latest_blockhash_info", lambda: (_ for _ in ()).throw(RuntimeError("rpc timeout")))
    with pytest.raises(RuntimeError, match="rpc timeout"):
        dt.broadcast_transaction(tx_id)
    assert _row(tx_id)["status"] == "PENDING_APPROVAL" and world["sends"] == []


def test_signing_failure_sends_nothing(world):
    tx_id = _staged()
    world["kms"].sign_transaction = lambda b: (_ for _ in ()).throw(RuntimeError("kms down"))
    with pytest.raises(RuntimeError, match="kms down"):
        dt.broadcast_transaction(tx_id)
    assert _row(tx_id)["status"] == "PENDING_APPROVAL" and world["sends"] == []


@pytest.mark.parametrize("exc", [TimeoutError("read timed out"), ConnectionResetError("reset"),
                                 RuntimeError("sendRawTransaction failed: timed out")])
def test_timeout_or_lost_answer_after_a_possible_send_is_unknown(world, exc):
    tx_id = _unknown(world, exc)
    row = _row(tx_id)
    assert row["status"] == "UNKNOWN_RECOVERY" and row["onchain"] == "INDETERMINATE_RECONCILIATION_REQUIRED"
    assert row["sig"] == dt._first_signature(world["sends"][0])
    assert base64.b64decode(row["signed"]) == world["sends"][0] and row["lvbh"] == 1_000
    assert row["status"] in SPEND_COUNTED_STATUSES               # still counts against the windows


def test_unexpected_rpc_signature_is_unknown(world):
    tx_id = _staged()
    world["send"] = lambda signed: "1" * 88
    with pytest.raises(dt.DevnetSendOutcomeUnknown):
        dt.broadcast_transaction(tx_id)
    assert _row(tx_id)["status"] == "UNKNOWN_RECOVERY"


def test_success_records_the_reserved_signature(world):
    tx_id = _staged()
    out = dt.broadcast_transaction(tx_id)
    row = _row(tx_id)
    assert out["status"] == "SUBMITTED" and row["status"] == "SUBMITTED" and row["hash"] == row["sig"]


def test_a_crash_between_reserve_and_send_leaves_a_counted_sending_row(world):
    tx_id = _staged()

    def crash(signed):
        raise KeyboardInterrupt  # not an Exception: simulates the process dying mid-send

    world["send"] = crash
    with pytest.raises(KeyboardInterrupt):
        dt.broadcast_transaction(tx_id)
    assert _row(tx_id)["status"] == "SENDING" and "SENDING" in SPEND_COUNTED_STATUSES
    with pytest.raises(dt.DevnetSendOutcomeUnknown):
        dt.broadcast_transaction(tx_id)


# ── no re-send, no rebuild ────────────────────────────────────────────────


def test_unknown_is_never_rebuilt_with_a_new_blockhash_or_resent(world):
    tx_id = _unknown(world)
    before = (world["blockhashes"], world["kms"].signed, len(world["sends"]))
    for _ in range(3):
        with pytest.raises(dt.DevnetSendOutcomeUnknown, match="never rebuilt or re-sent"):
            dt.broadcast_transaction(tx_id)
    assert (world["blockhashes"], world["kms"].signed, len(world["sends"])) == before
    with pytest.raises(dt.DevnetSendOutcomeUnknown):
        dt.approve_and_broadcast(tx_id, operator_authorized=True)


def test_concurrent_retries_send_at_most_once(world):
    world["kms"] = FakeKMS(barrier=threading.Barrier(2))
    tx_id, errors = _staged(), []

    def run():
        try:
            dt.broadcast_transaction(tx_id)
        except ValueError as exc:
            errors.append(str(exc))

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert len(world["sends"]) == 1 and len(errors) == 1 and "concurrent attempt refused" in errors[0]
    assert _row(tx_id)["status"] == "SUBMITTED"


# ── reconciliation ────────────────────────────────────────────────────────


def _status(item):
    return {"ok": True, "result": {"value": [item]}}


def test_reconcile_signature_landed(world):
    tx_id = _unknown(world)
    world["rpc"]["getSignatureStatuses"] = _status({"confirmationStatus": "finalized", "err": None})
    assert dt.reconcile_unknown(tx_id)["evidence"] == "signature_landed"
    assert _row(tx_id)["status"] == "SUBMITTED"


def test_reconcile_signature_failed_onchain(world):
    tx_id = _unknown(world)
    world["rpc"]["getSignatureStatuses"] = _status({"confirmationStatus": "finalized",
                                                    "err": {"InstructionError": [0, "Custom"]}})
    assert dt.reconcile_unknown(tx_id)["evidence"] == "signature_failed_onchain"
    assert _row(tx_id)["onchain"] == "FAILED_ONCHAIN"


def test_reconcile_processed_is_not_enough(world):
    tx_id = _unknown(world)
    world["rpc"]["getSignatureStatuses"] = _status({"confirmationStatus": "processed", "err": None})
    assert dt.reconcile_unknown(tx_id)["changed"] is False and _row(tx_id)["status"] == "UNKNOWN_RECOVERY"


def test_not_found_before_expiry_stays_unknown(world):
    tx_id = _unknown(world)
    world["rpc"]["getSignatureStatuses"] = _status(None)
    world["rpc"]["getBlockHeight"] = {"ok": True, "result": 1_000}         # == lastValidBlockHeight
    assert dt.reconcile_unknown(tx_id)["reason"] == "blockhash not expired yet"
    assert _row(tx_id)["status"] == "UNKNOWN_RECOVERY"


def test_not_found_after_finalized_expiry_is_proven_not_landed(world):
    tx_id = _unknown(world)
    asked = []
    world["rpc"]["getSignatureStatuses"] = lambda p: asked.append(p) or _status(None)
    world["rpc"]["getBlockHeight"] = lambda p: {"ok": True, "result": 1_001} if p == [{"commitment": "finalized"}] \
        else {"ok": False, "error": "wrong commitment"}
    out = dt.reconcile_unknown(tx_id)
    assert out["evidence"] == "expired_not_landed" and _row(tx_id)["onchain"] == "EXPIRED_NOT_LANDED"
    assert len(asked) == 2 and asked[0][1] == {"searchTransactionHistory": True}   # re-checked after expiry


def test_a_landing_seen_only_after_the_expiry_check_wins(world):
    tx_id = _unknown(world)
    answers = iter([_status(None), _status({"confirmationStatus": "confirmed", "err": None})])
    world["rpc"]["getSignatureStatuses"] = lambda p: next(answers)
    world["rpc"]["getBlockHeight"] = {"ok": True, "result": 5_000}
    assert dt.reconcile_unknown(tx_id)["evidence"] == "signature_landed"


@pytest.mark.parametrize("answers", [
    {},                                                                     # RPC unreachable
    {"getSignatureStatuses": {"ok": True, "result": {"value": []}}},        # malformed
    {"getSignatureStatuses": {"ok": True, "result": {"value": ["x"]}}},
    {"getSignatureStatuses": _status(None)},                                # no block height
    {"getSignatureStatuses": _status(None), "getBlockHeight": {"ok": True, "result": True}},
])
def test_missing_or_malformed_evidence_never_resolves(world, answers):
    tx_id = _unknown(world)
    world["rpc"].update(answers)
    assert dt.reconcile_unknown(tx_id)["changed"] is False
    assert _row(tx_id)["status"] == "UNKNOWN_RECOVERY"


def test_reconcile_ignores_rows_that_are_not_ambiguous(world):
    tx_id = _staged()
    assert dt.reconcile_unknown(tx_id) == {"tx_id": tx_id, "status": "PENDING_APPROVAL", "changed": False}


# ── operator resolution ───────────────────────────────────────────────────


def test_operator_resolution_is_explicit_and_audited(world):
    tx_id = _unknown(world)
    for bad in ({"outcome": "MAYBE", "operator": "op", "note": "n"},
                {"outcome": "NOT_LANDED", "operator": "", "note": "n"},
                {"outcome": "NOT_LANDED", "operator": "op", "note": " "}):
        with pytest.raises(ValueError):
            dt.resolve_unknown_by_operator(tx_id, bad.pop("outcome"), **bad)
    assert _row(tx_id)["status"] == "UNKNOWN_RECOVERY"
    out = dt.resolve_unknown_by_operator(tx_id, "NOT_LANDED", operator="op-1", note="explorer: absent")
    assert out["status"] == "FAILED" and _row(tx_id)["onchain"] == "OPERATOR_RESOLVED_NOT_LANDED"
    with pytest.raises(ValueError, match="not awaiting reconciliation"):
        dt.resolve_unknown_by_operator(tx_id, "LANDED", operator="op-1", note="again")
    with get_db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE log_type = 'DEVNET_TX_OPERATOR_RESOLVED'"
                            " AND details_json LIKE ?", (f"%{tx_id}%",)).fetchone()[0] == 1
