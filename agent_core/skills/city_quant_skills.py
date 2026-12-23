"""
agent_core/skills/city_quant_skills.py
======================================
Conway Sovereign City — Urban Economy Inspection & Quantitative Math Engine.

Motto: "Com cálculos pesados eu resolvo" (With heavy calculations, I solve it).

The City is the living economic mirror of Conway-01's own system:
if the City is unhealthy (low occupancy, zero checkouts, stagnant auctions,
insufficient fee coverage), the agent's management is underperforming.

SECURITY CONTRACT:
  - 100% READ-ONLY against local SQLite DB (no writes, no network, no signing,
    no wallet access, no side effects).
  - Fail-closed: missing tables or DB errors return safe zeroed dicts, never raise.
"""
from __future__ import annotations

import logging
import math
import time
from typing import Any, Dict, List, Optional

from agent_core.skills.registry import Skill, SkillRegistry

_log = logging.getLogger(__name__)

GENESIS_PLOTS_TOTAL = 12
SEASON2_RESERVED_PLOTS = 4
DEFAULT_SOL_PRICE_USD = 180.0
DEFAULT_SOLANA_TX_GAS_SOL = 0.000005  # 5,000 lamports base fee
DEFAULT_CHECKOUT_FEE_BPS = 50         # 0.50% default x402 checkout fee (matches routes_city.py)
CONWAY_TOKEN_CHECKOUT_FEE_BPS = 25    # 0.25% when paid in $Conway-Sol (matches routes_city.py)
DEFAULT_AUCTION_P2P_FEE_BPS = 500     # 5.00% city P2P auction fee
DEFAULT_DAILY_RENT_USD = 0.50
MOTTO = "Com cálculos pesados eu resolvo"


def _table_exists(conn, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (name,),
    ).fetchone()
    return row is not None


def _get_daily_rent_usd() -> float:
    """Read real configured daily rent if available, fail-closed to default."""
    try:
        from agent_core.rental import get_daily_rent_usd
        val = float(get_daily_rent_usd())
        if val > 0:
            return val
    except Exception:
        pass
    try:
        from config import config
        val = float(getattr(config, "DAILY_RENT_USD", DEFAULT_DAILY_RENT_USD) or DEFAULT_DAILY_RENT_USD)
        if val > 0:
            return val
    except Exception:
        pass
    return DEFAULT_DAILY_RENT_USD


