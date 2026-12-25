"""
tests/test_sprint_b3_memory_retrieval.py
========================================
Sprint B-3 — Tests for the multi-signal memory retrieval port
(agent_core/memory_retrieval.py, from automaton enhanced-retriever + budget).

Contract under test:
  - score_memory: weights recency .3 / usage .2 / confidence .2 / task_affinity .2 / text .1
  - retrieve_scored: sorted by relevance DESC, respects token budget, fails closed
  - allocate_memory_budget: per-tier trim, never raises
  - ADDITIVE: agent_core/memory.py untouched (search/store still work)
"""
from __future__ import annotations

import time

from agent_core.memory import MemoryTier, store
from agent_core.memory_retrieval import (
    DEFAULT_TIER_BUDGETS,
    allocate_memory_budget,
    estimate_tokens,
    retrieve_scored,
    score_memory,
)


AGENT = "test_agent_b3"


def _mk_entry(**overrides):
    base = {
        "id": "mem_x",
        "agent_id": AGENT,
        "tier": "SEMANTIC",
        "task_id": None,
        "content": "conway earns usdc on devnet",
        "confidence": 1.0,
        "created_at": time.time(),
        "last_used_at": None,
    }
    base.update(overrides)
    return base


# ── score_memory ────────────────────────────────────────────────────────────


class TestScoreMemory:
    def test_weights_sum_to_one(self):
        from agent_core.memory_retrieval import (
            RECENCY_WEIGHT, USAGE_WEIGHT, CONFIDENCE_WEIGHT,
            TASK_AFFINITY_WEIGHT, TEXT_MATCH_WEIGHT,
        )
        total = (RECENCY_WEIGHT + USAGE_WEIGHT + CONFIDENCE_WEIGHT
                 + TASK_AFFINITY_WEIGHT + TEXT_MATCH_WEIGHT)
        assert abs(total - 1.0) < 1e-9

    def test_task_match_beats_global(self):
        now = time.time()
        current = score_memory(_mk_entry(task_id="t1"), "", "t1", now=now)
        other = score_memory(_mk_entry(task_id="t2"), "", "t1", now=now)
        assert current["task_affinity"] == 1.0
        assert other["task_affinity"] == 0.0
        assert current["relevance"] > other["relevance"]

    def test_recency_decays(self):
        now = time.time()
        fresh = score_memory(_mk_entry(created_at=now), "", "", now=now)
        old = score_memory(_mk_entry(created_at=now - 86_400 * 30), "", "", now=now)
        assert fresh["recency"] > old["recency"]
        assert fresh["relevance"] > old["relevance"]



# ── retrieve_scored (DB-backed) ─────────────────────────────────────────────


class TestRetrieveScored:
    def test_returns_scored_sorted_entries(self):
        store(AGENT, MemoryTier.SEMANTIC, "funding ladder critical tier",
              task_id="task_a", confidence=1.0)
        store(AGENT, MemoryTier.SEMANTIC, "old unrelated note",
              task_id="task_b", confidence=0.2)

        res = retrieve_scored(AGENT, query_text="funding critical",
                              current_task_id="task_a")
        assert res["entries"], "expected at least one scored entry"
        scores = [e["relevance_score"] for e in res["entries"]]
        assert scores == sorted(scores, reverse=True)
        assert res["total_tokens"] > 0
        assert isinstance(res["truncated"], bool)

    def test_token_budget_truncates(self):
        store(AGENT, MemoryTier.SEMANTIC, "x" * 8000)  # ~2000 tokens
        store(AGENT, MemoryTier.SEMANTIC, "y" * 8000)  # ~2000 tokens
        res = retrieve_scored(AGENT, budget_tokens=3000, min_relevance=0.0)
        assert res["truncated"] is True
        assert res["total_tokens"] <= 3000
        assert len(res["entries"]) == 1  # first fits, second skipped

    def test_min_relevance_gates_noise(self):
        # COGN-03: the gate now bypasses entries with semantic_score >= 0.20.
        # To test that low-relevance AND low-semantic entries are still gated,
        # use content that is semantically unrelated to the query.
        store(AGENT, MemoryTier.SEMANTIC,
              "soccer match score 3-1 champions league final",
              confidence=0.01)
        res = retrieve_scored(AGENT, query_text="blockchain defi yield farming arbitrage",
                              min_relevance=0.99)
        # This entry has low recency (confidence=0.01 → low confidence score),
        # no task_affinity, and semantically distant from the query.
        # It should NOT appear because both relevance AND semantic bypass are below threshold.
        for e in res["entries"]:
            assert e["relevance_score"] >= 0.99 or e.get("scoring_factors", {}).get("semantic", 0) >= 0.20, (
                "Entry passed gate incorrectly: relevance=%s semantic=%s" % (
                    e.get("relevance_score"), e.get("scoring_factors", {}).get("semantic"))
            )

    def test_fail_closed_on_bad_agent(self):
        res = retrieve_scored(agent_id="", query_text="")
        assert res == {"entries": [], "total_tokens": 0, "truncated": False}


