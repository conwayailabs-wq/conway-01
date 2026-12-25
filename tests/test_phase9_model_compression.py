"""Phase 9 unit & integration tests: Model Compression (Quantization, Pruning & Distillation)."""

from __future__ import annotations

import array
import json
import sqlite3
import time

import database
from agent_core.db_maintenance import prune_redundant_episodic_memories, prune_telemetry_tables
from agent_core.semantic_encoder import (
    BINARY_EMBEDDING_BYTES,
    EMBEDDING_DIM,
    _PROJ_FLAT,
    cosine_sim_int8,
    embed,
    embed_binary_1bit,
    embed_batch,
    encoder_info,
    hamming_sim_1bit,
    prune_vector_int8,
    search_top_k,
    simd_cosine_scores_int8,
)
from agent_core.simd_accel import distilled_policy_forward
from agent_core.skill_evolution import consolidate_skills, recall_skills
from config import config


def test_quantization_simd_zero_point_matches_scalar_exact():
    texts = [
        "Solana RPC failover check balance onchain",
        "Jupiter swap USDC to SOL optimal route",
        "Monero P2Pool Mini shares PPLNS window verification",
        "Zero bytes pruned candidate simulation test",
        "",
    ]
    query = embed("Solana RPC onchain balance check")
    cand_vecs = [embed(t) for t in texts]
    # Also include a magnitude-pruned candidate containing embedded 0x00 bytes
    cand_vecs.append(prune_vector_int8(cand_vecs[0], threshold=12))

    batch = b"".join(cand_vecs)
    simd_scores = simd_cosine_scores_int8(query, batch)
    assert len(simd_scores) == len(cand_vecs)

    for idx, cvec in enumerate(cand_vecs):
        scalar = cosine_sim_int8(query, cvec)
        assert abs(simd_scores[idx] - scalar) < 1e-6, (
            f"idx={idx}: simd={simd_scores[idx]} vs scalar={scalar}"
        )

    # Verify search_top_k <= 256 uses SIMD path cleanly and ranks best match #1
    ranked = search_top_k("Jupiter USDC SOL route", texts, k=3)
    assert ranked[0][0] == 1
    assert isinstance(_PROJ_FLAT, array.array)
    assert _PROJ_FLAT.typecode == "f"

    info = encoder_info()
    assert info["compression"]["int8_bytes"] == EMBEDDING_DIM
    assert info["compression"]["binary_1bit_bytes"] == BINARY_EMBEDDING_BYTES
    assert info["compression"]["compression_ratio_1bit_vs_fp32"] == 32.0
    assert info["compression"]["simd_zero_point_enabled"] is True


def test_quantization_binary_1bit_32x_compression_and_hamming():
    b_query = embed_binary_1bit("Solana token swap arbitrage liquidity")
    b_match = embed_binary_1bit("Solana token swap liquidity pool")
    b_other = embed_binary_1bit("Cryptographic Monero RandomX CPU mining")
    b_empty = embed_binary_1bit("")

    assert len(b_query) == BINARY_EMBEDDING_BYTES == 16  # 128 bits = 32x smaller than 512B FP32
    assert b_empty == bytes(BINARY_EMBEDDING_BYTES)
    assert hamming_sim_1bit(b_empty, b_query) == 0.0
    assert hamming_sim_1bit(b_query, b_query) == 1.0
    assert hamming_sim_1bit(b_query, b_match) > hamming_sim_1bit(b_query, b_other)


def test_pruning_vector_magnitude_sparsity_and_cosine_preservation():
    raw = embed("Autonomous treasury balance audit runway verification Solana mainnet")
    zero_before = sum(1 for b in raw if b == 0)
    pruned_mild = prune_vector_int8(raw, threshold=4)
    pruned_aggressive = prune_vector_int8(raw, threshold=8)
    zero_mild = sum(1 for b in pruned_mild if b == 0)
    zero_aggressive = sum(1 for b in pruned_aggressive if b == 0)

    assert len(pruned_mild) == EMBEDDING_DIM
    assert zero_mild > zero_before
    assert zero_aggressive > zero_mild
    assert cosine_sim_int8(raw, pruned_mild) >= 0.98
    assert cosine_sim_int8(raw, pruned_aggressive) >= 0.90


def _exact_signed_dot_bias(q: bytes, w: bytes, bias: int) -> int:
    total = bias
    for qb, wb in zip(q, w):
        sq = qb - 256 if qb >= 128 else qb
        sw = wb - 256 if wb >= 128 else wb
        total += sq * sw
    return total


def test_distillation_simd_policy_forward_exact():
    query = embed("Check Solana USDC balance and calculate runway")
    prototypes = [
        prune_vector_int8(embed("Audit Solana USDC SOL treasury balance and calculate runway"), threshold=6),
        embed("Execute Monero P2Pool stratum onboarding share validation"),
        embed("Issue encrypted AAC-402 x402 virtual payment card credential"),
    ]
    biases = [25, -10, 5]

    outputs = distilled_policy_forward(query, prototypes, biases=biases)
    assert len(outputs) == len(prototypes)

    for idx, proto in enumerate(prototypes):
        expected = _exact_signed_dot_bias(query, proto, biases[idx])
        assert outputs[idx] == expected, f"proto={idx}: got {outputs[idx]}, expected {expected}"

    # Prototype 0 matches the query domain -> must score highest
    assert outputs[0] == max(outputs)


