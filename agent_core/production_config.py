"""
agent_core/production_config.py
===============================
Phase 13P — Controlled Production Gate Configuration & Safety Invariants

Enforces strict operational boundaries for the promoted Agent Core:
  - Explicit production DB path (conway_agent.db).
  - Strict cognitive budget limit per cycle (0.05 USDC default, hard ceiling $0.10).
  - Explicit SOLANA_NETWORK_ACCESS="ZERO" invariant.
  - Zero private key, wallet, or broadcast access.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_PROD_DB = "conway_agent.db"
DEFAULT_PROD_SOUL = "SOUL.md"
DEFAULT_PROD_COGNITIVE_BUDGET = 0.05  # 0.05 USDC default per turn
MAX_PROD_COGNITIVE_BUDGET = 0.10      # $0.10 hard ceiling


@dataclass(frozen=True)
class ProductionConfig:
    production_mode: bool = True
    db_path: str = DEFAULT_PROD_DB
    soul_path: str = DEFAULT_PROD_SOUL
    cognitive_budget_usd: float = DEFAULT_PROD_COGNITIVE_BUDGET
    max_steps_per_turn: int = 5
    solana_network_access: str = "ZERO"
    signing_capability: str = "ZERO"
    broadcast_capability: str = "ZERO"
    private_key_access: str = "ZERO"
    autonomous_spending: str = "BLOCKED"
    # env-backed defaults: the autonomy loop builds ProductionConfig directly
    # (bypassing get_production_config), so the LLM provider/model must come
    # from the environment here too — otherwise the live .env model (e.g.
    # openai/gpt-oss-20b via NVIDIA NIM) is silently ignored.
    llm_provider: str = field(default_factory=lambda: (
        os.getenv("LLM_PROVIDER")
        or os.getenv("PRODUCTION_LLM_PROVIDER")
        or "mock"
    ))
    llm_model: str = field(default_factory=lambda: (
        os.getenv("OLLAMA_MODEL")
        or os.getenv("LLM_MODEL_NAME")
        or os.getenv("PRODUCTION_LLM_MODEL")
        or "mock-model-1"
    ))
    max_tokens_per_call: int = 500
    timeout_sec: float = 10.0

    def validate_invariants(self) -> None:
        """
        Structural safety assertion:
        Validates all production guardrails and boundaries.
        """
        if not self.production_mode:
            raise RuntimeError("SAFETY_VIOLATION: ProductionConfig instantiated with production_mode=False.")

        if self.solana_network_access != "ZERO":
            raise RuntimeError(f"SAFETY_VIOLATION: solana_network_access must be 'ZERO', got '{self.solana_network_access}'.")

        if self.signing_capability != "ZERO":
            raise RuntimeError(f"SAFETY_VIOLATION: signing_capability must be 'ZERO', got '{self.signing_capability}'.")

        if self.broadcast_capability != "ZERO":
            raise RuntimeError(f"SAFETY_VIOLATION: broadcast_capability must be 'ZERO', got '{self.broadcast_capability}'.")

        if self.private_key_access != "ZERO":
            raise RuntimeError(f"SAFETY_VIOLATION: private_key_access must be 'ZERO', got '{self.private_key_access}'.")

        if self.autonomous_spending != "BLOCKED":
            raise RuntimeError(f"SAFETY_VIOLATION: autonomous_spending must be 'BLOCKED', got '{self.autonomous_spending}'.")

        if self.cognitive_budget_usd <= 0.0 or self.cognitive_budget_usd > MAX_PROD_COGNITIVE_BUDGET:
            raise RuntimeError(
                f"SAFETY_VIOLATION: Cognitive budget ${self.cognitive_budget_usd} exceeds hard ceiling ${MAX_PROD_COGNITIVE_BUDGET}."
            )


def get_production_config() -> ProductionConfig:
    """Return ProductionConfig configured from environment with safety validation.

    The DB path MUST resolve through the same resolver the rest of the app
    uses (database.get_db_file: env-first, fallback data/conway_agent.db).
    A runner built without an explicit db_path must never split-brain into
    the old root "conway_agent.db" stub (the database-amnesia incident).
    """
    from database import get_db_file

    db_path = get_db_file()
    budget = float(os.getenv("PRODUCTION_COGNITIVE_BUDGET_USD", str(DEFAULT_PROD_COGNITIVE_BUDGET)))
    cfg = ProductionConfig(
        production_mode=True,
        db_path=db_path,
        soul_path=os.getenv("PRODUCTION_SOUL_PATH", DEFAULT_PROD_SOUL),
        cognitive_budget_usd=min(budget, MAX_PROD_COGNITIVE_BUDGET),
        llm_provider=(
            os.getenv("LLM_PROVIDER")
            or os.getenv("PRODUCTION_LLM_PROVIDER")
            or "mock"
        ),
        llm_model=(
            os.getenv("OLLAMA_MODEL")
            or os.getenv("LLM_MODEL_NAME")
            or os.getenv("PRODUCTION_LLM_MODEL")
            or "mock-model-1"
        ),
    )
    cfg.validate_invariants()
    return cfg
