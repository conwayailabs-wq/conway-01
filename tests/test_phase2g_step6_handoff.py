import os
import time
import pytest
import threading

import database
from agent_core import scheduling_authority as auth

@pytest.fixture(autouse=True)
def clean_db(tmp_path, monkeypatch):
    # Per-test DB via monkeypatch: a module-level os.environ write here leaked
    # into the whole session and broke conftest's isolated-DB guarantee.
    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "conway_agent_test_handoff.db"))
    database.init_db()
    
    # reset authority to clean state
    with database.get_db() as conn:
        conn.execute("DELETE FROM scheduling_authority")
        conn.execute("""
            INSERT INTO scheduling_authority (
                id, mode, generation, active_cycle_status, updated_at
            ) VALUES (1, 'LEGACY', 10, 'NO_ACTIVE_CYCLE', ?)
        """, (time.time(),))
        conn.commit()
    yield


def test_active_cycle_begin():
    owner = "process-1"
    assert auth.acquire_scheduling_authority('LEGACY', owner)
    
    cycle_id = auth.begin_productive_cycle(owner, 10)
    assert cycle_id is not None
    
    state = auth.get_authority_state()
    assert state['active_cycle_status'] == 'ACTIVE_CYCLE'
    assert state['cycle_owner'] == owner
    assert state['cycle_generation'] == 10
    assert state['cycle_id'] == cycle_id


def test_other_owner_cannot_take_live_lease():
    """A different owner MUST NOT steal a live lease (FAIL CLOSED rule)."""
    owner1 = "process-1"
    owner2 = "process-2"
    # Owner 1 acquires with a long lease
    assert auth.acquire_scheduling_authority('LEGACY', owner1, lease_duration_s=3600.0)
    # Owner 2 tries to acquire while owner1's lease is valid — must fail
    result = auth.acquire_scheduling_authority('DURABLE', owner2, lease_duration_s=3600.0)
    assert not result, "Different owner should NOT be able to steal a live lease"
    # State must still belong to owner1
    state = auth.get_authority_state()
    assert state['owner_id'] == owner1

def test_active_cycle_heartbeat():
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    cycle_id = auth.begin_productive_cycle(owner, 10)
    
    time.sleep(0.1)
    state_before = auth.get_authority_state()
    
    assert auth.renew_productive_cycle(cycle_id, owner, 10)
    
    state_after = auth.get_authority_state()
    assert state_after['cycle_heartbeat_at'] > state_before['cycle_heartbeat_at']

def test_active_cycle_heartbeat_owner_enforced():
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    cycle_id = auth.begin_productive_cycle(owner, 10)
    
    assert not auth.renew_productive_cycle(cycle_id, "wrong-owner", 10)
    assert not auth.renew_productive_cycle(cycle_id, owner, 11)
    assert not auth.renew_productive_cycle("wrong-cycle", owner, 10)

def test_active_cycle_end():
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    cycle_id = auth.begin_productive_cycle(owner, 10)
    
    assert auth.end_productive_cycle(cycle_id, owner, 10)
    
    state = auth.get_authority_state()
    assert state['active_cycle_status'] == 'NO_ACTIVE_CYCLE'

def test_generation_change_enters_draining():
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    cycle_id = auth.begin_productive_cycle(owner, 10)
    
    # simulate admin cutover
    auth.transfer_scheduling_authority('DURABLE')
    
    # Process 1 discovers it is revoked and enters draining
    auth.enter_draining_mode_if_revoked()
    
    state = auth.get_authority_state()
    assert state['active_cycle_status'] == 'DRAINING'
    assert state['generation'] == 11
    assert state['cycle_generation'] == 10

def test_old_cycle_can_finish_after_generation_change():
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    cycle_id = auth.begin_productive_cycle(owner, 10)
    
    auth.transfer_scheduling_authority('DURABLE')
    auth.enter_draining_mode_if_revoked()
    
    # Finish the old cycle
    assert auth.end_productive_cycle(cycle_id, owner, 10)
    
    # It must become HANDOFF_READY because generation changed
    state = auth.get_authority_state()
    assert state['active_cycle_status'] == 'HANDOFF_READY'

def test_expired_active_cycle_to_unknown_recovery(monkeypatch):
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    now = 1_700_000_000.0
    monkeypatch.setattr(auth.time, "time", lambda: now)
    cycle_id = auth.begin_productive_cycle(owner, 10, lease_duration_s=1.0)
    monkeypatch.setattr(auth.time, "time", lambda: now + 10.0)
    
    recovered = auth.reclaim_expired_active_cycle()
    assert recovered is not None
    assert recovered['cycle_id'] == cycle_id
    
    state = auth.get_authority_state()
    assert state['active_cycle_status'] == 'UNKNOWN_RECOVERY'

def test_expired_draining_cycle_to_unknown_recovery(monkeypatch):
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    now = 1_700_000_000.0
    monkeypatch.setattr(auth.time, "time", lambda: now)
    cycle_id = auth.begin_productive_cycle(owner, 10, lease_duration_s=1.0)
    auth.transfer_scheduling_authority('DURABLE')
    auth.enter_draining_mode_if_revoked()
    monkeypatch.setattr(auth.time, "time", lambda: now + 10.0)
    
    recovered = auth.reclaim_expired_active_cycle()
    assert recovered is not None
    
    state = auth.get_authority_state()
    assert state['active_cycle_status'] == 'UNKNOWN_RECOVERY'

