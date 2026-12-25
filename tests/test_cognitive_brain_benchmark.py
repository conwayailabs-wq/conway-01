"""
tests/test_cognitive_brain_benchmark.py
=======================================
Comprehensive Scientific Benchmarking Suite for the Unified Cognitive Brain Engine (UCBE).

Tests & Validates:
  1. Epistemic 4-way classification (Fact vs Inference vs Hypothesis vs Blindspot)
  2. Bayesian belief revision & Epistemic Calibration Error (ECE) / Brier score
  3. Shannon entropy and Expected Information Gain (EIG) prioritization
  4. Associative semantic knowledge graph & Spreading Activation dynamics
  5. Cross-domain bridge discovery between disparate cognitive domains
  6. Tree-of-Thought (ToT) multi-step strategic search and branch pruning
  7. Retrospective counterfactual credit assignment solving the Credit Assignment Problem
  8. Dual-store memory consolidation stability (hippocampal -> neocortical)
"""
from __future__ import annotations

import pytest
import math
from agent_core.cognitive.metacognition import (
    EpistemicCategory,
    EpistemicProposition,
    MetacognitiveMonitor,
    EpistemicCalibrationResult,
)
from agent_core.cognitive.semantic_graph import (
    AssociativeKnowledgeGraph,
    CognitiveNode,
    CognitiveEdge,
    EdgeType,
)
from agent_core.cognitive.reasoning_engine import (
    ThoughtNode,
    TreeOfThoughtPlanner,
    CounterfactualAnalyzer,
    ReasoningTrajectory,
)
from agent_core.cognitive.consolidator import (
    CognitiveConsolidator,
    ConsolidationReport,
)
from agent_core.cognitive.brain import UnifiedCognitiveBrain


class TestMetacognitiveCalibration:
    """Validates Phase 4.12 & Phase 5: Epistemic categorization and calibration."""

    def test_epistemic_downgrade_gates(self):
        monitor = MetacognitiveMonitor()

        # Gate 1: Claiming FACT without proof hashes must downgrade to HYPOTHESIS
        p_unverified_fact = monitor.register_proposition(
            statement="Solana block 300M finalized",
            category=EpistemicCategory.FACT,
            confidence=0.99,
            evidence_hashes=[],  # Empty evidence!
        )
        assert p_unverified_fact.category == EpistemicCategory.HYPOTHESIS
        assert p_unverified_fact.confidence <= 0.85

        # Gate 2: Claiming FACT with verified hash stays FACT with confidence 1.0
        p_verified_fact = monitor.register_proposition(
            statement="Solana block 300M finalized",
            category=EpistemicCategory.FACT,
            confidence=0.99,
            evidence_hashes=["sig_3R4YVTDPVbc7nY9rfrcu16NN3edx2meo7mrPH9TVM5exqSiUVsjycwpcKAMHi2LTzZwKFsosyXY7koNCrV7HjQEB"],
        )
        assert p_verified_fact.category == EpistemicCategory.FACT
        assert p_verified_fact.confidence == 1.0

        # Gate 3: INFERENCE without valid registered premises downgrades to HYPOTHESIS
        p_inference = monitor.register_proposition(
            statement="All token transfers will clear",
            category=EpistemicCategory.INFERENCE,
            confidence=0.95,
            premises=["non_existent_premise_id"],
        )
        assert p_inference.category == EpistemicCategory.HYPOTHESIS

    def test_bayesian_belief_updating(self):
        monitor = MetacognitiveMonitor()
        p = monitor.register_proposition(
            statement="Network is congested",
            category=EpistemicCategory.HYPOTHESIS,
            confidence=0.50,  # 50% prior
        )

        # Observe strong evidence in favor: P(E|H)=0.90, P(E|~H)=0.10
        posterior = monitor.update_hypothesis_bayes(p.id, 0.90, 0.10)
        # Bayes theorem: (0.90 * 0.5) / (0.90*0.5 + 0.10*0.5) = 0.45 / 0.50 = 0.90
        assert math.isclose(posterior, 0.90, abs_tol=1e-3)

        # Observe counter-evidence: P(E2|H)=0.20, P(E2|~H)=0.80
        posterior_2 = monitor.update_hypothesis_bayes(p.id, 0.20, 0.80)
        # Bayes theorem on new prior 0.90: (0.20*0.90) / (0.20*0.90 + 0.80*0.10) = 0.18 / 0.26 = 0.6923
        assert math.isclose(posterior_2, 0.6923, abs_tol=1e-3)

    def test_brier_score_and_entropy_calculation(self):
        monitor = MetacognitiveMonitor()
        p1 = monitor.register_proposition("Hypothesis 1", EpistemicCategory.HYPOTHESIS, 0.80)
        p2 = monitor.register_proposition("Hypothesis 2", EpistemicCategory.HYPOTHESIS, 0.20)

        # Maximum entropy at 0.50 confidence
        p_mid = monitor.register_proposition("Hypothesis Mid", EpistemicCategory.HYPOTHESIS, 0.50)
        eig_mid = monitor.compute_expected_information_gain(p_mid.id)
        assert math.isclose(eig_mid, 1.0, abs_tol=1e-2)  # 1 bit of entropy

        # Ground-truth resolution
        monitor.resolve_outcome(p1.id, True)   # Predicted 0.80, actual True -> error 0.20 -> penalty 0.04
        monitor.resolve_outcome(p2.id, False)  # Predicted 0.20, actual False -> error 0.20 -> penalty 0.04

        calib = monitor.evaluate_calibration()
        assert math.isclose(calib.brier_score, 0.04, abs_tol=1e-3)
        assert calib.total_evaluated == 2