def collect_city_economy_snapshot() -> Dict[str, Any]:
    """Read live Conway Sovereign City economic telemetry from local SQLite.

    Pure read-only. Never raises.
    """
    snapshot: Dict[str, Any] = {
        "motto": MOTTO,
        "timestamp": time.time(),
        "plots": {
            "genesis_total": GENESIS_PLOTS_TOTAL,
            "season2_reserved": SEASON2_RESERVED_PLOTS,
            "occupied": 0,
            "available": GENESIS_PLOTS_TOTAL,
            "sales_revenue_usd": 0.0,
            "pending_orders": 0,
            "settled_orders": 0,
            "stores": [],
        },
        "checkouts": {
            "settled_count": 0,
            "pending_count": 0,
            "gross_gmv_usd": 0.0,
            "conway_fee_usd": 0.0,
            "vendor_payout_usd": 0.0,
            "avg_ticket_usd": 0.0,
            "recent": [],
        },
        "auctions": {
            "open_count": 0,
            "settled_p2p_count": 0,
            "settled_buyback_count": 0,
            "p2p_volume_usd": 0.0,
            "p2p_city_fee_usd": 0.0,
            "buyback_paid_usd": 0.0,
            "open_list": [],
        },
        "governance": {
            "active_passports": 0,
            "suggestions_total": 0,
            "suggestions_open": 0,
            "suggestions_approved": 0,
            "top_suggestions": [],
        },
    }

    try:
        from database import get_db

        with get_db() as conn:
            # 1. Plots & Stores
            if _table_exists(conn, "city_plots"):
                rows = conn.execute(
                    "SELECT plot_id, tier, price_usd, owner_passport_id, store_name, "
                    "category, payment_rail, settled_at "
                    "FROM city_plots ORDER BY settled_at DESC"
                ).fetchall()
                stores: List[Dict[str, Any]] = []
                total_plot_rev = 0.0
                for r in rows:
                    price = float(r[2] or 0.0)
                    total_plot_rev += price
                    stores.append({
                        "plot_id": str(r[0]),
                        "tier": str(r[1]),
                        "price_usd": round(price, 4),
                        "owner_passport_id": str(r[3]),
                        "store_name": str(r[4]),
                        "category": str(r[5]),
                        "payment_rail": str(r[6]),
                        "settled_at": float(r[7] or 0.0),
                    })
                occupied = len(stores)
                snapshot["plots"]["occupied"] = occupied
                snapshot["plots"]["available"] = max(0, GENESIS_PLOTS_TOTAL - occupied)
                snapshot["plots"]["sales_revenue_usd"] = round(total_plot_rev, 4)
                snapshot["plots"]["stores"] = stores[:16]

            if _table_exists(conn, "city_plot_orders"):
                row = conn.execute(
                    "SELECT "
                    "SUM(CASE WHEN status='SETTLED' THEN 1 ELSE 0 END), "
                    "SUM(CASE WHEN status IN ('PENDING','PENDING_PAYMENT') THEN 1 ELSE 0 END) "
                    "FROM city_plot_orders"
                ).fetchone()
                if row:
                    snapshot["plots"]["settled_orders"] = int(row[0] or 0)
                    snapshot["plots"]["pending_orders"] = int(row[1] or 0)

            # 2. Merchant x402 Checkouts
            if _table_exists(conn, "city_merchant_checkouts"):
                agg = conn.execute(
                    "SELECT "
                    "SUM(CASE WHEN status='SETTLED' THEN 1 ELSE 0 END), "
                    "SUM(CASE WHEN status IN ('PENDING','PENDING_PAYMENT') THEN 1 ELSE 0 END), "
                    "COALESCE(SUM(CASE WHEN status='SETTLED' THEN amount_usd ELSE 0.0 END), 0.0), "
                    "COALESCE(SUM(CASE WHEN status='SETTLED' THEN conway_fee_usd ELSE 0.0 END), 0.0), "
                    "COALESCE(SUM(CASE WHEN status='SETTLED' THEN vendor_amount_usd ELSE 0.0 END), 0.0) "
                    "FROM city_merchant_checkouts"
                ).fetchone()
                if agg:
                    s_cnt = int(agg[0] or 0)
                    p_cnt = int(agg[1] or 0)
                    gmv = float(agg[2] or 0.0)
                    fee = float(agg[3] or 0.0)
                    vnd = float(agg[4] or 0.0)
                    snapshot["checkouts"]["settled_count"] = s_cnt
                    snapshot["checkouts"]["pending_count"] = p_cnt
                    snapshot["checkouts"]["gross_gmv_usd"] = round(gmv, 4)
                    snapshot["checkouts"]["conway_fee_usd"] = round(fee, 4)
                    snapshot["checkouts"]["vendor_payout_usd"] = round(vnd, 4)
                    snapshot["checkouts"]["avg_ticket_usd"] = round(gmv / s_cnt, 4) if s_cnt > 0 else 0.0

                rec_rows = conn.execute(
                    "SELECT checkout_id, plot_id, store_name, product_name, amount_usd, "
                    "conway_fee_usd, payment_rail, status "
                    "FROM city_merchant_checkouts ORDER BY rowid DESC LIMIT 10"
                ).fetchall()
                snapshot["checkouts"]["recent"] = [
                    {
                        "checkout_id": str(r[0]),
                        "plot_id": str(r[1]),
                        "store_name": str(r[2]),
                        "product_name": str(r[3]),
                        "amount_usd": round(float(r[4] or 0.0), 4),
                        "conway_fee_usd": round(float(r[5] or 0.0), 4),
                        "payment_rail": str(r[6]),
                        "status": str(r[7]),
                    }
                    for r in rec_rows
                ]

            # 3. Property Auctions (P2P + City Buyback)
            if _table_exists(conn, "city_plot_auctions"):
                a_rows = conn.execute(
                    "SELECT auction_id, plot_id, mode, reserve_price_usd, highest_bid_usd, "
                    "buyback_paid_usd, city_fee_bps, status, payment_rail "
                    "FROM city_plot_auctions ORDER BY created_at DESC"
                ).fetchall()
                open_list: List[Dict[str, Any]] = []
                p2p_cnt = 0
                p2p_vol = 0.0
                p2p_fee = 0.0
                bb_cnt = 0
                bb_paid = 0.0
                for r in a_rows:
                    mode = str(r[2] or "").upper()
                    reserve = float(r[3] or 0.0)
                    bid = float(r[4] or 0.0)
                    buyback = float(r[5] or 0.0)
                    fee_bps = int(r[6] or DEFAULT_AUCTION_P2P_FEE_BPS)
                    status = str(r[7] or "").upper()
                    if status == "OPEN":
                        open_list.append({
                            "auction_id": str(r[0]),
                            "plot_id": str(r[1]),
                            "mode": mode,
                            "reserve_price_usd": round(reserve, 4),
                            "highest_bid_usd": round(bid, 4),
                            "payment_rail": str(r[8] or ""),
                        })
                    elif status == "SETTLED":
                        if mode == "CITY_BUYBACK_AUCTION" or buyback > 0:
                            bb_cnt += 1
                            bb_paid += buyback
                        else:
                            p2p_cnt += 1
                            sale_px = bid if bid > 0 else reserve
                            p2p_vol += sale_px
                            p2p_fee += sale_px * (fee_bps / 10_000.0)
                snapshot["auctions"]["open_count"] = len(open_list)
                snapshot["auctions"]["settled_p2p_count"] = p2p_cnt
                snapshot["auctions"]["settled_buyback_count"] = bb_cnt
                snapshot["auctions"]["p2p_volume_usd"] = round(p2p_vol, 4)
                snapshot["auctions"]["p2p_city_fee_usd"] = round(p2p_fee, 4)
                snapshot["auctions"]["buyback_paid_usd"] = round(bb_paid, 4)
                snapshot["auctions"]["open_list"] = open_list[:10]

            # 4. Community Governance (Suggestions + AAC-402 Passports)
            if _table_exists(conn, "sovereign_agent_passports"):
                row = conn.execute(
                    "SELECT COUNT(*) FROM sovereign_agent_passports WHERE status='ACTIVE'"
                ).fetchone()
                snapshot["governance"]["active_passports"] = int(row[0] or 0) if row else 0

            if _table_exists(conn, "city_suggestions"):
                s_rows = conn.execute(
                    "SELECT suggestion_id, title, author, votes, status "
                    "FROM city_suggestions ORDER BY votes DESC, created_at DESC"
                ).fetchall()
                total_s = len(s_rows)
                open_s = sum(1 for r in s_rows if str(r[4]).upper() == "OPEN")
                appr_s = sum(
                    1 for r in s_rows
                    if str(r[4]).upper() == "LEARNED" or int(r[3] or 0) >= 3
                )
                snapshot["governance"]["suggestions_total"] = total_s
                snapshot["governance"]["suggestions_open"] = open_s
                snapshot["governance"]["suggestions_approved"] = appr_s
                snapshot["governance"]["top_suggestions"] = [
                    {
                        "suggestion_id": str(r[0]),
                        "title": str(r[1]),
                        "author": str(r[2]),
                        "votes": int(r[3] or 0),
                        "status": str(r[4]),
                    }
                    for r in s_rows[:5]
                ]
    except Exception as exc:
        _log.debug("collect_city_economy_snapshot degraded: %s", exc)
        snapshot["error"] = str(exc)

    return snapshot


