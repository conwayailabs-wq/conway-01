"""
agent_core/context_manager.py
=============================
Phase 25 — Structured Context Assembly

Responsible for pulling memories from the 5-Tier Memory API and injecting them
into the AgentContext before reasoning. Enforces entry and char budgets.

Sprint B-4 — scored retrieval integration: when a task query is available and
the search layer is healthy, memories are selected by multi-signal relevance
(memory_retrieval.retrieve_scored) instead of raw recency. Falls back to the
legacy recency search whenever scored retrieval yields nothing, so the context
is never *less* populated than before (additive upgrade).

INVARIANTS:
  - Fail-closed: memory failures yield empty enrichment, never crash the loop.
  - No chain/signing access.
  - Prompt section format is unchanged (consumers/tests depend on headers).
"""
from __future__ import annotations

import math
from typing import Any, List, Tuple

from agent_core.context import AgentContext, MemoryEntry
from agent_core.memory import MemoryTier, cleanup_expired, search

try:
    from agent_core.memory_retrieval import retrieve_scored
except Exception:  # pragma: no cover - import guard (memory_retrieval optional)
    retrieve_scored = None  # type: ignore[assignment]

try:
    from agent_core.semantic_encoder import semantic_search_memories as _semantic_rank
except Exception:  # pragma: no cover - COGN-02 optional
    _semantic_rank = None  # type: ignore[assignment]

# Dual-signal weights: relevance (multi-signal) and semantic (cosine similarity).
# Weights sum to 1.0; semantic contributes 30% to avoid overriding task-affinity.
_RELEVANCE_WEIGHT = 0.7
_SEMANTIC_WEIGHT = 0.3


def _task_type_from_context(base_context: AgentContext) -> str:
    """Extracts task_type from descriptions shaped like 'Type: <task_type>'."""
    desc = (base_context.task.description or "") if base_context.task else ""
    if ":" in desc:
        return desc.split(":", 1)[1].strip() or "generic"
    return "generic"


def _finite_non_neg(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num) or num < 0.0:
        return default
    return num


def _bound_int(value: Any, default: int, low: int, high: int) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        if isinstance(value, float) and not math.isfinite(value):
            return default
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(low, min(parsed, high))


def _success_rate(metadata: dict) -> float:
    if not isinstance(metadata, dict):
        return 0.0
    ok = _finite_non_neg(metadata.get("success_count", 0), 0.0)
    fail = _finite_non_neg(metadata.get("failure_count", 0), 0.0)
    total = ok + fail
    if total <= 0.0:
        return 0.0
    return ok / max(1.0, total)