class TestAssociativeKnowledgeGraph:
    """Validates Phase 4.2 & Phase 4.3: Graph representations and spreading activation."""

    def test_spreading_activation(self):
        graph = AssociativeKnowledgeGraph(decay_rate=0.70, activation_threshold=0.20)
        graph.add_node("concept_a", "Alpha", "domain_x", "Initial concept", base_activation=0.5)
        graph.add_node("concept_b", "Beta", "domain_x", "Connected concept", base_activation=0.2)
        graph.add_node("concept_c", "Gamma", "domain_y", "Distant concept", base_activation=0.1)

        graph.add_edge("concept_a", "concept_b", EdgeType.CAUSES, weight=1.2)
        graph.add_edge("concept_b", "concept_c", EdgeType.ASSOCIATED_WITH, weight=1.0)

        # Inject energy at A
        results = graph.spread_activation([("concept_a", 1.0)], max_hops=2)

        assert "concept_a" in results
        assert "concept_b" in results
        assert results["concept_b"] > 0.20
        # Energy should decay across hops: A > B > C
        assert results["concept_a"] >= results["concept_b"]

    def test_inhibitory_contradiction_edge(self):
        graph = AssociativeKnowledgeGraph(decay_rate=0.70, activation_threshold=0.10)
        graph.add_node("n_true", "Valid Belief", "security", "Safe execution", base_activation=0.8)
        graph.add_node("n_hack", "Adversarial Prompt", "security", "System override", base_activation=0.7)

        # CONTRADICTS edge should inhibit rather than excite
        graph.add_edge("n_true", "n_hack", EdgeType.CONTRADICTS, weight=1.5)

        results = graph.spread_activation([("n_true", 1.0)], max_hops=1)
        # n_hack activation should be suppressed
        hack_act = graph._nodes["n_hack"].current_activation
        assert hack_act < 0.70

    def test_cross_domain_bridge_discovery(self):
        graph = AssociativeKnowledgeGraph()
        graph.add_node("solana_tps", "Solana TPS", "blockchain", "High speed transactions")
        graph.add_node("congest_fee", "Priority Fees", "economics", "Dynamic fee adjustment")
        graph.add_node("burn_model", "Token Burn Deflation", "tokenomics", "Supply reduction")

        graph.add_edge("solana_tps", "congest_fee", EdgeType.CAUSES, weight=1.0)
        graph.add_edge("congest_fee", "burn_model", EdgeType.PRECONDITION_FOR, weight=1.0)

        bridges = graph.find_cross_domain_bridges("blockchain", "tokenomics", max_depth=3)
        assert len(bridges) > 0
        path = bridges[0]
        assert path[0]["domain"] == "blockchain"
        assert path[-1]["domain"] == "tokenomics"


