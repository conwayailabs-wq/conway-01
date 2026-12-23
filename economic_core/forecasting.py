"""
Phase 6E: Deterministic, auditable financial forecasting.

STRICT INVARIANTS (inherit from 6D):
  - NO autonomous spending.
  - NO mocked USD price oracles / FX inventions.
  - Asset-agnostic: valuation = UNMEASURED when no verified oracle.
  - Virtual seed NEVER contributes to forecast liquidity, runway, or confidence.
  - Unallocated funds NEVER contribute to forecast liquidity.
  - Operating reserve and committed funds EXCLUDED from spendable projection.
  - Unknown costs explicitly reported; NEVER silently zeroed.

FORECAST MODEL (deterministic, no ML):
  Baseline  = average daily burn from longest available window.
  Best-case  = minimum observed average daily burn across windows.
  Worst-case = maximum observed average daily burn across windows.
  Confidence depends strictly on data completeness, not optimism.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import List, Optional

from database import get_db
from economic_core.runway import (
    calculate_available_liquidity,
    calculate_measured_burn,
    FinancialHealthState,
    RunwayStatus,
    AssetLiquidity,
)


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class ForecastStatus(str, Enum):
    MEASURED        = "MEASURED"
    PARTIALLY_MEASURED = "PARTIALLY_MEASURED"
    NO_MEASURED_BURN   = "NO_MEASURED_BURN"
    INSUFFICIENT_DATA  = "INSUFFICIENT_DATA"


class ForecastConfidence(str, Enum):
    HIGH    = "HIGH"     # Full 30-day window, all categories measured
    MEDIUM  = "MEDIUM"   # 7-day window present, some unmeasured categories
    LOW     = "LOW"      # Only 24-hour window
    UNKNOWN = "UNKNOWN"  # Insufficient data to estimate


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class BurnScenario:
    """Daily burn projection for one scenario (best / baseline / worst)."""
    projected_daily_burn: float          # USD per day
    runway_days: float                   # available_liquidity_usd / daily_burn
    scenario: str                        # "best_case" | "baseline" | "worst_case"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ForecastSnapshot:
    timestamp: float

    # Liquidity (identical semantics to Phase 6D)
    liquidity: List[AssetLiquidity]
    available_liquidity_usd: float       # converted ONLY for USDC_BASE_UNITS at 1e-6; else 0
    operating_reserve_bu: float
    committed_funds_bu: float

    # Measured historical burn
    measured_burn_24h: float
    measured_burn_7d: float
    measured_burn_30d: float

    # Trend (positive = burn accelerating, negative = decelerating)
    burn_trend_7d_vs_30d: Optional[float]  # = (7d_daily - 30d_daily) / 30d_daily; None if unavailable

    # Scenario projections
    best_case: BurnScenario
    baseline: BurnScenario
    worst_case: BurnScenario

    # Metadata
    forecast_status: ForecastStatus
    confidence: ForecastConfidence
    unmeasured_cost_categories: List[str]

    # Valuation status (UNMEASURED if no price oracle)
    valuation_status: str = "UNMEASURED"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["forecast_status"] = self.forecast_status.value
        d["confidence"] = self.confidence.value
        d["liquidity"] = [l.to_dict() for l in self.liquidity]
        d["best_case"] = self.best_case.to_dict()
        d["baseline"] = self.baseline.to_dict()
        d["worst_case"] = self.worst_case.to_dict()
        return d


# ---------------------------------------------------------------------------
# Core helpers
# ---------------------------------------------------------------------------

def _available_usd(liquidity: List[AssetLiquidity]) -> float:
    """
    Convert available_amount to a USD-comparable figure ONLY for USDC_BASE_UNITS
    using native USDC decimals (1e-6). No exchange-rate oracle applied.
    For any other asset, contribute 0 (valuation UNMEASURED).
    """
    total = 0.0
    for liq in liquidity:
        if liq.asset == "USDC_BASE_UNITS":
            total += liq.available_amount / 1_000_000.0
    return total


def _daily_burn(total_burn: float, window_days: int) -> float:
    """Average daily burn from a measured window total."""
    if window_days <= 0 or isinstance(total_burn, bool) or not math.isfinite(float(total_burn)):
        return 0.0
    return max(0.0, float(total_burn)) / window_days


def _runway_days(avail_usd: float, daily_burn: float) -> float:
    """
    Runway = eligible_usd / daily_burn.
    Returns 0.0 if avail_usd <= 0.
    Returns 0.0 if daily_burn <= 0 (caller must mark as NO_MEASURED_BURN).
    Never returns infinity.
    """
    if (
        isinstance(avail_usd, bool)
        or isinstance(daily_burn, bool)
        or not math.isfinite(float(avail_usd))
        or not math.isfinite(float(daily_burn))
        or avail_usd <= 0
        or daily_burn <= 0
    ):
        return 0.0
    ratio = float(avail_usd) / float(daily_burn)
    return ratio if math.isfinite(ratio) else 0.0


def _build_scenario(daily_burn: float, avail_usd: float, name: str) -> BurnScenario:
    safe_daily = float(daily_burn) if (not isinstance(daily_burn, bool) and math.isfinite(float(daily_burn)) and daily_burn >= 0.0) else 0.0
    return BurnScenario(
        projected_daily_burn=round(safe_daily, 8),
        runway_days=round(_runway_days(avail_usd, safe_daily), 2),
        scenario=name,
    )


def _determine_confidence(
    insuff_30d: bool,
    insuff_7d: bool,
    unmeasured: List[str],
) -> ForecastConfidence:
    if insuff_30d and insuff_7d:
        return ForecastConfidence.UNKNOWN
    if insuff_30d and not insuff_7d:
        return ForecastConfidence.LOW
    # Have 30d data
    if unmeasured:
        return ForecastConfidence.MEDIUM
    return ForecastConfidence.HIGH


def _determine_status(
    avail_usd: float,
    insuff_30d: bool,
    baseline_daily: float,
    unmeasured: List[str],
) -> ForecastStatus:
    if avail_usd <= 0:
        # Still report a status — liquidity state is reported via runway=0
        pass
    if insuff_30d:
        return ForecastStatus.INSUFFICIENT_DATA
    if baseline_daily <= 0:
        return ForecastStatus.NO_MEASURED_BURN
    if unmeasured:
        return ForecastStatus.PARTIALLY_MEASURED
    return ForecastStatus.MEASURED


def _treasury_reserve_committed() -> tuple[float, float]:
    """Read operating reserve and committed funds directly from DB (read-only)."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT operating_reserve_bu, committed_funds_bu FROM treasury_allocations WHERE id = 'default_treasury'"
        )
        row = cursor.fetchone()
    if not row:
        return 0.0, 0.0
    return float(row["operating_reserve_bu"]), float(row["committed_funds_bu"])