def test_distillation_two_stage_semantic_skill_evolution_and_list_recipe_resilience(tmp_path, monkeypatch):
    db_path = str(tmp_path / "phase9_evo.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db_path)
    database._DB_PATH = db_path  # pylint: disable=protected-access
    database.init_db()
    monkeypatch.setattr(config, "EVO_SKILLS_ENABLED", True)
    monkeypatch.setattr(config, "EVO_SKILLS_MIN_CLUSTER", 5)

    # Group A (3 rows) and Group B (2 rows) share high semantic meaning (cos ~0.90 >= 0.80)
    # despite reordered wording giving disjoint normalized keys (neither hits min_cluster=5 alone).
    text_a = "Solana RPC timeout recovery wait exponential backoff retry check"
    text_b = "Wait exponential backoff retry on Solana RPC timeout recovery"
    text_noise = "Monthly tax invoice settlement archival receipt"
    now = time.time()

    with database.get_db() as conn:
        for i in range(3):
            conn.execute(
                "INSERT INTO agent_memory_v3 (id, agent_id, tier, task_id, content, "
                "metadata_json, confidence, created_at) VALUES (?, 'conway-01', 'PROCEDURAL', '', ?, '{}', 0.9, ?)",
                (f"pa_{i}", text_a, now + i),
            )
        for i in range(2):
            conn.execute(
                "INSERT INTO agent_memory_v3 (id, agent_id, tier, task_id, content, "
                "metadata_json, confidence, created_at) VALUES (?, 'conway-01', 'PROCEDURAL', '', ?, '{}', 0.85, ?)",
                (f"pb_{i}", text_b, now + 10 + i),
            )
        conn.execute(
            "INSERT INTO agent_memory_v3 (id, agent_id, tier, task_id, content, "
            "metadata_json, confidence, created_at) VALUES ('p_noise', 'conway-01', 'PROCEDURAL', '', ?, '{}', 0.5, ?)",
            (text_noise, now + 20),
        )
        conn.commit()

    res = consolidate_skills("conway-01")
    assert res["ok"] is True
    assert res["written"] == 1

    # Also verify recall_skills tolerates list-shaped recipe_json rows without crashing
    with database.get_db() as conn:
        conn.execute(
            "INSERT INTO learned_skills (name, version, description, recipe_json, learned_at, times_used) "
            "VALUES (?, 1, ?, ?, ?, 10)",
            ("proc_steps_skill", "Multi-step recipe", json.dumps([{"tool": "audit_balance"}]), now),
        )
        conn.commit()

    recalled = recall_skills("conway-01", limit=10)
    by_name = {s["name"]: s for s in recalled}
    assert "proc_steps_skill" in by_name
    assert by_name["proc_steps_skill"]["occurrences"] is None
    evolved = [s for s in recalled if s["name"] != "proc_steps_skill"]
    assert len(evolved) == 1
    assert evolved[0]["occurrences"] == 5


def test_pruning_redundant_episodic_memories_preserves_procedural_and_audit(tmp_path):
    db_path = str(tmp_path / "phase9_prune.db")
    database.init_db()  # ensure schema shape reference
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE agent_memory_v3 ("
        "id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, tier TEXT NOT NULL, "
        "task_id TEXT, content TEXT, metadata_json TEXT, confidence REAL DEFAULT 1.0, "
        "created_at REAL NOT NULL, last_used_at REAL, expires_at REAL)"
    )
    conn.execute(
        "CREATE TABLE audit_logs ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, log_type TEXT, level TEXT, "
        "message TEXT, details_json TEXT, timestamp REAL, previous_hash TEXT, log_hash TEXT)"
    )
    now = time.time()
    # 4 redundant EPISODIC rows + 1 distinct EPISODIC + 2 identical PROCEDURAL + 2 identical SEMANTIC
    for i in range(4):
        conn.execute(
            "INSERT INTO agent_memory_v3 (id, agent_id, tier, content, confidence, created_at) "
            "VALUES (?, 'conway-01', 'EPISODIC', ?, 0.8, ?)",
            (f"ep_dup_{i}", "Checked RPC latency: 42ms OK!", now + i),
        )
    conn.execute(
        "INSERT INTO agent_memory_v3 (id, agent_id, tier, content, confidence, created_at) "
        "VALUES ('ep_unique', 'conway-01', 'EPISODIC', 'Unique mainnet slot milestone', 0.9, ?)",
        (now + 10,),
    )
    for tbl_tier, prefix in (("PROCEDURAL", "pr"), ("SEMANTIC", "sm")):
        for i in range(2):
            conn.execute(
                "INSERT INTO agent_memory_v3 (id, agent_id, tier, content, confidence, created_at) "
                "VALUES (?, 'conway-01', ?, 'Identical protected memory', 0.95, ?)",
                (f"{prefix}_{i}", tbl_tier, now + i),
            )
    conn.execute(
        "INSERT INTO audit_logs (log_type, level, message, timestamp) VALUES ('TEST', 'INFO', 'keep_me', ?)",
        (now,),
    )
    conn.commit()
    conn.close()

    pruned_count = prune_redundant_episodic_memories(db_path, window_size=100, max_prune=50)
    assert pruned_count == 3

    summary = prune_telemetry_tables(db_path)
    assert summary["redundant_episodic_memory"] == 0

    conn = sqlite3.connect(db_path)
    ep_ids = [r[0] for r in conn.execute("SELECT id FROM agent_memory_v3 WHERE tier='EPISODIC' ORDER BY id").fetchall()]
    proc_cnt = conn.execute("SELECT COUNT(*) FROM agent_memory_v3 WHERE tier='PROCEDURAL'").fetchone()[0]
    sem_cnt = conn.execute("SELECT COUNT(*) FROM agent_memory_v3 WHERE tier='SEMANTIC'").fetchone()[0]
    audit_cnt = conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
    conn.close()

    # Newest duplicate ep_dup_3 + ep_unique kept; older 3 pruned
    assert ep_ids == ["ep_dup_3", "ep_unique"]
    assert proc_cnt == 2
    assert sem_cnt == 2
    assert audit_cnt == 1

