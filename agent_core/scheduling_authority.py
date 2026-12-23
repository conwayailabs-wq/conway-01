import math
import re
import sqlite3
import time
import uuid
from typing import Optional, Dict, Any

from database import get_db

_ALLOWED_SCHEDULING_MODES = frozenset({"LEGACY", "DURABLE"})
_MAX_AUTHORITY_LEASE_S = 86400.0
_OPERATOR_ID_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,64}$")


def _begin_immediate(conn) -> None:
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        pass


def _validate_lease_duration(lease_duration_s: float) -> float:
    val = float(lease_duration_s)
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError("lease_duration_s must be positive and finite")
    return min(val, _MAX_AUTHORITY_LEASE_S)


class AuthorityRevokedException(Exception):
    """Raised when a process fails the scheduling authority fence check."""
    pass


def get_authority_state() -> Dict[str, Any]:
    with get_db() as conn:
        cursor = conn.execute("SELECT * FROM scheduling_authority WHERE id = 1")
        row = cursor.fetchone()
        return dict(row) if row else {}


def acquire_scheduling_authority(expected_mode: str, owner_id: str, lease_duration_s: float = 60.0) -> bool:
    """
    Atomic lease acquisition.

    Rules:
    - No owner or expired lease -> acquire unconditionally (set mode).
    - Same owner -> renew (update mode if needed).
    - Different owner with a live lease -> FAIL CLOSED.

    Returns True if successfully acquired or renewed.
    """
    if expected_mode not in _ALLOWED_SCHEDULING_MODES:
        raise ValueError(f"Invalid expected_mode: {expected_mode}")
    if not isinstance(owner_id, str) or not owner_id.strip():
        raise ValueError("owner_id must be a non-empty string")
    bounded_lease = _validate_lease_duration(lease_duration_s)
    clean_owner = owner_id.strip()

    now = time.time()
    lease_until = now + bounded_lease

    with get_db() as conn:
        _begin_immediate(conn)
        # Acquire when:
        #   (a) no owner / expired lease / null lease  — bootstrap or crashed previous owner
        #   (b) same owner renewing — always allowed regardless of mode
        # Blocked when:
        #   a *different* owner_id holds a still-valid lease.
        cursor = conn.execute("""
            UPDATE scheduling_authority
            SET owner_id = ?, mode = ?, lease_until = ?, updated_at = ?
            WHERE id = 1 AND (
                owner_id IS NULL OR
                lease_until IS NULL OR
                lease_until < ? OR
                owner_id = ?
            )
        """, (clean_owner, expected_mode, lease_until, now, now, clean_owner))
        conn.commit()
        return cursor.rowcount > 0


def transfer_scheduling_authority(new_mode: str) -> None:
    """
    Administrative cutover. Increments generation, revokes current lease.
    """
    if new_mode not in _ALLOWED_SCHEDULING_MODES:
        raise ValueError(f"Invalid new_mode: {new_mode}")
    now = time.time()
    with get_db() as conn:
        _begin_immediate(conn)
        conn.execute("""
            UPDATE scheduling_authority 
            SET mode = ?, owner_id = NULL, lease_until = NULL, 
                generation = generation + 1, updated_at = ?
            WHERE id = 1
        """, (new_mode, now))
        conn.commit()


def assert_scheduling_authority(owner_id: str, expected_generation: int) -> None:
    """
    Execution-time fence.
    Raises AuthorityRevokedException if this process is not the active owner.
    """
    state = get_authority_state()
    now = time.time()
    
    if state.get("owner_id") != owner_id:
        raise AuthorityRevokedException(f"Not the owner. Current owner: {state.get('owner_id')}")
    
    if state.get("generation") != expected_generation:
        raise AuthorityRevokedException(f"Generation mismatch. Expected: {expected_generation}, DB: {state.get('generation')}")
        
    lease = state.get("lease_until")
    if not lease or lease < now:
        raise AuthorityRevokedException("Authority lease expired.")


def begin_productive_cycle(owner_id: str, generation: int, lease_duration_s: float = 120.0) -> Optional[str]:
    """
    Atomic start.
    Returns cycle_id if successful, None if blocked by active cycle or revoked authority.
    """
    bounded_lease = _validate_lease_duration(lease_duration_s)
    now = time.time()
    cycle_id = str(uuid.uuid4())
    cycle_lease = now + bounded_lease
    
    with get_db() as conn:
        _begin_immediate(conn)
        cursor = conn.execute("""
            UPDATE scheduling_authority 
            SET active_cycle_status = 'ACTIVE_CYCLE', 
                cycle_owner = ?, 
                cycle_generation = ?, 
                cycle_id = ?, 
                cycle_started_at = ?, 
                cycle_heartbeat_at = ?, 
                cycle_lease_until = ?,
                updated_at = ?
            WHERE id = 1 
              AND active_cycle_status IN ('NO_ACTIVE_CYCLE', 'HANDOFF_READY')
              AND generation = ?
              AND owner_id = ?
              AND lease_until >= ?
        """, (owner_id, generation, cycle_id, now, now, cycle_lease, now, generation, owner_id, now))
        conn.commit()
        if cursor.rowcount > 0:
            return cycle_id
        return None


