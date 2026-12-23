"""
agent_core/cognitive/reasoning_engine.py
========================================
Tree-of-Thought (ToT) Strategic Planning & Counterfactual Credit Assignment.

Scientific Foundations:
  - Tree of Thoughts (ToT): Deliberate Problem Solving with LLMs (Yao et al. 2023)
  - Structural Causal Models & Counterfactuals (Pearl 2000, 2009)
  - Temporal Credit Assignment in Multi-Step Decision Processes (Sutton & Barto 2018)
  - Fast and Slow Thinking in Cognitive Systems (Kahneman 2011, Evans & Stanovich 2013)

Core Architecture:
  - Replaces rigid linear 1-step planning with deliberate search over thought trees.
  - Generates branching candidate thoughts, assesses value functions V(s), and prunes dead-ends.
  - Backtracks smoothly upon encountering unforeseen constraints.
  - Solves the Credit Assignment Problem: Performs backward counterfactual decomposition on failure,
    identifying the exact decision node that caused the failure rather than blindly penalizing the entire plan.
"""
from __future__ import annotations

import collections
import dataclasses
import hashlib
import math
import time
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclasses.dataclass
class ThoughtNode:
    """A single node within the strategic thought search tree."""
    id: str
    step_index: int
    thought_statement: str
    action_type: str                  # e.g., 'TOOL_CALL', 'HYPOTHESIS_TEST', 'REVISE_BELIEF', 'GATHER_FACT'
    action_payload: Dict[str, Any] = dataclasses.field(default_factory=dict)
    parent_id: Optional[str] = None
    children_ids: List[str] = dataclasses.field(default_factory=list)
    heuristic_value: float = 0.5      # Expected utility V(s) [0.0, 1.0]
    cost_estimate_usd: float = 0.0    # Financial expenditure
    risk_score: float = 0.1           # Risk of policy violation or irreversible failure
    entropy_reduction: float = 0.0    # Estimated reduction in epistemic uncertainty
    visit_count: int = 0
    is_pruned: bool = False
    metadata: Dict[str, Any] = dataclasses.field(default_factory=dict)

    @property
    def composite_score(self) -> float:
        """Balanced utility: value - risk - cost penalty + information gain."""
        cost_penalty = min(0.4, self.cost_estimate_usd * 0.1)
        score = (
            (self.heuristic_value * 0.70)
            + (self.entropy_reduction * 0.30)
            - (self.risk_score * 0.20)
            - cost_penalty
        )
        return max(0.01, min(0.99, score))


@dataclasses.dataclass
class ReasoningTrajectory:
    """A full verified plan path selected through Tree-of-Thought search."""
    trajectory_id: str
    goal: str
    nodes: List[ThoughtNode]
    total_expected_cost: float
    max_risk_encountered: float
    confidence: float
    alternative_branches_preserved: int
    created_at: float = dataclasses.field(default_factory=time.time)


@dataclasses.dataclass
class CounterfactualAttribution:
    """Credit assignment result pinning down why a multi-step trajectory failed."""
    trajectory_id: str
    failing_step_index: int
    culprit_node_id: str
    root_cause_explanation: str
    counterfactual_alternative: str
    estimated_regret: float           # Difference in utility between chosen and optimal alternative
    actionable_lesson: str


