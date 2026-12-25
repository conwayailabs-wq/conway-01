"""
scripts/prediction_arb_validation.py
====================================
Read-only quantitative validation suite for Polymarket shadow orderbook data:
  1. Walk-Forward Out-of-Sample Validation (chronological folds, zero look-ahead)
  2. Sensitivity Analysis (Maker fill-rate / adverse selection & Taker slippage grid)
  3. Non-Parametric Bootstrap (N=5,000 resamples, 95% CI, empirical p-value, P95 drawdown)

Strictly read-only: reads local JSONL telemetry only, never places orders or touches keys.
"""
from __future__ import annotations

import json
import math
import pathlib
import random
import statistics
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_FILES = [
    pathlib.Path(__file__).resolve().parents[1] / "data" / "prediction_arb_shadow.prev.jsonl",
    pathlib.Path(__file__).resolve().parents[1] / "data" / "prediction_arb_shadow.jsonl",
]


def load_chronological_snapshots(paths: List[pathlib.Path]) -> List[Dict[str, Any]]:
    snaps: List[Dict[str, Any]] = []
    for p in paths:
        if not p.exists():
            continue
        with p.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict) and obj.get("scanned_at") is not None:
                        snaps.append(obj)
                except Exception:
                    continue
    snaps.sort(key=lambda x: float(x.get("scanned_at") or 0.0))
    return snaps


def extract_unique_market_events(
    snaps: List[Dict[str, Any]],
    mode: str,
    min_edge: float,
    shares: float = 10.0,
) -> List[Dict[str, Any]]:
    """Deduplicate by market slug: take the FIRST chronological entry crossing `min_edge`."""
    seen: set[str] = set()
    events: List[Dict[str, Any]] = []
    for snap in snaps:
        ts = float(snap.get("scanned_at") or 0.0)
        for c in snap.get("top_candidates") or []:
            slug = str(c.get("slug") or "")
            if not slug or slug in seen:
                continue
            if mode == "taker":
                edge = c.get("net_taker_edge_per_pair")
                if edge is None:
                    continue
                edge_f = float(edge)
                if edge_f >= min_edge:
                    seen.add(slug)
                    events.append({"ts": ts, "slug": slug, "edge": edge_f, "shares": shares})
            else:
                edge = c.get("maker_edge_per_pair")
                if edge is None:
                    continue
                edge_f = float(edge)
                # Guard against unquoted / degenerate extreme spreads (> $0.35 edge usually means illiquid/resolved)
                if min_edge <= edge_f <= 0.35:
                    seen.add(slug)
                    events.append({"ts": ts, "slug": slug, "edge": edge_f, "shares": shares})
    return events


def maker_expected_pnl_usd(
    edge_per_pair: float,
    shares: float,
    p_both: float,
    p_one_adverse: float,
    adverse_loss_per_share: float,
) -> float:
    """Expected USD PnL per trade under explicit Maker execution friction."""
    return shares * (p_both * edge_per_pair - p_one_adverse * adverse_loss_per_share)


def taker_expected_pnl_usd(
    net_taker_edge: float,
    shares: float,
    extra_slippage_per_share: float = 0.0,
    fill_prob: float = 1.0,
) -> float:
    return fill_prob * shares * (net_taker_edge - extra_slippage_per_share)


def _max_drawdown(pnls: List[float]) -> float:
    peak = 0.0
    cum = 0.0
    mdd = 0.0
    for x in pnls:
        cum += x
        if cum > peak:
            peak = cum
        dd = peak - cum
        if dd > mdd:
            mdd = dd
    return mdd