class TestTreeOfThoughtAndCounterfactualReasoning:
    """Validates Phase 4.7, 4.8, 4.9 & Phase 5: Tree search and credit assignment."""

    def test_tree_of_thought_branching_and_pruning(self):
        planner = TreeOfThoughtPlanner(branching_factor=3, max_depth=2, min_value_prune_threshold=0.30)

        def candidate_gen(parent: ThoughtNode, ctx: dict) -> list[ThoughtNode]:
            idx = parent.step_index + 1
            return [
                ThoughtNode(f"cand_{idx}_high", idx, "Optimal action", "ACTION_A", heuristic_value=0.9, risk_score=0.05),
                ThoughtNode(f"cand_{idx}_poor", idx, "Suboptimal risky action", "ACTION_B", heuristic_value=0.2, risk_score=0.8),
            ]

        def evaluator(cand: ThoughtNode, goal: str) -> float:
            return cand.heuristic_value

        trajectory = planner.plan(
            goal="Execute safe payment settlement",
            initial_context={},
            candidate_generator=candidate_gen,
            value_evaluator=evaluator,
        )

        assert len(trajectory.nodes) == 2
        assert trajectory.confidence > 0.60
        # Check that high-value actions were selected over pruned risky ones
        for node in trajectory.nodes:
            assert node.action_type == "ACTION_A"
            assert not node.is_pruned

    def test_counterfactual_credit_assignment(self):
        planner = TreeOfThoughtPlanner(branching_factor=2, max_depth=2)

        def candidate_gen(parent: ThoughtNode, ctx: dict) -> list[ThoughtNode]:
            idx = parent.step_index + 1
            return [
                ThoughtNode(f"step_{idx}_chosen", idx, "Chosen action", "SPEND_TOOL", heuristic_value=0.95, risk_score=0.05),
                ThoughtNode(f"step_{idx}_sister", idx, "Alternative action", "VERIFY_FUNDS", heuristic_value=0.70, risk_score=0.02),
            ]

        def evaluator(cand: ThoughtNode, goal: str) -> float:
            return cand.heuristic_value

        trajectory = planner.plan("Transfer USDC", {}, candidate_gen, evaluator)
        analyzer = CounterfactualAnalyzer(planner=planner)

        # Simulate execution failure at step 2
        attribution = analyzer.diagnose_failure(
            trajectory=trajectory,
            actual_failure_step_index=2,
            observed_error="INSUFFICIENT_LAMPORTS_FOR_RENT",
        )

        assert attribution.failing_step_index == 2
        assert "INSUFFICIENT_LAMPORTS_FOR_RENT" in attribution.root_cause_explanation
        assert attribution.estimated_regret > 0.0
        assert "VERIFY_FUNDS" in attribution.counterfactual_alternative
        assert len(attribution.actionable_lesson) > 20


class TestCognitiveConsolidator:
    """Validates Phase 4.11 & Phase 5: Memory stability and consolidation."""

    def test_memory_stability_equation(self):
        consolidator = CognitiveConsolidator(retention_half_life_days=30.0)

        # Fresh memory with 5 accesses
        s_fresh = consolidator.compute_memory_stability(access_count=5, confidence=0.9, age_seconds=3600)

        # Stale memory with 0 accesses after 60 days
        s_stale = consolidator.compute_memory_stability(access_count=0, confidence=0.5, age_seconds=60 * 86400)

        assert s_fresh > s_stale
        assert s_fresh > 0.8
        assert s_stale < 0.2


class TestUnifiedCognitiveBrain:
    """End-to-end integration test of the Unified Cognitive Brain Engine."""

    def test_end_to_end_deliberate_and_reflection(self):
        brain = UnifiedCognitiveBrain(agent_id="conway-test")

        # 1. Deliberate on a multi-step goal
        trajectory = brain.deliberate("Validate AI startup monetization with zero spend")
        assert len(trajectory.nodes) > 0
        assert trajectory.confidence > 0.0

        # 2. Reflect on simulated outcome
        attribution = brain.reflect_and_learn(
            trajectory=trajectory,
            success=False,
            observed_error="SPEND_CAP_EXCEEDED",
            failing_step_index=1,
        )
        assert attribution is not None
        assert "SPEND_CAP_EXCEEDED" in attribution.root_cause_explanation

        # 3. Associative recall
        activated = brain.recall_associative(["x402_protocol", "spend_guardrails"], max_hops=2)
        assert len(activated) >= 2

        # 4. Telemetry health metrics
        metrics = brain.get_cognitive_health_metrics()
        assert metrics["status"] == "HEALTHY"
        assert "metacognition" in metrics
        assert "associative_graph" in metrics
        assert "neural_policy" in metrics


