"""Regression tests for the controlled-Mainnet scheduler authority fence."""

from security.mainnet_readiness import _validate_scheduler_authority


def test_scheduler_readiness_requires_state():
    ok, detail = _validate_scheduler_authority({})
    assert not ok
    assert "not initialised" in detail


def test_scheduler_readiness_requires_owner_and_generation():
    ok, detail = _validate_scheduler_authority({
        "owner_id": None,
        "generation": 3,
        "mode": "DURABLE",
        "active_cycle_status": "NO_ACTIVE_CYCLE",
    })
    assert not ok
    assert "no active owner/generation" in detail


def test_scheduler_readiness_blocks_unknown_recovery():
    ok, detail = _validate_scheduler_authority({
        "owner_id": "scheduler-1",
        "generation": 3,
        "mode": "DURABLE",
        "active_cycle_status": "UNKNOWN_RECOVERY",
    })
    assert not ok
    assert "UNKNOWN_RECOVERY" in detail


def test_scheduler_readiness_checks_live_lease_fence(monkeypatch):
    import agent_core.scheduling_authority as authority

    def revoked(_owner_id, _generation):
        raise authority.AuthorityRevokedException("Authority lease expired.")

    monkeypatch.setattr(authority, "assert_scheduling_authority", revoked)
    ok, detail = _validate_scheduler_authority({
        "owner_id": "scheduler-1",
        "generation": 3,
        "mode": "DURABLE",
        "active_cycle_status": "NO_ACTIVE_CYCLE",
    })
    assert not ok
    assert "scheduling authority fence failed" in detail


def test_scheduler_readiness_accepts_valid_live_lease_fence(monkeypatch):
    import agent_core.scheduling_authority as authority

    monkeypatch.setattr(authority, "assert_scheduling_authority", lambda _owner_id, _generation: None)
    ok, detail = _validate_scheduler_authority({
        "owner_id": "scheduler-1",
        "generation": 3,
        "mode": "DURABLE",
        "active_cycle_status": "NO_ACTIVE_CYCLE",
    })
    assert ok
    assert "owner lease valid" in detail



def test_scheduler_readiness_blocks_draining_cycle():
    ok, detail = _validate_scheduler_authority({
        "owner_id": "scheduler-1",
        "generation": 3,
        "mode": "DURABLE",
        "active_cycle_status": "DRAINING",
    })
    assert not ok
    assert "draining" in detail


def test_scheduler_readiness_blocks_cycle_with_stale_owner_generation(monkeypatch):
    import agent_core.scheduling_authority as authority

    monkeypatch.setattr(authority, "assert_scheduling_authority", lambda _owner_id, _generation: None)
    ok, detail = _validate_scheduler_authority({
        "owner_id": "scheduler-2",
        "generation": 4,
        "mode": "DURABLE",
        "active_cycle_status": "ACTIVE_CYCLE",
        "cycle_owner": "scheduler-1",
        "cycle_generation": 3,
        "cycle_lease_until": 9999999999,
    })
    assert not ok
    assert "does not match" in detail


def test_scheduler_readiness_blocks_expired_cycle_lease(monkeypatch):
    import agent_core.scheduling_authority as authority

    monkeypatch.setattr(authority, "assert_scheduling_authority", lambda _owner_id, _generation: None)
    ok, detail = _validate_scheduler_authority({
        "owner_id": "scheduler-1",
        "generation": 3,
        "mode": "DURABLE",
        "active_cycle_status": "ACTIVE_CYCLE",
        "cycle_owner": "scheduler-1",
        "cycle_generation": 3,
        "cycle_lease_until": 1,
    })
    assert not ok
    assert "cycle lease expired" in detail


def test_scheduler_readiness_accepts_active_cycle_with_valid_lease(monkeypatch):
    import agent_core.scheduling_authority as authority
    import time

    monkeypatch.setattr(authority, "assert_scheduling_authority", lambda _owner_id, _generation: None)
    ok, detail = _validate_scheduler_authority({
        "owner_id": "scheduler-1",
        "generation": 3,
        "mode": "DURABLE",
        "active_cycle_status": "ACTIVE_CYCLE",
        "cycle_owner": "scheduler-1",
        "cycle_generation": 3,
        "cycle_lease_until": time.time() + 60,
    })
    assert ok
    assert "owner lease valid" in detail
