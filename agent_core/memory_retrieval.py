"""
agent_core/memory_retrieval.py
==============================
Sprint B-3 — Enhanced multi-signal memory retrieval (port of the automaton
`memory/enhanced-retriever.ts` design, adapted to agent_memory_v3).

Sprint COGN-03 — Semantic gate bypass + integrated semantic scoring.

Scoring weights (COGN-03 unified model):
    recency 0.3 · usage 0.2 · confidence 0.2 · task_affinity 0.2 · semantic 0.1

ADDITIVE contract:
  - Does NOT modify agent_core/memory.py or the agent_memory_v3 schema.
  - Uses existing columns only (created_at, last_used_at, confidence,
    task_id, content).
  - Fail-closed: any DB error returns [] — never crashes the cognitive loop.
  - Solana-only product scope; never touches chain/signing.
  - Semantic scoring is additive / optional: graceful fallback to text_match
    when semantic_encoder is not available.

COGN-03 upgrades:
  - Semantic cosine similarity (COGN-02 encoder) is now a first-class scoring
    factor with weight 0.1 (replacing old text_match weight when available).
  - retrieve_scored() batch-embeds all candidates with one numpy call before
    scoring (25ms for 500 candidates warm).
  - Semantic gate bypass: entries whose cosine similarity exceeds
    SEMANTIC_BYPASS_THRESHOLD (0.2) are exempt from the MIN_RELEVANCE gate.
    This prevents pruning semantically relevant but low-recency memories that
    the context_manager dual-signal re-ranker would have promoted anyway.
"""
from __future__ import annotations

import logging
import math
import re
import time
from typing import Any, Dict, List, Optional

from agent_core.memory import MemoryTier, search

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Optional COGN-02 semantic encoder integration (fail-closed)
# ---------------------------------------------------------------------------

try:
    from agent_core.semantic_encoder import (
        embed as _embed,
        embed_batch as _embed_batch,
        cosine_sim_int8 as _cosine_sim,
        EMBEDDING_DIM as _EMB_DIM,
    )
    _HAS_ENCODER: bool = True
except Exception:  # pylint: disable=broad-except
    _embed = None          # type: ignore[assignment]
    _embed_batch = None    # type: ignore[assignment]
    _cosine_sim = None     # type: ignore[assignment]
    _EMB_DIM = 128
    _HAS_ENCODER = False

# Scoring weights (COGN-03 unified model — sum to 1.0)
RECENCY_WEIGHT = 0.3
USAGE_WEIGHT = 0.2          # proxy for frequency: freshness of last_used_at
CONFIDENCE_WEIGHT = 0.2
TASK_AFFINITY_WEIGHT = 0.2
# COGN-03: semantic replaces text_match when encoder is available.
SEMANTIC_WEIGHT = 0.1       # cosine similarity against task query
TEXT_MATCH_WEIGHT = 0.1     # keyword overlap (fallback when no encoder)

# Retrieval gate: entries below this relevance are not returned.
MIN_RELEVANCE = 0.3

# COGN-03: semantic gate bypass threshold — entries whose cosine similarity
# meets or exceeds this value skip MIN_RELEVANCE to prevent pruning of
# contextually vital but low-recency memories.
SEMANTIC_BYPASS_THRESHOLD = 0.20

# Rough token estimate: ~4 chars per token (English/Spanish/Portuguese mix).
_CHARS_PER_TOKEN = 4

_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with",
    "is", "are", "was", "were", "be", "been", "it", "this", "that", "as",
    "at", "by", "from", "de", "da", "do", "dos", "das", "em", "para", "com",
    "uma", "um", "que", "no", "na", "os", "as", "se", "por", "mais", "como",
})


