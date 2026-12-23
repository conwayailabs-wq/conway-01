"""
agent_core/cognitive/__init__.py
================================
Unified Cognitive Brain Engine (UCBE) — Conway-01 Next-Gen Brain Architecture.

Combines:
  1. Metacognition & Epistemic Uncertainty Calibration (metacognition.py)
  2. Cross-Domain Associative Knowledge Graph (semantic_graph.py)
  3. Tree-of-Thought (ToT) Strategic Reasoning & Counterfactual Credit Assignment (reasoning_engine.py)
  4. Dual-Store Memory Consolidation & Plasticity Engine (consolidator.py)
"""
from __future__ import annotations

from agent_core.cognitive.metacognition import (
    EpistemicCategory,
    EpistemicProposition,
    MetacognitiveMonitor,
    EpistemicCalibrationResult,
)
from agent_core.cognitive.semantic_graph import (
    CognitiveNode,
    CognitiveEdge,
    AssociativeKnowledgeGraph,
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
from agent_core.cognitive.neural_policy import (
    NeuralPolicyValueNetwork,
    NeuralTrainingStepResult,
)
from agent_core.cognitive.evaluator import (
    CognitiveBenchmarkEvaluator,
    DimensionBenchmarkResult,
)

__all__ = [
    "EpistemicCategory",
    "EpistemicProposition",
    "MetacognitiveMonitor",
    "EpistemicCalibrationResult",
    "CognitiveNode",
    "CognitiveEdge",
    "AssociativeKnowledgeGraph",
    "ThoughtNode",
    "TreeOfThoughtPlanner",
    "CounterfactualAnalyzer",
    "ReasoningTrajectory",
    "CognitiveConsolidator",
    "ConsolidationReport",
    "NeuralPolicyValueNetwork",
    "NeuralTrainingStepResult",
    "CognitiveBenchmarkEvaluator",
    "DimensionBenchmarkResult",
]

