"""Anonymous item calibration store, discrimination diagnostics, and 1,000-respondent simulations."""

from __future__ import annotations

import math
import os
import random
import sqlite3
import time
from pathlib import Path
from typing import Optional

from cognitive_index.generators import GENERATOR_VERSION, generate_item
from cognitive_index.irt_cat import (
    MAX_ITEMS,
    MIN_ITEMS,
    SE_THRESHOLD,
    AnsweredObservation,
    estimate_theta_map,
    irt_2pl_info,
    irt_2pl_prob,
    select_next_domain,
    should_stop,
)

DEFAULT_CALIBRATION_DB = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "cri_calibration.db",
)


def _connect(db_path: str = DEFAULT_CALIBRATION_DB) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cri_calibration_responses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_key TEXT NOT NULL,
            domain TEXT NOT NULL,
            seed INTEGER NOT NULL,
            generator_version TEXT NOT NULL,
            respondent_type TEXT NOT NULL DEFAULT 'human',
            estimated_b REAL NOT NULL,
            estimated_a REAL NOT NULL,
            correct INTEGER NOT NULL,
            elapsed_sec REAL NOT NULL,
            timed_out INTEGER NOT NULL,
            session_theta_est REAL NOT NULL,
            recorded_at INTEGER NOT NULL
        )
        """
    )
    cols = {
        r["name"]
        for r in conn.execute("PRAGMA table_info(cri_calibration_responses)").fetchall()
    }
    if "respondent_type" not in cols:
        conn.execute(
            "ALTER TABLE cri_calibration_responses ADD COLUMN respondent_type TEXT NOT NULL DEFAULT 'human'"
        )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cri_cal_item ON cri_calibration_responses (item_key)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cri_cal_rtype ON cri_calibration_responses (respondent_type)"
    )
    conn.commit()
    return conn


def record_anonymous_response(
    *,
    item_key: str,
    domain: str,
    seed: int,
    generator_version: str,
    estimated_b: float,
    estimated_a: float,
    correct: bool,
    elapsed_sec: float,
    timed_out: bool,
    session_theta_est: float,
    respondent_type: str = "human",
    db_path: str = DEFAULT_CALIBRATION_DB,
) -> None:
    """Persist an anonymized item response (zero PII: no IP, no user_id, no session_id)."""
    rtype = "agent" if str(respondent_type).lower() == "agent" else "human"
    conn = _connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO cri_calibration_responses (
                item_key, domain, seed, generator_version, respondent_type,
                estimated_b, estimated_a, correct, elapsed_sec,
                timed_out, session_theta_est, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item_key,
                domain,
                int(seed),
                generator_version,
                rtype,
                float(estimated_b),
                float(estimated_a),
                1 if correct else 0,
                float(elapsed_sec),
                1 if timed_out else 0,
                float(session_theta_est),
                int(time.time()),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _point_biserial(scores: list[int], thetas: list[float]) -> Optional[float]:
    n = len(scores)
    if n < 5:
        return None
    mean_x = sum(scores) / n
    mean_y = sum(thetas) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(scores, thetas))
    den_x = sum((x - mean_x) ** 2 for x in scores)
    den_y = sum((y - mean_y) ** 2 for y in thetas)
    if den_x <= 1e-12 or den_y <= 1e-12:
        return 0.0
    return num / math.sqrt(den_x * den_y)


def _summarize_rows(
    rows: list[sqlite3.Row],
    min_observations: int,
    low_disc_threshold: float,
) -> dict:
    by_item: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        by_item.setdefault(r["item_key"], []).append(r)

    items_summary: list[dict] = []
    flagged_low_discrimination: list[dict] = []

    for item_key, group in by_item.items():
        n = len(group)
        corrects = [int(r["correct"]) for r in group]
        thetas = [float(r["session_theta_est"]) for r in group]
        p_val = sum(corrects) / n
        p_clamped = max(0.02, min(0.98, p_val))
        empirical_b = -math.log(p_clamped / (1.0 - p_clamped))
        r_pb = _point_biserial(corrects, thetas)
        est_a = float(group[0]["estimated_a"])
        est_b = float(group[0]["estimated_b"])
        low_disc = (r_pb is not None and r_pb < low_disc_threshold) or (est_a < 0.50)

        entry = {
            "item_key": item_key,
            "domain": group[0]["domain"],
            "n_responses": n,
            "p_correct": round(p_val, 3),
            "estimated_b": round(est_b, 3),
            "empirical_b": round(empirical_b, 3),
            "estimated_a": round(est_a, 3),
            "point_biserial": round(r_pb, 3) if r_pb is not None else None,
            "avg_time_sec": round(sum(float(r["elapsed_sec"]) for r in group) / n, 2),
            "low_discrimination_flag": bool(low_disc and n >= min_observations),
        }
        items_summary.append(entry)
        if entry["low_discrimination_flag"]:
            flagged_low_discrimination.append(entry)

    return {
        "total_anonymous_responses": len(rows),
        "unique_items_observed": len(items_summary),
        "flagged_low_discrimination_count": len(flagged_low_discrimination),
        "flagged_low_discrimination": flagged_low_discrimination[:50],
        "items_sample": items_summary[:50],
    }


def calibration_report(
    db_path: str = DEFAULT_CALIBRATION_DB,
    min_observations: int = 5,
    low_disc_threshold: float = 0.20,
    respondent_type: Optional[str] = None,
) -> dict:
    """Generate anonymous calibration diagnostics separated by respondent_type (human | agent)."""
    conn = _connect(db_path)
    try:
        if respondent_type in ("human", "agent"):
            rows = conn.execute(
                """
                SELECT item_key, domain, respondent_type, estimated_b, estimated_a,
                       correct, elapsed_sec, session_theta_est
                FROM cri_calibration_responses
                WHERE respondent_type = ?
                """,
                (respondent_type,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT item_key, domain, respondent_type, estimated_b, estimated_a,
                       correct, elapsed_sec, session_theta_est
                FROM cri_calibration_responses
                """
            ).fetchall()
    finally:
        conn.close()

    overall = _summarize_rows(rows, min_observations, low_disc_threshold)
    human_rows = [r for r in rows if r["respondent_type"] == "human"]
    agent_rows = [r for r in rows if r["respondent_type"] == "agent"]

    return {
        "status": "PRE-LAUNCH",
        "generator_version": GENERATOR_VERSION,
        "filter_respondent_type": respondent_type or "all",
        "respondent_type_source": "self-declared (declarado na criação da sessão, sem verificação criptográfica)",
        "low_discrimination_threshold": low_disc_threshold,
        **overall,
        "by_respondent_type": {
            "human": {
                "respondent_type_label": "human (declarado)",
                **_summarize_rows(human_rows, min_observations, low_disc_threshold),
            },
            "agent": {
                "respondent_type_label": "agent (declarado)",
                **_summarize_rows(agent_rows, min_observations, low_disc_threshold),
            },
        },
    }


