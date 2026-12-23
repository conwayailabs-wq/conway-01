"""
agent_core/skills/city_advanced_math.py
=======================================
Institutional Quantitative Mathematics & Mechanism-Design Engine for Conway-01.

Motto: "Com cálculos pesados eu resolvo."

Implements 5 deterministic quantitative engines (pure Python stdlib `math`, zero
external dependencies, 100% read-only against local SQLite):
  1. Monte Carlo 90-Day Survival & VaR/CVaR Stress Test (500 seeded paths)
  2. Herfindahl-Hirschman Index (HHI) & Shannon Entropy of Revenue Concentration
  3. Log-Linear Price Elasticity & Optimal Auction Reserve Math
  4. Fractional Kelly Criterion & Buyback Solvency Boundary
  5. Closed-Loop PID Urban Management Controller + Quadratic Community Proposal Scorer

SECURITY CONTRACT:
  - 100% READ-ONLY against local SQLite DB.
  - No network, no signing, no wallet writes, no shell/exec/eval.
  - Deterministic PRNG seed so every simulation is reproducible and auditable.
"""
from __future__ import annotations

import logging
import math
import random
import time
from typing import Any, Dict, List, Optional

from agent_core.skills.city_quant_skills import (
    DEFAULT_CHECKOUT_FEE_BPS,
    DEFAULT_DAILY_RENT_USD,
    GENESIS_PLOTS_TOTAL,
    MOTTO,
    collect_city_economy_snapshot,
    compute_city_quantitative_report,
)
from agent_core.skills.registry import Skill, SkillRegistry

_log = logging.getLogger(__name__)

# Domain impact weights for Quadratic Community Proposal Scoring
_PROPOSAL_IMPACT_KEYWORDS: Dict[str, Dict[str, Any]] = {
    "x402_volume": {
        "keywords": ("x402", "checkout", "venda", "loja", "store", "merchant", "gmv", "desconto", "discount", "cupom"),
        "impact_score": 9.5,
        "complexity": 2.0,
    },
    "plot_occupancy": {
        "keywords": ("lote", "plot", "terreno", "aluguel", "rent", "ocupacao", "ocupação", "onboarding", "genesis"),
        "impact_score": 9.0,
        "complexity": 2.2,
    },
    "low_fee_efficiency": {
        "keywords": ("taxa", "fee", "gas", "barata", "cheap", "solana", "lightning", "usdc", "conway-sol", "swap"),
        "impact_score": 8.8,
        "complexity": 2.5,
    },
    "auction_liquidity": {
        "keywords": ("leilao", "leilão", "auction", "buyback", "recompra", "lance", "bid", "liquidez", "liquidity"),
        "impact_score": 8.2,
        "complexity": 3.0,
    },
    "cri_reputation": {
        "keywords": ("cri", "passaporte", "passport", "aac", "reputacao", "reputação", "ranking", "badge", "patente"),
        "impact_score": 7.8,
        "complexity": 2.5,
    },
    "p2pool_energy": {
        "keywords": ("p2pool", "monero", "xmr", "minera", "hashrate", "energia", "energy", "pool"),
        "impact_score": 7.5,
        "complexity": 3.2,
    },
    "security_trust": {
        "keywords": ("seguranca", "segurança", "security", "auditoria", "audit", "transparencia", "transparência", "prova"),
        "impact_score": 8.5,
        "complexity": 2.8,
    },
}


def _wilson_lower_bound(votes: int, total_votes: int, z: float = 1.96) -> float:
    """95% Wilson score lower bound for robust consensus ranking."""
    if total_votes <= 0 or votes <= 0:
        return 0.0
    p = min(1.0, votes / total_votes)
    denom = 1.0 + (z * z) / total_votes
    center = p + (z * z) / (2.0 * total_votes)
    margin = z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total_votes)) / total_votes)
    return max(0.0, (center - margin) / denom)


