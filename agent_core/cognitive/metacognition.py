"""
agent_core/cognitive/metacognition.py
=====================================
Metacognitive Epistemic Engine & Uncertainty Calibration.

Scientific Foundations:
  - Bayesian Epistemology & Belief Revision (Gärdenfors & Levi)
  - Proper Scoring Rules & Brier Calibration (Brier 1950, Gneiting & Raftery 2007)
  - Active Inference & Expected Information Gain (Friston et al. 2017)
  - Dual-Process Metacognition (Nelson & Narens 1990, Fleming & Dolan 2012)

Core Invariants:
  - Categorizes cognitive representations into 4 distinct epistemic statuses:
      1. FACT: Verified ground truth (on-chain state, crypto proof, direct sensor).
      2. INFERENCE: Logically deduced propositions with tracked premise links.
      3. HYPOTHESIS: Probabilistic belief with prior P(H) and likelihood updates P(E|H).
      4. BLINDSPOT: Identified missing information / knowledge boundary.
  - Computes Expected Information Gain (EIG) to prioritize autonomous research.
  - Measures calibration via Brier Score and Epistemic Calibration Error (ECE).
  - 100% deterministic, testable, fail-closed, zero external RPC requirements.
"""
from __future__ import annotations

import enum
import math
import time
import hashlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Set


class EpistemicCategory(str, enum.Enum):
    FACT = "FACT"              # Cryptographically or empirically verified ground-truth
    INFERENCE = "INFERENCE"    # Logically deduced from facts with tracked provenance
    HYPOTHESIS = "HYPOTHESIS"  # Probabilistic proposition undergoing validation
    BLINDSPOT = "BLINDSPOT"    # Explicitly recognized unknown / missing information


@dataclass
class EpistemicProposition:
    """A proposition tracked under the agent's metacognitive monitor."""
    id: str
    statement: str
    category: EpistemicCategory
    confidence: float                 # Subjective probability [0.0, 1.0]
    domain: str = "general"
    premises: List[str] = field(default_factory=list)  # IDs of supporting propositions
    evidence_hashes: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    verified_outcome: Optional[bool] = None  # None until ground-truth validation
    brier_penalty: float = 0.0

    def __post_init__(self):
        # Bound confidence
        self.confidence = max(0.001, min(0.999, float(self.confidence)))
        if self.category == EpistemicCategory.FACT:
            self.confidence = 1.0  # Facts are non-probabilistic ground truth


@dataclass
class EpistemicCalibrationResult:
    """Summary of metacognitive accuracy and calibration."""
    total_evaluated: int
    brier_score: float                # Lower is better: mean squared error of probability vs outcome
    epistemic_calibration_error: float # ECE across confidence bins
    underconfidence_bias: float       # Negative = overconfident, Positive = underconfident
    blindspots_count: int
    information_entropy: float        # Total Shannon entropy of active hypotheses
    top_research_priorities: List[Dict[str, Any]]