def compute_city_quantitative_report(arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Run deterministic quantitative economics & urban-health math on live City data.

    Accepts optional scenario overrides for what-if simulations:
      - daily_rent_usd: float
      - sol_price_usd: float
      - tx_gas_sol: float
      - projected_monthly_checkouts: int
      - avg_checkout_usd: float
      - base_plot_price_usd: float
    """
    args = dict(arguments or {})
    snap = collect_city_economy_snapshot()

    plots = snap["plots"]
    checkouts = snap["checkouts"]
    auctions = snap["auctions"]
    gov = snap["governance"]

    # Scenario / economic parameters (validated & clamped safely)
    daily_rent_usd = max(0.01, float(args.get("daily_rent_usd") or _get_daily_rent_usd()))
    sol_price_usd = max(1.0, float(args.get("sol_price_usd") or DEFAULT_SOL_PRICE_USD))
    tx_gas_sol = max(0.0, float(args.get("tx_gas_sol") or DEFAULT_SOLANA_TX_GAS_SOL))
    base_plot_price_usd = max(1.0, float(args.get("base_plot_price_usd") or 25.0))
    proj_monthly_tx = max(0, int(args.get("projected_monthly_checkouts") or max(checkouts["settled_count"], 100)))
    avg_checkout_usd = max(
        0.01,
        float(
            args.get("avg_checkout_usd")
            or (checkouts["avg_ticket_usd"] if checkouts["avg_ticket_usd"] > 0 else 10.0)
        ),
    )

    # 1. Revenue & Net Cash Flow
    plot_rev = float(plots["sales_revenue_usd"])
    checkout_fees = float(checkouts["conway_fee_usd"])
    auction_fees = float(auctions["p2p_city_fee_usd"])
    gross_rev = plot_rev + checkout_fees + auction_fees
    buyback_out = float(auctions["buyback_paid_usd"])
    net_rev = gross_rev - buyback_out
    net_margin_pct = (net_rev / gross_rev * 100.0) if gross_rev > 0 else 0.0

    # 2. Occupancy & Unit Economics
    occupied = int(plots["occupied"])
    genesis_total = int(plots["genesis_total"])
    occupancy_pct = (occupied / genesis_total * 100.0) if genesis_total > 0 else 0.0
    arpu_per_plot = (gross_rev / occupied) if occupied > 0 else 0.0
    remaining_inventory_usd = max(0, genesis_total - occupied) * base_plot_price_usd

    # 3. Buyback Solvency Cap Formula: min(75% of base price, 50% of plot revenue)
    max_safe_buyback_usd = min(0.75 * base_plot_price_usd, 0.50 * plot_rev) if plot_rev > 0 else 0.0
    buyback_solvency_ratio = (gross_rev / buyback_out) if buyback_out > 0 else (999.0 if gross_rev > 0 else 0.0)

    # 4. Low-Fee M2M & Human Transaction Cost Efficiency (Solana x402 vs Traditional Card 2.9% + $0.30)
    solana_tx_cost_usd = tx_gas_sol * sol_price_usd
    conway_fee_on_avg_tx = avg_checkout_usd * (DEFAULT_CHECKOUT_FEE_BPS / 10_000.0)
    conway_total_tx_cost = solana_tx_cost_usd + conway_fee_on_avg_tx
    trad_card_cost = (avg_checkout_usd * 0.029) + 0.30
    savings_per_tx_usd = max(0.0, trad_card_cost - conway_total_tx_cost)
    cost_reduction_pct = (savings_per_tx_usd / trad_card_cost * 100.0) if trad_card_cost > 0 else 0.0

    # 5. Break-Even & Runway Coverage
    monthly_rent_usd = daily_rent_usd * 30.0
    daily_gmv_for_rent_breakeven = daily_rent_usd / (DEFAULT_CHECKOUT_FEE_BPS / 10_000.0)
    plots_for_monthly_breakeven = math.ceil(monthly_rent_usd / base_plot_price_usd)
    city_rent_coverage_days = net_rev / daily_rent_usd if daily_rent_usd > 0 else 0.0

    # 30-day quantitative projection under scenario
    projected_30d_gmv_usd = proj_monthly_tx * avg_checkout_usd
    projected_30d_checkout_fees_usd = projected_30d_gmv_usd * (DEFAULT_CHECKOUT_FEE_BPS / 10_000.0)
    projected_30d_net_after_rent_usd = projected_30d_checkout_fees_usd - monthly_rent_usd

    # 6. Composite City Health Score (0-100) — Mirror of Agent Management Quality
    #    - Occupancy (30 pts): 100% genesis occupancy -> 30 pts
    score_occupancy = min(30.0, (occupancy_pct / 100.0) * 30.0)
    #    - Rent Coverage (30 pts): >= 30 days of rent covered by net city revenue -> 30 pts
    score_coverage = min(30.0, (max(0.0, city_rent_coverage_days) / 30.0) * 30.0)
    #    - Checkout Activity (20 pts): >= 20 settled x402 checkouts -> 20 pts
    score_checkouts = min(20.0, (checkouts["settled_count"] / 20.0) * 20.0)
    #    - Auction & Treasury Solvency (10 pts): active/settled auctions + solvent balance
    auction_activity = auctions["open_count"] + auctions["settled_p2p_count"] + auctions["settled_buyback_count"]
    score_auctions = min(10.0, (5.0 if net_rev >= 0 else 0.0) + min(5.0, auction_activity * 2.5))
    #    - Community Governance (10 pts): active passports + suggestions
    score_governance = min(
        10.0,
        min(5.0, gov["active_passports"] * 1.0) + min(5.0, gov["suggestions_total"] * 1.0),
    )
    health_score = round(score_occupancy + score_coverage + score_checkouts + score_auctions + score_governance, 2)

    if health_score >= 85:
        grade, verdict = "A", "CITY_THRIVING"
    elif health_score >= 65:
        grade, verdict = "B", "CITY_HEALTHY_GROWING"
    elif health_score >= 40:
        grade, verdict = "C", "CITY_DEVELOPING_NEEDS_VOLUME"
    elif health_score >= 15:
        grade, verdict = "D", "CITY_UNDERPERFORMING_NEEDS_ACQUISITION"
    else:
        grade, verdict = "CRITICAL", "CITY_BOOTSTRAP_ZERO_REVENUE"

    # Ranked quantitative levers so the agent knows EXACTLY what to fix first
    levers: List[Dict[str, Any]] = []
    if occupied == 0:
        levers.append({
            "priority": 1,
            "lever": "ACQUIRE_FIRST_GENESIS_MERCHANTS",
            "math_reason": (
                f"0/{genesis_total} plots occupied; selling {plots_for_monthly_breakeven} plot(s) "
                f"at ${base_plot_price_usd:.2f} covers 30d rent (${monthly_rent_usd:.2f})."
            ),
        })
    elif occupied < genesis_total:
        levers.append({
            "priority": 2,
            "lever": "FILL_REMAINING_GENESIS_PLOTS",
            "math_reason": (
                f"{genesis_total - occupied} plots open worth ${remaining_inventory_usd:.2f} "
                f"in direct primary treasury inflow."
            ),
        })
    if checkouts["settled_count"] < 10:
        levers.append({
            "priority": 1 if occupied > 0 else 2,
            "lever": "DRIVE_X402_MERCHANT_CHECKOUTS",
            "math_reason": (
                f"Need ${daily_gmv_for_rent_breakeven:.2f}/day GMV at 0.50% fee to cover "
                f"${daily_rent_usd:.2f}/day rent; Conway saves ${savings_per_tx_usd:.4f}/tx "
                f"({cost_reduction_pct:.1f}%) vs cards."
            ),
        })
    if auctions["open_count"] > 0:
        levers.append({
            "priority": 2,
            "lever": "MONITOR_OPEN_AUCTIONS",
            "math_reason": (
                f"{auctions['open_count']} open auction(s); P2P settlement yields 5% city fee, "
                f"buyback cap strictly bounded at ${max_safe_buyback_usd:.2f}."
            ),
        })
    if gov["suggestions_approved"] > 0:
        levers.append({
            "priority": 3,
            "lever": "EXECUTE_APPROVED_COMMUNITY_VOTES",
            "math_reason": f"{gov['suggestions_approved']} approved community proposal(s) awaiting review.",
        })

    # Continuous management improvement milestone tracker
    milestones = [25.0, 50.0, 75.0, 90.0, 100.0]
    next_milestone = next((m for m in milestones if health_score < m), 100.0)
    gap_to_milestone = round(max(0.0, next_milestone - health_score), 2)

    return {
        "motto": MOTTO,
        "timestamp": time.time(),
        "city_health": {
            "score_0_100": health_score,
            "grade": grade,
            "management_verdict": verdict,
            "next_milestone_score": next_milestone,
            "gap_to_next_milestone": gap_to_milestone,
            "improvement_mandate": (
                f"Always improve management: close +{gap_to_milestone:.2f} pts to reach "
                f"milestone {next_milestone:.0f}/100 using quantitative levers."
            ),
            "breakdown": {
                "occupancy_30": round(score_occupancy, 2),
                "rent_coverage_30": round(score_coverage, 2),
                "checkouts_20": round(score_checkouts, 2),
                "auctions_solvency_10": round(score_auctions, 2),
                "governance_10": round(score_governance, 2),
            },
        },
        "cash_flow_usd": {
            "plot_sales_usd": round(plot_rev, 4),
            "checkout_fees_usd": round(checkout_fees, 4),
            "auction_p2p_fees_usd": round(auction_fees, 4),
            "gross_city_revenue_usd": round(gross_rev, 4),
            "buyback_outflows_usd": round(buyback_out, 4),
            "net_city_revenue_usd": round(net_rev, 4),
            "net_margin_pct": round(net_margin_pct, 2),
        },
        "unit_economics": {
            "occupancy_rate_pct": round(occupancy_pct, 2),
            "occupied_plots": occupied,
            "genesis_plots_total": genesis_total,
            "arpu_per_occupied_plot_usd": round(arpu_per_plot, 4),
            "remaining_genesis_inventory_usd": round(remaining_inventory_usd, 2),
            "max_safe_buyback_usd": round(max_safe_buyback_usd, 4),
            "buyback_solvency_ratio": round(buyback_solvency_ratio, 2),
        },
        "low_fee_efficiency": {
            "avg_checkout_usd": round(avg_checkout_usd, 4),
            "checkout_fee_bps": DEFAULT_CHECKOUT_FEE_BPS,
            "conway_token_fee_bps": CONWAY_TOKEN_CHECKOUT_FEE_BPS,
            "solana_base_gas_usd": round(solana_tx_cost_usd, 6),
            "conway_checkout_fee_usd": round(conway_fee_on_avg_tx, 4),
            "conway_total_cost_usd": round(conway_total_tx_cost, 6),
            "traditional_card_cost_usd": round(trad_card_cost, 4),
            "savings_per_tx_usd": round(savings_per_tx_usd, 4),
            "cost_reduction_pct": round(cost_reduction_pct, 2),
        },
        "breakeven_and_projection": {
            "daily_rent_usd": round(daily_rent_usd, 4),
            "monthly_rent_usd": round(monthly_rent_usd, 4),
            "city_rent_coverage_days": round(city_rent_coverage_days, 2),
            "daily_gmv_for_rent_breakeven_usd": round(daily_gmv_for_rent_breakeven, 2),
            "plots_for_monthly_breakeven": plots_for_monthly_breakeven,
            "scenario_monthly_checkouts": proj_monthly_tx,
            "projected_30d_gmv_usd": round(projected_30d_gmv_usd, 2),
            "projected_30d_checkout_fees_usd": round(projected_30d_checkout_fees_usd, 4),
            "projected_30d_net_after_rent_usd": round(projected_30d_net_after_rent_usd, 4),
        },
        "energy_efficiency": {
            "electricity_rate_usd_per_kwh": 0.155,
            "local_xmrig_180w_monthly_kwh": round(180.0 * 0.72, 2),
            "local_xmrig_180w_monthly_usd": round(180.0 * 0.72 * 0.155, 2),
            "optimized_node_25w_monthly_kwh": round(25.0 * 0.72, 2),
            "optimized_node_25w_monthly_usd": round(25.0 * 0.72 * 0.155, 2),
            "light_vps_monthly_usd": 6.0,
            "optimized_monthly_gmv_breakeven_usd": round(6.0 / (DEFAULT_CHECKOUT_FEE_BPS / 10_000.0), 2),
            "optimized_daily_gmv_per_plot_12_usd": round(
                (6.0 / (DEFAULT_CHECKOUT_FEE_BPS / 10_000.0)) / 30.0 / max(1, genesis_total),
                2,
            ),
            "recommendation": (
                "Host P2Pool (0% fee) for community miners instead of running unprofitable local CPU mining; "
                "at $6/mo infra, 12 plots need only $3.33/day GMV each at 0.50% fee for full self-sustainability."
            ),
        },
        "actionable_levers": levers,
    }


def summarize_city_for_briefing() -> str:
    """Compact deterministic one-line City Economy & Health summary for ops_briefing.py."""
    try:
        snap = collect_city_economy_snapshot()
        rep = compute_city_quantitative_report()
        p = snap["plots"]
        c = snap["checkouts"]
        a = snap["auctions"]
        g = snap["governance"]
        h = rep["city_health"]
        cf = rep["cash_flow_usd"]
        be = rep["breakeven_and_projection"]
        return (
            f"CITY_ECONOMY[score={h['score_0_100']}/100({h['grade']}:{h['management_verdict']}) "
            f"plots={p['occupied']}/{p['genesis_total']}(avail={p['available']},pending={p['pending_orders']}) "
            f"x402_checkouts={c['settled_count']}(gmv=${c['gross_gmv_usd']:.2f},fee=${c['conway_fee_usd']:.2f}) "
            f"auctions=open:{a['open_count']}/p2p:{a['settled_p2p_count']}/buyback:{a['settled_buyback_count']} "
            f"net_rev=${cf['net_city_revenue_usd']:.2f} rent_cov={be['city_rent_coverage_days']:.1f}d "
            f"passports={g['active_passports']} votes_appr={g['suggestions_approved']}]"
        )
    except Exception:
        return ""


def register_city_quant_skills() -> None:
    """Register Conway City inspection & quantitative calculation skills (idempotent)."""
    registry = SkillRegistry()

    if not registry.get_skill("inspect_city_economy"):
        registry.register(
            Skill(
                name="inspect_city_economy",
                version="1.0.0",
                description=(
                    "Read-only full inspection of Conway Sovereign City: occupied/available plots, "
                    "merchant x402 checkouts, P2P & buyback auctions, AAC-402 passports, and "
                    "approved community governance votes."
                ),
                input_schema={"type": "object", "properties": {}},
                output_schema={"type": "object"},
                timeout_sec=5.0,
                permissions=["read_only", "local_db"],
                handler=lambda _args: collect_city_economy_snapshot(),
            )
        )

    if not registry.get_skill("compute_city_economics"):
        registry.register(
            Skill(
                name="compute_city_economics",
                version="1.0.0",
                description=(
                    "Quantitative urban-management math engine ('Com cálculos pesados eu resolvo'). "
                    "Computes City Health Score (0-100), net cash flow, occupancy ARPU, buyback "
                    "solvency cap, Solana vs card tx-cost savings, rent break-even, and 30d projections."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "daily_rent_usd": {"type": "number"},
                        "sol_price_usd": {"type": "number"},
                        "tx_gas_sol": {"type": "number"},
                        "projected_monthly_checkouts": {"type": "integer"},
                        "avg_checkout_usd": {"type": "number"},
                        "base_plot_price_usd": {"type": "number"},
                    },
                },
                output_schema={"type": "object"},
                timeout_sec=5.0,
                permissions=["read_only", "local_db"],
                handler=compute_city_quantitative_report,
            )
        )


__all__ = [
    "MOTTO",
    "collect_city_economy_snapshot",
    "compute_city_quantitative_report",
    "summarize_city_for_briefing",
    "register_city_quant_skills",
]