def run_walk_forward(
    snaps: List[Dict[str, Any]],
    folds: int = 5,
    shares: float = 10.0,
    maker_p_both: float = 0.50,
    maker_p_one: float = 0.25,
    maker_adverse_loss: float = 0.02,
) -> Dict[str, Any]:
    """Chronological walk-forward: calibrate min_edge on fold k, test strictly on fold k+1."""
    n = len(snaps)
    fold_size = max(1, n // folds)
    chunks = [snaps[i * fold_size : (i + 1) * fold_size if i < folds - 1 else n] for i in range(folds)]

    candidate_thresholds = [0.005, 0.01, 0.02, 0.03, 0.05]
    maker_folds: List[Dict[str, Any]] = []
    taker_folds: List[Dict[str, Any]] = []

    oos_maker_pnls: List[float] = []
    oos_taker_pnls: List[float] = []

    for i in range(folds - 1):
        train_snaps = chunks[i]
        test_snaps = chunks[i + 1]

        # Calibrate Maker threshold on train fold ONLY
        best_thr = candidate_thresholds[0]
        best_train_pnl = -1e18
        for thr in candidate_thresholds:
            tr_ev = extract_unique_market_events(train_snaps, "maker", thr, shares=shares)
            tr_pnl = sum(
                maker_expected_pnl_usd(e["edge"], shares, maker_p_both, maker_p_one, maker_adverse_loss)
                for e in tr_ev
            )
            if tr_pnl > best_train_pnl:
                best_train_pnl = tr_pnl
                best_thr = thr

        te_ev = extract_unique_market_events(test_snaps, "maker", best_thr, shares=shares)
        te_pnls = [
            maker_expected_pnl_usd(e["edge"], shares, maker_p_both, maker_p_one, maker_adverse_loss)
            for e in te_ev
        ]
        oos_maker_pnls.extend(te_pnls)
        maker_folds.append(
            {
                "fold": f"{i+1}->{i+2}",
                "calibrated_min_edge": best_thr,
                "train_pnl_usd": round(best_train_pnl, 4),
                "oos_trades": len(te_pnls),
                "oos_pnl_usd": round(sum(te_pnls), 4),
                "oos_win_rate": round(sum(1 for x in te_pnls if x > 0) / len(te_pnls), 3) if te_pnls else 0.0,
            }
        )

        # Evaluate Taker out-of-sample on fold i+1 with min_edge=0.002
        te_taker_ev = extract_unique_market_events(test_snaps, "taker", 0.002, shares=shares)
        te_taker_pnls = [taker_expected_pnl_usd(e["edge"], shares) for e in te_taker_ev]
        oos_taker_pnls.extend(te_taker_pnls)
        taker_folds.append(
            {
                "fold": f"{i+1}->{i+2}",
                "oos_trades": len(te_taker_pnls),
                "oos_pnl_usd": round(sum(te_taker_pnls), 4),
            }
        )

    return {
        "folds": folds,
        "maker_assumptions": {
            "shares": shares,
            "p_both_fill": maker_p_both,
            "p_one_leg_adverse": maker_p_one,
            "adverse_loss_per_share": maker_adverse_loss,
        },
        "maker_oos_summary": {
            "total_oos_trades": len(oos_maker_pnls),
            "total_oos_pnl_usd": round(sum(oos_maker_pnls), 4),
            "mean_oos_pnl_usd": round(statistics.mean(oos_maker_pnls), 4) if oos_maker_pnls else 0.0,
            "oos_win_rate": round(sum(1 for x in oos_maker_pnls if x > 0) / len(oos_maker_pnls), 3) if oos_maker_pnls else 0.0,
            "oos_max_drawdown_usd": round(_max_drawdown(oos_maker_pnls), 4),
            "folds": maker_folds,
        },
        "taker_oos_summary": {
            "total_oos_trades": len(oos_taker_pnls),
            "total_oos_pnl_usd": round(sum(oos_taker_pnls), 4),
            "folds": taker_folds,
        },
    }


def run_sensitivity_analysis(snaps: List[Dict[str, Any]], shares: float = 10.0) -> Dict[str, Any]:
    """Grid sensitivity over min_edge, fill probability, and one-leg adverse loss."""
    maker_grid: List[Dict[str, Any]] = []
    for min_edge in (0.01, 0.02, 0.03, 0.05):
        ev = extract_unique_market_events(snaps, "maker", min_edge, shares=shares)
        for p_both in (0.30, 0.50, 0.70):
            p_one = round((1.0 - p_both) * 0.5, 3)  # half of non-both outcomes result in adverse 1-leg fill
            for adv_loss in (0.01, 0.02, 0.04):
                pnls = [maker_expected_pnl_usd(e["edge"], shares, p_both, p_one, adv_loss) for e in ev]
                total = sum(pnls)
                mean = statistics.mean(pnls) if pnls else 0.0
                maker_grid.append(
                    {
                        "min_edge": min_edge,
                        "trades": len(pnls),
                        "p_both": p_both,
                        "p_one_adverse": p_one,
                        "adverse_loss": adv_loss,
                        "total_pnl_usd": round(total, 4),
                        "mean_pnl_usd": round(mean, 4),
                        "profitable": total > 0.0,
                    }
                )

    taker_grid: List[Dict[str, Any]] = []
    ev_t = extract_unique_market_events(snaps, "taker", 0.001, shares=shares)
    for slip in (0.0, 0.002, 0.005, 0.01):
        pnls = [taker_expected_pnl_usd(e["edge"], shares, extra_slippage_per_share=slip) for e in ev_t]
        taker_grid.append(
            {
                "extra_slippage_per_share": slip,
                "trades": len(pnls),
                "total_pnl_usd": round(sum(pnls), 4),
                "profitable": sum(pnls) > 0.0,
            }
        )

    profitable_cells = sum(1 for row in maker_grid if row["profitable"])
    return {
        "maker_grid_total_scenarios": len(maker_grid),
        "maker_grid_profitable_scenarios": profitable_cells,
        "maker_robustness_pct": round(100.0 * profitable_cells / len(maker_grid), 1) if maker_grid else 0.0,
        "maker_grid": maker_grid,
        "taker_slippage_grid": taker_grid,
    }


def _bootstrap_distribution(pnls: List[float], n_iter: int = 5000, seed: int = 42) -> Dict[str, Any]:
    if not pnls:
        return {"n_trades": 0, "n_iter": n_iter, "status": "INSUFFICIENT_DATA"}
    rng = random.Random(seed)
    n = len(pnls)
    means: List[float] = []
    totals: List[float] = []
    mdds: List[float] = []
    for _ in range(n_iter):
        sample = [pnls[rng.randrange(n)] for _ in range(n)]
        tot = sum(sample)
        totals.append(tot)
        means.append(tot / n)
        mdds.append(_max_drawdown(sample))
    means.sort()
    totals.sort()
    mdds.sort()

    def pct(arr: List[float], q: float) -> float:
        idx = min(len(arr) - 1, max(0, int(q * len(arr))))
        return arr[idx]

    p_val_non_pos = sum(1 for m in means if m <= 0.0) / n_iter
    return {
        "n_trades": n,
        "n_iter": n_iter,
        "observed_total_pnl_usd": round(sum(pnls), 4),
        "observed_mean_pnl_usd": round(sum(pnls) / n, 4),
        "ci95_mean_pnl_usd": [round(pct(means, 0.025), 4), round(pct(means, 0.975), 4)],
        "ci95_total_pnl_usd": [round(pct(totals, 0.025), 4), round(pct(totals, 0.975), 4)],
        "p_value_mean_le_zero": round(p_val_non_pos, 4),
        "p95_max_drawdown_usd": round(pct(mdds, 0.95), 4),
        "statistically_significant_95": pct(means, 0.025) > 0.0,
    }


def _bootstrap_maker_stochastic(
    edges: List[float],
    shares: float,
    p_both: float,
    p_one_adverse: float,
    adverse_loss_per_share: float,
    n_iter: int = 5000,
    seed: int = 42,
) -> Dict[str, Any]:
    """Stochastic Event+Execution Bootstrap: resamples markets AND simulates binary fill outcomes."""
    if not edges:
        return {"n_trades": 0, "n_iter": n_iter, "status": "INSUFFICIENT_DATA"}
    rng = random.Random(seed)
    n = len(edges)
    means: List[float] = []
    totals: List[float] = []
    mdds: List[float] = []
    win_rates: List[float] = []
    for _ in range(n_iter):
        sample_pnls: List[float] = []
        wins = 0
        filled = 0
        for _ in range(n):
            e = edges[rng.randrange(n)]
            u = rng.random()
            if u < p_both:
                pnl = shares * e
                wins += 1
                filled += 1
            elif u < p_both + p_one_adverse:
                pnl = -shares * adverse_loss_per_share
                filled += 1
            else:
                pnl = 0.0
            sample_pnls.append(pnl)
        tot = sum(sample_pnls)
        totals.append(tot)
        means.append(tot / n)
        mdds.append(_max_drawdown(sample_pnls))
        win_rates.append(wins / filled if filled else 0.0)

    means.sort()
    totals.sort()
    mdds.sort()
    win_rates.sort()

    def pct(arr: List[float], q: float) -> float:
        idx = min(len(arr) - 1, max(0, int(q * len(arr))))
        return arr[idx]

    p_val_non_pos = sum(1 for m in means if m <= 0.0) / n_iter
    return {
        "n_trades": n,
        "n_iter": n_iter,
        "median_total_pnl_usd": round(pct(totals, 0.50), 4),
        "median_mean_pnl_usd": round(pct(means, 0.50), 4),
        "ci95_mean_pnl_usd": [round(pct(means, 0.025), 4), round(pct(means, 0.975), 4)],
        "ci95_total_pnl_usd": [round(pct(totals, 0.025), 4), round(pct(totals, 0.975), 4)],
        "median_filled_win_rate": round(pct(win_rates, 0.50), 3),
        "p_value_mean_le_zero": round(p_val_non_pos, 4),
        "p95_max_drawdown_usd": round(pct(mdds, 0.95), 4),
        "statistically_significant_95": pct(means, 0.025) > 0.0,
    }


def run_bootstrap_suite(snaps: List[Dict[str, Any]], shares: float = 10.0, n_iter: int = 5000) -> Dict[str, Any]:
    maker_ev = extract_unique_market_events(snaps, "maker", min_edge=0.02, shares=shares)
    maker_edges = [e["edge"] for e in maker_ev]
    taker_ev = extract_unique_market_events(snaps, "taker", min_edge=0.001, shares=shares)

    return {
        "maker_conservative_stochastic (p_both=0.35, p_one=0.325, adv=0.03)": _bootstrap_maker_stochastic(
            maker_edges, shares, 0.35, 0.325, 0.03, n_iter=n_iter, seed=42
        ),
        "maker_realistic_stochastic (p_both=0.50, p_one=0.25, adv=0.02)": _bootstrap_maker_stochastic(
            maker_edges, shares, 0.50, 0.25, 0.02, n_iter=n_iter, seed=43
        ),
        "maker_stress_adverse (p_both=0.30, p_one=0.35, adv=0.04)": _bootstrap_maker_stochastic(
            maker_edges, shares, 0.30, 0.35, 0.04, n_iter=n_iter, seed=44
        ),
        "taker_fok_net_after_fees (slippage=0.002)": _bootstrap_distribution(
            [taker_expected_pnl_usd(e["edge"], shares, extra_slippage_per_share=0.002) for e in taker_ev],
            n_iter=n_iter,
            seed=45,
        ),
    }


def main() -> int:
    snaps = load_chronological_snapshots(DEFAULT_FILES)
    if not snaps:
        print(json.dumps({"error": "No snapshot data found in data/prediction_arb_shadow*.jsonl"}))
        return 1

    ts_start = float(snaps[0]["scanned_at"])
    ts_end = float(snaps[-1]["scanned_at"])
    unique_slugs = {
        str(c.get("slug"))
        for s in snaps
        for c in (s.get("top_candidates") or [])
        if c.get("slug")
    }

    report = {
        "dataset": {
            "snapshots": len(snaps),
            "unique_markets": len(unique_slugs),
            "span_hours": round((ts_end - ts_start) / 3600.0, 2),
        },
        "test_1_walk_forward": run_walk_forward(snaps),
        "test_2_sensitivity": run_sensitivity_analysis(snaps),
        "test_3_bootstrap_5000": run_bootstrap_suite(snaps, n_iter=5000),
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