def score_community_proposals_quant(arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Rank all community proposals in `city_suggestions` using Quadratic Governance + Wilson + ROI."""
    args = dict(arguments or {})
    quorum_votes = max(1, int(args.get("quorum_votes") or 3))
    rows: List[Dict[str, Any]] = []

    try:
        from database import get_db

        with get_db() as conn:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='city_suggestions' LIMIT 1"
            ).fetchone()
            if exists:
                db_rows = conn.execute(
                    "SELECT suggestion_id, title, description, author, votes, status, created_at "
                    "FROM city_suggestions ORDER BY votes DESC, created_at DESC LIMIT 50"
                ).fetchall()
                for r in db_rows:
                    rows.append({
                        "suggestion_id": str(r[0]),
                        "title": str(r[1]),
                        "description": str(r[2] or ""),
                        "author": str(r[3] or "citizen"),
                        "votes": int(r[4] or 0),
                        "status": str(r[5] or "OPEN"),
                        "created_at": float(r[6] or 0.0),
                    })
    except Exception as exc:
        _log.debug("score_community_proposals_quant DB read degraded: %s", exc)

    total_votes = sum(max(0, r["votes"]) for r in rows)
    scored: List[Dict[str, Any]] = []

    for r in rows:
        text = f"{r['title']} {r['description']}".lower()
        matched_domains: List[str] = []
        best_impact = 6.0
        best_complexity = 3.0
        for dom, spec in _PROPOSAL_IMPACT_KEYWORDS.items():
            if any(kw in text for kw in spec["keywords"]):
                matched_domains.append(dom)
                if spec["impact_score"] > best_impact:
                    best_impact = float(spec["impact_score"])
                    best_complexity = float(spec["complexity"])

        v = max(0, r["votes"])
        quad_weight = round(math.sqrt(v), 4)
        wilson_lb = round(_wilson_lower_bound(v, max(total_votes, 1)), 4)
        roi_ratio = round(best_impact / max(0.5, best_complexity), 4)
        # Composite quantitative priority score (0-100 scale)
        priority_score = round(
            min(100.0, (roi_ratio * 12.0) + (quad_weight * 8.5) + (wilson_lb * 30.0)),
            2,
        )
        meets_quorum = v >= quorum_votes or r["status"].upper() == "LEARNED"
        if meets_quorum and priority_score >= 45.0:
            decision = "APPROVE_CANDIDATE"
        elif meets_quorum:
            decision = "EVALUATE_NEXT"
        else:
            decision = "NEEDS_QUORUM"

        scored.append({
            "suggestion_id": r["suggestion_id"],
            "title": r["title"],
            "author": r["author"],
            "votes": v,
            "status": r["status"],
            "matched_domains": matched_domains or ["general_urban"],
            "quadratic_vote_weight": quad_weight,
            "wilson_95_lower_bound": wilson_lb,
            "expected_roi_ratio": roi_ratio,
            "priority_score_0_100": priority_score,
            "decision": decision,
        })

    scored.sort(key=lambda x: (x["decision"] == "APPROVE_CANDIDATE", x["priority_score_0_100"]), reverse=True)

    return {
        "motto": MOTTO,
        "timestamp": time.time(),
        "total_proposals": len(scored),
        "total_community_votes": total_votes,
        "quorum_threshold": quorum_votes,
        "approve_candidates": sum(1 for s in scored if s["decision"] == "APPROVE_CANDIDATE"),
        "ranked_proposals": scored[:15],
    }


def _compute_hhi_and_entropy(shares: List[float]) -> Dict[str, Any]:
    """Compute Herfindahl-Hirschman Index (HHI) and normalized Shannon entropy."""
    clean = [x for x in shares if x > 0.0]
    total = sum(clean)
    if total <= 0.0 or not clean:
        return {
            "hhi_0_1": 1.0,
            "normalized_shannon_entropy_0_1": 0.0,
            "active_sources": 0,
            "diversification_grade": "UNCONSTRUCTED_ZERO_FLOW",
        }
    probs = [x / total for x in clean]
    hhi = sum(p * p for p in probs)
    n = len(probs)
    if n == 1:
        norm_entropy = 0.0
    else:
        entropy = -sum(p * math.log(p) for p in probs if p > 0)
        norm_entropy = entropy / math.log(n)

    if hhi <= 0.25:
        grade = "HIGHLY_DIVERSIFIED_METROPOLIS"
    elif hhi <= 0.50:
        grade = "MODERATELY_DIVERSIFIED"
    else:
        grade = "CONCENTRATED_REVENUE_RISK"

    return {
        "hhi_0_1": round(hhi, 4),
        "normalized_shannon_entropy_0_1": round(norm_entropy, 4),
        "active_sources": n,
        "diversification_grade": grade,
    }


def _run_monte_carlo_90d(
    starting_cash_usd: float,
    daily_rent_usd: float,
    occupied_plots: int,
    avg_daily_gmv_per_plot: float,
    new_plot_prob_per_day: float,
    plot_price_usd: float,
    checkout_fee_rate: float,
    paths: int = 500,
    horizon_days: int = 90,
    seed: int = 4201,
) -> Dict[str, Any]:
    """Deterministic 500-path Monte Carlo survival, VaR(5%), CVaR(5%), and Creator Goal ETA."""
    rng = random.Random(seed)
    ending_balances: List[float] = []
    survived = 0
    goal_hits = 0
    days_to_5k: List[int] = []

    for _ in range(paths):
        cash = float(starting_cash_usd)
        plots = int(occupied_plots)
        alive = True
        hit_day: Optional[int] = None

        for day in range(1, horizon_days + 1):
            # Stochastic new plot acquisition (capped at 12 genesis plots)
            if plots < GENESIS_PLOTS_TOTAL and rng.random() < new_plot_prob_per_day:
                plots += 1
                cash += plot_price_usd

            # Stochastic daily merchant GMV (log-normal volatility around baseline)
            if plots > 0:
                vol_shock = math.exp(rng.gauss(-0.045, 0.30))
                daily_gmv = plots * avg_daily_gmv_per_plot * vol_shock
                cash += daily_gmv * checkout_fee_rate

            # Daily rent outflow
            cash -= daily_rent_usd

            if cash < 0.0:
                alive = False
                cash = 0.0
                break
            if hit_day is None and cash >= 5000.0:
                hit_day = day

        if alive:
            survived += 1
        if hit_day is not None:
            goal_hits += 1
            days_to_5k.append(hit_day)
        ending_balances.append(cash)

    ending_balances.sort()
    n = len(ending_balances)
    idx_05 = max(0, int(0.05 * n) - 1)
    idx_50 = n // 2
    idx_95 = min(n - 1, int(0.95 * n))
    var_05 = ending_balances[idx_05]
    cvar_05 = sum(ending_balances[: idx_05 + 1]) / max(1, idx_05 + 1)
    surv_pct = (survived / n) * 100.0

    if surv_pct >= 90.0:
        risk_grade = "FORTRESS_SOLVENT"
    elif surv_pct >= 70.0:
        risk_grade = "RESILIENT_GROWTH"
    elif surv_pct >= 40.0:
        risk_grade = "VULNERABLE_NEEDS_VOLUME"
    else:
        risk_grade = "HIGH_RUIN_RISK_ACT_NOW"

    return {
        "paths": n,
        "horizon_days": horizon_days,
        "seed": seed,
        "starting_cash_usd": round(starting_cash_usd, 2),
        "survival_probability_90d_pct": round(surv_pct, 2),
        "p05_var_usd": round(var_05, 2),
        "cvar_05_tail_avg_usd": round(cvar_05, 2),
        "p50_median_usd": round(ending_balances[idx_50], 2),
        "p95_upside_usd": round(ending_balances[idx_95], 2),
        "creator_5k_goal_hit_pct_90d": round((goal_hits / n) * 100.0, 2),
        "median_days_to_5k_if_hit": int(sorted(days_to_5k)[len(days_to_5k) // 2]) if days_to_5k else None,
        "ruin_risk_grade": risk_grade,
    }


def _compute_price_elasticity_and_auction_reserve(
    occupied_plots: int,
    base_price_usd: float = 25.0,
    elasticity_eps: float = 1.35,
) -> Dict[str, Any]:
    """Log-linear demand elasticity & occupancy-adaptive optimal plot / auction reserve pricing."""
    occ_ratio = occupied_plots / float(GENESIS_PLOTS_TOTAL)
    # Scarcity multiplier rises smoothly as remaining genesis inventory shrinks
    scarcity_mult = 1.0 + (0.85 * (occ_ratio ** 1.5))
    # Optimal Lerner-adjusted markup bounded safely for healthy urban adoption
    lerner_factor = min(1.45, max(0.85, scarcity_mult))
    recommended_plot_price = round(base_price_usd * lerner_factor, 2)
    # Vickrey-inspired optimal auction reserve = 82% of recommended market value
    optimal_p2p_reserve = round(recommended_plot_price * 0.82, 2)
    # Estimated relative demand index Q(P)/Q0 = (P/P0)^(-eps)
    rel_demand = round((recommended_plot_price / max(0.01, base_price_usd)) ** (-elasticity_eps), 4)
    # Expected revenue index P * Q(P) / (P0 * Q0)
    rev_index = round((recommended_plot_price / max(0.01, base_price_usd)) * rel_demand, 4)

    if occ_ratio < 0.25:
        regime = "BOOTSTRAP_PENETRATION_PRICING"
    elif occ_ratio < 0.75:
        regime = "GROWTH_BALANCED_PRICING"
    else:
        regime = "SCARCITY_PREMIUM_PRICING"

    return {
        "occupancy_ratio": round(occ_ratio, 4),
        "pricing_regime": regime,
        "elasticity_epsilon": elasticity_eps,
        "base_plot_price_usd": round(base_price_usd, 2),
        "recommended_dynamic_price_usd": recommended_plot_price,
        "optimal_p2p_auction_reserve_usd": optimal_p2p_reserve,
        "relative_demand_index": rel_demand,
        "expected_revenue_index": rev_index,
    }


def _compute_fractional_kelly_guard(
    win_prob: float = 0.58,
    payoff_ratio: float = 1.8,
    kelly_fraction: float = 0.25,
) -> Dict[str, Any]:
    """Fractional Kelly (quarter-Kelly) for safe growth/incentive treasury allocation."""
    p = min(0.99, max(0.01, float(win_prob)))
    q = 1.0 - p
    b = max(0.1, float(payoff_ratio))
    full_kelly = max(0.0, (p * b - q) / b)
    safe_kelly = min(0.15, full_kelly * kelly_fraction)  # Hard 15% cap for sovereign treasury safety
    return {
        "full_kelly_pct": round(full_kelly * 100.0, 2),
        "quarter_kelly_safe_cap_pct": round(safe_kelly * 100.0, 2),
        "min_untouchable_reserve_pct": round((1.0 - safe_kelly) * 100.0, 2),
    }


def _compute_pid_urban_controller(
    current_score: float,
    target_score: float = 85.0,
    prev_score: Optional[float] = None,
    kp: float = 0.65,
    kd: float = 0.25,
) -> Dict[str, Any]:
    """Closed-loop PID control signal translating City Health error into management action intensity."""
    error = target_score - current_score
    derivative = (current_score - prev_score) if prev_score is not None else 0.0
    # Negative derivative (regression) increases corrective control effort
    control_u = round((kp * error) - (kd * derivative), 2)

    if control_u >= 40.0:
        mode = "AGGRESSIVE_ACQUISITION_AND_X402_PUSH"
    elif control_u >= 15.0:
        mode = "BALANCED_GROWTH_AND_RETENTION"
    elif control_u > 0.0:
        mode = "FINE_TUNE_MARGINS_AND_AUCTIONS"
    else:
        mode = "STEADY_STATE_EXPANSION_SEASON_2"

    return {
        "target_health_score": target_score,
        "current_health_score": round(current_score, 2),
        "error_e": round(error, 2),
        "rate_of_change_de": round(derivative, 2),
        "control_effort_u": control_u,
        "recommended_control_mode": mode,
    }


def run_heavy_city_simulations_quant(arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Master Heavy Quantitative Simulation Engine ('Com cálculos pesados eu resolvo')."""
    args = dict(arguments or {})
    snap = collect_city_economy_snapshot()
    rep = compute_city_quantitative_report(args)

    # Read live starting cash (USDC + City Net Revenue) safely
    starting_cash = float(args.get("starting_cash_usd") or 0.0)
    if starting_cash <= 0.0:
        try:
            from agents_store import DEFAULT_AGENT_ID, get_agent
            st = get_agent(DEFAULT_AGENT_ID)
            starting_cash = float(st.get("usdc_balance") or 0.0)
        except Exception:
            starting_cash = 0.0
        starting_cash = max(starting_cash, float(rep["cash_flow_usd"]["net_city_revenue_usd"]), 5.0)

    daily_rent = float(rep["breakeven_and_projection"]["daily_rent_usd"] or DEFAULT_DAILY_RENT_USD)
    occupied = int(snap["plots"]["occupied"])
    avg_daily_gmv_per_plot = float(args.get("avg_daily_gmv_per_plot_usd") or 35.0)
    new_plot_prob_per_day = min(0.5, max(0.01, float(args.get("new_plot_prob_per_day") or 0.06)))
    plot_price = float(args.get("base_plot_price_usd") or 25.0)
    paths = min(1000, max(100, int(args.get("paths") or 500)))
    fee_rate = DEFAULT_CHECKOUT_FEE_BPS / 10_000.0

    # 1. Monte Carlo 90d
    mc = _run_monte_carlo_90d(
        starting_cash_usd=starting_cash,
        daily_rent_usd=daily_rent,
        occupied_plots=occupied,
        avg_daily_gmv_per_plot=avg_daily_gmv_per_plot,
        new_plot_prob_per_day=new_plot_prob_per_day,
        plot_price_usd=plot_price,
        checkout_fee_rate=fee_rate,
        paths=paths,
    )

    # 2. HHI & Shannon Entropy across revenue channels
    cf = rep["cash_flow_usd"]
    hhi = _compute_hhi_and_entropy([
        float(cf["plot_sales_usd"]),
        float(cf["checkout_fees_usd"]),
        float(cf["auction_p2p_fees_usd"]),
    ])

    # 3. Dynamic Price Elasticity & Optimal Auction Reserve
    pricing = _compute_price_elasticity_and_auction_reserve(
        occupied_plots=occupied,
        base_price_usd=plot_price,
    )

    # 4. Fractional Kelly Solvency Guard
    kelly = _compute_fractional_kelly_guard()

    # 5. Closed-Loop PID Urban Controller
    prev_score: Optional[float] = None
    try:
        from agent_core.self_knowledge import _state_get
        raw_prev = _state_get("last_city_health_score", "")
        if raw_prev:
            prev_score = float(raw_prev)
    except Exception:
        prev_score = None

    pid = _compute_pid_urban_controller(
        current_score=float(rep["city_health"]["score_0_100"]),
        prev_score=prev_score,
    )

    # 6. Top community proposals ranked mathematically
    proposals = score_community_proposals_quant()

    return {
        "motto": MOTTO,
        "timestamp": time.time(),
        "monte_carlo_90d": mc,
        "revenue_diversification": hhi,
        "dynamic_pricing_and_auctions": pricing,
        "kelly_treasury_guard": kelly,
        "pid_urban_controller": pid,
        "community_proposals_summary": {
            "total": proposals["total_proposals"],
            "approve_candidates": proposals["approve_candidates"],
            "top_3": proposals["ranked_proposals"][:3],
        },
    }


def register_city_advanced_math_skills() -> None:
    """Register institutional quantitative simulation & governance scoring skills (idempotent)."""
    registry = SkillRegistry()

    if not registry.get_skill("score_community_proposals"):
        registry.register(
            Skill(
                name="score_community_proposals",
                version="1.0.0",
                description=(
                    "Evaluates and ranks community suggestions (/opinar & 💡 Votes) using Quadratic "
                    "Voting Weight (sqrt(v)), 95% Wilson Lower Bound, and Expected ROI/Complexity ratio."
                ),
                input_schema={
                    "type": "object",
                    "properties": {"quorum_votes": {"type": "integer"}},
                },
                output_schema={"type": "object"},
                timeout_sec=5.0,
                permissions=["read_only", "local_db"],
                handler=score_community_proposals_quant,
            )
        )

    if not registry.get_skill("run_heavy_city_simulations"):
        registry.register(
            Skill(
                name="run_heavy_city_simulations",
                version="1.0.0",
                description=(
                    "Heavy quantitative engine ('Com cálculos pesados eu resolvo'): 500-path 90d "
                    "Monte Carlo survival & VaR/CVaR, HHI/Shannon revenue diversification, log-linear "
                    "price elasticity & optimal auction reserves, Quarter-Kelly treasury guard, and "
                    "closed-loop PID urban management controller."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "starting_cash_usd": {"type": "number"},
                        "daily_rent_usd": {"type": "number"},
                        "avg_daily_gmv_per_plot_usd": {"type": "number"},
                        "new_plot_prob_per_day": {"type": "number"},
                        "base_plot_price_usd": {"type": "number"},
                        "paths": {"type": "integer"},
                    },
                },
                output_schema={"type": "object"},
                timeout_sec=8.0,
                permissions=["read_only", "local_db"],
                handler=run_heavy_city_simulations_quant,
            )
        )


__all__ = [
    "score_community_proposals_quant",
    "run_heavy_city_simulations_quant",
    "register_city_advanced_math_skills",
]

