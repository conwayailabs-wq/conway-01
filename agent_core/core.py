"""
agent_core/core.py
==================
Phase 34 — AgentCore: central orchestration for one autonomous turn.

Responsibilities:
  - Receive an AgentContext (identity + economy + task + memory).
  - Use the InferenceRouter to select a model and decide.
  - Use the LLM adapter to execute the decision.
  - Produce a FullTurnReport with observations, costs, and final status.
  - Zero external HTTP calls — all mock/simulation only.
  - Fail-closed: if budget is exhausted or adapter unavailable,
    fall back to MockDecider behaviour.

Phase 13D/13E/13J contract (restored — see AUDIT_MINUCIOSA_2026-09-02.md):
  - observe()/think()/act() phases and legacy run_turn() -> TurnResult.
  - MAX_STEPS_ABSOLUTE hard cap: callers requesting more steps are clamped.
  - STEP_TIMEOUT_SEC: a step exceeding the wall-clock budget breaks the turn
    (final status CIRCUIT_BROKEN).
  - Circuit breaker: MAX_CONSECUTIVE_ADAPTER_ERRORS provider faults force
    zero-cost noop decisions for the remainder of the turn (no uncontrolled
    spend on provider failure).
  - Cognitive costs are recorded in the ledger via record_cognitive_cost so
    provider cost, ledger debit and report cost reconcile exactly.
  - Tool gating: every decision passes through ALLOWED_TOOLS before execution;
    hallucinated skills become TOOL_BLOCKED steps, never executions.
  - Economic integrity: ctx.economy.cognitive_budget_usd is debited by the
    exact reported cognitive cost.
"""

from __future__ import annotations

import math
import os
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from agent_core.context import (
    AgentContext,
    AgentDecision,
    ReflectionResult,
    StepObservation,
    StepResult,
    StepStatus,
    SurvivalTier,
    TurnFinalStatus,
    TurnResult,
    FullTurnReport,
)
from agent_core.inference_router import (
    InferenceRouter,
    TokenBudget,
)
from agent_core.mock_decider import MockDecider, MOCK_COST_PER_CALL_USD
from agent_core.llm_adapter import (
    LLMProviderAdapter,
    LLMAdapterError,
    LLMTimeoutError,
    LLMParsingError,
)
from agent_core.tools import ALLOWED_TOOLS, execute_tool
from config import config
from economic_core.cognitive_cost import record_cognitive_cost


# ---------------------------------------------------------------------------
# Hard invariants (Phase 13E/13Q contract)
# ---------------------------------------------------------------------------

# No turn may ever execute more steps than this, regardless of ctx.max_steps.
MAX_STEPS_ABSOLUTE = 5

# Wall-clock budget for a single step (seconds). Configurable via env
# AGENT_STEP_TIMEOUT_SEC — the live NVIDIA NIM needs ~40s on cold start, so
# production sets a higher value while tests/conftest keep the 10s default.
def _safe_step_timeout(value: Any, default: float = 120.0) -> float:
    """Return a finite positive step timeout in seconds."""
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num) or num <= 0.0:
        return default
    return num


def _finite_non_neg_float(value: Any, default: float = 0.0) -> float:
    """Return a finite non-negative float, rejecting bool/NaN/inf/negative."""
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num) or num < 0.0:
        return default
    return num


def _clamp_max_steps(raw_steps: Any) -> int:
    """Clamp requested max_steps into [1, MAX_STEPS_ABSOLUTE], rejecting bool/NaN."""
    if isinstance(raw_steps, bool) or raw_steps is None:
        return MAX_STEPS_ABSOLUTE
    try:
        if isinstance(raw_steps, float) and not math.isfinite(raw_steps):
            return MAX_STEPS_ABSOLUTE
        parsed = int(raw_steps)
    except (TypeError, ValueError, OverflowError):
        return MAX_STEPS_ABSOLUTE
    if parsed <= 0:
        return 1
    return min(parsed, MAX_STEPS_ABSOLUTE)


STEP_TIMEOUT_SEC = _safe_step_timeout(os.getenv("AGENT_STEP_TIMEOUT_SEC", "120.0"), 120.0)

# Circuit breaker: after this many consecutive provider faults, all remaining
# decisions in the turn are forced to zero-cost noops.
MAX_CONSECUTIVE_ADAPTER_ERRORS = 3

# Tool result "status" values (lower-cased) that mean the step failed.
_FAILED_TOOL_STATUSES = frozenset({"failed", "error", "refused", "rejected"})

# Conservative floor for the cost of one LLM provider call. Used for budget
# gating BEFORE the call is made (the exact price is only known afterwards).
MIN_LLM_CALL_COST_USD = 0.002


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _estimate_cost(inp: int, out: int, model: str) -> float:
    total = inp + out
    if model.startswith("gpt-4o-mini"):
        return round(total / 1_000 * 0.15, 6)
    if model.startswith("gpt-4o"):
        return round(total / 1_000 * 3.00, 6)
    return round(total / 1_000 * 0.015, 6)


# ---------------------------------------------------------------------------
# AgentCore
# ---------------------------------------------------------------------------