class MetacognitiveMonitor:
    """
    Supervises the agent's cognitive state:
      - Validates epistemic categories
      - Prevents treating hypotheses as verified facts
      - Discovers high-leverage blindspots
      - Evaluates predictive calibration over time
    """

    def __init__(self, agent_id: str = "conway-01"):
        self.agent_id = agent_id
        self._propositions: Dict[str, EpistemicProposition] = {}
        self._outcomes_history: List[Tuple[float, bool]] = []  # (confidence, actual)

    def register_proposition(
        self,
        statement: str,
        category: EpistemicCategory,
        confidence: float,
        domain: str = "general",
        premises: Optional[List[str]] = None,
        evidence_hashes: Optional[List[str]] = None,
        prop_id: Optional[str] = None,
    ) -> EpistemicProposition:
        """Register a new belief, fact, or recognized blindspot."""
        if not prop_id:
            h = hashlib.sha256(f"{statement}:{domain}:{time.time()}".encode("utf-8")).hexdigest()[:12]
            prop_id = f"prop_{h}"

        # If premises are provided, assert that INFERENCE requires valid premises
        valid_premises = []
        if premises:
            for p_id in premises:
                if p_id in self._propositions:
                    valid_premises.append(p_id)

        # Epistemic Gate: An INFERENCE with 0 valid premises is downgraded to HYPOTHESIS
        if category == EpistemicCategory.INFERENCE and not valid_premises:
            category = EpistemicCategory.HYPOTHESIS
            confidence = min(confidence, 0.75)

        # Epistemic Gate: A FACT requires at least one cryptographic or tool evidence hash
        if category == EpistemicCategory.FACT and not evidence_hashes:
            category = EpistemicCategory.HYPOTHESIS
            confidence = min(confidence, 0.85)

        prop = EpistemicProposition(
            id=prop_id,
            statement=statement,
            category=category,
            confidence=confidence,
            domain=domain,
            premises=valid_premises,
            evidence_hashes=evidence_hashes or [],
        )
        self._propositions[prop_id] = prop
        return prop

    def update_hypothesis_bayes(
        self,
        prop_id: str,
        likelihood_given_true: float,
        likelihood_given_false: float,
    ) -> float:
        """
        Bayesian belief revision:
        P(H|E) = [P(E|H) * P(H)] / [P(E|H)*P(H) + P(E|~H)*P(~H)]
        """
        prop = self._propositions.get(prop_id)
        if not prop or prop.category != EpistemicCategory.HYPOTHESIS:
            return 0.0

        prior = prop.confidence
        num = likelihood_given_true * prior
        den = num + (likelihood_given_false * (1.0 - prior))
        if den <= 1e-12:
            posterior = prior
        else:
            posterior = max(0.001, min(0.999, num / den))

        prop.confidence = posterior
        return posterior

    def resolve_outcome(self, prop_id: str, actual_outcome: bool) -> float:
        """Record the ground-truth resolution of a proposition for calibration tracking."""
        prop = self._propositions.get(prop_id)
        if not prop:
            return 0.0

        prop.verified_outcome = actual_outcome
        # Brier score component: (f - o)^2
        forecast = prop.confidence
        target = 1.0 if actual_outcome else 0.0
        penalty = (forecast - target) ** 2
        prop.brier_penalty = penalty

        self._outcomes_history.append((forecast, actual_outcome))
        return penalty

    def compute_expected_information_gain(self, prop_id: str) -> float:
        """
        Calculates the Shannon mutual information gain from resolving a hypothesis:
        H(p) = -p*log2(p) - (1-p)*log2(1-p)
        Maximum EIG occurs at p=0.5 (1 bit of maximum uncertainty).
        """
        prop = self._propositions.get(prop_id)
        if not prop or prop.category not in (EpistemicCategory.HYPOTHESIS, EpistemicCategory.BLINDSPOT):
            return 0.0

        p = prop.confidence
        # Clamp for numerical stability
        p = max(1e-6, min(1.0 - 1e-6, p))
        entropy = -p * math.log2(p) - (1.0 - p) * math.log2(1.0 - p)
        return round(entropy, 4)

    def identify_highest_priority_blindspots(self, top_k: int = 5) -> List[Dict[str, Any]]:
        """Finds knowledge gaps that carry the highest entropy and decision impact."""
        candidates = []
        for p in self._propositions.values():
            if p.verified_outcome is not None:
                continue
            if p.category in (EpistemicCategory.BLINDSPOT, EpistemicCategory.HYPOTHESIS):
                eig = self.compute_expected_information_gain(p.id)
                candidates.append({
                    "id": p.id,
                    "statement": p.statement,
                    "category": p.category.value,
                    "confidence": p.confidence,
                    "domain": p.domain,
                    "information_gain_potential": eig,
                })

        candidates.sort(key=lambda x: x["information_gain_potential"], reverse=True)
        return candidates[:top_k]

    def evaluate_calibration(self, num_bins: int = 5) -> EpistemicCalibrationResult:
        """
        Computes formal Brier Score, ECE (Expected Calibration Error), and bias.
        ECE divides forecasts into confidence bins and computes weighted avg |acc(b) - conf(b)|.
        """
        if not self._outcomes_history:
            return EpistemicCalibrationResult(
                total_evaluated=0,
                brier_score=0.0,
                epistemic_calibration_error=0.0,
                underconfidence_bias=0.0,
                blindspots_count=sum(1 for p in self._propositions.values() if p.category == EpistemicCategory.BLINDSPOT),
                information_entropy=0.0,
                top_research_priorities=self.identify_highest_priority_blindspots(),
            )

        n = len(self._outcomes_history)
        brier = sum((conf - (1.0 if actual else 0.0)) ** 2 for conf, actual in self._outcomes_history) / n

        # Binning for ECE
        bins: List[List[Tuple[float, bool]]] = [[] for _ in range(num_bins)]
        for conf, actual in self._outcomes_history:
            idx = min(int(conf * num_bins), num_bins - 1)
            bins[idx].append((conf, actual))

        ece = 0.0
        conf_sum = 0.0
        acc_sum = 0.0
        for b in bins:
            if not b:
                continue
            b_size = len(b)
            avg_conf = sum(x[0] for x in b) / b_size
            avg_acc = sum(1.0 if x[1] else 0.0 for x in b) / b_size
            ece += (b_size / n) * abs(avg_acc - avg_conf)
            conf_sum += sum(x[0] for x in b)
            acc_sum += sum(1.0 if x[1] else 0.0 for x in b)

        # Underconfidence bias = avg_acc - avg_conf (positive means model is smarter than it thinks)
        bias = (acc_sum / n) - (conf_sum / n)

        # Total entropy of unresolved propositions
        total_entropy = sum(
            self.compute_expected_information_gain(p.id)
            for p in self._propositions.values()
            if p.verified_outcome is None
        )

        return EpistemicCalibrationResult(
            total_evaluated=n,
            brier_score=round(brier, 4),
            epistemic_calibration_error=round(ece, 4),
            underconfidence_bias=round(bias, 4),
            blindspots_count=sum(1 for p in self._propositions.values() if p.category == EpistemicCategory.BLINDSPOT),
            information_entropy=round(total_entropy, 4),
            top_research_priorities=self.identify_highest_priority_blindspots(),
        )

    def get_propositions_summary(self) -> Dict[str, Any]:
        counts = {cat.value: 0 for cat in EpistemicCategory}
        for p in self._propositions.values():
            counts[p.category.value] += 1
        return {
            "total_tracked": len(self._propositions),
            "distribution": counts,
            "resolved_outcomes": len(self._outcomes_history),
        }