def estimate_tokens(text: str) -> int:
    """Cheap deterministic token estimate (no tokenizer dependency)."""
    if not text:
        return 0
    return max(1, len(text) // _CHARS_PER_TOKEN)


def _extract_terms(query_text: str) -> List[str]:
    """Lowercase non-stopword terms from a free-text query."""
    if not query_text:
        return []
    raw = re.findall(r"[a-zA-Z0-9_]{2,}", query_text.lower())
    return [t for t in raw if t not in _STOPWORDS]


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _recency_score(entry: Dict[str, Any], now: float, half_life_s: float) -> float:
    """Exponential decay on creation time (half-life configurable)."""
    created = float(entry.get("created_at") or 0)
    if created <= 0:
        return 0.0
    age = max(0.0, now - created)
    return _clamp01(math.pow(0.5, age / half_life_s)) if age > 0 else 1.0


def _usage_score(entry: Dict[str, Any], now: float) -> float:
    """Freshness of last retrieval (frequency proxy — no use_count column)."""
    last_used = float(entry.get("last_used_at") or 0)
    if last_used <= 0:
        return 0.0
    age = max(0.0, now - last_used)
    # 1.0 if used within the last hour, decaying to 0.0 after ~24h.
    return _clamp01(1.0 - (age / 86_400.0))


def _task_affinity_score(entry: Dict[str, Any], current_task_id: str) -> float:
    """Exact task match beats same-task-context beats global memory."""
    entry_task = str(entry.get("task_id") or "")
    if not current_task_id:
        # Without task context, global (task-less) memories are neutral-good.
        return 0.5 if not entry_task else 0.25
    if entry_task == current_task_id:
        return 1.0
    if not entry_task:
        return 0.5
    return 0.0


def _text_match_score(entry: Dict[str, Any], terms: List[str]) -> float:
    """Fraction of query terms present in the memory content."""
    if not terms:
        return 0.0
    content = str(entry.get("content") or "").lower()
    hits = sum(1 for t in terms if t in content)
    return _clamp01(hits / len(terms))


def score_memory(
    entry: Dict[str, Any],
    query_text: str = "",
    current_task_id: str = "",
    now: Optional[float] = None,
    recency_half_life_s: float = 86_400.0 * 3,
    semantic_score: Optional[float] = None,
) -> Dict[str, float]:
    """
    Score one memory entry; returns the factor breakdown + relevance.

    COGN-03: When semantic_score is provided (batch pre-computed in
    retrieve_scored), it replaces the text_match signal (weight 0.1).
    Falls back to keyword text_match when encoder is unavailable.
    """
    now = now if now is not None else time.time()
    terms = _extract_terms(query_text)
    factors = {
        "recency": _recency_score(entry, now, recency_half_life_s),
        "usage": _usage_score(entry, now),
        "confidence": _clamp01(float(entry.get("confidence") or 0.0)),
        "task_affinity": _task_affinity_score(entry, current_task_id),
        "text_match": _text_match_score(entry, terms),
        "semantic": _clamp01(float(semantic_score)) if semantic_score is not None else 0.0,
    }
    if semantic_score is not None:
        # COGN-03: semantic replaces text_match in the relevance formula.
        relevance = _clamp01(
            factors["recency"] * RECENCY_WEIGHT
            + factors["usage"] * USAGE_WEIGHT
            + factors["confidence"] * CONFIDENCE_WEIGHT
            + factors["task_affinity"] * TASK_AFFINITY_WEIGHT
            + factors["semantic"] * SEMANTIC_WEIGHT
        )
    else:
        relevance = _clamp01(
            factors["recency"] * RECENCY_WEIGHT
            + factors["usage"] * USAGE_WEIGHT
            + factors["confidence"] * CONFIDENCE_WEIGHT
            + factors["task_affinity"] * TASK_AFFINITY_WEIGHT
            + factors["text_match"] * TEXT_MATCH_WEIGHT
        )
    return {"relevance": relevance, **factors}


def _batch_sem_scores(
    query_text: str, candidates: List[Dict[str, Any]]
) -> List[Optional[float]]:
    """
    COGN-03 helper: batch-embed all candidate contents + compute cosine sims.
    Returns a parallel list of Optional[float] — None when encoder unavailable.
    """
    if not _HAS_ENCODER or not query_text:
        return [None] * len(candidates)
    try:
        import numpy as _np  # pylint: disable=import-outside-toplevel,import-error
        query_emb = _embed(query_text)
        contents = [str(c.get("content") or "") for c in candidates]
        cand_embs = _embed_batch(contents)
        n = len(candidates)
        cand_mat = _np.frombuffer(cand_embs, dtype=_np.int8).reshape(n, _EMB_DIM).astype(_np.float32)
        qv = _np.frombuffer(query_emb, dtype=_np.int8).astype(_np.float32)
        q_norm = float(_np.sqrt((_np  .dot(qv, qv)))) + 1e-9
        c_norms = _np.sqrt((_np.sum(cand_mat * cand_mat, axis=1))) + 1e-9
        sims = (cand_mat @ qv) / (c_norms * q_norm)
        return [float(s) for s in sims]
    except Exception as exc:  # pylint: disable=broad-except
        _log.debug("COGN-03 batch sem scoring skipped: %s", exc)
        return [None] * len(candidates)


def retrieve_scored(
    agent_id: str,
    query_text: str = "",
    current_task_id: str = "",
    tier: Optional[MemoryTier] = None,
    limit: int = 50,
    budget_tokens: int = 2000,
    min_relevance: float = MIN_RELEVANCE,
) -> Dict[str, Any]:
    """
    Multi-signal retrieval with token-budget packing.

    Returns {"entries": [...], "total_tokens": int, "truncated": bool}.
    Entries are sorted by relevance DESC; each carries `relevance_score`
    and `scoring_factors` (audit-friendly). Fails closed to empty result.

    COGN-03 upgrades:
    - Batch-embeds all candidates in one numpy call before scoring.
    - Injects semantic cosine score into score_memory() for each entry.
    - Semantic bypass: entries with semantic_score >= SEMANTIC_BYPASS_THRESHOLD
      skip the MIN_RELEVANCE gate to prevent pruning of contextually vital
      but low-recency memories.
    """
    if isinstance(min_relevance, bool):
        safe_min_rel = MIN_RELEVANCE
    else:
        try:
            mr = float(min_relevance)
            safe_min_rel = mr if (math.isfinite(mr) and 0.0 <= mr <= 1.0) else MIN_RELEVANCE
        except (TypeError, ValueError):
            safe_min_rel = MIN_RELEVANCE

    if isinstance(budget_tokens, bool) or budget_tokens is None:
        budget = 0
    else:
        try:
            if isinstance(budget_tokens, float) and not math.isfinite(budget_tokens):
                budget = 0
            else:
                budget = max(0, int(budget_tokens))
        except (TypeError, ValueError, OverflowError):
            budget = 0

    try:
        candidates = search(agent_id=agent_id, tier=tier, limit=limit)
    except Exception as exc:  # pylint: disable=broad-except
        _log.warning("memory_retrieval.retrieve_scored failed: %s", exc)
        return {"entries": [], "total_tokens": 0, "truncated": False}

    if not candidates:
        return {"entries": [], "total_tokens": 0, "truncated": False}

    # COGN-03: batch semantic scoring (one numpy call for all candidates).
    sem_scores = _batch_sem_scores(query_text, candidates)

    scored: List[Dict[str, Any]] = []
    now = time.time()
    for idx, entry in enumerate(candidates):
        sem_score = sem_scores[idx]
        factors = score_memory(entry, query_text, current_task_id, now=now,
                               semantic_score=sem_score)
        relevance = factors["relevance"]
        sem_val = factors.get("semantic", 0.0)

        # COGN-03: high-cosine entries bypass the relevance gate.
        passes_gate = (
            relevance >= safe_min_rel
            or sem_val >= SEMANTIC_BYPASS_THRESHOLD
        )
        if not passes_gate:
            continue

        entry = dict(entry)
        entry["relevance_score"] = round(relevance, 6)
        entry["scoring_factors"] = {k: round(v, 6) for k, v in factors.items()}
        if sem_score is not None:
            entry["semantic_score"] = round(sem_val, 6)
        scored.append(entry)

    scored.sort(key=lambda e: e["relevance_score"], reverse=True)

    selected: List[Dict[str, Any]] = []
    total_tokens = 0
    truncated = False
    for candidate in scored:
        entry_tokens = estimate_tokens(str(candidate.get("content") or ""))
        if entry_tokens <= 0:
            continue
        if budget and total_tokens + entry_tokens > budget:
            truncated = True
            continue
        selected.append(candidate)
        total_tokens += entry_tokens

    return {"entries": selected, "total_tokens": total_tokens,
            "truncated": truncated}


# ---------------------------------------------------------------------------
# Tier budget (port of memory/budget.ts — allocate + trim per tier)
# ---------------------------------------------------------------------------

# Default per-tier token budgets (automaton parity, working tier largest).
DEFAULT_TIER_BUDGETS: Dict[str, int] = {
    "WORKING": 4000,
    "EPISODIC": 2000,
    "SEMANTIC": 2500,
    "PROCEDURAL": 1500,
    "RELATIONSHIP": 1000,
}


def allocate_memory_budget(
    entries_by_tier: Dict[str, List[Dict[str, Any]]],
    budget_per_tier: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """
    Trim per-tier entry lists so each fits its token budget.

    Preserves input order within a tier (caller decides priority order —
    typically scored retrieval output). Returns the trimmed mapping plus
    per-tier stats. Never raises: malformed input fails closed to empty.
    """
    budgets = dict(DEFAULT_TIER_BUDGETS)
    if budget_per_tier:
        budgets.update({k: int(v) for k, v in budget_per_tier.items() if v >= 0})

    result: Dict[str, List[Dict[str, Any]]] = {}
    stats: Dict[str, Dict[str, Any]] = {}
    try:
        for tier, entries in (entries_by_tier or {}).items():
            cap = budgets.get(tier, 2000)
            kept: List[Dict[str, Any]] = []
            used = 0
            dropped = 0
            for entry in entries or []:
                tokens = estimate_tokens(str(entry.get("content") or ""))
                if used + tokens > cap:
                    dropped += 1
                    continue
                kept.append(entry)
                used += tokens
            result[tier] = kept
            stats[tier] = {"budget_tokens": cap, "used_tokens": used,
                           "kept": len(kept), "dropped": dropped}
        return {"tiers": result, "stats": stats}
    except Exception as exc:  # pylint: disable=broad-except
        _log.warning("memory_retrieval.allocate_memory_budget failed: %s", exc)
        return {"tiers": {}, "stats": {}}