def renew_productive_cycle(cycle_id: str, owner_id: str, generation: int, lease_duration_s: float = 120.0) -> bool:
    """
    Heartbeat for the active cycle.
    """
    bounded_lease = _validate_lease_duration(lease_duration_s)
    now = time.time()
    cycle_lease = now + bounded_lease
    
    with get_db() as conn:
        _begin_immediate(conn)
        cursor = conn.execute("""
            UPDATE scheduling_authority 
            SET cycle_heartbeat_at = ?, cycle_lease_until = ?, updated_at = ?
            WHERE id = 1 
              AND active_cycle_status = 'ACTIVE_CYCLE'
              AND cycle_id = ? 
              AND cycle_owner = ? 
              AND cycle_generation = ?
        """, (now, cycle_lease, now, cycle_id, owner_id, generation))
        conn.commit()
        return cursor.rowcount > 0


def end_productive_cycle(cycle_id: str, owner_id: str, generation: int) -> bool:
    """
    Atomic end.
    """
    now = time.time()
    
    with get_db() as conn:
        _begin_immediate(conn)
        cursor = conn.execute("""
            UPDATE scheduling_authority 
            SET active_cycle_status = CASE 
                    WHEN generation = ? THEN 'NO_ACTIVE_CYCLE' 
                    ELSE 'HANDOFF_READY' 
                END,
                cycle_owner = NULL,
                cycle_generation = NULL,
                cycle_id = NULL,
                cycle_lease_until = NULL,
                updated_at = ?
            WHERE id = 1 
              AND active_cycle_status IN ('ACTIVE_CYCLE', 'DRAINING')
              AND cycle_id = ? 
              AND cycle_owner = ? 
              AND cycle_generation = ?
        """, (generation, now, cycle_id, owner_id, generation))
        conn.commit()
        return cursor.rowcount > 0


def enter_draining_mode_if_revoked() -> bool:
    """
    Transitions ACTIVE_CYCLE to DRAINING if the process's generation is outdated.
    """
    now = time.time()
    with get_db() as conn:
        _begin_immediate(conn)
        cursor = conn.execute("""
            UPDATE scheduling_authority 
            SET active_cycle_status = 'DRAINING', updated_at = ?
            WHERE id = 1 
              AND active_cycle_status = 'ACTIVE_CYCLE'
              AND cycle_generation < generation
        """, (now,))
        conn.commit()
        return cursor.rowcount > 0


def reclaim_expired_active_cycle() -> Optional[Dict[str, Any]]:
    """
    Crash detection. If cycle lease expired -> UNKNOWN_RECOVERY.
    """
    now = time.time()
    with get_db() as conn:
        _begin_immediate(conn)
        cursor = conn.execute("SELECT * FROM scheduling_authority WHERE id = 1")
        row = cursor.fetchone()
        if not row:
            conn.rollback()
            return None
        
        status = row["active_cycle_status"]
        if status in ("ACTIVE_CYCLE", "DRAINING"):
            lease = row["cycle_lease_until"]
            if lease is not None and float(lease) < now:
                cursor = conn.execute("""
                    UPDATE scheduling_authority 
                    SET active_cycle_status = 'UNKNOWN_RECOVERY',
                        recovery_detected_at = ?,
                        recovery_reason = 'cycle_lease_expired',
                        updated_at = ?
                    WHERE id = 1 AND active_cycle_status IN ('ACTIVE_CYCLE', 'DRAINING') 
                      AND cycle_id = ?
                """, (now, now, row["cycle_id"]))
                conn.commit()
                if cursor.rowcount > 0:
                    return {
                        "cycle_id": row["cycle_id"],
                        "old_owner": row["cycle_owner"],
                        "old_generation": row["cycle_generation"],
                        "reason": "cycle_lease_expired"
                    }
                return None
        conn.rollback()
    return None


def resolve_active_cycle_recovery(cycle_id: str, resolution: str, operator_id: str) -> bool:
    """
    Administrative resolution from UNKNOWN_RECOVERY -> HANDOFF_READY.
    Allowed resolutions: "reconciled_clean", "reconciled_with_side_effect"
    """
    allowed_resolutions = ["reconciled_clean", "reconciled_with_side_effect"]
    if resolution not in allowed_resolutions:
        raise ValueError(f"Invalid resolution: {resolution}")
    clean_operator = str(operator_id or "").strip()
    if not _OPERATOR_ID_RE.match(clean_operator):
        raise ValueError("Invalid operator_id")
        
    now = time.time()
    with get_db() as conn:
        _begin_immediate(conn)
        cursor = conn.execute("""
            UPDATE scheduling_authority 
            SET active_cycle_status = 'HANDOFF_READY',
                recovery_reason = ?,
                cycle_owner = NULL,
                cycle_generation = NULL,
                cycle_id = NULL,
                cycle_lease_until = NULL,
                updated_at = ?
            WHERE id = 1 
              AND active_cycle_status = 'UNKNOWN_RECOVERY'
              AND cycle_id = ?
        """, (f"resolved_by_{clean_operator}_{resolution}", now, cycle_id))
        conn.commit()
        return cursor.rowcount > 0
