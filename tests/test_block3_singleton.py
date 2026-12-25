"""Block 3 — one execution authority. Isolated temp DB, no network."""
from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    import database

    db = tmp_path / "b3.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    monkeypatch.setattr(database, "_DB_FILE", str(db), raising=False)
    database.init_db()
    yield db


def _loop():
    from agent_core.autonomy_loop import AutonomyLoop

    return AutonomyLoop(runner=mock.Mock())


def _expire_main_lease():
    from database import get_db

    with get_db() as conn:
        conn.execute("UPDATE scheduling_authority SET lease_until = ? WHERE id = 1", (time.time() - 1,))
        conn.commit()


def test_only_one_owner_holds_authority_and_handoff_after_expiry(fresh_db):
    a, b = _loop(), _loop()
    assert a._hold_legacy_authority() is True
    assert b._hold_legacy_authority() is False          # live lease held by A -> B passive
    assert a._hold_legacy_authority() is True           # A renews
    _expire_main_lease()                                 # A died / stalled
    assert b._hold_legacy_authority() is True           # B takes over
    assert a._hold_legacy_authority() is False          # A can no longer renew


def test_graceful_stop_releases_only_its_own_lease(fresh_db):
    a, b, c = _loop(), _loop(), _loop()
    assert a._hold_legacy_authority() is True
    b._sched_authority_acquired = True           # a non-owner "releasing" must not affect A
    b._release_legacy_authority()
    assert c._hold_legacy_authority() is False
    a.stop()                                     # A stops gracefully -> its lease is expired at once
    assert c._hold_legacy_authority() is True


def test_no_duplicate_productive_cycle_across_owners(fresh_db):
    from agent_core.scheduling_authority import begin_productive_cycle, end_productive_cycle

    a, b = _loop(), _loop()
    a._hold_legacy_authority()
    cyc = begin_productive_cycle(a._sched_owner_id, a._sched_generation, lease_duration_s=900)
    assert cyc
    _expire_main_lease()
    assert b._hold_legacy_authority() is True
    assert begin_productive_cycle(b._sched_owner_id, b._sched_generation) is None   # A's cycle still active
    assert end_productive_cycle(cyc, a._sched_owner_id, a._sched_generation) is True
    assert begin_productive_cycle(b._sched_owner_id, b._sched_generation) is not None


def test_generation_fence_revokes_the_old_owner(fresh_db):
    from agent_core.scheduling_authority import (AuthorityRevokedException, assert_scheduling_authority,
                                                 transfer_scheduling_authority)

    a = _loop()
    a._hold_legacy_authority()
    assert_scheduling_authority(a._sched_owner_id, a._sched_generation)
    transfer_scheduling_authority("LEGACY")                           # administrative cutover
    with pytest.raises(AuthorityRevokedException):
        assert_scheduling_authority(a._sched_owner_id, a._sched_generation)


def test_crashed_cycle_goes_to_unknown_recovery_and_is_never_auto_resolved(fresh_db):
    from agent_core.scheduling_authority import (begin_productive_cycle, get_authority_state,
                                                 resolve_active_cycle_recovery)
    from database import get_db

    a, b = _loop(), _loop()
    a._hold_legacy_authority()
    cyc = begin_productive_cycle(a._sched_owner_id, a._sched_generation, lease_duration_s=900)
    with get_db() as conn:            # A crashes mid-cycle: both leases lapse
        conn.execute("UPDATE scheduling_authority SET lease_until = ?, cycle_lease_until = ? WHERE id = 1",
                     (time.time() - 1, time.time() - 1))
        conn.commit()
    assert b._hold_legacy_authority() is True
    assert get_authority_state()["active_cycle_status"] == "UNKNOWN_RECOVERY"
    assert begin_productive_cycle(b._sched_owner_id, b._sched_generation) is None    # blocked until an operator decides
    assert b._hold_legacy_authority() is True
    assert get_authority_state()["active_cycle_status"] == "UNKNOWN_RECOVERY"         # renewals never clear it
    assert resolve_active_cycle_recovery(cyc, "reconciled_clean", "operator") is True
    assert begin_productive_cycle(b._sched_owner_id, b._sched_generation) is not None


def test_passive_loop_runs_no_cycle(fresh_db, monkeypatch):
    a, b = _loop(), _loop()
    a._hold_legacy_authority()
    ran = []
    monkeypatch.setattr(b, "_run_cycle", lambda *x: ran.append(1))
    monkeypatch.setattr(b, "_handle_autonomy_gate", lambda: False)
    monkeypatch.setattr("agent_core.autonomy_loop.get_agent", lambda aid: {})
    monkeypatch.setattr("agent_core.autonomy_loop.is_legacy_mode", lambda: True)
    monkeypatch.setattr("agent_core.autonomy_loop.time.sleep", lambda s: setattr(b, "_stop_event", True))
    b._run()
    assert ran == [] and b._idle_reason.startswith("PASSIVE: scheduling")


def test_watchdog_never_resolves_financial_state():
    src = (ROOT / "scripts" / "watchdog.py").read_text(encoding="utf-8")
    for forbidden in ("resolve_active_cycle_recovery", "resolve_unknown", "UPDATE transactions", "UPDATE trade_proposals",
                      "signer_operations", "transfer_scheduling_authority", "mark_broadcast", "sign_for_operation"):
        assert forbidden not in src, forbidden


def test_same_operation_cannot_be_signed_twice_concurrently(fresh_db):
    from solders.hash import Hash
    from solders.keypair import Keypair
    from solders.message import Message
    from solders.pubkey import Pubkey
    from solders.signature import Signature
    from solders.system_program import TransferParams, transfer
    from solders.transaction import VersionedTransaction

    from finance import signing

    kp = Keypair()

    class LocalKM:   # devnet-style local key: no remote replay store behind it
        def get_public_key(self):
            return str(kp.pubkey())

        def sign_transaction(self, tx_bytes):
            time.sleep(0.05)
            tx = VersionedTransaction.from_bytes(tx_bytes)
            return bytes(VersionedTransaction(tx.message, [kp]))

    to = Pubkey.new_unique()

    def build():
        ix = transfer(TransferParams(from_pubkey=kp.pubkey(), to_pubkey=to, lamports=5))
        msg = Message.new_with_blockhash([ix], kp.pubkey(), Hash.new_unique())
        return bytes(VersionedTransaction.populate(msg, [Signature.default()]))

    results = []
    barrier = threading.Barrier(4)

    def worker():
        barrier.wait()
        try:
            signing.sign_for_operation(LocalKM(), build(), operation_type="sol_transfer", operation_id="op_same")
            results.append("signed")
        except signing.SigningRefused:
            results.append("refused")

    ts = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert results.count("signed") == 1 and results.count("refused") == 3


def test_reconciliation_refresh_is_single_flight_and_off_by_default_off_mainnet(fresh_db, monkeypatch):
    from config import config
    from finance import reconciliation_job as rj

    monkeypatch.setattr(config, "RECONCILIATION_AUTO_REFRESH", None, raising=False)
    assert rj.run_reconciliation_refresh_safe()["reason"] == "disabled"           # devnet: off
    gate = threading.Event()
    calls = []
    monkeypatch.setattr(rj, "_run_refresh", lambda db, cache: (calls.append(db), gate.wait(2), rj._LOCK.release()))
    assert rj.run_reconciliation_refresh_safe(force=True)["started"] is True
    assert rj.run_reconciliation_refresh_safe(force=True)["reason"] == "already running"
    gate.set()
    time.sleep(0.2)
    assert len(calls) == 1