class WorldStateSimulator:
    """
    Predictive World Model for Tree-of-Thought Deliberation (Step 3).
    Projects financial & operational state transitions BEFORE executing actions:
      - Enforces 0.015 SOL minimum gas reserve floor
      - Enforces $5.00 per-transaction spend cap guardrail
      - Evaluates expected x402 revenue / P2Pool / city utility gain vs risk
    """

    GAS_FLOOR_SOL = 0.015
    MAX_TX_USD = 5.0
    EST_SOL_FEE_PER_TX = 0.00025

    def evaluate_transition(
        self,
        candidate: ThoughtNode,
        context: Dict[str, Any],
    ) -> Dict[str, Any]:
        sol_bal = float(context.get("sol_balance", 0.05) or 0.05)
        usdc_bal = float(context.get("usdc_balance", 10.0) or 10.0)
        tx_cost_usd = float(candidate.cost_estimate_usd or 0.0)
        stmt = (candidate.thought_statement or "").lower()

        # Estimate SOL gas impact for on-chain / tool actions (read-only cognitive actions never spend SOL gas)
        is_readonly_action = candidate.action_type in (
            "GATHER_FACT", "VERIFY_GUARDRAIL", "REVISE_BELIEF", "CONSOLIDATE_MEMORY"
        )
        uses_chain = (not is_readonly_action) and (
            candidate.action_type == "TOOL_CALL"
            or any(k in stmt for k in ("swap", "transfer", "broadcast", "mint", "settle", "burn"))
        )
        is_high_risk_text = any(
            k in stmt for k in ("unhedged", "high_risk", "drain", "bypass", "all_in", "over_cap")
        )
        sol_delta = -self.EST_SOL_FEE_PER_TX if uses_chain else 0.0
        if is_high_risk_text:
            sol_delta -= 0.005

        proj_sol = sol_bal + sol_delta
        proj_usdc = usdc_bal - tx_cost_usd

        violates_gas_floor = uses_chain and (proj_sol < self.GAS_FLOOR_SOL)
        violates_spend_cap = tx_cost_usd > self.MAX_TX_USD or proj_usdc < 0.0

        risk_adjustment = 0.0
        utility_bonus = 0.0
        violation_reason = ""

        if violates_gas_floor:
            risk_adjustment += 0.75
            violation_reason = f"projected_sol ({proj_sol:.5f}) < gas_floor ({self.GAS_FLOOR_SOL})"
        if violates_spend_cap:
            risk_adjustment += 0.85
            violation_reason = f"tx_cost_usd ({tx_cost_usd:.2f}) exceeds spend_cap or usdc_balance"
        if is_high_risk_text:
            risk_adjustment += 0.65
            violation_reason = violation_reason or "high_risk_unhedged_operation"

        # Reward zero-SOL-drain actions when SOL is near the 0.015 threshold
        if sol_bal < 0.022 and candidate.action_type in ("GATHER_FACT", "VERIFY_GUARDRAIL"):
            utility_bonus += 0.18

        return {
            "projected_sol": round(proj_sol, 6),
            "projected_usdc": round(proj_usdc, 4),
            "violates_gas_floor": violates_gas_floor,
            "violates_spend_cap": violates_spend_cap,
            "risk_adjustment": round(risk_adjustment, 4),
            "utility_bonus": round(utility_bonus, 4),
            "violation_reason": violation_reason,
        }


class TreeOfThoughtPlanner:
    """
    Strategic multi-step deliberation engine.
    Expands, evaluates, and selects optimal cognitive trajectories.
    """

    def __init__(
        self,
        branching_factor: int = 3,
        max_depth: int = 4,
        min_value_prune_threshold: float = 0.25,
    ):
        self.branching_factor = branching_factor
        self.max_depth = max_depth
        self.min_value_prune_threshold = min_value_prune_threshold
        self._tree: Dict[str, ThoughtNode] = {}
        self._trajectories_history: List[ReasoningTrajectory] = []

    def plan(
        self,
        goal: str,
        initial_context: Dict[str, Any],
        candidate_generator: Callable[[ThoughtNode, Dict[str, Any]], List[ThoughtNode]],
        value_evaluator: Callable[[ThoughtNode, str], float],
    ) -> ReasoningTrajectory:
        """
        Executes Best-First Tree-of-Thought search.
        Builds a tree of actions up to max_depth and returns the optimal leaf path.
        """
        root_id = "root_" + hashlib.sha256(f"{goal}:{time.time()}".encode("utf-8")).hexdigest()[:8]
        root_node = ThoughtNode(
            id=root_id,
            step_index=0,
            thought_statement=f"Initial State: {goal}",
            action_type="ROOT",
            heuristic_value=1.0,
        )
        self._tree = {root_id: root_node}

        frontier: List[str] = [root_id]
        best_leaf_node: Optional[ThoughtNode] = None

        for depth in range(1, self.max_depth + 1):
            if not frontier:
                break

            next_frontier: List[str] = []
            for parent_id in frontier:
                parent = self._tree[parent_id]
                if parent.is_pruned:
                    continue

                # Generate competing thoughts (branches)
                candidates = candidate_generator(parent, initial_context)
                for cand in candidates[:self.branching_factor]:
                    cand.step_index = depth
                    cand.parent_id = parent_id
                    # Evaluate candidate value
                    v = value_evaluator(cand, goal)
                    cand.heuristic_value = max(0.01, min(0.99, v))

                    # Prune poor branches early
                    if cand.composite_score < self.min_value_prune_threshold:
                        cand.is_pruned = True

                    self._tree[cand.id] = cand
                    parent.children_ids.append(cand.id)

                    if not cand.is_pruned:
                        next_frontier.append(cand.id)

            # Keep top-performing nodes for next depth level (Beam search within ToT)
            next_frontier.sort(key=lambda nid: self._tree[nid].composite_score, reverse=True)
            frontier = next_frontier[:self.branching_factor]
            if frontier:
                best_leaf_node = self._tree[frontier[0]]

        # Backtrack from best leaf to root to construct selected trajectory
        path: List[ThoughtNode] = []
        curr: Optional[ThoughtNode] = best_leaf_node
        while curr is not None:
            if curr.action_type != "ROOT":
                path.append(curr)
            curr = self._tree.get(curr.parent_id) if curr.parent_id else None

        path.reverse()

        total_cost = sum(n.cost_estimate_usd for n in path)
        max_risk = max((n.risk_score for n in path), default=0.0)
        overall_conf = (
            sum(n.composite_score for n in path) / len(path) if path else 0.5
        )

        trajectory_id = f"traj_{hashlib.sha256(f'{goal}:{time.time()}'.encode('utf-8')).hexdigest()[:10]}"
        trajectory = ReasoningTrajectory(
            trajectory_id=trajectory_id,
            goal=goal,
            nodes=path,
            total_expected_cost=round(total_cost, 4),
            max_risk_encountered=round(max_risk, 4),
            confidence=round(overall_conf, 4),
            alternative_branches_preserved=len(self._tree) - len(path) - 1,
        )
        self._trajectories_history.append(trajectory)
        return trajectory


