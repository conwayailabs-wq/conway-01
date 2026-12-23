"""
Phase 6D: Read-only Real Economic Runway and Financial Health.

STRICT INVARIANTS:
  - NO autonomous spending.
  - NO mocked USD price oracles.
  - Asset-agnostic: tracks asset, amount, available, reserved, committed.
  - Virtual seed is NEVER counted as real liquidity.
  - Unknown costs are explicitly UNMEASURED.
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Dict, List, Optional

_log = logging.getLogger(__name__)

from database import get_db
from config import config


class FinancialHealthState(str, Enum):
    HEALTHY = "HEALTHY"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"

class RunwayStatus(str, Enum):
    MEASURED = "MEASURED"
    PARTIALLY_MEASURED = "PARTIALLY_MEASURED"
    NO_MEASURED_BURN = "NO_MEASURED_BURN"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


@dataclass
class AssetLiquidity:
    asset: str
    total_amount: float
    available_amount: float
    reserved_amount: float
    committed_amount: float
    valuation_status: str  # e.g. "MEASURED" or "UNMEASURED" if USD equiv is missing

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RunwaySnapshot:
    timestamp: float
    liquidity: List[AssetLiquidity]
    measured_burn_24h: float
    measured_burn_7d: float
    measured_burn_30d: float
    runway_basis_days: int
    unmeasured_cost_categories: List[str]
    runway_days_measured: float
    runway_status: RunwayStatus
    financial_health: FinancialHealthState

    def to_dict(self) -> dict:
        d = asdict(self)
        d["runway_status"] = self.runway_status.value
        d["financial_health"] = self.financial_health.value
        # ensure liquidity is serialized properly
        d["liquidity"] = [l.to_dict() for l in self.liquidity]
        return d


def calculate_available_liquidity(treasury_id: str = "default_treasury") -> List[AssetLiquidity]:
    """
    Calculates multi-asset available liquidity from the treasury.
    virtual_seed_bu is strictly excluded.
    Returns a list of AssetLiquidity.
    """
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT total_balance_bu, virtual_seed_bu, on_chain_reconciled_bu,
                   unallocated_onchain_funds_bu, operating_reserve_bu, committed_funds_bu
            FROM treasury_allocations
            WHERE id = ?
            """,
            (treasury_id,)
        )
        row = cursor.fetchone()

    if not row:
        return []

    # All amounts are in base units.
    # The real economic liquidity is the reconciled on-chain funds.
    # Virtual seed is never real liquidity.
    on_chain = float(row["on_chain_reconciled_bu"])
    unallocated = float(row["unallocated_onchain_funds_bu"])
    
    # In Phase 6D, we treat on_chain as the total real pool, 
    # but the rule states: available = real_reconciled_funds + eligible_real_assets - reserve - committed
    # We will use on_chain_reconciled_bu as the primary real asset pool.
    
    total_real = on_chain
    reserved = float(row["operating_reserve_bu"])
    committed = float(row["committed_funds_bu"])
    
    available = total_real - reserved - committed

    # Return as an asset-agnostic record. Since we don't have an oracle,
    # its USD valuation status is UNMEASURED (base units are likely USDC, but we stay agnostic).
    return [
        AssetLiquidity(
            asset="USDC_BASE_UNITS",
            total_amount=total_real,
            available_amount=available,
            reserved_amount=reserved,
            committed_amount=committed,
            valuation_status="UNMEASURED"  # No mocked oracle allowed
        )
    ]


def calculate_measured_burn(window_days: int) -> tuple[float, List[str], bool]:
    """
    Calculates measured burn rate (in USD) over the last `window_days`.
    Returns (burn_amount, unmeasured_categories, has_insufficient_data).
    """
    if isinstance(window_days, bool) or not isinstance(window_days, (int, float)) or not math.isfinite(window_days) or window_days <= 0:
        raise ValueError("window_days must be a positive number")
    cutoff = time.time() - (window_days * 86400)
    
    with get_db() as conn:
        cursor = conn.cursor()
        
        # 1. Measured LLM cost
        cursor.execute(
            """
            SELECT COALESCE(SUM(planning_cost_usd), 0.0) as plan_cost
            FROM tasks
            WHERE completed_at >= ?
            """,
            (cutoff,)
        )
        plan_cost = cursor.fetchone()["plan_cost"]
        
        cursor.execute(
            """
            SELECT COALESCE(SUM(ts.llm_cost_usd), 0.0) as exec_cost
            FROM task_steps ts
            JOIN tasks t ON ts.task_id = t.id
            WHERE t.completed_at >= ?
            """,
            (cutoff,)
        )
        exec_cost = cursor.fetchone()["exec_cost"]
        
        measured_usd = plan_cost + exec_cost

        # --- Phase E1: unified spend ledger (Automaton spend-tracker parity) ---
        # The REAL cost truth lives in unified_spend_ledger: record_cognitive_cost
        # mirrors every LLM debit there (category 'inference', id prefix 'cog_'),
        # and tool_execution / onchain_fee / gas_refill are appended by the
        # spend tracker. Tasks/planning costs above only cover the task-engine
        # path; the autonomy loop NEVER writes them — so without this query the
        # runway saw $0 burn while the ledger had real spend. Fail-closed: a
        # missing table (fresh test DB) contributes $0.0, never a crash.
        try:
            cursor.execute(
                """
                SELECT amount_usd, category, metadata
                FROM unified_spend_ledger
                WHERE recorded_at >= ?
                """,
                (cutoff,),
            )
            rows = cursor.fetchall()
            ledger_usd = 0.0
            import json as _json
            for r in rows:
                amt = float(r["amount_usd"] or 0.0)
                if not math.isfinite(amt) or amt < 0.0:
                    continue
                cat = str(r["category"] or "")
                meta_raw = str(r["metadata"] or "")
                if cat == "inference":
                    try:
                        m = _json.loads(meta_raw)
                        provider = str(m.get("provider", "")).lower()
                        if provider in ("mock", "ollama", "local"):
                            continue
                    except Exception as exc:
                        _log.debug("runway: malformed inference metadata skipped: %s", exc)
                ledger_usd += amt
            measured_usd = round(measured_usd + ledger_usd, 8)
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        
        # 2. Find unmeasured categories in this window
        cursor.execute(
            """
            SELECT DISTINCT category
            FROM task_resource_usage
            WHERE recorded_at >= ? AND monetary_status = 'UNMEASURED'
            """,
            (cutoff,)
        )
        unmeasured_cats = [r["category"] for r in cursor.fetchall()]
        
        # 3. Check for insufficient data:
        # If the earliest task in the DB is newer than the cutoff, we don't have a full window of data.
        # But if the DB is empty, it's also insufficient.
        cursor.execute("SELECT MIN(completed_at) as earliest FROM tasks WHERE completed_at IS NOT NULL")
        earliest_row = cursor.fetchone()
        earliest = earliest_row["earliest"] if earliest_row and earliest_row["earliest"] else None
        
        has_insufficient = False
        if not earliest or earliest > cutoff:
            has_insufficient = True

    return measured_usd, unmeasured_cats, has_insufficient