def _evaluate_simulation_metrics(
    true_thetas: list[float],
    est_thetas: list[float],
    ses: list[float],
    item_counts: list[int],
    stopped_early: int,
) -> dict:
    n = len(true_thetas)
    if n == 0:
        return {}
    errors = [e - t for e, t in zip(est_thetas, true_thetas)]
    abs_errors = [abs(x) for x in errors]
    rmse = math.sqrt(sum(x * x for x in errors) / n)
    mae = sum(abs_errors) / n
    bias = sum(errors) / n

    mean_t = sum(true_thetas) / n
    mean_e = sum(est_thetas) / n
    cov = sum((t - mean_t) * (e - mean_e) for t, e in zip(true_thetas, est_thetas))
    var_t = sum((t - mean_t) ** 2 for t in true_thetas)
    var_e = sum((e - mean_e) ** 2 for e in est_thetas)
    pearson_r = cov / math.sqrt(var_t * var_e) if var_t > 0 and var_e > 0 else 0.0

    covered = sum(
        1
        for t, e, s in zip(true_thetas, est_thetas, ses)
        if (e - 1.96 * s) <= t <= (e + 1.96 * s)
    )
    reached_max = sum(1 for c in item_counts if c >= MAX_ITEMS)

    bands = [
        ("below_-1.5", lambda t: t < -1.5),
        ("-1.5_to_-0.5", lambda t: -1.5 <= t < -0.5),
        ("-0.5_to_0.5", lambda t: -0.5 <= t <= 0.5),
        ("0.5_to_1.5", lambda t: 0.5 < t <= 1.5),
        ("above_1.5", lambda t: t > 1.5),
    ]
    by_theta_band: dict[str, dict] = {}
    for band_name, pred in bands:
        idxs = [i for i, t in enumerate(true_thetas) if pred(t)]
        if not idxs:
            by_theta_band[band_name] = {"n": 0}
            continue
        b_errs = [est_thetas[i] - true_thetas[i] for i in idxs]
        b_rmse = math.sqrt(sum(x * x for x in b_errs) / len(idxs))
        b_bias = sum(b_errs) / len(idxs)
        b_se = sum(ses[i] for i in idxs) / len(idxs)
        b_items = sum(item_counts[i] for i in idxs) / len(idxs)
        b_max_pct = sum(1 for i in idxs if item_counts[i] >= MAX_ITEMS) / len(idxs)
        by_theta_band[band_name] = {
            "n": len(idxs),
            "rmse_theta": round(b_rmse, 4),
            "bias_theta": round(b_bias, 4),
            "mean_se": round(b_se, 4),
            "mean_items_administered": round(b_items, 2),
            "pct_reaching_max_items": round(b_max_pct, 4),
        }

    return {
        "n_respondents": n,
        "min_items": MIN_ITEMS,
        "max_items": MAX_ITEMS,
        "se_threshold": SE_THRESHOLD,
        "pearson_r": round(pearson_r, 4),
        "rmse_theta": round(rmse, 4),
        "mae_theta": round(mae, 4),
        "bias_theta": round(bias, 4),
        "rmse_index_points": round(rmse * 15.0, 2),
        "mean_se": round(sum(ses) / n, 4),
        "mean_items_administered": round(sum(item_counts) / n, 2),
        "early_stop_rate": round(stopped_early / n, 4),
        "pct_reaching_max_items": round(reached_max / n, 4),
        "ci_95_coverage": round(covered / n, 4),
        "by_theta_band": by_theta_band,
    }


