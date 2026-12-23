"""Mathematical Utility-Scored Memory Packing for Fluid Agent Reasoning.

Prevents prompt bloat and attention dilution ("Lost in the Middle") when
selecting from 24,000+ DB memories and KnowledgeLibrary topics for small local
LLMs (e.g., llama3.2:1b on CPU).

Utility formula:
  U(m) = 0.45 * semantic_sim
       + 0.25 * tier_weight(tier)
       + 0.15 * confidence
       + 0.15 * recency_factor(age_hours, tier)

Greedy budgeted packing selects up to `max_items` (default 5) distinct items
fitting within `max_chars` (default 1,600 chars ~ 400 tokens).
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List

TIER_WEIGHTS: Dict[str, float] = {
    "SEMANTIC": 1.00,
    "PROCEDURAL": 0.85,
    "WORKING": 0.80,
    "EPISODIC": 0.65,
}


def compute_memory_utility(
    *,
    semantic_sim: float,
    tier: str = "EPISODIC",
    confidence: float = 0.8,
    age_hours: float = 0.0,
    half_life_hours: float = 72.0,
) -> float:
    """Compute bounded [0, 1] utility score balancing relevance, tier, confidence, and recency."""
    sim = max(0.0, min(1.0, float(semantic_sim)))
    conf = max(0.0, min(1.0, float(confidence)))
    tier_u = str(tier or "EPISODIC").upper()
    t_weight = TIER_WEIGHTS.get(tier_u, 0.60)

    if tier_u == "SEMANTIC":
        recency = 1.0
    else:
        hl = max(1.0, float(half_life_hours))
        recency = math.exp(-math.log(2.0) * max(0.0, float(age_hours)) / hl)

    return round(0.45 * sim + 0.25 * t_weight + 0.15 * conf + 0.15 * recency, 6)


def pack_fluid_context(
    candidates: Iterable[Dict[str, Any]],
    *,
    max_items: int = 5,
    max_chars: int = 1600,
) -> Dict[str, Any]:
    """Deduplicate, rank by utility, and pack candidates within a strict char/token budget."""
    scored: List[Dict[str, Any]] = []
    seen_norm = set()

    for item in candidates:
        if not isinstance(item, dict):
            continue
        text = " ".join(str(item.get("content") or item.get("text") or "").split())
        if not text:
            continue
        norm_key = text[:120].lower()
        if norm_key in seen_norm:
            continue
        seen_norm.add(norm_key)

        util = compute_memory_utility(
            semantic_sim=float(item.get("semantic_sim", 0.5)),
            tier=str(item.get("tier", "EPISODIC")),
            confidence=float(item.get("confidence", 0.8)),
            age_hours=float(item.get("age_hours", 0.0)),
        )
        scored.append({**item, "content": text, "utility": util})

    scored.sort(key=lambda x: x["utility"], reverse=True)

    selected: List[Dict[str, Any]] = []
    used_chars = 0
    for entry in scored:
        if len(selected) >= max_items:
            break
        snippet = entry["content"][:400]
        cost = len(snippet) + (1 if selected else 0)
        if used_chars + cost > max_chars:
            continue
        selected.append({**entry, "content": snippet})
        used_chars += cost

    return {
        "items": selected,
        "count": len(selected),
        "used_chars": used_chars,
        "estimated_tokens": math.ceil(used_chars / 4),
        "budget_chars": max_chars,
    }
