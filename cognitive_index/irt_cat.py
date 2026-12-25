"""2PL Item Response Theory (IRT) and Computerized Adaptive Testing (CAT) engine.

Provides:
- 2PL probability P(correct | theta, a, b) and Fisher item information I(theta; a, b)
- MAP ability estimation with Normal(0, 1) prior via Newton-Raphson / grid search
- Standard error SE(theta) = 1 / sqrt(1 + sum(I_i(theta)))
- Stopping rule: MIN_ITEMS = 10, SE_THRESHOLD = 0.36, MAX_ITEMS = 21
- Domain-balanced next-item selection
- 100/15 index scaling with 95% confidence interval and domain strengths
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

from cognitive_index import BETA_NOTE_EN, BETA_NOTE_PT, DISCLAIMER_EN, DISCLAIMER_PT, MATURITY
from cognitive_index.generators import DOMAINS, DOMAIN_LABELS

MIN_ITEMS = 10
MAX_ITEMS = 21
SE_THRESHOLD = 0.36
INITIAL_THETA = 0.0
THETA_MIN = -3.5
THETA_MAX = 3.5


@dataclass(frozen=True)
class AnsweredObservation:
    """Single item response observation used by IRT/CAT."""

    domain: str
    difficulty_b: float
    discrimination_a: float
    correct: bool
    elapsed_sec: float = 0.0
    timed_out: bool = False


def irt_2pl_prob(theta: float, a: float, b: float) -> float:
    """2PL IRT probability P(X=1 | theta, a, b) = 1 / (1 + exp(-a * (theta - b)))."""
    z = max(-30.0, min(30.0, a * (theta - b)))
    return 1.0 / (1.0 + math.exp(-z))


def irt_2pl_info(theta: float, a: float, b: float) -> float:
    """Fisher information I(theta) = a^2 * P * (1 - P)."""
    p = irt_2pl_prob(theta, a, b)
    return (a * a) * p * (1.0 - p)


def estimate_theta_map(observations: Sequence[AnsweredObservation]) -> tuple[float, float]:
    """Estimate latent ability theta (MAP with N(0,1) prior) and its standard error.

    Uses a coarse grid search followed by damped Newton-Raphson steps so the
    estimate is globally well-behaved even for all-correct or all-wrong sequences.
    """
    if not observations:
        return INITIAL_THETA, 1.0

    # Grid search over [-3.5, 3.5] to avoid local issues
    best_theta = INITIAL_THETA
    best_log_post = -1e18
    steps = 141
    for i in range(steps):
        t = THETA_MIN + (THETA_MAX - THETA_MIN) * (i / (steps - 1))
        lp = -0.5 * (t * t)  # N(0, 1) prior
        for obs in observations:
            p = irt_2pl_prob(t, obs.discrimination_a, obs.difficulty_b)
            p = max(1e-9, min(1.0 - 1e-9, p))
            lp += math.log(p) if obs.correct else math.log(1.0 - p)
        if lp > best_log_post:
            best_log_post = lp
            best_theta = t

    theta = best_theta
    # Refine with damped Newton-Raphson
    for _ in range(12):
        grad = -theta  # derivative of -0.5 * theta^2
        hess_neg = 1.0  # -second derivative of prior
        for obs in observations:
            a = obs.discrimination_a
            p = irt_2pl_prob(theta, a, obs.difficulty_b)
            y = 1.0 if obs.correct else 0.0
            grad += a * (y - p)
            hess_neg += (a * a) * p * (1.0 - p)
        if hess_neg <= 1e-9:
            break
        step = max(-0.5, min(0.5, grad / hess_neg))
        theta = max(THETA_MIN, min(THETA_MAX, theta + step))
        if abs(step) < 1e-5:
            break

    total_info = 1.0  # prior precision = 1.0
    for obs in observations:
        total_info += irt_2pl_info(theta, obs.discrimination_a, obs.difficulty_b)
    se = 1.0 / math.sqrt(max(1e-9, total_info))
    return round(theta, 4), round(se, 4)


def should_stop(observations: Sequence[AnsweredObservation], se: float) -> tuple[bool, str]:
    """Determine whether CAT session should stop and why."""
    n = len(observations)
    if n >= MAX_ITEMS:
        return True, "max_items_reached"
    if n >= MIN_ITEMS and se <= SE_THRESHOLD:
        return True, "se_threshold_reached"
    return False, "continue"


def select_next_domain(observations: Sequence[AnsweredObservation]) -> str:
    """Select next domain to keep domain coverage balanced across all 7 domains."""
    counts = {d: 0 for d in DOMAINS}
    for obs in observations:
        if obs.domain in counts:
            counts[obs.domain] += 1
    min_count = min(counts.values())
    # Deterministic tie-breaking rotated by len(observations) so order isn't fixed
    candidates = [d for d in DOMAINS if counts[d] == min_count]
    return candidates[len(observations) % len(candidates)]


def theta_to_index(theta: float) -> float:
    """Convert latent theta (mean 0, sd 1) to 100/15 index scale (clamped 40..160)."""
    raw = 100.0 + 15.0 * theta
    return round(max(40.0, min(160.0, raw)), 1)


def summarize_session(
    observations: Sequence[AnsweredObservation],
    lang: str = "pt",
) -> dict:
    """Compute final CRI score, 95% CI, domain strengths, and timing summary."""
    theta, se = estimate_theta_map(observations)
    index_score = theta_to_index(theta)
    ci_low = theta_to_index(theta - 1.96 * se)
    ci_high = theta_to_index(theta + 1.96 * se)

    by_domain: dict[str, list[AnsweredObservation]] = {d: [] for d in DOMAINS}
    for obs in observations:
        if obs.domain in by_domain:
            by_domain[obs.domain].append(obs)

    domain_breakdown: list[dict] = []
    for d in DOMAINS:
        items = by_domain[d]
        if not items:
            domain_breakdown.append(
                {
                    "domain": d,
                    "label": DOMAIN_LABELS[d].get(lang, DOMAIN_LABELS[d]["pt"]),
                    "items_answered": 0,
                    "correct_count": 0,
                    "accuracy": None,
                    "domain_theta": None,
                    "domain_index": None,
                    "avg_time_sec": None,
                }
            )
            continue
        d_theta, _ = estimate_theta_map(items)
        acc = sum(1 for x in items if x.correct) / len(items)
        avg_t = sum(x.elapsed_sec for x in items) / len(items)
        domain_breakdown.append(
            {
                "domain": d,
                "label": DOMAIN_LABELS[d].get(lang, DOMAIN_LABELS[d]["pt"]),
                "items_answered": len(items),
                "correct_count": sum(1 for x in items if x.correct),
                "accuracy": round(acc, 3),
                "domain_theta": d_theta,
                "domain_index": theta_to_index(d_theta),
                "avg_time_sec": round(avg_t, 2),
            }
        )

    scored_domains = [x for x in domain_breakdown if x["domain_index"] is not None]
    scored_domains.sort(key=lambda x: x["domain_index"], reverse=True)
    indicative_ranking = [x["domain"] for x in scored_domains[:2]]

    n = len(observations)
    avg_time = round(sum(x.elapsed_sec for x in observations) / n, 2) if n else 0.0
    total_correct = sum(1 for x in observations if x.correct)

    _, stop_reason = should_stop(observations, se)

    ci_note = (
        "Provisional (nominal) 95% interval based on uncalibrated item parameters; not yet empirically calibrated."
        if lang == "en"
        else "Intervalo provisório (nominal) de 95% baseado em parâmetros estimados; ainda não calibrado empiricamente."
    )
    domain_note = (
        "Indicative only: each of the 7 domains receives 1 to 3 items per session (round-robin up to 21 items)."
        if lang == "en"
        else "Apenas indicativo: cada um dos 7 domínios recebe de 1 a 3 itens por sessão (balanceamento até 21 itens)."
    )

    return {
        "name": "Cognitive Reasoning Index",
        "maturity": MATURITY,
        "beta_note": BETA_NOTE_EN if lang == "en" else BETA_NOTE_PT,
        "index_score": index_score,
        "scale": "100/15 (latent IRT N(0,1) prior; non-normed)",
        "theta": theta,
        "standard_error": se,
        "confidence_interval_95": [ci_low, ci_high],
        "confidence_interval_label": "intervalo provisório (nominal)" if lang != "en" else "provisional (nominal) interval",
        "confidence_interval_note": ci_note,
        "items_answered": n,
        "correct_count": total_correct,
        "accuracy": round(total_correct / n, 3) if n else 0.0,
        "avg_time_sec": avg_time,
        "stop_reason": stop_reason,
        "indicative_top_domains": indicative_ranking,
        "domain_breakdown_note": domain_note,
        "domain_breakdown": domain_breakdown,
        "percentile": None,
        "disclaimer_pt": DISCLAIMER_PT,
        "disclaimer_en": DISCLAIMER_EN,
        "disclaimer": DISCLAIMER_EN if lang == "en" else DISCLAIMER_PT,
    }