def run_synthetic_calibration_simulation(
    n_respondents: int = 1000,
    seed: int = 42,
) -> dict:
    """Simulate n_respondents using the ACTUAL item generators and Top-3 exposure control."""
    rng = random.Random(seed)
    true_thetas: list[float] = []
    est_thetas: list[float] = []
    ses: list[float] = []
    item_counts: list[int] = []
    stopped_early = 0

    for idx in range(n_respondents):
        true_theta = max(-3.0, min(3.0, rng.gauss(0.0, 1.0)))
        obs: list[AnsweredObservation] = []
        theta_hat = 0.0
        se = 1.0

        for step in range(MAX_ITEMS):
            domain = select_next_domain(obs)
            # Top-3 exposure control across 8 generated candidates
            cands = [
                generate_item(domain, seed=seed * 100000 + idx * 31 + step * 11 + k, target_difficulty=theta_hat)
                for k in range(8)
            ]
            cands.sort(
                key=lambda it: irt_2pl_info(theta_hat, it.discrimination_a, it.difficulty_b),
                reverse=True,
            )
            item = rng.choice(cands[:3])
            p_true = irt_2pl_prob(true_theta, item.discrimination_a, item.difficulty_b)
            correct = rng.random() < p_true
            obs.append(
                AnsweredObservation(
                    domain=domain,
                    difficulty_b=item.difficulty_b,
                    discrimination_a=item.discrimination_a,
                    correct=correct,
                    elapsed_sec=rng.uniform(8.0, 35.0),
                )
            )
            theta_hat, se = estimate_theta_map(obs)
            stop, reason = should_stop(obs, se)
            if stop:
                if reason == "se_threshold_reached":
                    stopped_early += 1
                break

        true_thetas.append(true_theta)
        est_thetas.append(theta_hat)
        ses.append(se)
        item_counts.append(len(obs))

    res = _evaluate_simulation_metrics(true_thetas, est_thetas, ses, item_counts, stopped_early)
    res["seed"] = seed
    res["uses_actual_generators"] = True
    return res


def run_misspecified_calibration_simulation(
    n_respondents: int = 1000,
    seed: int = 42,
    b_bias: float = 0.60,
    b_noise_sd: float = 0.50,
    a_scale: float = 0.70,
) -> dict:
    """Stress-test CAT ability recovery when assumed item parameters are biased and noisy."""
    rng = random.Random(seed + 100)
    true_thetas: list[float] = []
    est_thetas: list[float] = []
    ses: list[float] = []
    item_counts: list[int] = []
    stopped_early = 0

    for _ in range(n_respondents):
        true_theta = max(-3.0, min(3.0, rng.gauss(0.0, 1.0)))
        obs: list[AnsweredObservation] = []
        theta_hat = 0.0
        se = 1.0

        for _step in range(MAX_ITEMS):
            domain = select_next_domain(obs)
            # CAT believes item has (a_assumed, b_assumed), while true item differs by bias + noise
            b_assumed = max(-2.5, min(2.5, theta_hat + rng.uniform(-0.15, 0.15)))
            a_assumed = rng.uniform(1.25, 1.75)
            b_true = max(-3.0, min(3.0, b_assumed - b_bias + rng.gauss(0.0, b_noise_sd)))
            a_true = max(0.35, a_assumed * a_scale)

            p_true = irt_2pl_prob(true_theta, a_true, b_true)
            correct = rng.random() < p_true
            obs.append(
                AnsweredObservation(
                    domain=domain,
                    difficulty_b=b_assumed,
                    discrimination_a=a_assumed,
                    correct=correct,
                    elapsed_sec=rng.uniform(8.0, 35.0),
                )
            )
            theta_hat, se = estimate_theta_map(obs)
            stop, reason = should_stop(obs, se)
            if stop:
                if reason == "se_threshold_reached":
                    stopped_early += 1
                break

        true_thetas.append(true_theta)
        est_thetas.append(theta_hat)
        ses.append(se)
        item_counts.append(len(obs))

    res = _evaluate_simulation_metrics(true_thetas, est_thetas, ses, item_counts, stopped_early)
    res["seed"] = seed
    res["misspecification"] = {
        "b_bias": b_bias,
        "b_noise_sd": b_noise_sd,
        "a_scale": a_scale,
    }
    return res