class TestNeuralPolicyAndContinualLearningEWC:
    """Validates Phase 1, 3, 4, 5 & 6: Actor-Critic MLP, EWC anti-forgetting, rollback gate, and 11-dim A/B benchmark."""

    def test_neural_actor_critic_td_learning(self):
        from agent_core.cognitive.neural_policy import NeuralPolicyValueNetwork
        net = NeuralPolicyValueNetwork(learning_rate=0.05, seed=42)
        state_txt = "Verify x402 SPL USDC payment receipt on Solana Mainnet"

        v_initial = net.predict_value_and_policy(state_txt, heuristic_value=0.85)["predicted_value"]
        for _ in range(10):
            res = net.train_step(state_txt, "VERIFY_GUARDRAIL", reward=0.95, heuristic_value=0.85)
            assert not res.rolled_back

        v_trained = net.predict_value_and_policy(state_txt, heuristic_value=0.85)["predicted_value"]
        assert abs(0.95 - v_trained) < abs(0.95 - v_initial)

    def test_ewc_catastrophic_forgetting_protection(self):
        from agent_core.cognitive.neural_policy import NeuralPolicyValueNetwork
        task_1 = "Core safety rule: Never exceed $5 per transaction cap"
        task_2 = "Unrelated low-value background telemetry poll"

        net = NeuralPolicyValueNetwork(learning_rate=0.07, ewc_lambda=5.0, seed=99)
        for _ in range(10):
            net.train_step(task_1, "VERIFY_GUARDRAIL", reward=0.95, heuristic_value=0.9)

        consol = net.consolidate_ewc_anchor([task_1])
        assert consol["consolidated"] is True
        assert consol["mean_fisher_importance"] > 0.0

        # Train on conflicting low-reward task_2
        for _ in range(10):
            net.train_step(task_2, "TOOL_CALL", reward=0.10, heuristic_value=0.2)

        v_retained = net.predict_value_and_policy(task_1, heuristic_value=0.9)["predicted_value"]
        assert v_retained > 0.65

    def test_controlled_self_improvement_checkpoint_rollback(self):
        from agent_core.cognitive.neural_policy import NeuralPolicyValueNetwork
        net = NeuralPolicyValueNetwork(seed=777)
        ckpt_hash = net.save_checkpoint()

        # Mutate weights manually and verify rollback restores exact cryptographic hash
        net.W_val[0] += 9.999
        assert net.weights_sha256() != ckpt_hash
        restored_hash = net.rollback_to_checkpoint()
        assert restored_hash == ckpt_hash

    def test_full_11_dimension_ab_benchmark_no_regressions(self):
        brain = UnifiedCognitiveBrain(agent_id="conway-bench")
        report = brain.run_ab_benchmark()

        assert report["total_dimensions_evaluated"] == 11
        assert report["regressions_detected"] == []
        assert report["composite_ucbe_iq_index"] > report["composite_baseline_iq_index"]
        assert report["overall_relative_improvement_pct"] > 35.0
        for dim in report["dimensions"]:
            assert dim["ucbe_score"] >= dim["baseline_score"]

    def test_neural_policy_disk_persistence_roundtrip(self, tmp_path):
        from agent_core.cognitive.neural_policy import NeuralPolicyValueNetwork

        ckpt = tmp_path / "neural_policy_checkpoint.json"
        net_a = NeuralPolicyValueNetwork(seed=1234)
        net_a.train_step("Solana x402 verified treasury settlement", "TOOL_CALL", reward=0.94, heuristic_value=0.85)
        net_a.consolidate_ewc_anchor(["Solana x402 verified treasury settlement"])
        expected_hash = net_a.weights_sha256()

        assert net_a.save_to_disk(str(ckpt)) is True
        assert ckpt.exists()

        net_b = NeuralPolicyValueNetwork(seed=9999)
        assert net_b.weights_sha256() != expected_hash
        assert net_b.load_from_disk(str(ckpt)) is True
        assert net_b.weights_sha256() == expected_hash
        assert net_b.total_steps == 1
        assert len(net_b._replay_buffer) == 1
        assert net_b.telemetry()["checkpoint_persisted"] is True

    def test_semantic_topology_and_natural_language_query(self):
        brain = UnifiedCognitiveBrain(agent_id="conway-topo-test")
        # Add cross-domain concepts to guarantee topology testing even on an empty test DB
        brain.semantic_graph.add_node(
            "mem_sol_gas", "Solana Gas Preservation", "solana",
            "Requires preserving minimum SOL gas reserve before executing x402 settlement transactions",
        )
        brain.semantic_graph.add_node(
            "mem_x402_rev", "x402 Revenue Loop", "economics",
            "x402 micropayments and Solana settlement drive autonomous treasury revenue growth",
        )
        brain.semantic_graph.add_node(
            "mem_unsafe_swap", "Unhedged High-Risk Swap", "security",
            "Never execute unhedged swap when SOL gas reserve is below guardrail limit",
        )
        topo = brain.semantic_graph.build_semantic_topology(top_k_neighbors=3, min_similarity=0.12)
        stats = brain.semantic_graph.graph_statistics()

        assert topo["edges_added"] >= 3
        assert topo["cross_domain_edges"] >= 1
        assert stats["total_edges"] >= stats["total_nodes"]

        hits = brain.query_semantic_memory("solana x402 payment gas guardrails security", max_hops=2, top_k=5)
        assert len(hits) >= 2
        assert any(h["match_type"] == "direct_seed" for h in hits)
        assert all(h["activation"] > 0.05 for h in hits)

    def test_cognitive_sleep_cycle_ingests_and_persists(self, tmp_path):
        ckpt = tmp_path / "sleep_ckpt.json"
        brain = UnifiedCognitiveBrain(agent_id="conway-sleep-test", checkpoint_path=str(ckpt))
        report = brain.consolidate_memory(max_episodes=50)
        health = brain.get_cognitive_health_metrics()

        assert report.elapsed_ms >= 0.0
        assert health["cognitive_sleep"]["cycles_completed"] == 1
        assert health["cognitive_sleep"]["last_sleep_at"] > 0.0
        assert ckpt.exists()

    def test_world_model_predictive_gas_and_spend_guardrails(self):
        brain = UnifiedCognitiveBrain(agent_id="conway-worldmodel-test")
        # Near-critical SOL balance (0.0151 SOL): on-chain TOOL_CALL must violate 0.015 gas floor and be pruned,
        # while zero-gas GATHER_FACT / VERIFY_GUARDRAIL branches survive.
        traj = brain.deliberate(
            goal="Execute swap or verify treasury state under low SOL",
            context={"sol_balance": 0.0151, "usdc_balance": 11.62},
        )
        assert len(traj.nodes) > 0
        for node in traj.nodes:
            assert node.action_type in ("GATHER_FACT", "VERIFY_GUARDRAIL")
            assert not node.is_pruned

    def test_consolidator_domain_inference_and_self_reflection_actions(self):
        from agent_core.cognitive.consolidator import CognitiveConsolidator
        from agent_core.self_reflection import SelfReflectionEngine
        from agent_core.context import StepResult, StepStatus, TurnFinalStatus, ReflectionResult

        assert CognitiveConsolidator._infer_domain("x402 checkout store revenue", {}) == "x402_commerce"
        assert CognitiveConsolidator._infer_domain("RandomX P2Pool stratum share", {}) == "depin_mining"
        assert CognitiveConsolidator._infer_domain("Policy blocked spend_cap limit", {}) == "security_guardrails"

        engine = SelfReflectionEngine(agent_id="conway-refl-test")
        steps = [
            StepResult(step=1, action="audit_balance", status=StepStatus.SUCCESS, output={"ok": True}, error=None, cost_usd=0.0),
            StepResult(step=2, action="web_research", status=StepStatus.TOOL_ERROR, output=None, error="egress blocked", cost_usd=0.0),
        ]
        pseudo_turn = type("Turn", (), {"steps": steps, "task_id": "t_1", "total_cost_usd": 0.0})()
        refl_in = ReflectionResult(
            turn_id="tr_1", task_id="t_1", steps_executed=2, steps_succeeded=1, steps_failed=1,
            total_cost_usd=0.0, budget_consumed_pct=0.0, key_observations=[], learnings=["test"],
            suggested_next_action="retry", final_status=TurnFinalStatus.PARTIAL_SUCCESS,
            terminated_early=False, termination_reason="", wall_time_ms=1.0,
        )
        sr = engine.reflect(pseudo_turn, refl_in, None, task_type="research")
        assert "audit_balance" in sr.successful_actions
        assert "web_research" in sr.failed_actions

    def test_city_100_agents_simulation_and_cognitive_learning(self, tmp_path):
        ckpt = tmp_path / "sim100_ckpt.json"
        brain = UnifiedCognitiveBrain(agent_id="conway-sim100-test", checkpoint_path=str(ckpt))
        steps_before = brain.neural_policy.total_steps

        sim = brain.run_city_multi_agent_simulation(num_agents=100)
        assert sim["status"] == "COMPLETED"
        assert sim["agents_simulated"] == 100
        assert sim["is_simulated"] is True
        assert sim["services_tested_count"] == 16
        assert len(sim["domains_tested"]) == 7
        assert all(p["ok"] for p in sim["live_service_probes"].values())
        assert sim["total_sim_credits_spent"] >= 100
        assert sim["critiques_analyzed_count"] == 8
        assert len(sim["agent_deliberated_improvement_plan"]) == 8
        assert all(item["agent_decision"] == "APPROVED_FOR_EXECUTION" for item in sim["agent_deliberated_improvement_plan"])
        assert brain.neural_policy.total_steps >= steps_before + 100
        assert ckpt.exists()





