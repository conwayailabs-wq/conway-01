"""Unit tests for mathematical utility-scored memory packing (fluid_memory.py)."""

from agent_core.fluid_memory import compute_memory_utility, pack_fluid_context


def test_semantic_tier_resists_time_decay_vs_old_episodic():
    sem_old = compute_memory_utility(semantic_sim=0.85, tier="SEMANTIC", confidence=0.9, age_hours=500)
    epi_old = compute_memory_utility(semantic_sim=0.85, tier="EPISODIC", confidence=0.9, age_hours=500)
    assert sem_old > epi_old


def test_pack_fluid_context_deduplicates_and_respects_budget():
    candidates = [
        {"tier": "EPISODIC", "semantic_sim": 0.9, "confidence": 0.9, "age_hours": 1, "content": "Duplicate lesson " * 10},
        {"tier": "EPISODIC", "semantic_sim": 0.9, "confidence": 0.9, "age_hours": 1, "content": "Duplicate lesson " * 10},
        {"tier": "SEMANTIC", "semantic_sim": 0.95, "confidence": 1.0, "age_hours": 200, "content": "99% PumpSwap fee policy"},
        {"tier": "PROCEDURAL", "semantic_sim": 0.80, "confidence": 0.85, "age_hours": 2, "content": "Token-2022 BurnChecked tag 15"},
        {"tier": "WORKING", "semantic_sim": 0.75, "confidence": 0.80, "age_hours": 0.5, "content": "x402 Proof-of-Delivery SHA-256"},
        {"tier": "EPISODIC", "semantic_sim": 0.60, "confidence": 0.70, "age_hours": 10, "content": "SOL reserve floor 0.01"},
        {"tier": "EPISODIC", "semantic_sim": 0.40, "confidence": 0.50, "age_hours": 100, "content": "Low value old noise"},
    ]
    packed = pack_fluid_context(candidates, max_items=5, max_chars=1600)
    assert packed["count"] == 5
    assert packed["used_chars"] <= 1600
    assert packed["estimated_tokens"] <= 400
    # Top item must be the high-similarity SEMANTIC policy
    assert packed["items"][0]["content"] == "99% PumpSwap fee policy"
    # Low-value old noise must be excluded by top-5 cap
    assert all("Low value old noise" not in it["content"] for it in packed["items"])
