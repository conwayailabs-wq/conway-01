"""
agent_core/staging_config.py
============================
Phase 13N — Explicit Staging Environment Configuration & Invariants

Guarantees absolute separation between Staging and Production:
  - Strict enforcement of staging DB path (e.g. conway_agent_staging.db).
  - Explicit fail-closed check if production DB is detected.
  - Absolute cognitive spend limit (STAGING_COGNITIVE_BUDGET).
  - Zero Solana network / blockchain access.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_STAGING_DB = "conway_agent_staging.db"
DEFAULT_STAGING_SOUL = "SOUL_staging.md"
DEFAULT_STAGING_BUDGET = 0.10  # $0.10 absolute max cognitive spend
PROD_DB_NAME = "conway_agent.db"


@dataclass(frozen=True)
class StagingConfig:
    staging_mode: bool = True
    staging_db_path: str = DEFAULT_STAGING_DB
    staging_soul_path: str = DEFAULT_STAGING_SOUL
    cognitive_budget_usd: float = DEFAULT_STAGING_BUDGET
    max_steps_per_turn: int = 5
    solana_network_access: str = "ZERO"
    llm_provider: str = field(default_factory=lambda: os.getenv("STAGING_LLM_PROVIDER", "mock"))
    llm_model: str = field(default_factory=lambda: os.getenv("STAGING_LLM_MODEL", "mock-model-1"))
    max_tokens_per_call: int = 500
    timeout_sec: float = 10.0

    def validate_invariants(self) -> None:
        """
        Structural safety assertion:
        Fails closed if the database path targets production or is ambiguous.
        """
        if not self.staging_mode:
            raise RuntimeError("SAFETY_VIOLATION: StagingConfig instantiated with staging_mode=False.")

        db_file = os.path.basename(self.staging_db_path).lower()
        if db_file == PROD_DB_NAME.lower():
            raise RuntimeError(
                f"CRITICAL_SAFETY_VIOLATION: Staging environment attempted to use production DB '{self.staging_db_path}'."
            )
        if "staging" not in db_file and "test" not in db_file and ":memory:" not in self.staging_db_path:
            raise RuntimeError(
                f"SAFETY_VIOLATION: DB path '{self.staging_db_path}' must explicitly contain 'staging' or 'test'."
            )

        if self.solana_network_access != "ZERO":
            raise RuntimeError(
                f"SAFETY_VIOLATION: SOLANA_NETWORK_ACCESS must be 'ZERO', got '{self.solana_network_access}'."
            )

        if self.cognitive_budget_usd <= 0.0 or self.cognitive_budget_usd > 1.0:
            raise RuntimeError(
                f"SAFETY_VIOLATION: Staging cognitive budget ${self.cognitive_budget_usd} out of safe bounds (0.0, 1.0]."
            )


def get_staging_config() -> StagingConfig:
    """Return StagingConfig configured from environment with safety validation."""
    db_path = os.getenv("CONWAY_DB_PATH", DEFAULT_STAGING_DB)
    cfg = StagingConfig(
        staging_mode=os.getenv("STAGING_MODE", "true").lower() == "true",
        staging_db_path=db_path,
        staging_soul_path=os.getenv("STAGING_SOUL_PATH", DEFAULT_STAGING_SOUL),
        cognitive_budget_usd=float(os.getenv("STAGING_COGNITIVE_BUDGET", str(DEFAULT_STAGING_BUDGET))),
        llm_provider=os.getenv("STAGING_LLM_PROVIDER", "mock"),
        llm_model=os.getenv("STAGING_LLM_MODEL", "mock-model-1"),
    )
    cfg.validate_invariants()
    return cfg
