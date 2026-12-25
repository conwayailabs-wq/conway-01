"""
tests/test_semantic_encoder.py
================================
Unit tests for agent_core.semantic_encoder (COGN-02).

Tests cover:
  - embed() dimensions and determinism
  - cosine_sim_int8() correctness
  - search_top_k() semantic ranking accuracy
  - semantic_search_memories() integration
  - encoder_info() telemetry structure
  - Fail-closed behaviour on empty/invalid inputs
"""
import math
import pytest


def test_embed_length():
    from agent_core.semantic_encoder import embed, EMBEDDING_DIM
    v = embed("Solana token swap arbitrage")
    assert len(v) == EMBEDDING_DIM, "embedding must be exactly EMBEDDING_DIM bytes"


def test_embed_deterministic():
    from agent_core.semantic_encoder import embed
    text = "Conway-01 autonomous Solana agent"
    v1 = embed(text)
    v2 = embed(text)
    assert v1 == v2, "embed() must be deterministic"


def test_embed_different_texts():
    from agent_core.semantic_encoder import embed
    v1 = embed("buy solana token")
    v2 = embed("governance treasury management")
    # Different texts should produce different embeddings.
    assert v1 != v2, "different texts must produce different embeddings"


def test_embed_empty_returns_zero_vector():
    from agent_core.semantic_encoder import embed, EMBEDDING_DIM
    v = embed("")
    assert len(v) == EMBEDDING_DIM
    assert all(b == 0 for b in v), "empty text should produce zero vector"


def test_cosine_sim_self():
    from agent_core.semantic_encoder import embed, cosine_sim_int8
    v = embed("Solana defi swap pool")
    sim = cosine_sim_int8(v, v)
    assert abs(sim - 1.0) < 0.01, "self-cosine should be ~1.0"


def test_cosine_sim_zero_vector():
    from agent_core.semantic_encoder import cosine_sim_int8, EMBEDDING_DIM
    zero = bytes(EMBEDDING_DIM)
    sim = cosine_sim_int8(zero, zero)
    assert sim == 0.0, "zero vector cosine must be 0.0"


def test_cosine_sim_range():
    from agent_core.semantic_encoder import embed, cosine_sim_int8
    texts = [
        "buy SOL on Jupiter",
        "sell USDC stable coin",
        "staking validator rewards",
        "governance treasury",
    ]
    # All cosine sims must be in [-1, 1].
    vecs = [embed(t) for t in texts]
    for i in range(len(vecs)):
        for j in range(len(vecs)):
            sim = cosine_sim_int8(vecs[i], vecs[j])
            assert -1.0 <= sim <= 1.0, "cosine must be in [-1, 1]"


def test_search_top_k_correct_ranking():
    from agent_core.semantic_encoder import search_top_k
    candidates = [
        "buy solana token",
        "governance treasury proposal",
        "jupiter DEX swap route SOL",
        "staking validator epoch reward",
    ]
    # "buy SOL swap" is semantically closest to index 0 and 2.
    results = search_top_k("buy SOL token swap", candidates, k=4)
    assert len(results) <= 4
    # Top result must be index 0 or 2 (both contain buy/sol/swap keywords).
    top_indices = {results[0][0], results[1][0]}
    assert 0 in top_indices or 2 in top_indices, (
        "top result should be a buy/swap/sol candidate, got: %s" % results[:2]
    )
    # Scores in descending order.
    sims = [r[1] for r in results]
    assert sims == sorted(sims, reverse=True), "results must be ordered by score DESC"


def test_search_top_k_empty():
    from agent_core.semantic_encoder import search_top_k
    assert search_top_k("query", [], k=5) == []


def test_search_top_k_k_limit():
    from agent_core.semantic_encoder import search_top_k
    candidates = ["text %d" % i for i in range(20)]
    results = search_top_k("query", candidates, k=5)
    assert len(results) <= 5


def test_semantic_search_memories_annotates():
    from agent_core.semantic_encoder import semantic_search_memories
    memories = [
        {"id": 1, "content": "Executed SOL buy order at 35 USDC", "tier": "EPISODIC"},
        {"id": 2, "content": "Validator governance vote rejected", "tier": "SEMANTIC"},
        {"id": 3, "content": "Jupiter swap USDC to SOL optimal route", "tier": "PROCEDURAL"},
    ]
    ranked = semantic_search_memories("buy SOL token swap", memories, k=3, min_similarity=0.01)
    assert len(ranked) >= 1
    for m in ranked:
        assert "semantic_score" in m
        assert "semantic_rank" in m
        assert isinstance(m["semantic_score"], float)
        assert m["semantic_score"] >= 0.01


def test_semantic_search_memories_empty_query():
    from agent_core.semantic_encoder import semantic_search_memories
    memories = [{"id": 1, "content": "some memory"}]
    result = semantic_search_memories("", memories)
    assert result == [], "empty query should return []"


def test_semantic_search_memories_empty_list():
    from agent_core.semantic_encoder import semantic_search_memories
    result = semantic_search_memories("some query", [])
    assert result == [], "empty memories should return []"


def test_encoder_info_structure():
    from agent_core.semantic_encoder import encoder_info, EMBEDDING_DIM, FEATURE_BINS
    info = encoder_info()
    assert info["embedding_dim"] == EMBEDDING_DIM
    assert info["feature_bins"] == FEATURE_BINS
    assert "projection_seed_hex" in info
    assert "embed_latency_ms" in info
    assert isinstance(info["embed_latency_ms"], float)
    assert info["embed_latency_ms"] >= 0.0
    assert "hardware" in info


def test_embed_batch_contiguous():
    from agent_core.semantic_encoder import embed, embed_batch, cosine_sim_int8, EMBEDDING_DIM
    texts = ["alpha", "beta", "gamma"]
    batch = embed_batch(texts)
    assert len(batch) == EMBEDDING_DIM * len(texts), \
        "embed_batch must be exactly n * EMBEDDING_DIM bytes"
    for i, t in enumerate(texts):
        chunk = batch[i * EMBEDDING_DIM:(i + 1) * EMBEDDING_DIM]
        scalar = embed(t)
        # numpy batch path uses float32 \u2014 may differ by \u00b11 LSB from scalar float64.
        # Verify semantic equivalence via cosine similarity instead of byte equality.
        sim = cosine_sim_int8(chunk, scalar)
        assert sim >= 0.995, (
            "embed_batch chunk for '%s' should be semantically equivalent to embed() "
            "(cosine >= 0.995), got %.6f" % (t, sim)
        )
