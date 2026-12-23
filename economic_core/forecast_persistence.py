"""
Phase 6E: Persistence for forecast snapshots.
"""
from __future__ import annotations

import json
import uuid
from database import get_db


def _ensure_schema():
    with get_db() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS forecast_snapshots (
            id                       TEXT PRIMARY KEY,
            timestamp                REAL NOT NULL,
            available_liquidity_usd  REAL NOT NULL,
            operating_reserve_bu     REAL NOT NULL,
            committed_funds_bu       REAL NOT NULL,
            burn_24h                 REAL NOT NULL,
            burn_7d                  REAL NOT NULL,
            burn_30d                 REAL NOT NULL,
            burn_trend_7d_vs_30d     REAL,
            projected_daily_burn     REAL NOT NULL,
            best_case_burn           REAL NOT NULL,
            baseline_burn            REAL NOT NULL,
            worst_case_burn          REAL NOT NULL,
            best_case_runway         REAL NOT NULL,
            baseline_runway          REAL NOT NULL,
            worst_case_runway        REAL NOT NULL,
            forecast_status          TEXT NOT NULL,
            confidence               TEXT NOT NULL,
            unmeasured_costs         TEXT NOT NULL,
            valuation_status         TEXT NOT NULL DEFAULT 'UNMEASURED'
        );
        """)
        conn.commit()


def save_forecast_snapshot(snap) -> str:
    if snap is None:
        return ""
    _ensure_schema()
    snap_id = f"fcs_{uuid.uuid4().hex[:12]}"
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO forecast_snapshots (
                id, timestamp, available_liquidity_usd,
                operating_reserve_bu, committed_funds_bu,
                burn_24h, burn_7d, burn_30d, burn_trend_7d_vs_30d,
                projected_daily_burn,
                best_case_burn, baseline_burn, worst_case_burn,
                best_case_runway, baseline_runway, worst_case_runway,
                forecast_status, confidence, unmeasured_costs, valuation_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snap_id,
                snap.timestamp,
                snap.available_liquidity_usd,
                snap.operating_reserve_bu,
                snap.committed_funds_bu,
                snap.measured_burn_24h,
                snap.measured_burn_7d,
                snap.measured_burn_30d,
                snap.burn_trend_7d_vs_30d,
                snap.baseline.projected_daily_burn,
                snap.best_case.projected_daily_burn,
                snap.baseline.projected_daily_burn,
                snap.worst_case.projected_daily_burn,
                snap.best_case.runway_days,
                snap.baseline.runway_days,
                snap.worst_case.runway_days,
                snap.forecast_status.value,
                snap.confidence.value,
                json.dumps(snap.unmeasured_cost_categories),
                snap.valuation_status,
            ),
        )
        conn.commit()
    return snap_id


def get_latest_forecast():
    _ensure_schema()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM forecast_snapshots ORDER BY timestamp DESC LIMIT 1"
        )
        return cursor.fetchone()
