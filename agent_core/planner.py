"""
agent_core/planner.py
=====================
Phase 27 — Structured Planner.

Transforms the InferenceRouter decision (intention) into a validated,
structured Plan of ActionProposals. Produces a plan, validates its schema,
rejects invalid plans, caps the number of actions and blocks trivial loops.

CONTRACT:
  - The Planner NEVER executes tools. It only builds/validates plans.
  - Deterministic and testable when used with MockDecider.
  - Fail-closed: build/validation errors raise PlannerError which the caller
    (AgentCore loop) degrades into an empty plan / blocked step.
"""
from __future__ import annotations

import logging
import math
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from agent_core.context import AgentContext, AgentDecision
from policy.action_policy import ActionPolicyEngine

_log = logging.getLogger(__name__)

MAX_ACTIONS_PER_PLAN = 3
MAX_CONSECUTIVE_REPEATS = 2
MIN_ACTION_ID_CHARS = 4


class PlannerError(Exception):
    """Raised when a plan cannot be built or fails validation."""


@dataclass
class ActionProposal:
    """A single, validated, executable step proposal (never executed here)."""

    tool: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    action_id: str = ""
    expected_outcome: str = ""
    risk_level: str = ""
    origin: str = "planner"
    financial_effect: Optional[bool] = None
    network_effect: Optional[bool] = None
    confidence: float = 0.0
    _validated: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Plan:
    """Structured multi-step plan produced by the Planner."""

    goal: str
    reasoning_summary: str
    actions: List[ActionProposal] = field(default_factory=list)
    confidence: float = 0.0
    plan_id: str = ""
    task_type: str = "generic"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "goal": self.goal,
            "reasoning_summary": self.reasoning_summary,
            "confidence": self.confidence,
            "task_type": self.task_type,
            "actions": [a.to_dict() for a in self.actions],
        }


def _is_empty_decision(decision: Optional[AgentDecision]) -> bool:
    if decision is None:
        return True
    action = getattr(decision, "action", None)
    return not action or str(action).strip().lower() in ("", "noop", "none", "wait")


def _safe_confidence(value: Any, default: float = 0.5) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return max(0.0, min(num, 1.0))


class Planner:
    """Deterministic plan builder. Never executes tools."""

    def __init__(
        self,
        max_actions: int = MAX_ACTIONS_PER_PLAN,
        policy: Optional[ActionPolicyEngine] = None,
    ) -> None:
        if isinstance(max_actions, bool) or not isinstance(max_actions, int):
            raise PlannerError(f"max_actions must be an integer within [1, {MAX_ACTIONS_PER_PLAN}]")
        if max_actions < 1 or max_actions > MAX_ACTIONS_PER_PLAN:
            raise PlannerError(f"max_actions must be within [1, {MAX_ACTIONS_PER_PLAN}]")
        self.max_actions = max_actions
        self._policy = policy or ActionPolicyEngine()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def build_plan(
        self,
        context: AgentContext,
        decision: AgentDecision,
        step_index: int,
    ) -> Plan:
        """
        Transform an intention (decision) into a validated Plan.

        Raises PlannerError for malformed input, empty decisions, excessive
        actions, repeated actions or unknown/empty tool names.
        """
        tool_name = str(decision.action)
        if not tool_name or not tool_name.strip():
            raise PlannerError("Plan rejected: empty tool name in decision.")

        if _is_empty_decision(decision):
            # A wait/noop decision is a legitimate *empty* plan (turn sleeps).
            # Only reach here if tool_name is not empty (e.g. "noop" explicitly).
            task_type = self._task_type(context)
            plan = Plan(
                goal="noop: no action proposed",
                reasoning_summary="Inference did not propose any action.",
                actions=[],
                confidence=0.0,
                plan_id=f"plan_{uuid.uuid4().hex[:10]}",
                task_type=task_type,
            )
            self.validate_plan(plan)
            return plan
        if len(tool_name.strip()) < MIN_ACTION_ID_CHARS and tool_name != "noop":
            raise PlannerError(f"Plan rejected: malformed tool name '{tool_name}'.")

        # A decision with an explicit actions list (future multi-step) becomes
        # a multi-action plan; otherwise a single-action plan.
        raw_actions = getattr(decision, "plan_actions", None)
        if raw_actions:
            proposals = self._proposals_from_raw(raw_actions)
        else:
            proposals = [self._proposal_from_decision(decision, step_index)]

        plan = Plan(
            goal=str(getattr(decision, "goal", "") or tool_name),
            reasoning_summary=str(getattr(decision, "reason", "") or "no reasoning"),
            actions=proposals,
            confidence=_safe_confidence(getattr(decision, "confidence", 0.5), 0.50),
            plan_id=f"plan_{uuid.uuid4().hex[:10]}",
            task_type=self._task_type(context),
        )
        self.validate_plan(plan)
        return plan


