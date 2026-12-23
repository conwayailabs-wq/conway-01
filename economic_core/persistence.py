"""
Phase 6D: Persistence for Runway Snapshots.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from typing import Optional
from database import get_db

logger = logging.getLogger("conway_debt")

def _ensure_schema():
    with get_db() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS runway_snapshots (
            id TEXT PRIMARY KEY,
            timestamp REAL NOT NULL,
            liquidity_json TEXT NOT NULL,
            measured_burn_24h REAL NOT NULL,
            measured_burn_7d REAL NOT NULL,
            measured_burn_30d REAL NOT NULL,
            runway_basis_days INTEGER NOT NULL,
            unmeasured_cost_categories TEXT NOT NULL,
            runway_days_measured REAL NOT NULL,
            runway_status TEXT NOT NULL,
            financial_health TEXT NOT NULL
        );
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_runway_snapshots_ts ON runway_snapshots(timestamp DESC);"
        )
        conn.commit()

_SCHEMA_ENSURED = False

def save_runway_snapshot(snap) -> Optional[str]:
    if snap is None:
        return None
    global _SCHEMA_ENSURED
    if not _SCHEMA_ENSURED:
        _ensure_schema()
        _SCHEMA_ENSURED = True

    snap_id = f"rws_{uuid.uuid4().hex[:12]}"

    def _insert():
        conn.execute(
            """
            INSERT INTO runway_snapshots (
                id, timestamp, liquidity_json,
                measured_burn_24h, measured_burn_7d, measured_burn_30d,
                runway_basis_days, unmeasured_cost_categories,
                runway_days_measured, runway_status, financial_health
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snap_id,
                snap.timestamp,
                json.dumps([l.to_dict() for l in snap.liquidity]),
                snap.measured_burn_24h,
                snap.measured_burn_7d,
                snap.measured_burn_30d,
                snap.runway_basis_days,
                json.dumps(snap.unmeasured_cost_categories),
                snap.runway_days_measured,
                snap.runway_status.value,
                snap.financial_health.value
            ),
        )

    with get_db() as conn:
        try:
            _insert()
            conn.commit()
        except sqlite3.OperationalError as exc:
            message = str(exc).lower()
            if "no such table" in message:
                conn.rollback()
                # Self-healing: the module-level _SCHEMA_ENSURED flag is
                # process-global, but test suites switch CONWAY_DB_PATH (e.g. the
                # phase14 fixture uses its own conway_agent_phase14.db). When the
                # flag was already set for a previous database the runway table may
                # be missing here — recreate it deterministically and retry once.
                _ensure_schema()
                _SCHEMA_ENSURED = True
                _insert()
                conn.commit()
            elif "locked" in message or "busy" in message:
                # A snapshot is telemetry, not financial state. policy/engine.py,
                # policy/sweeper.py, agent_core/task_engine.py and
                # economic_core/autonomous_value_creation.py all hold
                # BEGIN EXCLUSIVE while they settle money, and in WAL that blocks a
                # competing *writer* (concurrent readers are unaffected).
                # generate_financial_snapshot() is reached from the GET
                # /api/economy/dashboard/v2 handler, so the browser's poll turned
                # into a write that could lose that race: it waited out
                # busy_timeout (30 s) and then raised, which is why the dashboard
                # endpoint timed out and the UI reported the agent as OFFLINE.
                # Dropping the datapoint is strictly better than taking the
                # endpoint down — a missing snapshot cannot move a balance, and the
                # dashboard still renders from live values.
                conn.rollback()
                logger.warning(
                    "[RUNWAY] snapshot %s dropped: SQLite writer contention (%s)",
                    snap_id, exc,
                )
                return None
            else:
                raise
    return snap_id



def get_latest_snapshot():
    _ensure_schema()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM runway_snapshots ORDER BY timestamp DESC LIMIT 1")
        return cursor.fetchone()
