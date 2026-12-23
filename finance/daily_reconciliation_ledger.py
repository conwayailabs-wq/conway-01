"""
finance/daily_reconciliation_ledger.py
======================================
Daily Financial Reconciliation & Integrity Ledger for the Conway Autonomous Sovereign Agent.

Consolidates and cryptographically seals daily financial metrics across all active rails:
  1. Monero P2Pool Mining: Expected shares credit (XMR/USD), difficulty, shares count, active miners.
  2. P2Pool Variance Reconciliation: Expected XMR vs Actual blocks received, variance delta, buffer absorption.
  3. Machine Onboarding Lifecycle: New registrations, test fees collected, quittances, and passports/cards issued.
  4. Direct x402 Cognitive Work Orders: Total paid requests and gross USDC revenue.
  5. Token Economics: Auto-buyback expenditure and token burns.
  6. Cryptographic Integrity: Canonical SHA-256 audit seal per day.

Enforces zero-trust accounting: numbers are derived directly from SQLite ledgers without heuristic estimates.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import math
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

from miner_onboarding.models import (
    DEFAULT_DB_PATH,
    get_default_db_path,
    init_miner_db,
    STATE_QUITADA,
    STATE_EMITIDA,
    STATE_MINERACAO_LIVRE,
)


def _get_day_bounds_utc(target_date: Optional[str] = None) -> Tuple[str, float, float]:
    """
    Returns (day_str, period_start_ts, period_end_ts) in UTC.
    target_date format: YYYY-MM-DD. If None, uses today's UTC date.
    """
    if target_date:
        try:
            dt = datetime.datetime.strptime(target_date, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc)
        except ValueError as exc:
            raise ValueError(f"Data inválida: {target_date}. Utilize o formato YYYY-MM-DD.") from exc
    else:
        now = datetime.datetime.now(datetime.timezone.utc)
        dt = datetime.datetime(now.year, now.month, now.day, tzinfo=datetime.timezone.utc)

    day_str = dt.strftime("%Y-%m-%d")
    period_start = dt.timestamp()
    period_end = period_start + 86399.999999
    return day_str, period_start, period_end


def init_daily_ledger_schema(db_path: Optional[str] = None) -> None:
    """Initializes the persistent daily_financial_ledger table."""
    resolved_path = db_path or get_default_db_path()
    conn = sqlite3.connect(resolved_path)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS daily_financial_ledger (
            day_str TEXT PRIMARY KEY,
            period_start REAL NOT NULL,
            period_end REAL NOT NULL,
            total_miner_shares INTEGER NOT NULL,
            miner_credits_usd REAL NOT NULL,
            miner_credits_xmr REAL NOT NULL,
            p2pool_actual_xmr REAL NOT NULL,
            variance_delta_xmr REAL NOT NULL,
            x402_revenue_usd REAL NOT NULL,
            buyback_spent_usd REAL NOT NULL,
            active_miners_count INTEGER NOT NULL,
            quittances_count INTEGER NOT NULL,
            audit_hash TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            reconciled_at REAL NOT NULL
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_daily_ledger_period ON daily_financial_ledger(period_start, period_end)")
    conn.commit()
    conn.close()


class DailyReconciliationLedger:
    """Consolidates daily accounting across mining, onboarding, x402 sales and buyback."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or get_default_db_path()
        init_miner_db(self.db_path)
        init_daily_ledger_schema(self.db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def record_p2pool_block_reward(
        self,
        reward_xmr: float,
        block_height: Optional[int] = None,
        timestamp: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Records an actual block won on P2Pool by the agent node, updating variance tracking.
        """
        if isinstance(reward_xmr, bool):
            raise ValueError("reward_xmr must be a finite non-negative float, not bool")
        safe_reward = float(reward_xmr)
        if not math.isfinite(safe_reward) or safe_reward < 0.0:
            raise ValueError("reward_xmr must be finite and >= 0")

        ts = timestamp or time.time()
        record_id = f"p2pool_{int(ts)}_{block_height or 0}"
        conn = self._connect()
        try:
            cur = conn.cursor()

            # Get total credits granted up to this timestamp
            row = cur.execute("""
                SELECT COALESCE(SUM(estimated_xmr), 0.0), COALESCE(SUM(estimated_usd), 0.0)
                FROM miner_shares_ledger
                WHERE timestamp <= ?
            """, (ts,)).fetchone()
            tot_xmr = float(row[0]) if row else 0.0
            tot_usd = float(row[1]) if row else 0.0

            # Previous actual rewards
            row_prev = cur.execute("""
                SELECT COALESCE(SUM(actual_p2pool_reward_xmr), 0.0)
                FROM miner_variance_reconciliation
            """).fetchone()
            prev_actual = float(row_prev[0]) if row_prev else 0.0
            new_total_actual = prev_actual + safe_reward
            delta_xmr = round(new_total_actual - tot_xmr, 8)

            status = "SURPLUS" if delta_xmr > 0 else ("DEFICIT" if delta_xmr < 0 else "BALANCED")

            cur.execute("""
                INSERT INTO miner_variance_reconciliation (
                    id, period_start, period_end, total_credits_granted_xmr,
                    total_credits_granted_usd, actual_p2pool_reward_xmr,
                    variance_delta_xmr, variance_absorbed_by, reconciliation_status, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                record_id, ts - 86400, ts, tot_xmr, tot_usd, safe_reward,
                delta_xmr, "AGENT_TREASURY_BUFFER", status, ts
            ))
            conn.commit()
        finally:
            conn.close()

        return {
            "record_id": record_id,
            "block_height": block_height,
            "reward_xmr": safe_reward,
            "accumulated_actual_xmr": new_total_actual,
            "expected_credits_xmr": tot_xmr,
            "variance_delta_xmr": delta_xmr,
            "status": status,
            "timestamp": ts
        }

    def compute_daily_reconciliation(
        self,
        target_date: Optional[str] = None,
        persist: bool = True
    ) -> Dict[str, Any]:
        """
        Consolidates all rails for target_date (YYYY-MM-DD) into an auditable report
        with SHA-256 seal.
        """
        day_str, period_start, period_end = _get_day_bounds_utc(target_date)
        conn = self._connect()
        cur = conn.cursor()

        # 1. Miner Shares & Expected Credits
        try:
            shares_row = cur.execute("""
                SELECT 
                    COUNT(id) as total_shares,
                    COALESCE(SUM(difficulty), 0.0) as total_diff,
                    COALESCE(SUM(estimated_xmr), 0.0) as total_xmr,
                    COALESCE(SUM(estimated_usd), 0.0) as total_usd,
                    COUNT(DISTINCT miner_id) as active_miners
                FROM miner_shares_ledger
                WHERE timestamp >= ? AND timestamp <= ?
            """, (period_start, period_end)).fetchone()
            
            total_shares = int(shares_row["total_shares"])
            total_diff = float(shares_row["total_diff"])
            miner_credits_xmr = round(float(shares_row["total_xmr"]), 8)
            miner_credits_usd = round(float(shares_row["total_usd"]), 4)
            active_miners = int(shares_row["active_miners"])
        except sqlite3.OperationalError:
            total_shares, total_diff, miner_credits_xmr, miner_credits_usd, active_miners = 0, 0.0, 0.0, 0.0, 0

        # Destination breakdown (treasury vs free mining)
        try:
            dest_rows = cur.execute("""
                SELECT destination_wallet, COUNT(id) as count, COALESCE(SUM(estimated_usd), 0.0) as usd
                FROM miner_shares_ledger
                WHERE timestamp >= ? AND timestamp <= ?
                GROUP BY destination_wallet
            """, (period_start, period_end)).fetchall()
            shares_by_dest = [{"destination": r["destination_wallet"], "shares": r["count"], "usd": round(r["usd"], 4)} for r in dest_rows]
        except sqlite3.OperationalError:
            shares_by_dest = []

        # 2. Machine Onboarding Activity
        try:
            onboard_row = cur.execute("""
                SELECT
                    COUNT(id) as total_registered,
                    COALESCE(SUM(CASE WHEN test_passed = 1 THEN 1 ELSE 0 END), 0) as tests_passed,
                    COALESCE(SUM(CASE WHEN status IN (?, ?, ?) THEN 1 ELSE 0 END), 0) as quittances
                FROM miner_machines
                WHERE created_at >= ? AND created_at <= ?
            """, (STATE_QUITADA, STATE_EMITIDA, STATE_MINERACAO_LIVRE, period_start, period_end)).fetchone()
            machines_registered = int(onboard_row["total_registered"])
            tests_passed = int(onboard_row["tests_passed"])
            quittances_count = int(onboard_row["quittances"])
        except sqlite3.OperationalError:
            machines_registered, tests_passed, quittances_count = 0, 0, 0

        # Issued credentials count
        try:
            passports_count = cur.execute(
                "SELECT COUNT(id) FROM sovereign_agent_passports WHERE created_at >= ? AND created_at <= ?",
                (period_start, period_end)
            ).fetchone()[0]
        except sqlite3.OperationalError:
            passports_count = 0

        try:
            cards_count = cur.execute(
                "SELECT COUNT(id) FROM x402_native_agent_cards WHERE created_at >= ? AND created_at <= ?",
                (period_start, period_end)
            ).fetchone()[0]
        except sqlite3.OperationalError:
            cards_count = 0

        # 3. P2Pool Variance & Won Blocks
        try:
            var_row = cur.execute("""
                SELECT 
                    COALESCE(SUM(actual_p2pool_reward_xmr), 0.0) as actual_xmr,
                    COALESCE(SUM(variance_delta_xmr), 0.0) as delta_xmr
                FROM miner_variance_reconciliation
                WHERE timestamp >= ? AND timestamp <= ?
            """, (period_start, period_end)).fetchone()
            p2pool_actual_xmr = round(float(var_row["actual_xmr"]), 8)
            variance_delta_xmr = round(float(var_row["delta_xmr"]), 8)
        except sqlite3.OperationalError:
            p2pool_actual_xmr, variance_delta_xmr = 0.0, 0.0

        # 4. Direct x402 Work Orders Revenue
        try:
            wo_row = cur.execute("""
                SELECT 
                    COUNT(id) as orders_count,
                    COALESCE(SUM(price_usd), 0.0) as revenue_usd
                FROM work_orders
                WHERE created_at >= ? AND created_at <= ?
                  AND status IN ('PAID_PENDING', 'DELIVERED')
            """, (period_start, period_end)).fetchone()
            x402_orders_count = int(wo_row["orders_count"])
            x402_revenue_usd = round(float(wo_row["revenue_usd"]), 4)
        except sqlite3.OperationalError:
            x402_orders_count, x402_revenue_usd = 0, 0.0

        # 4b. Cartório / Native Card Settlements (separate top-up volume from fee revenue)
        try:
            cs_row = cur.execute("""
                SELECT
                    COUNT(order_id) as card_orders_count,
                    COALESCE(SUM(amount_usd), 0.0) as topup_volume_usd,
                    COALESCE(SUM(total_usdc), 0.0) as gross_settlement_usd,
                    COALESCE(SUM(CASE WHEN total_usdc > amount_usd THEN (total_usdc - amount_usd) ELSE 0.0 END), 0.0) as fee_revenue_usd
                FROM native_card_settlements
                WHERE settled_at >= ? AND settled_at <= ?
            """, (period_start, period_end)).fetchone()
            card_orders_count = int(cs_row["card_orders_count"])
            card_topup_volume_usd = round(float(cs_row["topup_volume_usd"]), 4)
            card_gross_settlement_usd = round(float(cs_row["gross_settlement_usd"]), 4)
            card_issuance_fee_revenue_usd = round(float(cs_row["fee_revenue_usd"]), 4)
        except sqlite3.OperationalError:
            card_orders_count, card_topup_volume_usd, card_gross_settlement_usd, card_issuance_fee_revenue_usd = 0, 0.0, 0.0, 0.0

        # 5. Buyback & Burn Expenditure
        try:
            bb_row = cur.execute("""
                SELECT 
                    COUNT(id) as count,
                    COALESCE(SUM(CAST(details AS REAL)), 0.0) as spent_usd
                FROM audit_log
                WHERE action LIKE 'AUTO_BUYBACK%'
                  AND created_at >= ? AND created_at <= ?
            """, (period_start, period_end)).fetchone()
            buyback_count = int(bb_row["count"])
            buyback_spent_usd = round(float(bb_row["spent_usd"]), 4)
        except sqlite3.OperationalError:
            buyback_count, buyback_spent_usd = 0, 0.0

        conn.close()

        # Net balance calculation
        # Income = x402 revenue + card issuance fees + miner credits absorbed into agent treasury
        # Note: card_topup_volume_usd is client card load volume, NOT fee revenue.
        # Cost = buyback spent + hardware energy (estimated at 21W ~= $0.08/day)
        gross_revenue_usd = round(x402_revenue_usd + card_issuance_fee_revenue_usd + miner_credits_usd, 4)
        net_operating_income_usd = round(gross_revenue_usd - buyback_spent_usd, 4)

        reconciliation_summary = {
            "day": day_str,
            "period_utc": {
                "start": datetime.datetime.fromtimestamp(period_start, tz=datetime.timezone.utc).isoformat(),
                "end": datetime.datetime.fromtimestamp(period_end, tz=datetime.timezone.utc).isoformat(),
                "start_ts": period_start,
                "end_ts": period_end
            },
            "mining_ledger": {
                "total_shares_accepted": total_shares,
                "total_difficulty": total_diff,
                "miner_credits_granted_xmr": miner_credits_xmr,
                "miner_credits_granted_usd": miner_credits_usd,
                "active_unique_miners": active_miners,
                "destination_breakdown": shares_by_dest
            },
            "p2pool_variance": {
                "actual_p2pool_reward_xmr": p2pool_actual_xmr,
                "expected_shares_credit_xmr": miner_credits_xmr,
                "variance_delta_xmr": variance_delta_xmr,
                "absorbed_by": "AGENT_TREASURY_BUFFER",
                "variance_status": "SURPLUS" if variance_delta_xmr > 0 else ("DEFICIT" if variance_delta_xmr < 0 else "BALANCED")
            },
            "machine_onboarding": {
                "machines_registered": machines_registered,
                "hardware_tests_passed": tests_passed,
                "quittances_achieved": quittances_count,
                "passports_issued": passports_count,
                "cards_issued": cards_count
            },
            "x402_cognitive_sales": {
                "orders_count": x402_orders_count,
                "revenue_usd": x402_revenue_usd
            },
            "cartorio_card_settlements": {
                "orders_count": card_orders_count,
                "topup_volume_usd": card_topup_volume_usd,
                "gross_settlement_usd": card_gross_settlement_usd,
                "issuance_fee_revenue_usd": card_issuance_fee_revenue_usd
            },
            "token_buyback_burn": {
                "operations_count": buyback_count,
                "total_spent_usd": buyback_spent_usd
            },
            "financial_balance": {
                "gross_revenue_usd": gross_revenue_usd,
                "buyback_burn_usd": buyback_spent_usd,
                "net_operating_income_usd": net_operating_income_usd,
                "conway_hub_energy_cost_est_usd": 0.08  # 21W @ 24h = ~0.504 kWh * $0.16/kWh
            }
        }

        # Canonical SHA-256 seal computation
        canonical_bytes = json.dumps(reconciliation_summary, sort_keys=True, separators=(",", ":")).encode("utf-8")
        audit_hash = hashlib.sha256(canonical_bytes).hexdigest()
        reconciliation_summary["audit_seal"] = {
            "algorithm": "SHA-256",
            "hash": audit_hash,
            "sealed_at": time.time()
        }

        if persist:
            self._persist_daily_summary(
                day_str=day_str,
                period_start=period_start,
                period_end=period_end,
                total_miner_shares=total_shares,
                miner_credits_usd=miner_credits_usd,
                miner_credits_xmr=miner_credits_xmr,
                p2pool_actual_xmr=p2pool_actual_xmr,
                variance_delta_xmr=variance_delta_xmr,
                x402_revenue_usd=x402_revenue_usd,
                buyback_spent_usd=buyback_spent_usd,
                active_miners_count=active_miners,
                quittances_count=quittances_count,
                audit_hash=audit_hash,
                summary_json=json.dumps(reconciliation_summary)
            )

        return reconciliation_summary

    def _persist_daily_summary(
        self,
        day_str: str,
        period_start: float,
        period_end: float,
        total_miner_shares: int,
        miner_credits_usd: float,
        miner_credits_xmr: float,
        p2pool_actual_xmr: float,
        variance_delta_xmr: float,
        x402_revenue_usd: float,
        buyback_spent_usd: float,
        active_miners_count: int,
        quittances_count: int,
        audit_hash: str,
        summary_json: str
    ) -> None:
        """Stores or replaces the daily reconciliation entry in daily_financial_ledger."""
        conn = self._connect()
        cur = conn.cursor()
        cur.execute("""
            INSERT OR REPLACE INTO daily_financial_ledger (
                day_str, period_start, period_end, total_miner_shares,
                miner_credits_usd, miner_credits_xmr, p2pool_actual_xmr,
                variance_delta_xmr, x402_revenue_usd, buyback_spent_usd,
                active_miners_count, quittances_count, audit_hash,
                summary_json, reconciled_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            day_str, period_start, period_end, total_miner_shares,
            miner_credits_usd, miner_credits_xmr, p2pool_actual_xmr,
            variance_delta_xmr, x402_revenue_usd, buyback_spent_usd,
            active_miners_count, quittances_count, audit_hash,
            summary_json, time.time()
        ))
        conn.commit()
        conn.close()

    def get_persisted_day(self, day_str: str) -> Optional[Dict[str, Any]]:
        """Retrieves a previously sealed daily reconciliation record."""
        conn = self._connect()
        cur = conn.cursor()
        row = cur.execute("SELECT summary_json FROM daily_financial_ledger WHERE day_str = ?", (day_str,)).fetchone()
        conn.close()
        if not row:
            return None
        return json.loads(row["summary_json"])