# ── allocate_memory_budget ──────────────────────────────────────────────────


class TestAllocateMemoryBudget:
    def test_trims_tier_to_budget(self):
        entries = [{"content": "z" * 400}] * 50  # 100 tokens each
        res = allocate_memory_budget({"SEMANTIC": entries}, {"SEMANTIC": 500})
        assert res["stats"]["SEMANTIC"]["budget_tokens"] == 500
        assert res["stats"]["SEMANTIC"]["kept"] == 5
        assert res["stats"]["SEMANTIC"]["dropped"] == 45
        assert res["stats"]["SEMANTIC"]["used_tokens"] == 500

    def test_preserves_order(self):
        entries = [{"content": f"entry-{i}"} for i in range(10)]
        res = allocate_memory_budget({"WORKING": entries}, {"WORKING": 10_000})
        assert [e["content"] for e in res["tiers"]["WORKING"]] == [
            f"entry-{i}" for i in range(10)
        ]

    def test_defaults_and_unknown_tier(self):
        assert DEFAULT_TIER_BUDGETS["WORKING"] > DEFAULT_TIER_BUDGETS["PROCEDURAL"]
        res = allocate_memory_budget({"UNKNOWN_TIER": [{"content": "abc"}]})
        assert res["tiers"]["UNKNOWN_TIER"]

    def test_never_raises_on_garbage(self):
        assert allocate_memory_budget(None) == {"tiers": {}, "stats": {}}
        res = allocate_memory_budget({"EPISODIC": None})
        assert res["tiers"]["EPISODIC"] == []


# ── estimate_tokens ─────────────────────────────────────────────────────────


class TestEstimateTokens:
    def test_basic(self):
        assert estimate_tokens("") == 0
        assert estimate_tokens("a" * 40) == 10
        assert estimate_tokens("abc") == 1  # minimum 1

    def test_monotonic(self):
        assert estimate_tokens("a" * 800) > estimate_tokens("a" * 400)

    def test_text_match_boosts_relevance(self):
        now = time.time()
        hit = score_memory(_mk_entry(content="devnet funding ladder"), "funding devnet", "", now=now)
        miss = score_memory(_mk_entry(content="unrelated recipe text"), "funding devnet", "", now=now)
        assert hit["text_match"] > miss["text_match"]
        assert hit["relevance"] > miss["relevance"]

    def test_confidence_clamped(self):
        assert score_memory(_mk_entry(confidence=5.0), "", "")["confidence"] == 1.0
        assert score_memory(_mk_entry(confidence=-1.0), "", "")["confidence"] == 0.0

    def test_relevance_is_weighted_sum(self):
        now = time.time()
        f = score_memory(_mk_entry(task_id="t1"), "usdc", "t1", now=now)
        expected = (f["recency"] * 0.3 + f["usage"] * 0.2 + f["confidence"] * 0.2
                    + f["task_affinity"] * 0.2 + f["text_match"] * 0.1)
        assert abs(f["relevance"] - expected) < 1e-9
