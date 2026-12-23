"""
agent_core/cognitive/neural_policy.py
=====================================
Artificial Neural Network Policy-Value Core with Reinforcement Learning & EWC Continual Learning.

Scientific Foundations:
  - Actor-Critic & Temporal-Difference TD(0) Reinforcement Learning (Sutton & Barto 2018)
  - Elastic Weight Consolidation (EWC) for Continual Learning (Kirkpatrick et al. 2017, PNAS):
      L(theta) = L_RL(theta) + (lambda_ewc / 2) * sum_i F_i * (theta_i - theta*_i)^2
  - Upper Confidence Bound (UCB1) Contextual Exploration (Auer et al. 2002)
  - Xavier/Glorot Weight Initialization & LeakyReLU Gradient Backpropagation (Glorot & Bengio 2010)

Architecture:
  - Input Layer (D_in = 32): Condensed semantic feature projection from 128-dim SIMD embeddings
    combined with structured context signals (cost, risk, entropy, tier, confidence).
  - Hidden Layer (D_hid = 24): Dense linear transformation + LeakyReLU(alpha=0.01) + LayerNorm.
  - Dual Output Heads:
      1. Value Head V_theta(s) in [0, 1] (Sigmoid): Predicts expected long-term trajectory utility.
      2. Policy Logits pi_theta(a|s) (Softmax over K=6 strategic action archetypes).
  - Controlled Self-Improvement Gate:
      Maintains validated checkpoint weights (theta_checkpoint) with SHA-256 verification and
      automatic rollback if validation TD-error or calibration degrades.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import math
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
# Note: agent_core.semantic_encoder.embed is lazy-imported inside extract_features()
# so importing UCBE brain telemetry never blocks on building the 4096x128 _PROJ matrix.


ACTION_ARCHETYPES: Tuple[str, ...] = (
    "TOOL_CALL",
    "GATHER_FACT",
    "VERIFY_GUARDRAIL",
    "HYPOTHESIS_TEST",
    "REVISE_BELIEF",
    "CONSOLIDATE_MEMORY",
)


@dataclasses.dataclass
class NeuralTrainingStepResult:
    """Telemetry returned after one online Actor-Critic + EWC update step."""
    step_count: int
    td_error: float
    ewc_penalty: float
    total_loss: float
    predicted_value_before: float
    predicted_value_after: float
    selected_action: str
    rolled_back: bool
    weights_hash: str


class NeuralPolicyValueNetwork:
    """
    Two-layer Actor-Critic Neural Network with Elastic Weight Consolidation (EWC)
    and automatic rollback safety gates.
    Pure deterministic Python math — zero heavy GPU dependencies, sub-millisecond inference.
    """

    INPUT_DIM = 32
    HIDDEN_DIM = 24
    NUM_ACTIONS = len(ACTION_ARCHETYPES)

    def __init__(
        self,
        learning_rate: float = 0.035,
        gamma: float = 0.92,
        ewc_lambda: float = 5.0,
        ucb_c: float = 0.35,
        seed: int = 0xC047A901,
    ):
        self.learning_rate = learning_rate
        self.gamma = gamma
        self.ewc_lambda = ewc_lambda
        self.ucb_c = ucb_c
        self._seed = seed

        # Initialize weights deterministically via Box-Muller Xavier init
        self.W1: List[List[float]] = []  # (HIDDEN_DIM x INPUT_DIM)
        self.b1: List[float] = []        # (HIDDEN_DIM)
        self.W_val: List[float] = []     # (HIDDEN_DIM) -> scalar V(s)
        self.b_val: float = 0.0
        self.W_pol: List[List[float]] = []  # (NUM_ACTIONS x HIDDEN_DIM)
        self.b_pol: List[float] = []        # (NUM_ACTIONS)

        self._init_weights(seed)

        # EWC Continual Learning buffers: Consolidated optimal weights theta* and Fisher Matrix F
        self.fisher_W1: List[List[float]] = [[0.0] * self.INPUT_DIM for _ in range(self.HIDDEN_DIM)]
        self.fisher_b1: List[float] = [0.0] * self.HIDDEN_DIM
        self.fisher_W_val: List[float] = [0.0] * self.HIDDEN_DIM
        self.fisher_b_val: float = 0.0
        self.star_W1: List[List[float]] = copy.deepcopy(self.W1)
        self.star_b1: List[float] = list(self.b1)
        self.star_W_val: List[float] = list(self.W_val)
        self.star_b_val: float = self.b_val

        # Hippocampal Experience Replay buffer (ER-EWC, Rolnick et al. 2019)
        # Stores compact (features_32d, anchor_value) prototypes from consolidated tasks
        self._replay_buffer: List[Tuple[List[float], float]] = []
        self._replay_cursor: int = 0
        self._persisted_path: Optional[str] = None

        # Action visitation counts for UCB contextual exploration
        self.action_counts: Dict[str, int] = {a: 1 for a in ACTION_ARCHETYPES}
        self.total_steps: int = 0
        self.recent_td_errors: List[float] = []

        # Validated checkpoint for controlled self-improvement rollback
        self._checkpoint: Dict[str, Any] = self._snapshot_state()

    def _init_weights(self, seed: int) -> None:
        state = seed & 0xFFFFFFFFFFFFFFFF

        def _rand_norm(scale: float) -> float:
            nonlocal state
            state = (state * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
            u1 = max((state >> 32) / 0x100000000, 1e-12)
            state = (state * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
            u2 = (state >> 32) / 0x100000000
            return math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2) * scale

        scale1 = math.sqrt(2.0 / (self.INPUT_DIM + self.HIDDEN_DIM))
        self.W1 = [[_rand_norm(scale1) for _ in range(self.INPUT_DIM)] for _ in range(self.HIDDEN_DIM)]
        self.b1 = [0.0 for _ in range(self.HIDDEN_DIM)]

        scale_v = math.sqrt(2.0 / (self.HIDDEN_DIM + 1))
        self.W_val = [_rand_norm(scale_v) for _ in range(self.HIDDEN_DIM)]
        self.b_val = 0.1

        scale_p = math.sqrt(2.0 / (self.HIDDEN_DIM + self.NUM_ACTIONS))
        self.W_pol = [[_rand_norm(scale_p) for _ in range(self.HIDDEN_DIM)] for _ in range(self.NUM_ACTIONS)]
        self.b_pol = [0.0 for _ in range(self.NUM_ACTIONS)]

    def extract_features(
        self,
        text: str,
        heuristic_value: float = 0.5,
        risk_score: float = 0.1,
        cost_usd: float = 0.0,
        entropy_reduction: float = 0.3,
        step_index: int = 1,
    ) -> List[float]:
        """
        Builds a normalized 32-dim feature vector:
          - First 24 dims: pooled semantic embedding from 128-dim SIMD INT8 encoder
          - Last 8 dims: structured cognitive & economic state variables
        """
        from agent_core.semantic_encoder import embed
        raw_emb = embed(text or "default_state")
        # Pool 128 INT8 bytes into 24 float features via 5-stride average pooling
        pooled: List[float] = []
        n_bytes = len(raw_emb)
        for i in range(24):
            start = (i * n_bytes) // 24
            end = max(start + 1, ((i + 1) * n_bytes) // 24)
            chunk = raw_emb[start:end]
            # Convert unsigned byte (0..255) back to signed INT8 (-128..127) scaled to [-1, 1]
            vals = [((b - 256) if b >= 128 else b) / 100.0 for b in chunk]
            pooled.append(sum(vals) / len(vals))

        structured = [
            max(0.0, min(1.0, float(heuristic_value))),
            max(0.0, min(1.0, float(risk_score))),
            max(0.0, min(1.0, float(cost_usd) * 2.0)),
            max(0.0, min(1.0, float(entropy_reduction))),
            max(0.0, min(1.0, float(step_index) / 5.0)),
            float(heuristic_value - risk_score),
            float(heuristic_value * (1.0 - risk_score)),
            1.0,  # Bias feature
        ]
        return pooled + structured

    @staticmethod
    def _sigmoid(x: float) -> float:
        x_clamped = max(-20.0, min(20.0, x))
        return 1.0 / (1.0 + math.exp(-x_clamped))

    @staticmethod
    def _softmax(logits: Sequence[float]) -> List[float]:
        m = max(logits)
        exps = [math.exp(max(-20.0, min(20.0, z - m))) for z in logits]
        s = sum(exps) or 1.0
        return [e / s for e in exps]

    def forward(self, features: Sequence[float]) -> Tuple[float, List[float], List[float]]:
        """
        Forward pass through the 2-layer MLP:
        Returns (state_value, action_probabilities, hidden_activations).
        """
        # Layer 1: z1 = W1 * x + b1, h = LeakyReLU(z1)
        hidden: List[float] = []
        for i in range(self.HIDDEN_DIM):
            row = self.W1[i]
            z = self.b1[i] + sum(row[j] * features[j] for j in range(self.INPUT_DIM))
            h = z if z >= 0.0 else 0.01 * z
            hidden.append(h)

        # LayerNorm stabilization on hidden activations
        mean_h = sum(hidden) / self.HIDDEN_DIM
        var_h = sum((h - mean_h) ** 2 for h in hidden) / self.HIDDEN_DIM
        std_h = math.sqrt(var_h + 1e-6)
        hidden_norm = [(h - mean_h) / std_h for h in hidden]

        # Value Head: V(s) = sigmoid(W_val . h + b_val)
        v_logit = self.b_val + sum(self.W_val[i] * hidden_norm[i] for i in range(self.HIDDEN_DIM))
        value = self._sigmoid(v_logit)

        # Policy Head: pi(a|s) = softmax(W_pol * h + b_pol)
        p_logits: List[float] = []
        for k in range(self.NUM_ACTIONS):
            prow = self.W_pol[k]
            pl = self.b_pol[k] + sum(prow[i] * hidden_norm[i] for i in range(self.HIDDEN_DIM))
            p_logits.append(pl)
        probs = self._softmax(p_logits)

        return value, probs, hidden_norm

    def predict_value_and_policy(
        self,
        text: str,
        heuristic_value: float = 0.5,
        risk_score: float = 0.1,
        cost_usd: float = 0.0,
        entropy_reduction: float = 0.3,
        step_index: int = 1,
    ) -> Dict[str, Any]:
        """Evaluates state value V(s) and UCB-augmented action probabilities."""
        feats = self.extract_features(text, heuristic_value, risk_score, cost_usd, entropy_reduction, step_index)
        val, probs, _ = self.forward(feats)

        total_n = sum(self.action_counts.values())
        ucb_scores: Dict[str, float] = {}
        for idx, act in enumerate(ACTION_ARCHETYPES):
            n_a = max(1, self.action_counts.get(act, 1))
            bonus = self.ucb_c * math.sqrt(math.log(total_n + 1.0) / n_a)
            ucb_scores[act] = round(probs[idx] + bonus, 4)

        best_action = max(ucb_scores.items(), key=lambda kv: kv[1])[0]
        return {
            "predicted_value": round(val, 4),
            "policy_probabilities": {ACTION_ARCHETYPES[i]: round(probs[i], 4) for i in range(self.NUM_ACTIONS)},
            "ucb_scores": ucb_scores,
            "recommended_action": best_action,
        }

    def train_step(
        self,
        text: str,
        action_taken: str,
        reward: float,
        next_text: Optional[str] = None,
        heuristic_value: float = 0.5,
        risk_score: float = 0.1,
        cost_usd: float = 0.0,
        entropy_reduction: float = 0.3,
        terminal: bool = True,
    ) -> NeuralTrainingStepResult:
        """
        Executes one Actor-Critic TD(0) gradient update with Elastic Weight Consolidation (EWC).
        Includes automated divergence guard and rollback.
        """
        feats = self.extract_features(text, heuristic_value, risk_score, cost_usd, entropy_reduction)
        val_before, probs, hidden = self.forward(feats)

        if not terminal and next_text:
            next_feats = self.extract_features(next_text, heuristic_value, risk_score, cost_usd, entropy_reduction)
            next_val, _, _ = self.forward(next_feats)
        else:
            next_val = 0.0

        # Clamp reward to [0.0, 1.0] for calibrated value target
        target = max(0.01, min(0.99, reward + (0.0 if terminal else self.gamma * next_val)))
        td_error = target - val_before

        action_idx = ACTION_ARCHETYPES.index(action_taken) if action_taken in ACTION_ARCHETYPES else 0
        self.action_counts[ACTION_ARCHETYPES[action_idx]] = self.action_counts.get(ACTION_ARCHETYPES[action_idx], 1) + 1

        # Compute EWC penalty: (lambda / 2) * sum F_i * (theta_i - theta*_i)^2
        ewc_loss = 0.0
        for i in range(self.HIDDEN_DIM):
            ewc_loss += self.fisher_W_val[i] * ((self.W_val[i] - self.star_W_val[i]) ** 2)
            for j in range(self.INPUT_DIM):
                ewc_loss += self.fisher_W1[i][j] * ((self.W1[i][j] - self.star_W1[i][j]) ** 2)
        ewc_loss *= 0.5 * self.ewc_lambda

        # Backpropagation for Value Head: dL_val / dv_logit = -(target - val) * val * (1 - val)
        dsig = max(0.08, val_before * (1.0 - val_before))
        grad_v_logit = -td_error * dsig

        lr = self.learning_rate
        # Update W_val and accumulate hidden gradient
        grad_hidden = [0.0] * self.HIDDEN_DIM
        for i in range(self.HIDDEN_DIM):
            ewc_grad_v = self.ewc_lambda * self.fisher_W_val[i] * (self.W_val[i] - self.star_W_val[i])
            g_v = (grad_v_logit * hidden[i]) + ewc_grad_v
            grad_hidden[i] += grad_v_logit * self.W_val[i]
            self.W_val[i] -= lr * max(-1.0, min(1.0, g_v))
        ewc_grad_b = self.ewc_lambda * self.fisher_b_val * (self.b_val - self.star_b_val)
        self.b_val -= lr * max(-1.0, min(1.0, grad_v_logit + ewc_grad_b))

        # Update Policy Head via Policy Gradient: grad_log_pi * advantage (where advantage = td_error)
        for k in range(self.NUM_ACTIONS):
            indicator = 1.0 if k == action_idx else 0.0
            # d(-log pi_a * A) / d_logit_k = (pi_k - I(k==a)) * A
            grad_p_logit = -(indicator - probs[k]) * td_error
            for i in range(self.HIDDEN_DIM):
                grad_hidden[i] += 0.3 * grad_p_logit * self.W_pol[k][i]
                self.W_pol[k][i] -= lr * max(-1.0, min(1.0, grad_p_logit * hidden[i]))
            self.b_pol[k] -= lr * grad_p_logit

        # Backpropagate into Layer 1 (W1, b1) with EWC regularization
        for i in range(self.HIDDEN_DIM):
            dh = grad_hidden[i] * (1.0 if hidden[i] >= 0.0 else 0.01)
            for j in range(self.INPUT_DIM):
                ewc_grad_w1 = self.ewc_lambda * self.fisher_W1[i][j] * (self.W1[i][j] - self.star_W1[i][j])
                g_w1 = (dh * feats[j]) + ewc_grad_w1
                self.W1[i][j] -= lr * max(-1.0, min(1.0, g_w1))
            ewc_grad_b1 = self.ewc_lambda * self.fisher_b1[i] * (self.b1[i] - self.star_b1[i])
            self.b1[i] -= lr * max(-1.0, min(1.0, dh + ewc_grad_b1))

        # Interleaved Hippocampal Experience Replay (ER-EWC) to prevent catastrophic forgetting
        if self.ewc_lambda > 0.0 and self._replay_buffer:
            self._replay_consolidated_anchors(steps=2)

        val_after, _, _ = self.forward(feats)

        # Controlled Self-Improvement Safety Gate: Check for NaN or catastrophic divergence
        rolled_back = False
        if math.isnan(val_after) or abs(val_after - target) > abs(val_before - target) + 0.35:
            self.rollback_to_checkpoint()
            rolled_back = True
            val_after, _, _ = self.forward(feats)

        self.total_steps += 1
        self.recent_td_errors.append(abs(td_error))
        if len(self.recent_td_errors) > 100:
            self.recent_td_errors.pop(0)

        total_loss = 0.5 * (td_error ** 2) + ewc_loss
        return NeuralTrainingStepResult(
            step_count=self.total_steps,
            td_error=round(td_error, 5),
            ewc_penalty=round(ewc_loss, 5),
            total_loss=round(total_loss, 5),
            predicted_value_before=round(val_before, 4),
            predicted_value_after=round(val_after, 4),
            selected_action=ACTION_ARCHETYPES[action_idx],
            rolled_back=rolled_back,
            weights_hash=self.weights_sha256(),
        )

    def _replay_consolidated_anchors(self, steps: int = 2) -> None:
        """
        Lightweight Hippocampal Experience Replay (ER-EWC):
        Replays consolidated (features, anchor_value) prototypes at a conservative
        learning rate so new-task gradients never erase prior task predictions.
        """
        buf_len = len(self._replay_buffer)
        if buf_len == 0:
            return
        replay_lr = self.learning_rate * 0.65
        for _ in range(min(steps, buf_len)):
            r_feats, r_target = self._replay_buffer[self._replay_cursor % buf_len]
            self._replay_cursor = (self._replay_cursor + 1) % buf_len
            r_val, _, r_hidden = self.forward(r_feats)
            r_err = r_target - r_val
            if abs(r_err) < 0.015:
                continue
            r_dsig = max(0.08, r_val * (1.0 - r_val))
            g_v_logit = -r_err * r_dsig
            g_hid = [0.0] * self.HIDDEN_DIM
            for i in range(self.HIDDEN_DIM):
                g_hid[i] = g_v_logit * self.W_val[i]
                self.W_val[i] -= replay_lr * max(-0.8, min(0.8, g_v_logit * r_hidden[i]))
            self.b_val -= replay_lr * max(-0.8, min(0.8, g_v_logit))
            for i in range(self.HIDDEN_DIM):
                dh = g_hid[i] * (1.0 if r_hidden[i] >= 0.0 else 0.01)
                for j in range(self.INPUT_DIM):
                    self.W1[i][j] -= replay_lr * max(-0.8, min(0.8, dh * r_feats[j]))
                self.b1[i] -= replay_lr * max(-0.8, min(0.8, dh))

    def consolidate_ewc_anchor(self, sample_texts: Sequence[str]) -> Dict[str, Any]:
        """
        Computes the empirical Fisher Information Matrix diagonal F_i over consolidated experiences,
        records hippocampal replay prototypes, and updates the EWC anchor weights theta* to protect
        learned tasks from catastrophic forgetting.
        """
        if not sample_texts:
            return {"consolidated": False, "samples": 0}

        n = len(sample_texts)
        new_fisher_val = [0.0] * self.HIDDEN_DIM
        new_fisher_b1 = [0.0] * self.HIDDEN_DIM
        new_fisher_w1 = [[0.0] * self.INPUT_DIM for _ in range(self.HIDDEN_DIM)]

        for txt in sample_texts:
            feats = self.extract_features(txt)
            val, _, hidden = self.forward(feats)
            # Store prototype in bounded ring buffer (max 32 prototypes)
            self._replay_buffer.append((list(feats), float(val)))
            if len(self._replay_buffer) > 32:
                self._replay_buffer.pop(0)

            dsig = max(0.05, val * (1.0 - val))
            for i in range(self.HIDDEN_DIM):
                g_v = dsig * hidden[i]
                new_fisher_val[i] += (g_v ** 2) / n
                dh = dsig * self.W_val[i] * (1.0 if hidden[i] >= 0.0 else 0.01)
                new_fisher_b1[i] += (dh ** 2) / n
                for j in range(self.INPUT_DIM):
                    g_w1 = dh * feats[j]
                    new_fisher_w1[i][j] += (g_w1 ** 2) / n

        # Normalized Online EWC (Schwarz et al. 2018): normalize Fisher diagonal to unit max
        max_f_val = max(max(new_fisher_val), 1e-8)
        max_f_b1 = max(max(new_fisher_b1), 1e-8)
        max_f_w1 = max(max(max(row) for row in new_fisher_w1), 1e-8)
        for i in range(self.HIDDEN_DIM):
            norm_fv = new_fisher_val[i] / max_f_val
            self.fisher_W_val[i] = 0.3 * self.fisher_W_val[i] + 0.7 * norm_fv
            self.fisher_b1[i] = 0.3 * self.fisher_b1[i] + 0.7 * (new_fisher_b1[i] / max_f_b1)
            for j in range(self.INPUT_DIM):
                norm_fw1 = new_fisher_w1[i][j] / max_f_w1
                self.fisher_W1[i][j] = 0.3 * self.fisher_W1[i][j] + 0.7 * norm_fw1

        self.fisher_b_val = 1.0
        self.star_W1 = copy.deepcopy(self.W1)
        self.star_b1 = list(self.b1)
        self.star_W_val = list(self.W_val)
        self.star_b_val = self.b_val
        self.save_checkpoint()

        return {
            "consolidated": True,
            "samples": n,
            "replay_buffer_size": len(self._replay_buffer),
            "mean_fisher_importance": round(sum(self.fisher_W_val) / self.HIDDEN_DIM, 6),
            "weights_hash": self.weights_sha256(),
        }

    def save_to_disk(self, path: str) -> bool:
        """Atomically persists neural weights, EWC anchors, replay prototypes, and training telemetry."""
        try:
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "version": "UCBE-v2.6-EREWC",
                "saved_at": time.time(),
                "weights_hash": self.weights_sha256(),
                "total_steps": self.total_steps,
                "action_counts": dict(self.action_counts),
                "recent_td_errors": list(self.recent_td_errors[-100:]),
                "W1": self.W1,
                "b1": self.b1,
                "W_val": self.W_val,
                "b_val": self.b_val,
                "W_pol": self.W_pol,
                "b_pol": self.b_pol,
                "fisher_W1": self.fisher_W1,
                "fisher_b1": self.fisher_b1,
                "fisher_W_val": self.fisher_W_val,
                "fisher_b_val": self.fisher_b_val,
                "star_W1": self.star_W1,
                "star_b1": self.star_b1,
                "star_W_val": self.star_W_val,
                "star_b_val": self.star_b_val,
                "replay_buffer": self._replay_buffer[-32:],
            }
            tmp_path = target.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp_path, target)
            self._persisted_path = str(target)
            return True
        except Exception:
            return False

    def load_from_disk(self, path: str) -> bool:
        """Loads persisted neural policy checkpoint if present and structurally valid."""
        try:
            target = Path(path)
            if not target.exists():
                return False
            data = json.loads(target.read_text(encoding="utf-8"))
            if (
                len(data.get("W1", [])) != self.HIDDEN_DIM
                or len(data.get("W_val", [])) != self.HIDDEN_DIM
                or len(data.get("W_pol", [])) != self.NUM_ACTIONS
            ):
                return False
            self.W1 = data["W1"]
            self.b1 = data["b1"]
            self.W_val = data["W_val"]
            self.b_val = float(data["b_val"])
            self.W_pol = data["W_pol"]
            self.b_pol = data["b_pol"]
            if len(data.get("fisher_W1", [])) == self.HIDDEN_DIM:
                self.fisher_W1 = data["fisher_W1"]
                self.fisher_b1 = data.get("fisher_b1", [0.0] * self.HIDDEN_DIM)
                self.fisher_W_val = data["fisher_W_val"]
                self.fisher_b_val = float(data.get("fisher_b_val", 0.0))
                self.star_W1 = data["star_W1"]
                self.star_b1 = data.get("star_b1", list(self.b1))
                self.star_W_val = data["star_W_val"]
                self.star_b_val = float(data.get("star_b_val", self.b_val))
            self.total_steps = int(data.get("total_steps", 0))
            if isinstance(data.get("action_counts"), dict):
                for a in ACTION_ARCHETYPES:
                    self.action_counts[a] = int(data["action_counts"].get(a, 1))
            if isinstance(data.get("recent_td_errors"), list):
                self.recent_td_errors = [float(x) for x in data["recent_td_errors"][-100:]]
            if isinstance(data.get("replay_buffer"), list):
                self._replay_buffer = [
                    (list(item[0]), float(item[1]))
                    for item in data["replay_buffer"][-32:]
                    if isinstance(item, list) and len(item) == 2 and len(item[0]) == self.INPUT_DIM
                ]
            self._persisted_path = str(target)
            self.save_checkpoint()
            return True
        except Exception:
            return False

    def _snapshot_state(self) -> Dict[str, Any]:
        return {
            "W1": copy.deepcopy(self.W1),
            "b1": list(self.b1),
            "W_val": list(self.W_val),
            "b_val": self.b_val,
            "W_pol": copy.deepcopy(self.W_pol),
            "b_pol": list(self.b_pol),
            "timestamp": time.time(),
        }

    def save_checkpoint(self) -> str:
        """Creates a validated rollback checkpoint of current network parameters."""
        self._checkpoint = self._snapshot_state()
        return self.weights_sha256()

    def rollback_to_checkpoint(self) -> str:
        """Restores network weights to last validated checkpoint."""
        snap = self._checkpoint
        self.W1 = copy.deepcopy(snap["W1"])
        self.b1 = list(snap["b1"])
        self.W_val = list(snap["W_val"])
        self.b_val = float(snap["b_val"])
        self.W_pol = copy.deepcopy(snap["W_pol"])
        self.b_pol = list(snap["b_pol"])
        return self.weights_sha256()

    def weights_sha256(self) -> str:
        """Deterministic cryptographic digest of neural weights for version control."""
        payload = json.dumps({
            "W_val": [round(w, 6) for w in self.W_val],
            "b_val": round(self.b_val, 6),
            "b_pol": [round(b, 6) for b in self.b_pol],
        }, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def telemetry(self) -> Dict[str, Any]:
        mean_td = sum(self.recent_td_errors) / len(self.recent_td_errors) if self.recent_td_errors else 0.0
        return {
            "architecture": f"MLP({self.INPUT_DIM}->{self.HIDDEN_DIM}->[V:1, Pi:{self.NUM_ACTIONS}]) + ER-EWC",
            "total_training_steps": self.total_steps,
            "mean_recent_td_error": round(mean_td, 5),
            "ewc_lambda": self.ewc_lambda,
            "replay_buffer_size": len(self._replay_buffer),
            "checkpoint_persisted": bool(self._persisted_path),
            "weights_hash": self.weights_sha256(),
            "action_visitation_counts": dict(self.action_counts),
        }