def generate_financial_snapshot() -> RunwaySnapshot:
    """
    Generates a full auditable financial snapshot of the agent's runway and health.
    Thresholds: >30 HEALTHY, 8-30 WARNING, 0-7 CRITICAL
    """
    liquidity_list = calculate_available_liquidity()
    
    burn_24h, unmeasured_24h, _ = calculate_measured_burn(1)
    burn_7d, unmeasured_7d, _ = calculate_measured_burn(7)
    burn_30d, unmeasured_30d, insuff_30d = calculate_measured_burn(30)
    
    # Consolidate unmeasured categories — only from real DB records, never fabricated
    unmeasured = sorted(list(set(unmeasured_24h + unmeasured_7d + unmeasured_30d)))
    # NOTE: if unmeasured = [] it means NO unmeasured categories were recorded.
    # Do NOT add hardcoded fallbacks — that would be fabricating economic state.
    

    # Runway Basis: 30-day measured burn.
    runway_basis_days = 30
    
    # Total available across all assets (assuming 1:1 for now since we only have USDC_BASE_UNITS)
    # BUT wait, the rule says: DO NOT convert on-chain assets to USD using a fabricated oracle.
    # We have burn in USD, and liquidity in USDC_BASE_UNITS.
    # Since 1 USDC_BASE_UNIT = 10^-6 USDC, we can convert natively IF the asset is USDC.
    # For generic assets, if USD valuation is UNMEASURED, we cannot calculate a combined runway.
    
    total_available_usd = 0.0
    for liq in liquidity_list:
        if liq.asset == "USDC_BASE_UNITS":
            total_available_usd += liq.available_amount / 1_000_000.0
        else:
            # We don't know the USD value, ignore from USD runway calculation.
            pass

    status = RunwayStatus.MEASURED
    health = FinancialHealthState.HEALTHY
    runway_days = 0.0
    
    if total_available_usd <= 0:
        runway_days = 0.0
        health = FinancialHealthState.CRITICAL
        if unmeasured:
            status = RunwayStatus.PARTIALLY_MEASURED
    elif insuff_30d:
        status = RunwayStatus.INSUFFICIENT_DATA
        health = FinancialHealthState.UNKNOWN
    elif not math.isfinite(burn_30d) or burn_30d <= 0.0:
        status = RunwayStatus.NO_MEASURED_BURN
        health = FinancialHealthState.UNKNOWN
        # Can't calculate runway days without burn
        if unmeasured:
            status = RunwayStatus.PARTIALLY_MEASURED
    else:
        # burn_30d is the total burn over 30 days. Daily average = burn_30d / 30
        daily_burn = burn_30d / 30.0
        if daily_burn <= 0.0 or not math.isfinite(total_available_usd / daily_burn):
            status = RunwayStatus.PARTIALLY_MEASURED if unmeasured else RunwayStatus.NO_MEASURED_BURN
            health = FinancialHealthState.UNKNOWN
            runway_days = 0.0
        else:
            runway_days = total_available_usd / daily_burn
            if unmeasured:
                status = RunwayStatus.PARTIALLY_MEASURED

            # Apply configurable thresholds (defaults)
            if runway_days > 30:
                health = FinancialHealthState.HEALTHY
            elif runway_days >= 8:
                health = FinancialHealthState.WARNING
            else:
                health = FinancialHealthState.CRITICAL

    snap = RunwaySnapshot(
        timestamp=time.time(),
        liquidity=liquidity_list,
        measured_burn_24h=burn_24h,
        measured_burn_7d=burn_7d,
        measured_burn_30d=burn_30d,
        runway_basis_days=runway_basis_days,
        unmeasured_cost_categories=unmeasured,
        runway_days_measured=round(runway_days, 2),
        runway_status=status,
        financial_health=health
    )
    
    # Persist the snapshot
    from economic_core.persistence import save_runway_snapshot
    save_runway_snapshot(snap)
    
    return snap