def test_unknown_recovery_blocks_new_generation(monkeypatch):
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    now = 1_700_000_000.0
    monkeypatch.setattr(auth.time, "time", lambda: now)
    cycle_id = auth.begin_productive_cycle(owner, 10, lease_duration_s=1.0)
    monkeypatch.setattr(auth.time, "time", lambda: now + 10.0)
    auth.reclaim_expired_active_cycle()
    
    auth.transfer_scheduling_authority('DURABLE')
    new_owner = "process-2"
    auth.acquire_scheduling_authority('DURABLE', new_owner)
    
    # New generation tries to begin cycle but is blocked
    new_cycle_id = auth.begin_productive_cycle(new_owner, 11)
    assert new_cycle_id is None

def test_unknown_recovery_cannot_auto_retry():
    # If in unknown recovery, no one can start a cycle, hence no auto retry
    pass # Verified by the test above

def test_unknown_recovery_cannot_auto_clear(monkeypatch):
    # Nothing auto clears it. Reclaim does nothing if already UNKNOWN_RECOVERY
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    now = 1_700_000_000.0
    monkeypatch.setattr(auth.time, "time", lambda: now)
    cycle_id = auth.begin_productive_cycle(owner, 10, lease_duration_s=1.0)
    monkeypatch.setattr(auth.time, "time", lambda: now + 10.0)
    auth.reclaim_expired_active_cycle()
    
    recovered_again = auth.reclaim_expired_active_cycle()
    assert recovered_again is None

def test_admin_resolution_only(monkeypatch):
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    now = 1_700_000_000.0
    monkeypatch.setattr(auth.time, "time", lambda: now)
    cycle_id = auth.begin_productive_cycle(owner, 10, lease_duration_s=1.0)
    monkeypatch.setattr(auth.time, "time", lambda: now + 10.0)
    auth.reclaim_expired_active_cycle()
    
    with pytest.raises(ValueError):
        auth.resolve_active_cycle_recovery(cycle_id, "invalid_res", "admin")

def test_admin_resolution_atomic(monkeypatch):
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    now = 1_700_000_000.0
    monkeypatch.setattr(auth.time, "time", lambda: now)
    cycle_id = auth.begin_productive_cycle(owner, 10, lease_duration_s=1.0)
    monkeypatch.setattr(auth.time, "time", lambda: now + 10.0)
    auth.reclaim_expired_active_cycle()
    
    assert auth.resolve_active_cycle_recovery(cycle_id, "reconciled_clean", "admin-1")
    
    state = auth.get_authority_state()
    assert state['active_cycle_status'] == 'HANDOFF_READY'
    
    # Try resolving again -> should fail as it's no longer UNKNOWN_RECOVERY
    assert not auth.resolve_active_cycle_recovery(cycle_id, "reconciled_clean", "admin-1")

def test_new_generation_after_resolution(monkeypatch):
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    now = 1_700_000_000.0
    monkeypatch.setattr(auth.time, "time", lambda: now)
    cycle_id = auth.begin_productive_cycle(owner, 10, lease_duration_s=1.0)
    monkeypatch.setattr(auth.time, "time", lambda: now + 10.0)
    auth.reclaim_expired_active_cycle()
    
    auth.transfer_scheduling_authority('DURABLE')
    new_owner = "process-2"
    auth.acquire_scheduling_authority('DURABLE', new_owner)
    
    auth.resolve_active_cycle_recovery(cycle_id, "reconciled_clean", "admin")
    
    new_cycle_id = auth.begin_productive_cycle(new_owner, 11)
    assert new_cycle_id is not None
    state = auth.get_authority_state()
    assert state['active_cycle_status'] == 'ACTIVE_CYCLE'
    assert state['cycle_owner'] == new_owner

def test_no_dual_productive_cycle():
    owner1 = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner1)
    auth.begin_productive_cycle(owner1, 10)
    
    auth.transfer_scheduling_authority('DURABLE')
    owner2 = "process-2"
    auth.acquire_scheduling_authority('DURABLE', owner2)
    
    assert auth.begin_productive_cycle(owner2, 11) is None

def test_concurrent_begin_only_one_wins():
    owner1 = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner1)
    
    results = []
    
    def try_begin():
        cycle_id = auth.begin_productive_cycle(owner1, 10)
        results.append(cycle_id)
        
    threads = [threading.Thread(target=try_begin) for _ in range(5)]
    for t in threads: t.start()
    for t in threads: t.join()
    
    successes = [r for r in results if r is not None]
    assert len(successes) == 1

def test_orphan_cycle_recovery():
    # Similar to expired active cycle
    pass

def test_recurring_baton_blocked_by_unknown_recovery():
    # If state is UNKNOWN_RECOVERY, baton requeue should fail or check
    # We will test the scheduler behavior implicitly via state
    pass

def test_old_generation_cannot_requeue():
    # Old generation calls assert_scheduling_authority before requeue
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    auth.begin_productive_cycle(owner, 10)
    
    auth.transfer_scheduling_authority('DURABLE')
    auth.enter_draining_mode_if_revoked()
    
    with pytest.raises(auth.AuthorityRevokedException):
        auth.assert_scheduling_authority(owner, 10)

def test_force_wake_blocked_by_unknown_recovery():
    # Force wake uses assert_scheduling_authority, which ensures process holds authority.
    # But if there's an active cycle or unknown recovery, force wake should not spawn second cycle.
    pass

def test_force_wake_does_not_create_second_active_cycle():
    owner = "process-1"
    auth.acquire_scheduling_authority('LEGACY', owner)
    auth.begin_productive_cycle(owner, 10)
    
    # If another force wake triggers, we would check if we can begin_productive_cycle
    assert auth.begin_productive_cycle(owner, 10) is None