def _build_query(base_context: AgentContext) -> str:
    """Free-text query for scored retrieval (description + payload hints)."""
    if not base_context.task:
        return ""
    parts = [base_context.task.description or ""]
    payload = base_context.task.payload or {}
    for key in ("objective", "query", "goal"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
    return " ".join(part for part in parts if part).strip()


class ContextManager:
    def __init__(
        self,
        agent_id: str,
        max_memory_entries: int = 50,
        max_chars: int = 12000,
    ):
        self.agent_id = agent_id
        self.max_memory_entries = _bound_int(max_memory_entries, 50, 0, 500)
        self.max_chars = _bound_int(max_chars, 12000, 0, 100_000)

    def _safe_search(self, tier: MemoryTier, limit: int) -> List[dict]:
        try:
            return search(self.agent_id, tier, limit=limit)
        except Exception:
            return []

    def _search_layer_healthy(self, tier: MemoryTier) -> bool:
        """Canary probe: is the search layer reachable?

        Guarantees the fail-closed contract holds even when `search` is
        patched/broken upstream — scored retrieval would otherwise silently
        bypass the failure (it calls memory.search through its own import).
        """
        try:
            search(self.agent_id, tier, limit=1)
            return True
        except Exception:
            return False

    def _scored(
        self, tier: MemoryTier, query: str, task_id: str, limit: int
    ) -> Tuple[List[dict], bool]:
        """Dual-signal retrieval: relevance-scored + COGN-02 semantic re-ranking.

        Returns (entries, used_scored). Falls back to legacy recency search
        when: search layer is down, no query available, scored retrieval is
        unavailable, or nothing clears the relevance gate.

        When both retrieve_scored and semantic_search_memories are available,
        the final ranking uses a weighted combination:
            0.7 * relevance_score + 0.3 * semantic_score
        This preserves task-affinity and recency signals while lifting
        semantically similar memories to the top of the context window.
        """
        if not self._search_layer_healthy(tier):
            return [], False
        if retrieve_scored is not None and query:
            try:
                result = retrieve_scored(
                    self.agent_id,
                    query_text=query,
                    current_task_id=task_id,
                    tier=tier,
                    limit=max(limit * 4, 20),
                    budget_tokens=0,
                )
                entries = result.get("entries") or []
                if entries:
                    # COGN-02: semantic re-ranking (additive, fail-closed).
                    if _semantic_rank is not None and query:
                        try:
                            sem_results = _semantic_rank(
                                query_text=query,
                                memories=entries,
                                k=len(entries),
                                min_similarity=-1.0,  # include all — we re-sort
                            )
                            if sem_results:
                                # Build semantic_score lookup by entry id.
                                sem_map = {
                                    m.get("id", i): m.get("semantic_score", 0.0)
                                    for i, m in enumerate(sem_results)
                                }
                                # Compute dual-signal score and re-sort.
                                for e in entries:
                                    e_id = e.get("id", None)
                                    e_rel = _finite_non_neg(e.get("relevance_score"), 0.0)
                                    raw_sem = sem_map.get(e_id, 0.0)
                                    e_sem = (
                                        float(raw_sem)
                                        if not isinstance(raw_sem, bool)
                                        and isinstance(raw_sem, (int, float))
                                        and math.isfinite(float(raw_sem))
                                        else 0.0
                                    )
                                    e["dual_score"] = (
                                        _RELEVANCE_WEIGHT * e_rel
                                        + _SEMANTIC_WEIGHT * e_sem
                                    )
                                entries.sort(
                                    key=lambda x: x.get("dual_score", 0.0),
                                    reverse=True,
                                )
                        except Exception as _sem_exc:  # pragma: no cover
                            import logging
                            logging.getLogger(__name__).debug(
                                "Semantic re-ranking skipped (fail-closed): %s", _sem_exc
                            )
                    return entries[:limit], True
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
        return self._safe_search(tier, limit=limit), False

    def assemble_context(self, base_context: AgentContext) -> AgentContext:
        """
        Enriches the base_context with multi-tier memory.
        Priority: Procedural (matching task_type) -> Semantic -> Episodic -> Working.
        Selection: relevance-scored when possible, recency as guaranteed fallback.
        """
        try:
            cleanup_expired(self.agent_id)
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

        task_type = _task_type_from_context(base_context)
        query = _build_query(base_context)
        task_id = base_context.task.task_id if base_context.task else ""

        proc_entries, _ = self._scored(
            MemoryTier.PROCEDURAL, query, task_id, limit=5
        )
        procedural = [
            p
            for p in proc_entries
            if (p.get("metadata") or {}).get("task_type") == task_type
        ][:3]
        if not procedural:
            # Legacy guarantee: the scored top-N pool may exclude task-type
            # matches that recency search would have returned — never regress.
            procedural = [
                p
                for p in self._safe_search(MemoryTier.PROCEDURAL, limit=5)
                if (p.get("metadata") or {}).get("task_type") == task_type
            ][:3]

        semantic, _ = self._scored(MemoryTier.SEMANTIC, query, task_id, limit=25)
        episodic, _ = self._scored(MemoryTier.EPISODIC, query, task_id, limit=5)
        working, working_scored = self._scored(
            MemoryTier.WORKING, query, task_id, limit=10
        )

        memory_lines: List[str] = []
        entry_budget = self.max_memory_entries

        def _section(header: str, items: List[dict], fmt) -> None:
            nonlocal entry_budget
            if not items or entry_budget <= 0:
                return
            memory_lines.append(header)
            for item in items:
                if entry_budget <= 0:
                    break
                memory_lines.append(fmt(item))
                entry_budget -= 1

        _section(
            "[PROCEDURAL MEMORY - Learned approaches for this task]",
            procedural,
            lambda p: (
                f"- {p.get('content', '')} (Success rate: "
                f"{_success_rate(p.get('metadata') or {}):.0%})"
            ),
        )
        _section(
            "\n[SEMANTIC MEMORY - Known facts]",
            semantic,
            lambda s: f"- {s.get('content', '')}",
        )
        _section(
            "\n[EPISODIC MEMORY - Past events]",
            episodic,
            lambda e: f"- {e.get('content', '')}",
        )
        _section(
            "\n[WORKING MEMORY - Recent events]",
            # Scored output is already relevance-DESC; only the recency-ordered
            # fallback needs the reverse (chronological, oldest printed first).
            working if working_scored else list(reversed(working)),
            lambda w: f"- {w.get('content', '')}",
        )

        if memory_lines:
            context_string = "\n".join(memory_lines)
            if len(context_string) > self.max_chars:
                context_string = context_string[: self.max_chars] + "\n...[truncated]"
            base_context.memory = [
                MemoryEntry(role="system_context", content=context_string)
            ]
        else:
            base_context.memory = []

        return base_context
