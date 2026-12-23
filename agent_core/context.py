"""
agent_core/context.py
=====================
Phase 13D/13E — Structured context objects for the Agent Core.

Phase 13E adds:
  - StepObservation  : rich per-step capture (result, duration, cost, econ state)
  - ReflectionResult : structured turn reflection (success rate, learnings, next action)
  - FullTurnReport   : final output of run_full_turn() containing all phases

No blockchain deps. No private keys. No wallet refs.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional
from agent_core.injection_defense import ContentOrigin


# ---------------------------------------------------------------------------
# Survival Tier (maps to economic_core.runway.FinancialHealthState)
# ---------------------------------------------------------------------------

class SurvivalTier(str, Enum):
    NORMAL      = "NORMAL"       # runway > 30 days
    LOW_COMPUTE = "LOW_COMPUTE"  # runway 8–30 days  → reduce model complexity
    CRITICAL    = "CRITICAL"     # runway 0–7 days  → minimal cognition only
    DEAD        = "DEAD"         # runway = 0       → stop immediately
    UNKNOWN     = "UNKNOWN"      # on-chain RPC unavailable / unverified (fail-closed)


# ---------------------------------------------------------------------------
# Agent context fed into every turn
# ---------------------------------------------------------------------------

@dataclass
class EconomicSnapshot:
    usdc_balance: float = 0.0
    total_spent: float = 0.0
    total_revenue: float = 0.0
    runway_days: float = 0.0
    survival_tier: SurvivalTier = SurvivalTier.NORMAL
    cognitive_budget_usd: float = 0.01   # max spend per turn

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["survival_tier"] = self.survival_tier.value
        return d


@dataclass
class AgentIdentity:
    agent_id: str = "conway-01"
    name: str = "Conway Solana"
    # explicitly NO private_key, NO signer, NO wallet_secret

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TaskContext:
    task_id: str = ""
    description: str = ""
    priority: int = 0
    payload: Dict[str, Any] = field(default_factory=dict)
    origin: ContentOrigin = ContentOrigin.EXTERNAL_CONTENT
    authenticated_author: Optional[str] = None
    is_authenticated: bool = False

    def __post_init__(self):
        if isinstance(self.origin, str):
            from agent_core.injection_defense import InjectionDefense
            self.origin = InjectionDefense().classify_origin(self.origin)
        elif not isinstance(self.origin, ContentOrigin):
            self.origin = ContentOrigin.EXTERNAL_CONTENT

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["origin"] = self.origin.value if hasattr(self.origin, "value") else str(self.origin)
        return d


@dataclass
class MemoryEntry:
    role: str          # "observation" | "action" | "result"
    content: str
    timestamp: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AgentContext:
    """Full context passed to AgentCore.run_turn()."""
    identity: AgentIdentity = field(default_factory=AgentIdentity)
    economy: EconomicSnapshot = field(default_factory=EconomicSnapshot)
    task: TaskContext = field(default_factory=TaskContext)
    memory: List[MemoryEntry] = field(default_factory=list)
    soul: str = ""
    max_steps: int = 5
    effective_provenance: Optional[ContentOrigin] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "identity": self.identity.to_dict(),
            "economy": self.economy.to_dict(),
            "task": self.task.to_dict(),
            "memory": [m.to_dict() for m in self.memory],
            "max_steps": self.max_steps,
            "effective_provenance": (
                self.effective_provenance.value
                if self.effective_provenance and hasattr(self.effective_provenance, "value")
                else None
            ),
        }


def get_effective_provenance(ctx: AgentContext) -> ContentOrigin:
    """Derive authenticated content provenance from application context, never from unverified text."""
    if ctx.effective_provenance is not None:
        return ctx.effective_provenance
    task = getattr(ctx, "task", None)
    if task and getattr(task, "is_authenticated", False):
        author = str(getattr(task, "authenticated_author", "") or "").strip().lower()
        if author in ("system", "operator", "admin", "agent"):
            return getattr(task, "origin", ContentOrigin.USER_INPUT)
    return ContentOrigin.EXTERNAL_CONTENT


# ---------------------------------------------------------------------------
# Structured decision produced by THINK
# ---------------------------------------------------------------------------

@dataclass
class AgentDecision:
    action: str                    # tool name from ALLOWED_TOOLS whitelist
    arguments: Dict[str, Any] = field(default_factory=dict)
    reason: str = ""
    estimated_cost_usd: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Result of one ACT step
# ---------------------------------------------------------------------------

class StepStatus(str, Enum):
    SUCCESS        = "SUCCESS"
    TOOL_ERROR     = "TOOL_ERROR"
    TOOL_BLOCKED   = "TOOL_BLOCKED"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    CIRCUIT_BREAK  = "CIRCUIT_BREAK"


def _coerce_step_status(value: Any) -> StepStatus:
    """Coerce any status-like value into the StepStatus enum.

    Downstream code reads ``status.value`` directly; a plain string would
    raise AttributeError. Fail-closed: unparseable values become TOOL_ERROR
    so status access never crashes the turn.
    """
    if isinstance(value, StepStatus):
        return value
    try:
        return StepStatus(str(value).strip().upper())
    except (ValueError, TypeError):
        return StepStatus.TOOL_ERROR


@dataclass
class StepResult:
    step: int
    action: str
    status: StepStatus
    output: Any = None
    error: Optional[str] = None
    cost_usd: float = 0.0

    def __post_init__(self):
        self.status = _coerce_step_status(self.status)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["status"] = (
            self.status.value if isinstance(self.status, StepStatus) else str(self.status)
        )
        return d


# ---------------------------------------------------------------------------
# Final turn result returned by run_turn()
# ---------------------------------------------------------------------------

@dataclass
class TurnResult:
    task_id: str
    agent_id: str
    steps_executed: int
    steps: List[StepResult] = field(default_factory=list)
    total_cost_usd: float = 0.0
    terminated_early: bool = False
    termination_reason: str = ""
    observations: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["steps"] = [s.to_dict() for s in self.steps]
        return d


# ---------------------------------------------------------------------------
# Phase 13E: Rich per-step observation (captures full OBSERVE output)
# ---------------------------------------------------------------------------

@dataclass
class StepObservation:
    """Rich, structured output of one OBSERVE phase after an ACT."""
    step: int
    action: str
    status: StepStatus
    output: Any                        # raw tool output
    error: Optional[str]
    duration_ms: float                 # wall clock time of the ACT call
    cost_usd: float                    # cognitive cost charged for this step
    budget_remaining_usd: float        # budget left after this step
    economic_snapshot: Dict[str, Any]  # agent econ state at observation time
    observed_at: float                 # unix timestamp

    def __post_init__(self):
        self.status = _coerce_step_status(self.status)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["status"] = (
            self.status.value if isinstance(self.status, StepStatus) else str(self.status)
        )
        return d


# ---------------------------------------------------------------------------
# Phase 13E: Structured reflection of an entire turn
# ---------------------------------------------------------------------------

class TurnFinalStatus(str, Enum):
    SUCCESS          = "SUCCESS"           # all steps completed without error
    PARTIAL_SUCCESS  = "PARTIAL_SUCCESS"   # some steps errored but turn continued
    FAILED           = "FAILED"            # critical failure; no useful output
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"  # ran out of cognitive budget
    CIRCUIT_BROKEN   = "CIRCUIT_BROKEN"    # step timeout / DEAD tier / forced stop
    IDLE             = "IDLE"              # only successful noops; no useful work


@dataclass
class ReflectionResult:
    """Structured reflection produced at the end of a full turn."""
    turn_id: str
    task_id: str
    steps_executed: int
    steps_succeeded: int
    steps_failed: int
    total_cost_usd: float
    budget_consumed_pct: float         # 0.0–1.0 fraction of initial budget used
    key_observations: List[str]        # top-N notable observations from the turn
    learnings: List[str]               # extracted actionable learnings
    suggested_next_action: str         # recommended action for the next turn
    final_status: TurnFinalStatus
    terminated_early: bool
    termination_reason: str
    wall_time_ms: float

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["final_status"] = self.final_status.value
        return d


# ---------------------------------------------------------------------------
# Phase 13E: Full turn report — the complete structured output
# ---------------------------------------------------------------------------

@dataclass
class FullTurnReport:
    """
    Complete output of run_full_turn().

    Contains every phase: initial observation, all step observations,
    structured reflection, and the final status.
    """
    task_id: str
    agent_id: str
    turn_id: str
    initial_observation: Dict[str, Any]
    step_observations: List[StepObservation] = field(default_factory=list)
    actions_taken: List[str]              = field(default_factory=list)
    raw_steps: List[StepResult]           = field(default_factory=list)
    reflection: Optional[ReflectionResult] = None
    cognitive_cost_usd: float             = 0.0
    final_status: TurnFinalStatus         = TurnFinalStatus.SUCCESS
    terminated_early: bool                = False
    termination_reason: str               = ""
    wall_time_ms: float                   = 0.0

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["final_status"] = self.final_status.value
        d["step_observations"] = [o.to_dict() for o in self.step_observations]
        d["raw_steps"] = [s.to_dict() for s in self.raw_steps]
        if self.reflection:
            d["reflection"] = self.reflection.to_dict()
        return d