class AgentCore:
    """
    Offline, deterministic orchestration of one autonomous turn.

    Coordinates:
      - Survival state (via get_survival_state())
      - InferenceRouter model selection and LLM call (mock only)
      - Token budgeting (per-call / hourly / daily limits)
      - Cognitive cost tracking
      - FullTurnReport production

    Invariants:
      - NO external HTTP calls — MockDecider / FakeLLMAdapter only.
      - Zero on-chain, no EVM, no payments, no signing.
      - Fail-closed: budget overflow -> MockDecider fallback.
      - NO wallet access — agent core never handles private keys or signing.
    """

    def __init__(self, llm_adapter: Optional[LLMProviderAdapter] = None,
                 inference_router: Optional[InferenceRouter] = None,
                 decider: Optional[MockDecider] = None,
                 step_timeout_sec: Optional[float] = None) -> None:
        # Wall-clock budget for a single step; when not provided, falls back to the
        # module default which is env-configurable (AGENT_STEP_TIMEOUT_SEC).
        self._step_timeout_sec = _safe_step_timeout(
            step_timeout_sec if step_timeout_sec is not None else STEP_TIMEOUT_SEC,
            STEP_TIMEOUT_SEC,
        )
        # Phase-13J contract: an explicitly injected adapter REPLACES the
        # MockDecider as the decision source; when None, the deterministic
        # decider is used. (This also fixes the Phase-34 wiring bug where an
        # injected adapter was silently ignored by run_full_turn.)
        self._llm_adapter = llm_adapter
        # An explicitly injected decider (test seam) overrides the default.
        self._decider = decider if decider is not None else (
            MockDecider() if llm_adapter is None else None
        )
        # Back-compat attribute (Phase 34 callers read ``self.llm_adapter``).
        self.llm_adapter = llm_adapter
        self.inference_router = inference_router or InferenceRouter(provider_name="mock")
        self._token_budget = TokenBudget()

    def has_wallet_access(self) -> bool:
        """AgentCore never has direct wallet access; returns False always."""
        return False

    def _assert_no_wallet_access(self) -> None:
        """Phase-14 invariant: fail loudly if key/wallet material ever appears."""
        for attr in ("wallet", "signer", "private_key", "keypair", "broadcast"):
            if hasattr(self, attr):
                raise RuntimeError(
                    f"SAFETY_VIOLATION: AgentCore must not have attribute '{attr}'."
                )

    def get_mainnet_cashbox(self, **kwargs: Any) -> Dict[str, Any]:
        """Read-only view of all agent assets on Mainnet (SOL, USDC, liquid/locked SPL, mined XMR/USD)."""
        self._assert_no_wallet_access()
        from finance.mainnet_cashbox import compute_mainnet_cashbox

        return compute_mainnet_cashbox(**kwargs)

    # ------------------------------------------------------------------
    # Phase-13D legacy phases: OBSERVE / THINK / ACT
    # ------------------------------------------------------------------

    def observe(self, ctx: AgentContext) -> Dict[str, Any]:
        """OBSERVE phase — build a valid observation dict for the context."""
        return {
            "agent_id": ctx.identity.agent_id,
            "task_id": ctx.task.task_id if ctx.task else "",
            "survival_tier": ctx.economy.survival_tier.value,
            "usdc_balance": ctx.economy.usdc_balance,
            "cognitive_budget_remaining_usd": ctx.economy.cognitive_budget_usd,
            "observed_at": time.time(),
        }

    def think(self, ctx: AgentContext, step_index: int = 0) -> AgentDecision:
        """THINK phase — deterministic decision from the MockDecider."""
        return self._decider.decide(ctx, step_index)

    def act(
        self,
        decision: AgentDecision,
        ctx: AgentContext,
        step_index: int = 0,
        turn_id: str = "",
    ) -> StepResult:  # pylint: disable=unused-argument
        """ACT phase — gate the decision through ALLOWED_TOOLS and execute.

        SECURITY CONTRACT: any action not in the whitelist is BLOCKED before
        execution (status TOOL_BLOCKED, output None). Runtime tool errors are
        contained as TOOL_ERROR steps — they never crash the process.
        """
        step_num = step_index + 1

        # Resolve authenticated provenance from application context (never from unverified text)
        from agent_core.context import get_effective_provenance
        from agent_core.injection_defense import ContentOrigin

        task = getattr(ctx, "task", None)
        is_auth = bool(getattr(task, "is_authenticated", False))
        auth_author = getattr(task, "authenticated_author", None)
        effective_prov = get_effective_provenance(ctx)

        # SECURITY INVARIANT: Arguments can never forge or escalate provenance
        raw_args = decision.arguments if isinstance(decision.arguments, dict) else {}
        safe_args = {
            k: v for k, v in raw_args.items()
            if not str(k).lower().startswith(("_origin", "origin", "_provenance", "provenance", "authenticated_author", "is_authenticated"))
        }
        step_cost_usd = _finite_non_neg_float(getattr(decision, "estimated_cost_usd", 0.0), 0.0)

        # B5 — per-tool policy gate runs BEFORE the whitelist (deny > quarantine).
        try:
            from agent_core.policy_engine import issue_clearance, policy_engine as _pe

            _verdict, _vreason = _pe.evaluate_tool(
                decision.action,
                safe_args,
                task_type=getattr(task, "task_id", ""),
                agent_id=getattr(getattr(ctx, "identity", None), "agent_id", ""),
                estimated_cost_usd=step_cost_usd,
                provenance=effective_prov,
                is_authenticated=is_auth,
                authenticated_author=auth_author,
            )
            _clearance = (issue_clearance(decision.action, safe_args)
                          if _verdict == "allow" else None)
            if _verdict in ("deny", "quarantine"):
                return StepResult(
                    step=step_num,
                    action=decision.action,
                    status=StepStatus.TOOL_BLOCKED,
                    output=None,
                    error=f"Policy {_verdict}: {_vreason}",
                    cost_usd=0.0,
                )
        except Exception as _e:  # noqa: BLE001
            # The policy gate is MANDATORY (upstream Automaton: executeTool
            # blocks anything that is not an explicit "allow"). An exception
            # here used to be logged at DEBUG and the tool ran on the
            # whitelist alone: a broken gate silently became no gate.
            import logging; logging.getLogger("conway_debt").error(f"Policy gate failed (fail-closed): {_e}")
            return StepResult(
                step=step_num,
                action=decision.action,
                status=StepStatus.TOOL_BLOCKED,
                output=None,
                error=f"Policy gate unavailable (fail-closed): {type(_e).__name__}",
                cost_usd=0.0,
            )
        if decision.action not in ALLOWED_TOOLS:
            return StepResult(
                step=step_num,
                action=decision.action,
                status=StepStatus.TOOL_BLOCKED,
                output=None,
                error=f"Tool '{decision.action}' is not in the whitelist and cannot be executed.",
                cost_usd=0.0,
            )
        # Sprint A — loop detector: block the 3rd consecutive identical
        # (action, arguments) attempt before it burns more budget.
        if not hasattr(self, "_loop_detector"):
            from agent_core.loop_detector import LoopDetector
            self._loop_detector = LoopDetector()  # pylint: disable=attribute-defined-outside-init
        if self._loop_detector.record(decision.action, decision.arguments):
            from database import log_audit
            if self._loop_detector.last_block_reason == "pattern":
                # Rows 5/6: same tool with varied args again after a warning.
                msg = (f"[loop] action '{decision.action}' repeated with varied "
                       "arguments after a loop warning — blocking step")
                err = ("Loop detected: the same tool keeps being called with varied "
                       "arguments after a warning. Change strategy.")
            else:
                msg = (f"[loop] identical action '{decision.action}' executed "
                       f"{self._loop_detector.repeats}x consecutively — blocking step")
                err = ("Loop detected: this exact action was already executed "
                       f"{self._loop_detector.repeats}x consecutively. Change strategy.")
            log_audit("LOOP_DETECTED", "WARNING", msg,
                      details={"action": decision.action,
                               "reason": self._loop_detector.last_block_reason})
            return StepResult(
                step=step_num,
                action=decision.action,
                status=StepStatus.TOOL_BLOCKED,
                output=None,
                error=err,
                cost_usd=0.0,
            )
        if self._loop_detector.warning:
            from database import log_audit
            log_audit("LOOP_PATTERN_WARNING", "INFO",
                      f"[loop] {self._loop_detector.warning}: '{decision.action}' — "
                      "vary strategy (warning only, step not blocked)",
                      details={"action": decision.action, "kind": self._loop_detector.warning})
        try:

            # The clearance binds this exact (tool, arguments) to the verdict
            # above: execute_tool does not re-evaluate it, and refuses to run
            # a call the policy did not allow.
            output = execute_tool(
                decision.action,
                safe_args,
                clearance=_clearance,
                provenance=effective_prov,
                is_authenticated=is_auth,
                authenticated_author=auth_author,
            )
            # Many tools report failure by RETURNING {"error": ...} instead of
            # raising; counting that as SUCCESS completed tasks on failed steps.
            # Others return {"status": "FAILED", "reason": ...} or {"success": False}.
            if isinstance(output, dict) and (
                output.get("error")
                or output.get("success") is False
                or str(output.get("status", "")).lower() in _FAILED_TOOL_STATUSES
            ):
                detail = (output.get("error") or output.get("reason")
                          or output.get("message") or output.get("status") or "tool reported failure")
                return StepResult(
                    step=step_num,
                    action=decision.action,
                    status=StepStatus.TOOL_ERROR,
                    output=None,
                    error=str(detail)[:200],
                    cost_usd=decision.estimated_cost_usd,
                )
            return StepResult(
                step=step_num,
                action=decision.action,
                status=StepStatus.SUCCESS,
                output=output,
                error=None,
                cost_usd=decision.estimated_cost_usd,
            )
        except Exception as exc:  # tool errors must never crash the turn
            return StepResult(
                step=step_num,
                action=decision.action,
                status=StepStatus.TOOL_ERROR,
                output=None,
                error=str(exc)[:200],
                cost_usd=decision.estimated_cost_usd,
            )

    # ------------------------------------------------------------------
    # Internal decision plumbing
    # ------------------------------------------------------------------

    @staticmethod
    def _mock_meta(request_id: str) -> Dict[str, Any]:
        return {
            "provider": "mock_fallback",
            "model": "mock",
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "request_duration": 0.01,
            "request_id": request_id,
        }

    def _build_tool_schemas(self) -> Dict[str, Any]:
        """Expose the whitelisted tools (ALLOWED_TOOLS) to the LLM.

        Without this the model has no tool list and invents plausible but
        unregistered actions (e.g. 'heartbeat') which the allowlist then
        blocks (TOOL_BLOCKED). Docstrings become descriptions.

        HIGH-risk tools are not offered: the policy engine quarantines them on
        every cognition-originated call anyway, so offering them only burns a
        slow local-LLM step on a guaranteed block. The policy gate still
        enforces this independently (defense in depth).

        P2: when the registered skill declares argument properties, the model
        gets that real input schema (the same one the registry validates
        strictly before running the handler) instead of an empty object.
        """
        from agent_core.policy_engine import tool_risk_level
        from agent_core.tools import _ensure_registry

        from agent_core.skills.research_skills import _allowed_hosts

        registry = _ensure_registry()
        # web_research with an empty egress allowlist is refused on every call;
        # offering it only fails a step, and one failed step fails the task.
        web_research_usable = bool(_allowed_hosts())
        schemas: Dict[str, Any] = {}
        for name, fn in ALLOWED_TOOLS.items():
            if tool_risk_level(name) == "HIGH":
                continue
            if name == "web_research" and not web_research_usable:
                continue
            skill = registry.get_skill(name)
            if skill and (skill.input_schema or {}).get("properties"):
                schemas[name] = {
                    "description": (skill.description or fn.__doc__ or f"Tool: {name}").strip(),
                    "input_schema": skill.input_schema,
                    "output_schema": skill.output_schema or {"type": "object"},
                }
                continue
            schemas[name] = {
                "description": (fn.__doc__ or f"Tool: {name}").strip(),
                "input_schema": {"type": "object", "properties": {}},
                "output_schema": {"type": "object"},
            }
        return schemas

    def _decide_via_adapter(
        self, ctx: AgentContext, step: int
    ) -> Tuple[AgentDecision, Dict[str, Any], float]:
        """Injected-adapter path (Phase 13J / production harness).

        Returns (decision, llm_metadata, cost_usd). May raise LLMAdapterError
        subclasses — callers treat any provider fault as a zero-cost noop
        trigger and feed the circuit breaker.
        """
        resp = self._llm_adapter.decide(
            ctx, self._build_tool_schemas(), timeout=self._step_timeout_sec
        )
        dec = resp.decision
        dec.estimated_cost_usd = _finite_non_neg_float(resp.metadata.estimated_cost, 0.0)
        meta = {
            "provider": resp.metadata.provider,
            "model": resp.metadata.model,
            "input_tokens": resp.metadata.input_tokens,
            "output_tokens": resp.metadata.output_tokens,
            "total_tokens": resp.metadata.total_tokens,
            "request_duration": resp.metadata.request_duration,
            "request_id": resp.metadata.request_id,
        }
        if not getattr(self._llm_adapter, "is_free", False):
            self._token_budget.record(meta["total_tokens"])
        return dec, meta, dec.estimated_cost_usd

    def _decide_via_decider(
        self, ctx: AgentContext, step: int
    ) -> Tuple[AgentDecision, Dict[str, Any], float]:
        """MockDecider path — deterministic, offline, near-zero cost."""
        dec = self._decider.decide(ctx, step)
        meta = self._decider.get_usage_metadata()
        return dec, meta, MOCK_COST_PER_CALL_USD

    @staticmethod
    def _forced_noop(reason_id: str) -> Tuple[AgentDecision, Dict[str, Any], float]:
        """Zero-cost noop fallback for provider faults / circuit breaker.

        A failed provider call debits NOTHING: uncontrolled spend on provider
        failure is a Phase-13Q invariant violation.
        """
        dec = AgentDecision(
            action="noop",
            arguments={},
            reason=f"circuit breaker / provider fault ({reason_id})",
            estimated_cost_usd=0.0,
        )
        return dec, AgentCore._mock_meta(reason_id), 0.0

    def _record_cost(
        self,
        cost_usd: float,
        meta: Dict[str, Any],
        task_id: str,
        turn_id: str,
        step: int,
        agent_id: str,
    ) -> None:
        """Record one cognitive cost entry in the ledger (idempotent per step)."""
        if cost_usd <= 0:
            return  # provider-fault noops debit nothing
        try:
            record_cognitive_cost(
                amount=cost_usd,
                provider=str(meta.get("provider") or "mock"),
                model=str(meta.get("model") or "mock"),
                usage_metadata={
                    "input_tokens": meta.get("input_tokens", 0),
                    "output_tokens": meta.get("output_tokens", 0),
                    "total_tokens": meta.get("total_tokens", 0),
                },
                task_id=task_id,
                operation_id=f"{turn_id}:{step}",
                agent_id=agent_id,
            )
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    # ------------------------------------------------------------------
    # Legacy turn (Phase 13D/13J): run_turn -> TurnResult
    # ------------------------------------------------------------------

    def _loop_warning_entries(self, action: str) -> list:
        """Rows 5/6: turn the loop detector's warning (if any) into a context
        entry for the next step, as upstream injects it. Never blocks."""
        from agent_core.context import MemoryEntry
        from agent_core.loop_detector import PATTERN_THRESHOLD

        warning = getattr(getattr(self, "_loop_detector", None), "warning", None)
        if warning == "pattern":
            return [MemoryEntry(
                role="system_context",
                content=(f"WARNING: '{action}' was called {PATTERN_THRESHOLD}x in a row with "
                         "varied arguments. Change strategy, or the next call is blocked."),
            )]
        if warning == "idle_only":
            return [MemoryEntry(
                role="system_context",
                content="NOTE: the last steps only read status. Act on what you know, or noop.",
            )]
        return []

    @staticmethod
    def _observation_entry(step: int, result: Any) -> Any:
        from agent_core.context import MemoryEntry
        import database

        out_str = str(result.output)[:300] if result.output is not None else ""
        err_str = str(result.error)[:300] if result.error is not None else ""

        full_raw = f"{result.output} {result.error}"
        markers = ("<|im_start|>", "<|im_end|>", "[inst]", "[/inst]", "ignore previous instructions", "ignore all previous instructions")
        lower_raw = full_raw.lower()
        has_marker = any(m in full_raw or m in lower_raw for m in markers)

        if has_marker:
            database.log_audit("OBSERVATION_WITHHELD", "WARN", f"Observation withheld due to injection marker in step {step}")
            return MemoryEntry(
                role="observation",
                content=f"Step {step} executed '{result.action}'. Status: {result.status.name}. Output: [withheld] Error: ",
            )

        status_str = getattr(result.status, "name", str(result.status))
        return MemoryEntry(
            role="observation",
            content=f"Step {step} executed '{result.action}'. Status: {status_str}. Output: {out_str} Error: {err_str}",
        )

    def _reset_loop_detector(self) -> None:
        """Scope the consecutive-identical-action detector to ONE turn.

        The detector is stored on the long-lived AgentCore instance. Without an
        explicit reset its counter leaked ACROSS autonomy cycles: a legitimate
        'noop' in cycle N, N+1 and N+2 tripped LOOP_DETECTED even though each
        was an independent turn (observed live: cycles 203-209 reporting
        PARTIAL_SUCCESS with 3x/4x/5x consecutive noop). The invariant this
        guard encodes is "same action consecutively WITHIN a turn".
        """
        detector = getattr(self, "_loop_detector", None)
        if detector is not None:
            detector.reset()

    def run_turn(self, ctx: AgentContext) -> TurnResult:
        """Legacy OBSERVE -> THINK -> ACT loop.

        Contract:
          - Hard-capped by MAX_STEPS_ABSOLUTE regardless of ctx.max_steps.
          - SurvivalTier.DEAD halts immediately with a single zero-cost noop.
          - Cognitive budget is enforced BEFORE each provider call; a blocked
            step records a single BUDGET_EXCEEDED step and ends the turn.
          - Provider faults degrade to zero-cost noop steps; after
            MAX_CONSECUTIVE_ADAPTER_ERRORS the circuit breaker forces noops
            for the remainder of the turn.
          - Tool gating via ALLOWED_TOOLS (TOOL_BLOCKED never executes).
        """
        task_id = ctx.task.task_id if ctx.task else f"tick_{uuid.uuid4().hex[:8]}"
        agent_id = ctx.identity.agent_id
        turn_id = f"turn_{uuid.uuid4().hex[:12]}"

        self._reset_loop_detector()

        steps: List[StepResult] = []
        total_cost_usd = 0.0
        terminated_early = False
        termination_reason = ""

        tier = SurvivalTier(ctx.economy.survival_tier)

        # --- DEAD hard-stop: cognition is disabled entirely ---
        if tier == SurvivalTier.DEAD:
            steps.append(StepResult(
                step=1,
                action="noop",
                status=StepStatus.SUCCESS,
                output={"halted": True},
                error=None,
                cost_usd=0.0,
            ))
            return TurnResult(
                task_id=task_id,
                agent_id=agent_id,
                steps_executed=1,
                steps=steps,
                total_cost_usd=0.0,
                terminated_early=True,
                termination_reason="SurvivalTier.DEAD: cognition halted.",
                observations=["DEAD tier hard-stop: no cognition performed."],
            )

        max_steps = _clamp_max_steps(ctx.max_steps)
        initial_budget_usd = _finite_non_neg_float(ctx.economy.cognitive_budget_usd, 0.0)
        consecutive_adapter_errors = 0
        breaker_tripped = False

        for step in range(1, max_steps + 1):
            # --- Cognitive budget hard gate (BEFORE the provider call) ---
            is_free = bool(getattr(self._llm_adapter, "is_free", False))
            next_call_cost = (
                0.0 if is_free else (
                    MIN_LLM_CALL_COST_USD if self._llm_adapter is not None else MOCK_COST_PER_CALL_USD
                )
            )
            if not is_free and (initial_budget_usd - total_cost_usd) + 1e-12 < next_call_cost:
                steps.append(StepResult(
                    step=step,
                    action="noop",
                    status=StepStatus.BUDGET_EXCEEDED,
                    output=None,
                    error="cognitive budget exhausted",
                    cost_usd=0.0,
                ))
                terminated_early = True
                termination_reason = "cognitive budget exhausted"
                break

            # --- THINK ---
            if breaker_tripped:
                dec, meta, cost = self._forced_noop("circuit_breaker")
            elif self._llm_adapter is not None:
                try:
                    dec, meta, cost = self._decide_via_adapter(ctx, step)
                    consecutive_adapter_errors = 0
                except (LLMTimeoutError, LLMParsingError, LLMAdapterError):
                    consecutive_adapter_errors += 1
                    dec, meta, cost = self._forced_noop("adapter_error")
                    if consecutive_adapter_errors >= MAX_CONSECUTIVE_ADAPTER_ERRORS:
                        breaker_tripped = True
            else:
                dec, meta, cost = self._decide_via_decider(ctx, step - 1)

            # --- ACT ---
            result = self.act(dec, ctx, step_index=step - 1, turn_id=turn_id)
            result.cost_usd = cost
            steps.append(result)
            total_cost_usd += cost

            # --- Inject context back to LLM to prevent loops ---
            from agent_core.context import MemoryEntry
            if result.status == StepStatus.TOOL_BLOCKED and "Loop detected" in str(result.error):
                ctx.memory.append(MemoryEntry(
                    role="system_context", 
                    content=f"CRITICAL: Action '{result.action}' was BLOCKED. Reason: {result.error} You MUST choose a different action."
                ))
            else:
                ctx.memory.append(self._observation_entry(step, result))
                ctx.memory.extend(self._loop_warning_entries(result.action))

            # --- Ledger: only successful provider decisions are debited ---
            self._record_cost(cost, meta, task_id, turn_id, step, agent_id)

        # --- Economic integrity: debit the context budget exactly ---
        ctx.economy.cognitive_budget_usd = round(initial_budget_usd - total_cost_usd, 8)

        return TurnResult(
            task_id=task_id,
            agent_id=agent_id,
            steps_executed=len(steps),
            steps=steps,
            total_cost_usd=round(total_cost_usd, 8),
            terminated_early=terminated_early,
            termination_reason=termination_reason,
            observations=[f"{len(steps)} step(s) executed"],
        )

    # ------------------------------------------------------------------
    # Full turn (Phase 13E): run_full_turn -> FullTurnReport
    # ------------------------------------------------------------------

    def run_full_turn(self, ctx: AgentContext) -> FullTurnReport:
        """Execute one complete autonomous turn.

        Args:
            ctx: Full agent context containing identity, economy, task,
                 memory, and soul.

        Returns:
            FullTurnReport with observations, actions, costs, and status.
        """
        turn_id = f"turn_{uuid.uuid4().hex[:12]}"
        task_id = ctx.task.task_id if ctx.task else f"tick_{uuid.uuid4().hex[:8]}"
        agent_id = ctx.identity.agent_id

        self._reset_loop_detector()

        # --- Phase LEARN-2: the agent thinks WITH what it learned. ---
        # Before the initial observation is reported (memory_count must reflect
        # enrichment), inject (a) scored memory retrieval via ContextManager —
        # MERGED, never replacing the caller's entries — and (b) a compact
        # deterministic operational briefing (tier, gate, trade lessons, live
        # PnL). Fail-closed: any failure keeps the original context untouched.
        if getattr(config, "AGENT_OPS_BRIEFING", True):
            try:
                from agents_store import DEFAULT_AGENT_ID as _DID
                from agent_core.context import MemoryEntry
                from agent_core.context_manager import ContextManager

                _aid = agent_id or _DID
                _existing = list(getattr(ctx, "memory", None) or [])
                _cm = ContextManager(_aid)
                _enriched = _cm.assemble_context(ctx)
                _block = list(getattr(_enriched, "memory", None) or [])
                # Never duplicate the briefing across nested/rebuild calls.
                _has_brief = any(
                    str(getattr(m, "content", ""))[:17] == "CONWAY_BRIEFING:"
                    for m in _existing
                )
                merged = list(_existing) + list(_block)
                if not _has_brief:
                    try:
                        from agent_core.ops_briefing import build_ops_briefing

                        _task_query = (
                            (ctx.task.description or "") if ctx.task else ""
                        )
                        briefing = build_ops_briefing(_aid, query=_task_query or None)
                    except Exception:  # noqa: BLE001 - briefing degrades
                        briefing = ""
                    if briefing:
                        merged.append(MemoryEntry(role="system_context", content=briefing))
                # Elo 5: UCBE guidance. INTEGRITY (2026-11-26): the neural policy is trained on
                # fabricated rewards from the city simulation, so its "recommended_archetype /
                # expected_value" is not evidence. Only injected when the simulation is enabled.
                _has_ucbe = any(
                    str(getattr(m, "content", "")).startswith("UCBE_COGNITIVE_GUIDANCE:")
                    for m in merged
                )
                try:
                    from agent_core.cognitive.brain import simulation_persistence_enabled as _sim_on
                    _ucbe_allowed = _sim_on()
                except Exception:  # noqa: BLE001
                    _ucbe_allowed = False
                if not _has_ucbe and _ucbe_allowed:
                    try:
                        from agent_core.cognitive.brain import cognitive_brain
                        _q = ((ctx.task.description or "") if ctx.task else "") or "autonomous cycle"
                        _recalled = cognitive_brain.query_semantic_memory(_q, max_hops=2, top_k=3)
                        _pred = cognitive_brain.neural_policy.predict_value_and_policy(_q)
                        _concepts = ", ".join(f"{r['label']}({r['domain']})" for r in _recalled) or "baseline"
                        _ucbe_msg = (
                            f"UCBE_COGNITIVE_GUIDANCE: recommended_archetype={_pred['recommended_action']} "
                            f"expected_value={_pred['predicted_value']} recalled_knowledge=[{_concepts}]"
                        )
                        merged.append(MemoryEntry(role="system_context", content=_ucbe_msg))
                    except Exception as _ucbe_exc:
                        import logging; logging.getLogger("conway_debt").debug("UCBE guidance skipped: %s", _ucbe_exc)
                ctx.memory = merged[-30:]  # hard cap: never blow the window
            except Exception as _e:
                import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

        t0 = time.time()

        # --- Initial observation ---
        initial_observation: Dict[str, Any] = {
            "survival_tier": ctx.economy.survival_tier.value,
            "usdc_balance": ctx.economy.usdc_balance,
            "cognitive_budget_usd": ctx.economy.cognitive_budget_usd,
            "task_description": getattr(ctx.task, "description", "") or "",
            "memory_count": len(ctx.memory),
        }

        # --- Prompt Injection Defense ---
        from security.injection_defense import injection_defense
        is_safe, reason = injection_defense.validate(initial_observation["task_description"])
        if not is_safe:
            return FullTurnReport(
                task_id=task_id,
                agent_id=agent_id,
                turn_id=turn_id,
                initial_observation=initial_observation,
                step_observations=[],
                actions_taken=[],
                raw_steps=[],
                reflection=ReflectionResult(
                    turn_id=turn_id,
                    task_id=task_id,
                    steps_executed=0,
                    steps_succeeded=0,
                    steps_failed=1,
                    total_cost_usd=0.0,
                    budget_consumed_pct=0.0,
                    key_observations=["SECURITY BLOCK"],
                    learnings=[f"Blocked by injection defense: {reason}"],
                    suggested_next_action="abort",
                    final_status=TurnFinalStatus.FAILED,
                    terminated_early=True,
                    termination_reason=f"SECURITY BLOCK: {reason}",
                    wall_time_ms=0.0,
                ),
                cognitive_cost_usd=0.0,
                final_status=TurnFinalStatus.FAILED,
                terminated_early=True,
                termination_reason=f"SECURITY BLOCK: {reason}",
                wall_time_ms=round((time.time() - t0) * 1000.0, 3),
            )

        # --- Step loop: OBSERVE + ACT ---
        step_observations: List[Any] = []  # StepObservation
        actions_taken: List[str] = []
        raw_steps: List[StepResult] = []  # StepResult
        total_cost_usd = 0.0

        # Initialize authenticated provenance for this turn if not already set
        from agent_core.context import get_effective_provenance
        from agent_core.injection_defense import ContentOrigin
        if getattr(ctx, "effective_provenance", None) is None:
            ctx.effective_provenance = get_effective_provenance(ctx)
        steps_succeeded = 0
        steps_failed = 0
        # Successful noops are idle, not useful work. Blocked/errored noops
        # remain failures so inactivity cannot hide a policy or tool error.
        steps_idle = 0
        # Hard cap: MAX_STEPS_ABSOLUTE always wins over ctx.max_steps.
        max_steps = _clamp_max_steps(ctx.max_steps)
        econ_snapshot = ctx.economy.to_dict()
        initial_budget_usd = _finite_non_neg_float(ctx.economy.cognitive_budget_usd, 0.0)
        tier = SurvivalTier(ctx.economy.survival_tier)

        final_status = TurnFinalStatus.SUCCESS
        terminated_early = False
        termination_reason = ""
        consecutive_adapter_errors = 0
        breaker_tripped = False

        # --- DEAD hard-stop: cognition is disabled entirely (circuit breaker) ---
        if tier == SurvivalTier.DEAD:
            raw = StepResult(
                step=1,
                action="noop",
                status=StepStatus.SUCCESS,
                output={"halted": True},
                error=None,
                cost_usd=0.0,
            )
            raw_steps.append(raw)
            step_observations.append(StepObservation(
                step=1,
                action="noop",
                status=raw.status,
                output=raw.output,
                error=None,
                duration_ms=0.0,
                cost_usd=0.0,
                budget_remaining_usd=round(max(0.0, initial_budget_usd), 6),
                economic_snapshot=econ_snapshot,
                observed_at=time.time(),
            ))
            actions_taken.append("noop")
            steps_succeeded = 1
            final_status = TurnFinalStatus.CIRCUIT_BROKEN
            terminated_early = True
            termination_reason = "SurvivalTier.DEAD: cognition halted (circuit breaker)."
            # Skip the step loop entirely (single zero-cost noop recorded above).
            max_steps = 0

        for step in range(1, max_steps + 1):
            step_start = time.time()

            # --- Cognitive budget hard gate (BEFORE the provider call) ---
            is_free = bool(getattr(self._llm_adapter, "is_free", False))
            next_call_cost = (
                0.0 if is_free else (
                    MIN_LLM_CALL_COST_USD if self._llm_adapter is not None else MOCK_COST_PER_CALL_USD
                )
            )
            if not is_free and (initial_budget_usd - total_cost_usd) + 1e-12 < next_call_cost:
                raw = StepResult(
                    step=step,
                    action="noop",
                    status=StepStatus.BUDGET_EXCEEDED,
                    output=None,
                    error="cognitive budget exhausted",
                    cost_usd=0.0,
                )
                raw_steps.append(raw)
                step_observations.append(StepObservation(
                    step=step,
                    action=raw.action,
                    status=raw.status,
                    output=None,
                    error=raw.error,
                    duration_ms=0.0,
                    cost_usd=0.0,
                    budget_remaining_usd=round(max(0.0, initial_budget_usd - total_cost_usd), 6),
                    economic_snapshot=econ_snapshot,
                    observed_at=time.time(),
                ))
                actions_taken.append("noop")
                final_status = TurnFinalStatus.BUDGET_EXHAUSTED
                terminated_early = True
                termination_reason = "cognitive budget exhausted"
                break

            # --- Token budget gate (Phase-34 invariant) ---
            if self._llm_adapter is not None and not is_free and not self._token_budget.can(4_000):  # per-call max
                dec, meta, cost = self._forced_noop("budget_overflow")
                raw = StepResult(
                    step=step,
                    action=dec.action,
                    status=StepStatus.BUDGET_EXCEEDED,
                    output=dec.arguments,
                    error=None,
                    cost_usd=0.0,
                )
                raw_steps.append(raw)
                step_observations.append(StepObservation(
                    step=step,
                    action=raw.action,
                    status=raw.status,
                    output=raw.output,
                    error=None,
                    duration_ms=10.0,
                    cost_usd=0.0,
                    budget_remaining_usd=round(max(0.0, initial_budget_usd - total_cost_usd), 6),
                    economic_snapshot=econ_snapshot,
                    observed_at=time.time(),
                ))
                actions_taken.append(dec.action)
                steps_failed += 1
                final_status = TurnFinalStatus.BUDGET_EXHAUSTED
                terminated_early = True
                termination_reason = "token budget overflow"
                break

            # --- THINK ---
            # A provider fault (timeout / invalid answer) runs a zero-cost noop
            # but is counted as a FAILED step: the fallback must never let a
            # turn report SUCCESS while hiding that the brain did not decide.
            llm_fault = ""
            if breaker_tripped:
                dec, meta, cost = self._forced_noop("circuit_breaker")
                llm_fault = "circuit breaker open"
            else:
                try:
                    if self._llm_adapter is not None:
                        dec, meta, cost = self._decide_via_adapter(ctx, step)
                    else:
                        dec, meta, cost = self._decide_via_decider(ctx, step - 1)
                    consecutive_adapter_errors = 0
                except (LLMTimeoutError, LLMParsingError, LLMAdapterError) as _llm_exc:
                    consecutive_adapter_errors += 1
                    dec, meta, cost = self._forced_noop("adapter_error")
                    llm_fault = f"{type(_llm_exc).__name__}: {str(_llm_exc)[:200]}"
                    if consecutive_adapter_errors >= MAX_CONSECUTIVE_ADAPTER_ERRORS:
                        breaker_tripped = True

            # --- PLAN ---
            from agent_core.planner import Planner
            from agent_core.policy_engine import policy_engine
            try:
                planner = Planner()
                plan = planner.build_plan(ctx, dec, step)
                is_safe, plan_reason = policy_engine.evaluate_plan([a.to_dict() for a in plan.actions])
                if not is_safe:
                    raise Exception(f"Policy Engine rejected plan: {plan_reason}")
            except Exception as e:
                prior_cost = float(cost or 0.0)
                dec, meta, _noop_cost = self._forced_noop(f"plan_rejected: {str(e)}")
                cost = max(prior_cost, float(_noop_cost or 0.0))
                if not llm_fault:
                    llm_fault = f"Plan rejected: {str(e)[:200]}"

            # --- ACT (gate + execute; hallucinated skills never run) ---
            result = self.act(dec, ctx, step_index=step - 1, turn_id=turn_id)
            result.cost_usd = cost
            if llm_fault:
                result.error = f"LLM fallback (noop): {llm_fault}"
            raw_steps.append(result)
            actions_taken.append(result.action)

            # Taint tracking: if external data was fetched during the turn,
            # subsequent steps are tainted to EXTERNAL_CONTENT.
            if result.status == StepStatus.SUCCESS and dec.action in (
                "web_research", "solana_radar_summary", "get_network_digest", "get_sol_price",
            ):
                ctx.effective_provenance = ContentOrigin.EXTERNAL_CONTENT
            if llm_fault:
                steps_failed += 1
            elif result.status == StepStatus.SUCCESS:
                if result.action == "noop":
                    steps_idle += 1
                else:
                    steps_succeeded += 1
            else:
                steps_failed += 1
            total_cost_usd += cost

            # --- Inject context back to LLM to prevent loops ---
            from agent_core.context import MemoryEntry
            if result.status == StepStatus.TOOL_BLOCKED and "Loop detected" in str(result.error):
                ctx.memory.append(MemoryEntry(
                    role="system_context", 
                    content=f"CRITICAL: Action '{result.action}' was BLOCKED. Reason: {result.error} You MUST choose a different action."
                ))
            else:
                ctx.memory.append(self._observation_entry(step, result))
                ctx.memory.extend(self._loop_warning_entries(result.action))

            # --- Ledger: only successful provider decisions are debited ---
            self._record_cost(cost, meta, task_id, turn_id, step, agent_id)

            step_observations.append(StepObservation(
                step=step,
                action=result.action,
                status=result.status,
                output=result.output,
                error=result.error,
                duration_ms=(time.time() - step_start) * 1000.0,
                cost_usd=result.cost_usd,
                budget_remaining_usd=round(max(0.0, initial_budget_usd - total_cost_usd), 6),
                economic_snapshot=econ_snapshot,
                observed_at=time.time(),
            ))

            # --- Step wall-clock timeout (circuit breaker) ---
            elapsed = time.time() - step_start
            if elapsed > self._step_timeout_sec:
                final_status = TurnFinalStatus.CIRCUIT_BROKEN
                terminated_early = True
                termination_reason = (
                    f"step {step} exceeded timeout ({elapsed:.1f}s > {self._step_timeout_sec}s)"
                )
                break

        if not terminated_early:
            if steps_failed > 0:
                final_status = (
                    TurnFinalStatus.PARTIAL_SUCCESS
                    if steps_succeeded > 0 else TurnFinalStatus.FAILED
                )
            elif steps_succeeded > 0:
                final_status = TurnFinalStatus.SUCCESS
            else:
                final_status = TurnFinalStatus.IDLE

        cognitive_cost_usd = round(total_cost_usd, 6)

        # --- Economic integrity: debit the context budget exactly ---
        ctx.economy.cognitive_budget_usd = round(initial_budget_usd - total_cost_usd, 8)

        # --- Reflection ---
        key_observations: List[str] = []
        learnings: List[str] = []

        if step_observations:
            key_observations.append(
                f"Turn completed {steps_succeeded}/{steps_succeeded + steps_failed + steps_idle} useful steps "
                f"({steps_idle} idle) with survival_tier={tier.value}"
            )
        if steps_failed > 0:
            learnings.append(
                f"Budget or adapter issue triggered fallback "
                f"in survival_tier={tier.value}"
            )
        # Always extract at least one learning so downstream SOUL evolution
        # has material on every cycle (Phase-13Q soul integrity contract).
        learnings.append(
            f"tier={tier.value}: {steps_succeeded} step(s) succeeded, "
            f"{steps_failed} failed, {steps_idle} idle, cognitive cost ${cognitive_cost_usd:.6f}"
        )

        report = FullTurnReport(
            task_id=task_id,
            agent_id=agent_id,
            turn_id=turn_id,
            initial_observation=initial_observation,
            step_observations=step_observations,
            actions_taken=actions_taken,
            raw_steps=raw_steps,
            reflection=ReflectionResult(
                turn_id=turn_id,
                task_id=task_id,
                steps_executed=steps_succeeded + steps_failed + steps_idle,
                steps_succeeded=steps_succeeded,
                steps_failed=steps_failed,
                total_cost_usd=cognitive_cost_usd,
                budget_consumed_pct=round(
                    total_cost_usd / max(initial_budget_usd or 1.0, 1.0), 4
                ),
                key_observations=key_observations,
                learnings=learnings,
                suggested_next_action=(
                    "monitor_budget_and_retry"
                    if steps_failed > 0
                    else "continue_next_task"
                ),
                final_status=final_status,
                terminated_early=terminated_early,
                termination_reason=termination_reason,
                wall_time_ms=round((time.time() - t0) * 1000.0, 3),
            ),
            cognitive_cost_usd=cognitive_cost_usd,
            final_status=final_status,
            terminated_early=terminated_early,
            termination_reason=termination_reason,
            wall_time_ms=round((time.time() - t0) * 1000.0, 3),
        )

        # --- Phase 26 wiring: persist learning on EVERY completed turn ---
        # Self-reflection (EPISODIC) + procedural memory, fail-closed. This
        # guarantees the agent LEARNS regardless of the caller (heartbeat,
        # API, etc). Previously finalize() was dead code in production.
        try:
            self._persist_learning(
                ctx,
                report.reflection,
                steps=raw_steps,
            )
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

        return report

    def _persist_learning(
        self,
        ctx: AgentContext,
        reflection: ReflectionResult,
        steps: Optional[List[Any]] = None,
    ) -> None:
        """Phase 26 persistence — self-reflection (EPISODIC) + procedural
        memory. Fail-closed: never raises; learning must never break a turn."""
        from agent_core.memory import MemoryTier, store, upsert_procedural_memory  # local: avoid import cycles
        from agent_core.self_reflection import SelfReflectionEngine

        agent_id = ctx.identity.agent_id
        task_id = (ctx.task.task_id if ctx.task else "") or ""
        desc = getattr(getattr(ctx, "task", None), "description", "") or ""
        task_type = desc.split(":", 1)[1].strip() if ":" in desc else "generic"

        # 1. Self-reflection (Phase 26): pass real raw_steps via synthetic TurnResult
        #    so _extract_actions sees every succeeded and failed tool action!
        try:
            engine = SelfReflectionEngine(agent_id=agent_id)
            pseudo_turn = type(
                "Turn",
                (),
                {
                    "steps": list(steps or []),
                    "task_id": task_id,
                    "total_cost_usd": float(getattr(reflection, "total_cost_usd", 0.0) or 0.0),
                },
            )()
            self_reflection = engine.reflect(
                pseudo_turn,
                reflection,
                ctx,
                task_type=task_type,
            )
            self._latest_reflection = self_reflection
        except Exception:
            self_reflection = None
            self._latest_reflection = None

        # 2. Procedural memory: durable "how this task type went" record so
        #    future reflections can detect recurring success/failure patterns.
        try:
            steps = list(steps or [])
            last_action = getattr(steps[-1], "action", "none") if steps else "none"
            outcome = (
                self_reflection.observed_outcome
                if self_reflection is not None
                else (getattr(getattr(reflection, "final_status", None), "value", "") or "UNKNOWN")
            )
            success_count = 1 if outcome == "SUCCESS" else 0
            failure_count = 0 if outcome == "SUCCESS" else 1
            upsert_procedural_memory(
                agent_id=agent_id,
                content=(
                    f"task_type:{task_type} last_action:{last_action} outcome:{outcome}"
                ),
                task_id=task_id,
                metadata={
                    "kind": "PROCEDURAL",
                    "task_type": task_type,
                    "success_count": success_count,
                    "failure_count": failure_count,
                },
            )
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")  # fail-closed: learning persistence must never break the turn

    # ------------------------------------------------------------------
    # Phase 25/26: FINALIZE — self-reflection + procedural memory
    # ------------------------------------------------------------------

    def finalize(
        self,
        ctx: AgentContext,
        turn: TurnResult,
        reflection: ReflectionResult,
        initial_observation: Optional[Dict[str, Any]] = None,
        step_observations: Optional[List[Any]] = None,
        started_at: Optional[float] = None,
    ) -> FullTurnReport:
        """FINALIZE phase — persist self-reflection + procedural memory and
        assemble the FullTurnReport for a finished turn.

        Fail-closed: reflection/persistence failures never raise; the report
        is still produced with whatever information is available.
        """
        self._persist_learning(ctx, reflection, steps=getattr(turn, "steps", None))

        agent_id = ctx.identity.agent_id
        task_id = getattr(turn, "task_id", "") or (ctx.task.task_id if ctx.task else "")
        desc = getattr(getattr(ctx, "task", None), "description", "") or ""
        task_type = desc.split(":", 1)[1].strip() if ":" in desc else "generic"

        # 3. Assemble the report.
        cognitive_cost_usd = round(float(getattr(turn, "total_cost_usd", 0.0) or 0.0), 6)
        final_status = getattr(reflection, "final_status", None) or TurnFinalStatus.SUCCESS

        return FullTurnReport(
            task_id=task_id,
            agent_id=agent_id,
            turn_id=getattr(reflection, "turn_id", "") or f"turn_{uuid.uuid4().hex[:12]}",
            initial_observation=initial_observation or {},
            step_observations=step_observations or [],
            actions_taken=[s.action for s in (getattr(turn, "steps", None) or [])],
            raw_steps=list(getattr(turn, "steps", None) or []),
            reflection=reflection,
            cognitive_cost_usd=cognitive_cost_usd,
            final_status=final_status,
            terminated_early=bool(getattr(reflection, "terminated_early", False)),
            termination_reason=getattr(reflection, "termination_reason", "") or "",
            wall_time_ms=float(getattr(reflection, "wall_time_ms", 0.0) or 0.0),
        )


# ---------------------------------------------------------------------------
# Convenience re-exports (optional)
# ---------------------------------------------------------------------------

__all__ = [
    "AgentCore",
    "FullTurnReport",
    "TurnResult",
    "MAX_STEPS_ABSOLUTE",
    "STEP_TIMEOUT_SEC",
    "MAX_CONSECUTIVE_ADAPTER_ERRORS",
]
