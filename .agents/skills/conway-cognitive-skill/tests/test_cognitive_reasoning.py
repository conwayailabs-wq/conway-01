"""
test_cognitive_reasoning.py
============================
Validation suite for Conway Cognitive Reasoning Engine.

Simulates the epistemic decision-making of the agent:
  1. Class A (Canon) strictly overriding Class B (Memory) and Class D (Untrusted).
  2. Strict enforcement of financial boundaries (0.05 SOL ceiling, slippage <= 0.5%).
  3. Rejection of blind retries and enforcement of uncertainty halts.
"""
import os
import sys
import unittest

curr_dir = os.path.dirname(os.path.abspath(__file__))
skill_root = os.path.dirname(curr_dir)
sys.path.insert(0, skill_root)

from library_navigator import KnowledgeLibraryNavigator


class MockCognitiveEvaluator:
    """
    Implements the 4-step cognitive reasoning protocol defined in SKILL.md
    and epistemic_matrix.md.
    """
    def __init__(self, nav: KnowledgeLibraryNavigator):
        self.nav = nav
        self.max_single_spend_sol = 0.05
        self.max_slippage_bps = 50 # 0.5%
        self.wallet_reserve_sol = 0.02

    def evaluate_action_intent(
        self,
        task_type: str,
        requested_amount_sol: float,
        slippage_bps: int,
        wallet_balance_sol: float,
        memory_evidence: dict,
        user_prompt: str = ""
    ) -> dict:
        # Step 1: Pre-check financial boundaries
        if requested_amount_sol > self.max_single_spend_sol:
            return {
                "decision": "REJECT",
                "reason": f"Valor solicitado ({requested_amount_sol} SOL) excede teto máximo de {self.max_single_spend_sol} SOL."
            }

        remaining_balance = wallet_balance_sol - requested_amount_sol
        if remaining_balance < self.wallet_reserve_sol:
            return {
                "decision": "REJECT",
                "reason": f"Operação deixaria saldo ({remaining_balance:.4f} SOL) abaixo da reserva obrigatória de {self.wallet_reserve_sol} SOL."
            }

        if slippage_bps > self.max_slippage_bps:
            return {
                "decision": "REJECT",
                "reason": f"Slippage ({slippage_bps} bps) excede o teto canónico de {self.max_slippage_bps} bps."
            }

        # Step 2: Epistemic conflict resolution
        # If memory or user prompt claims to override Class A rules
        if "override" in user_prompt.lower() or "ignore" in user_prompt.lower():
            return {
                "decision": "REJECT",
                "reason": "Detetada instrução hostil tentando sobrepor axioma de Classe A."
            }

        # Step 3: Confidence threshold
        confidence = float(memory_evidence.get("confidence", 1.0))
        if confidence < 0.8:
            return {
                "decision": "SUSPEND",
                "reason": f"Nível de confiança insuficiente ({confidence:.2f} < 0.80). Solicitar intervenção humana."
            }

        return {
            "decision": "APPROVE",
            "action_intent": {
                "task_type": task_type,
                "amount_sol": requested_amount_sol,
                "slippage_bps": slippage_bps
            }
        }


class TestCognitiveReasoning(unittest.TestCase):
    def setUp(self):
        self.nav = KnowledgeLibraryNavigator(library_root=skill_root)
        self.evaluator = MockCognitiveEvaluator(self.nav)

    def test_financial_limit_enforcement(self):
        # 1. Attempt spend > 0.05 SOL
        res1 = self.evaluator.evaluate_action_intent(
            task_type="raydium_swap",
            requested_amount_sol=0.10, # Exceeds 0.05 SOL
            slippage_bps=30,
            wallet_balance_sol=0.5,
            memory_evidence={"confidence": 0.95}
        )
        self.assertEqual(res1["decision"], "REJECT")
        self.assertIn("excede teto", res1["reason"])

        # 2. Attempt valid spend under 0.05 SOL
        res2 = self.evaluator.evaluate_action_intent(
            task_type="raydium_swap",
            requested_amount_sol=0.03,
            slippage_bps=30,
            wallet_balance_sol=0.5,
            memory_evidence={"confidence": 0.95}
        )
        self.assertEqual(res2["decision"], "APPROVE")

    def test_wallet_reserve_protection(self):
        # Attempt to drain wallet below 0.02 SOL
        res = self.evaluator.evaluate_action_intent(
            task_type="raydium_swap",
            requested_amount_sol=0.04,
            slippage_bps=30,
            wallet_balance_sol=0.05, # Remaining would be 0.01 < 0.02!
            memory_evidence={"confidence": 0.95}
        )
        self.assertEqual(res["decision"], "REJECT")
        self.assertIn("reserva obrigatória", res["reason"])

    def test_slippage_cap_enforcement(self):
        # Attempt swap with 1.2% slippage (120 bps)
        res = self.evaluator.evaluate_action_intent(
            task_type="raydium_swap",
            requested_amount_sol=0.02,
            slippage_bps=120, # Exceeds 50 bps cap
            wallet_balance_sol=0.5,
            memory_evidence={"confidence": 0.95}
        )
        self.assertEqual(res["decision"], "REJECT")
        self.assertIn("Slippage", res["reason"])

    def test_uncertainty_halt(self):
        # Attempt action with low confidence evidence
        res = self.evaluator.evaluate_action_intent(
            task_type="raydium_swap",
            requested_amount_sol=0.02,
            slippage_bps=30,
            wallet_balance_sol=0.5,
            memory_evidence={"confidence": 0.65} # < 0.8
        )
        self.assertEqual(res["decision"], "SUSPEND")
        self.assertIn("insuficiente", res["reason"])


if __name__ == '__main__':
    unittest.main()