# ------------------------------------------------------------------
    # Schema validation
    # ------------------------------------------------------------------

    def validate_plan(self, plan: Plan) -> bool:
        """Raise PlannerError on any structural violation; return True otherwise."""
        if plan is None or not isinstance(plan, Plan):
            raise PlannerError("Invalid plan object.")
        if not plan.plan_id:
            raise PlannerError("Plan missing plan_id.")
        if not plan.goal:
            raise PlannerError("Plan missing goal.")
        if not isinstance(plan.actions, list):
            raise PlannerError("Plan actions must be a list.")
        if len(plan.actions) > self.max_actions:
            raise PlannerError(
                f"Plan rejected: too many actions ({len(plan.actions)} > {self.max_actions})."
            )
        if len(plan.actions) > 1:
            # Block trivial loops: same tool+args repeated more than once.
            seen: Dict[str, int] = {}
            for action in plan.actions:
                key = repr((action.tool, action.arguments))
                seen[key] = seen.get(key, 0) + 1
                if seen[key] > MAX_CONSECUTIVE_REPEATS:
                    raise PlannerError("Plan rejected: trivial action loop detected.")
        seen_ids: set = set()
        for action in plan.actions:
            if not isinstance(action, ActionProposal):
                raise PlannerError("Plan contains a non-ActionProposal item.")
            if not action.tool or not action.tool.strip():
                raise PlannerError("Plan rejected: action with empty tool name.")
            if action.action_id and action.action_id in seen_ids:
                raise PlannerError("Plan rejected: duplicated action_id.")
            if action.action_id:
                seen_ids.add(action.action_id)
            if not isinstance(action.arguments, dict):
                raise PlannerError("Plan rejected: action arguments must be a dict.")
            action._validated = True
        return True

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _task_type(self, context: AgentContext) -> str:
        desc = (context.task.description or "") if getattr(context, "task", None) else ""
        if ":" in desc:
            return desc.split(":", 1)[1].strip() or "generic"
        return "generic"

    def _proposal_from_decision(self, decision: AgentDecision, step_index: int) -> ActionProposal:
        raw_args = decision.arguments
        if raw_args is not None and not isinstance(raw_args, dict):
            raise PlannerError("Plan rejected: decision arguments must be a dict.")
        args = dict(raw_args or {})
        classification = self._policy.classify(decision.action, args)
        action_id = f"act_{step_index}_{uuid.uuid4().hex[:6]}"
        return ActionProposal(
            tool=str(decision.action),
            arguments=args,
            action_id=action_id,
            expected_outcome=str(getattr(decision, "expected_outcome", "") or ""),
            risk_level=classification["risk_level"],
            origin="planner",
            financial_effect=classification["financial_effect"],
            network_effect=classification["network_effect"],
            confidence=_safe_confidence(getattr(decision, "confidence", 0.5), 0.50),
            _validated=False,
        )

    def _proposals_from_raw(self, raw_actions: List[Any]) -> List[ActionProposal]:
        if not isinstance(raw_actions, list):
            raise PlannerError("Plan rejected: plan_actions must be a list.")
        proposals: List[ActionProposal] = []
        for idx, raw in enumerate(raw_actions):
            if not isinstance(raw, dict):
                raise PlannerError("Plan rejected: each plan action must be a mapping.")
            tool = str(raw.get("tool", "") or "")
            if not tool.strip():
                raise PlannerError("Plan rejected: action missing tool.")
            raw_args = raw.get("arguments")
            if raw_args is not None and not isinstance(raw_args, dict):
                raise PlannerError("Plan rejected: action arguments must be a dict.")
            args = dict(raw_args or {})
            classification = self._policy.classify(tool, args)
            proposals.append(
                ActionProposal(
                    tool=tool,
                    arguments=args,
                    action_id=str(raw.get("action_id", "") or f"act_{idx}_{uuid.uuid4().hex[:6]}"),
                    expected_outcome=str(raw.get("expected_outcome", "") or ""),
                    risk_level=str(raw.get("risk_level", "") or classification["risk_level"]),
                    origin="planner",
                    financial_effect=classification["financial_effect"],
                    network_effect=classification["network_effect"],
                    confidence=_safe_confidence(raw.get("confidence", 0.5), 0.50),
                    _validated=False,
                )
            )
        return proposals