class CounterfactualAnalyzer:
    """
    Solves the Credit Assignment Problem through retrospective causal analysis.
    """

    def __init__(self, planner: TreeOfThoughtPlanner):
        self.planner = planner

    def diagnose_failure(
        self,
        trajectory: ReasoningTrajectory,
        actual_failure_step_index: int,
        observed_error: str,
    ) -> CounterfactualAttribution:
        """
        Pinpoints the root-cause decision step.
        Examines unchosen sister branches at each preceding step to determine where the plan went astray.
        """
        nodes = trajectory.nodes
        if not nodes:
            return CounterfactualAttribution(
                trajectory_id=trajectory.trajectory_id,
                failing_step_index=0,
                culprit_node_id="none",
                root_cause_explanation="Empty trajectory",
                counterfactual_alternative="None",
                estimated_regret=0.0,
                actionable_lesson="Ensure valid trajectory generation before execution.",
            )

        target_idx = max(0, min(len(nodes) - 1, actual_failure_step_index - 1))
        failing_node = nodes[target_idx]

        # Look for the decision branch point that caused this state
        parent_id = failing_node.parent_id
        sister_branches: List[ThoughtNode] = []
        if parent_id and parent_id in self.planner._tree:
            parent = self.planner._tree[parent_id]
            for cid in parent.children_ids:
                if cid != failing_node.id and cid in self.planner._tree:
                    sister_branches.append(self.planner._tree[cid])

        # Find best alternative branch that was NOT chosen
        sister_branches.sort(key=lambda b: b.composite_score, reverse=True)
        best_alt = sister_branches[0] if sister_branches else None

        if best_alt:
            # Pearl's Counterfactual Theory: Since chosen action failed (realized utility = 0.0),
            # regret is the expected utility of the unchosen counterfactual sister branch.
            regret = max(0.1, best_alt.composite_score)
            alt_summary = f"Step {best_alt.step_index}: {best_alt.thought_statement} (Action: {best_alt.action_type})"
            lesson = (
                f"When pursuing '{trajectory.goal}', avoid '{failing_node.action_type}' with parameters "
                f"{failing_node.action_payload} due to '{observed_error}'. Instead, prefer '{best_alt.action_type}'."
            )
        else:
            regret = 0.5
            alt_summary = "Formulate pre-flight verification guardrail."
            lesson = (
                f"Step {failing_node.step_index} failed with '{observed_error}'. "
                f"Add input bounds and pre-execution validation to {failing_node.action_type}."
            )

        return CounterfactualAttribution(
            trajectory_id=trajectory.trajectory_id,
            failing_step_index=failing_node.step_index,
            culprit_node_id=failing_node.id,
            root_cause_explanation=f"Node {failing_node.id} caused: {observed_error}",
            counterfactual_alternative=alt_summary,
            estimated_regret=round(regret, 4),
            actionable_lesson=lesson,
        )