# ---------------------------------------------------------------------------
# Main forecast generator
# ---------------------------------------------------------------------------

def generate_forecast() -> ForecastSnapshot:
    """
    Produces a deterministic, auditable financial forecast.
    All values derived from measured historical data — no invented assumptions.
    """
    # 1. Eligible real liquidity (virtual seed excluded by calculate_available_liquidity)
    liquidity = calculate_available_liquidity()
    avail_usd = _available_usd(liquidity)

    # 2. Treasury structural figures
    reserve_bu, committed_bu = _treasury_reserve_committed()

    # 3. Measured burn across all windows
    burn_24h, unmeas_24h, insuff_24h = calculate_measured_burn(1)
    burn_7d,  unmeas_7d,  insuff_7d  = calculate_measured_burn(7)
    burn_30d, unmeas_30d, insuff_30d = calculate_measured_burn(30)

    # 4. Consolidated unmeasured categories (always explicitly reported)
    unmeasured = sorted(list(set(unmeas_24h + unmeas_7d + unmeas_30d)))
    if not unmeasured:
        # Structural unknowns always present (Phase 6C invariant)
        unmeasured = ["compute", "infrastructure", "rpc", "tool_execution"]

    # 5. Daily burn averages for each window
    daily_24h = _daily_burn(burn_24h, 1)
    daily_7d  = _daily_burn(burn_7d,  7)
    daily_30d = _daily_burn(burn_30d, 30)

    # 6. Burn trend: (7d_daily - 30d_daily) / 30d_daily (None if no 30d data)
    burn_trend: Optional[float] = None
    if not insuff_30d and daily_30d > 0:
        burn_trend = round((daily_7d - daily_30d) / daily_30d, 4)

    # 7. Scenario construction
    #    Baseline: longest reliable window (30d if available, else 7d, else 24h)
    #    Best-case: minimum observed daily burn from available windows
    #    Worst-case: maximum observed daily burn from available windows

    available_dailys = []
    if not insuff_30d:
        available_dailys.append(daily_30d)
    if not insuff_7d:
        available_dailys.append(daily_7d)
    # 24h is always a data point (even if very short window)
    if burn_24h > 0:
        available_dailys.append(daily_24h)

    if not available_dailys:
        # No data at all
        baseline_daily = 0.0
        best_daily     = 0.0
        worst_daily    = 0.0
    else:
        # Baseline uses longest window
        if not insuff_30d:
            baseline_daily = daily_30d
        elif not insuff_7d:
            baseline_daily = daily_7d
        else:
            baseline_daily = daily_24h

        best_daily  = min(available_dailys)
        worst_daily = max(available_dailys)

    baseline  = _build_scenario(baseline_daily,  avail_usd, "baseline")
    best_case = _build_scenario(best_daily,       avail_usd, "best_case")
    worst_case = _build_scenario(worst_daily,     avail_usd, "worst_case")

    # 8. Confidence and status
    confidence = _determine_confidence(insuff_30d, insuff_7d, unmeasured)
    status     = _determine_status(avail_usd, insuff_30d, baseline_daily, unmeasured)

    snap = ForecastSnapshot(
        timestamp=time.time(),
        liquidity=liquidity,
        available_liquidity_usd=round(avail_usd, 6),
        operating_reserve_bu=reserve_bu,
        committed_funds_bu=committed_bu,
        measured_burn_24h=round(burn_24h, 8),
        measured_burn_7d=round(burn_7d, 8),
        measured_burn_30d=round(burn_30d, 8),
        burn_trend_7d_vs_30d=burn_trend,
        best_case=best_case,
        baseline=baseline,
        worst_case=worst_case,
        forecast_status=status,
        confidence=confidence,
        unmeasured_cost_categories=unmeasured,
        valuation_status="UNMEASURED",   # no price oracle
    )

    # 9. Persist the forecast snapshot
    from economic_core.forecast_persistence import save_forecast_snapshot
    save_forecast_snapshot(snap)

    return snap
