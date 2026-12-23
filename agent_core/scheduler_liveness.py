"""
agent_core/scheduler_liveness.py
=================================
Pure read/write functions for the DurableScheduler liveness ping.

INVARIANTS:
- This module NEVER starts the DurableScheduler.
- This module NEVER calls signer, Jupiter, broadcast, or any financial executor.
- It only reads/writes the `autonomy_kv` table (already exists in schema).
- The three states it exposes are:
    NOT_STARTED   - key absent from DB (scheduler was never started)
    FRESH         - key present and ping is recent (<= stale_threshold_s)
    STALE         - key present but ping is older than stale_threshold_s

These are DISTINCT:
    NOT_STARTED is NOT a failure — it means the scheduler hasn't been enabled yet.
    STALE is a warning — the scheduler may have crashed or been blocked.
    FRESH is healthy.
"""
from __future__ import annotations

import math
import time
from typing import Dict, Any

from database import get_db

# Default threshold: if the scheduler has not pinged in this many seconds,
# its liveness is considered STALE (not failed — that determination is the
# caller's responsibility).
DEFAULT_STALE_THRESHOLD_S: float = 120.0

_LIVENESS_KEY = "scheduler_liveness_ping"


def write_liveness_ping() -> None:
    """Write current timestamp as the scheduler liveness ping.

    Called by DurableSchedulerWorker._ping_liveness() on each tick.
    Never called automatically by this module.
    """
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO autonomy_kv (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (_LIVENESS_KEY, str(now), now),
        )


def read_liveness_ping() -> Dict[str, Any]:
    """Read the scheduler liveness state.

    Returns a dict with:
        state: 'NOT_STARTED' | 'FRESH' | 'STALE'
        last_ping_at: float | None
        age_s: float | None
        stale_threshold_s: float
    """
    now = time.time()
    with get_db() as conn:
        row = conn.execute(
            "SELECT value FROM autonomy_kv WHERE key = ?",
            (_LIVENESS_KEY,),
        ).fetchone()

    if row is None:
        return {
            "state": "NOT_STARTED",
            "last_ping_at": None,
            "age_s": None,
            "stale_threshold_s": DEFAULT_STALE_THRESHOLD_S,
        }

    try:
        last_ping_at = float(row["value"])
    except (TypeError, ValueError):
        last_ping_at = float("nan")

    if not math.isfinite(last_ping_at) or last_ping_at <= 0.0:
        # Corrupt or non-finite value — treat as NOT_STARTED (fail-open; not a crash)
        return {
            "state": "NOT_STARTED",
            "last_ping_at": None,
            "age_s": None,
            "stale_threshold_s": DEFAULT_STALE_THRESHOLD_S,
        }

    age_s = now - last_ping_at
    if not math.isfinite(age_s):
        return {
            "state": "NOT_STARTED",
            "last_ping_at": None,
            "age_s": None,
            "stale_threshold_s": DEFAULT_STALE_THRESHOLD_S,
        }
    state = "FRESH" if age_s <= DEFAULT_STALE_THRESHOLD_S else "STALE"

    return {
        "state": state,
        "last_ping_at": last_ping_at,
        "age_s": round(age_s, 2),
        "stale_threshold_s": DEFAULT_STALE_THRESHOLD_S,
    }


def scheduler_is_healthy(liveness: Dict[str, Any]) -> bool:
    """True when FRESH. False for STALE. NOT_STARTED is not a health failure."""
    return isinstance(liveness, dict) and liveness.get("state") == "FRESH"


def scheduler_not_started(liveness: Dict[str, Any]) -> bool:
    """True when the scheduler has never been started."""
    return isinstance(liveness, dict) and liveness.get("state") == "NOT_STARTED"
