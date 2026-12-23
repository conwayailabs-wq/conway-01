import hashlib
import json
import logging
import math
from dataclasses import dataclass
from typing import Tuple, Dict, Any, Optional

logger = logging.getLogger("policy_engine")

# ---------------------------------------------------------------------------
# InternalTaskSource — the ONLY mechanism for granting non-external task origin.
#
# Fase 23: task_type strings from databases, LLM output, or external APIs
# MUST NOT elevate argument provenance. Only code that explicitly instantiates
# InternalTaskSource (with an appropriate value) can signal operator/system
# context to derive_argument_origin().
#
# This enum is constructed by application code (runners, entry points), never
# reconstructed from user-supplied text.
# ---------------------------------------------------------------------------

from enum import Enum


class InternalTaskSource(str, Enum):
    """Closed enumeration of task origins that application code can assert.

    These values may be passed as task_type to evaluate_tool() and
    derive_argument_origin() to indicate the internal source of a task.
    They are NEVER reconstructed from free text; the enum is the authority.

    EXTERNAL / AUTONOMOUS tasks MUST use EXTERNAL or AUTONOMOUS_TICK.
    DB-claimed tasks use EXTERNAL (no authenticated context).
    """
    OPERATOR_SESSION  = "operator_session"   # FastAPI + require_operator passed
    SYSTEM_WAKEUP     = "system_wakeup"      # internal scheduler wakeup
    SYSTEM_NOTE       = "system_note"        # internal system notification
    EXTERNAL          = "external"           # default for DB/external tasks
    AUTONOMOUS_TICK   = "autonomy_tick"      # autonomous heartbeat

    @classmethod
    def _missing_(cls, value: object) -> "InternalTaskSource":
        """Any unrecognized value maps to EXTERNAL (fail-closed)."""
        return cls.EXTERNAL


# ---------------------------------------------------------------------------
# Per-tool risk map (Automaton parity — src/agent/policy-rules/*).
# Every ALLOWED_TOOLS entry gets a risk level; unknown tools are HIGH.
# ---------------------------------------------------------------------------

_TOOL_RISK: Dict[str, str] = {
    # read-only / local-DB — LOW
    "audit_balance": "LOW",
    "calculate_runway": "LOW",
    "get_cognitive_cost_summary": "LOW",
    "noop": "LOW",
    "read_market_signal": "LOW",
    "consult_knowledge_library": "LOW",
    "consult_cyber_defense": "LOW",
    "triage_vulnerability": "LOW",
    "validate_prompt_safety": "LOW",
    "inspect_city_economy": "LOW",
    "compute_city_economics": "LOW",
    "score_community_proposals": "LOW",
    "run_heavy_city_simulations": "LOW",
    # founder intelligence (read-only business validation) — LOW
    "founder_validate_idea": "LOW",
    "founder_assess_market_fit": "LOW",
    "founder_generate_brand_brief": "LOW",
    "founder_generate_ops_plan": "LOW",
    "founder_run_consumer_panel": "LOW",
    "founder_compute_business_plan": "LOW",
    "list_structured_api_recipes": "LOW",
    # local writes (audit/memory/task queue) — MEDIUM
    "record_observation": "MEDIUM",
    "check_earnings": "MEDIUM",
    # network / external research — MEDIUM (SSRF-guarded upstream)
    "web_research": "MEDIUM",
    "query_structured_api": "MEDIUM",
    # P2 (2026-10): every remaining ALLOWED_TOOLS entry is listed explicitly
    # at the level it already had through the unknown->HIGH fallback, so the
    # map and the whitelist match 1:1 with NO change in behaviour. Lowering
    # any of these (e.g. the read-only list_*/get_*/monitor_* tools) is an
    # operator decision. store_lesson / learn_skill MUST stay HIGH (L-4).
    "list_skills": "HIGH",
    "learn_skill": "HIGH",
    "derive_lesson": "HIGH",
    "store_lesson": "HIGH",
    "list_lessons": "HIGH",
    "scan_contract": "HIGH",
    "get_bounty_status": "HIGH",
    "get_own_token_status": "HIGH",
    "monitor_token_market": "HIGH",
    # money / external side effects — staged approval only
    "create_service_invoice": "HIGH",
    "deliver_work": "HIGH",
    "submit_finding": "HIGH",
    "create_own_token": "HIGH",
    "transfer_own_token": "HIGH",
}

_HIGH_RISK_PREFIXES = (
    "stage_", "transfer", "trade_", "submit_", "swap_",
    "withdraw", "fund_", "remit", "launch_",
)


def tool_risk_level(tool_name: str) -> str:
    """Return LOW/MEDIUM/HIGH for a tool name (unknown -> HIGH, fail-closed)."""
    if tool_name in _TOOL_RISK:
        return _TOOL_RISK[tool_name]
    name = (tool_name or "").lower()
    if name.startswith(_HIGH_RISK_PREFIXES):
        return "HIGH"
    return "HIGH" if name else "LOW"


def derive_authority(
    task_type: str = "",
    source: str = "",
    *,
    is_authenticated: bool = False,
    authenticated_author: Optional[str] = None,
    provenance: Optional[Any] = None,
) -> str:
    """Automaton parity: authenticated author -> system|agent|external tiers.

    SECURITY INVARIANT (Fase 22 — strictly enforced):
    - Authority is NEVER derived from keywords in task_type, source, or any
      unverified string.  The legacy Optional[bool] fallback has been removed.
    - is_authenticated must be *explicitly* True (passed by a verified entry
      point) for any authority above "external" to be granted.
    - Absent, False, or ambiguous authentication always yields "external".
    - Names such as "creator", "system_note", "operator" in task descriptions
      do NOT confer authority; only is_authenticated=True + a verified
      authenticated_author does.

    Callers that previously omitted is_authenticated now get "external"
    (fail-closed), which is correct: legacy unit-test strings are not
    authenticated authority.
    """
    from agent_core.injection_defense import ContentOrigin

    # Strictly fail-closed: anything that is not explicitly True is external.
    if is_authenticated is not True:
        return "external"

    author = str(authenticated_author or "").strip().lower()
    if author == "system" or provenance in (
        ContentOrigin.TRUSTED_SYSTEM_POLICY,
        ContentOrigin.TRUSTED_AGENT_STATE,
    ):
        return "system"
    if author in ("operator", "admin", "agent", "creator"):
        return "agent"
    # is_authenticated=True but no recognized author -> external (fail-closed)
    return "external"


# Task markers whose content comes from a third party (never the operator).
_THIRD_PARTY_MARKERS = (
    "customer_request", "task_assignment", "peer_query", "peer", "customer",
    "livestream", "chat", "webhook", "web", "external", "autonomy_tick",
)


# Closed set of task_type values (InternalTaskSource enum values) that may
# grant user_input argument provenance. Only exact string matches are accepted.
# Substrings of DB-sourced task descriptions MUST NOT appear here.
_INTERNAL_OPERATOR_TASK_TYPES: frozenset = frozenset({
    InternalTaskSource.OPERATOR_SESSION.value,   # "operator_session"
    InternalTaskSource.SYSTEM_WAKEUP.value,      # "system_wakeup"
    InternalTaskSource.SYSTEM_NOTE.value,        # "system_note"
})

# Third-party markers remain substring-based because their purpose is to
# *deny* trust when any third-party signal appears in the task string.
# The asymmetry is intentional: denials are conservative (substring), grants are exact.
_THIRD_PARTY_MARKERS_TUPLE = _THIRD_PARTY_MARKERS  # alias for clarity below


def derive_argument_origin(
    task_type: str = "",
    source: str = "",
    *,
    provenance: Optional[Any] = None,
) -> str:
    """InjectionDefense origin for a tool call's ARGUMENTS (Fase 24).

    SECURITY INVARIANT (Fase 24 - strictly enforced):
    - Free-text strings (task_type, source) from databases, LLM output,
      webhooks, JSON payloads, or external APIs can NEVER grant 'user_input'
      provenance, even if they match tokens like 'operator_session',
      'system_wakeup', or 'system_note'.
    - String matching for privilege grant is completely eliminated.
    - Only explicit internal provenance passed via `provenance` (constructed
      and verified by application code) can yield 'user_input' or trusted tiers.
    - All unverified task_type / source strings strictly fail-closed to
      'external_content'.
    """
    if provenance is not None:
        from agent_core.injection_defense import InjectionDefense
        p = InjectionDefense().classify_origin(provenance)
        return p.value if hasattr(p, "value") else str(p)

    return "external_content"


def _injection_block_reason(args: Dict[str, Any], origin: str) -> Optional[str]:
    """Deny reason when InjectionDefense blocks the arguments, else None.
    Any error in the defense itself blocks (fail-closed)."""
    try:
        from agent_core.injection_defense import DefenseVerdict, InjectionDefense

        assessment = InjectionDefense().assess_arguments(args, origin=origin)
    except Exception as exc:  # noqa: BLE001
        return f"Injection defense evaluation failed (fail-closed): {type(exc).__name__}"
    if assessment.verdict == DefenseVerdict.BLOCKED:
        return f"Injection defense ({origin}): {'; '.join(assessment.reasons)}"
    return None


def _args_hash(arguments: Dict[str, Any]) -> str:
    try:
        return hashlib.sha256(
            json.dumps(arguments or {}, sort_keys=True, default=str).encode()
        ).hexdigest()[:16]
    except Exception:  # noqa: BLE001 — hashing must never block
        return "unhashable"


@dataclass(frozen=True)
class ToolClearance:
    """Proof that evaluate_tool ALLOWED this exact call (tool + arguments).

    core.act() evaluates the policy once and hands the clearance to
    execute_tool, which then does not evaluate (and audit) it a second time.
    Any call without a matching clearance is evaluated inside execute_tool."""

    tool: str
    args_hash: str


def clearance_matches(clearance: Any, tool_name: str, arguments: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(clearance, ToolClearance):
        return False
    digest = _args_hash(dict(arguments or {}))
    return digest != "unhashable" and clearance.tool == tool_name and clearance.args_hash == digest


def issue_clearance(tool_name: str, arguments: Optional[Dict[str, Any]]) -> Optional[ToolClearance]:
    """Clearance for a call evaluate_tool just ALLOWED (None if unhashable).
    Structural, not cryptographic: it only spares an already-made decision a
    second evaluation; it is never issued for deny/quarantine."""
    digest = _args_hash(dict(arguments or {}))
    return None if digest == "unhashable" else ToolClearance(tool_name, digest)


class PolicyEngine:
    """Centralized Policy Engine for the Conway Autonomous Agent.

    Consolidates economic limits, safety constraints, and permissions evaluation.
    This acts as the single point of truth for policy enforcement.
    """
    
    @classmethod
    def evaluate_transaction(
        cls,
        amount: float,
        recipient: str,
        tx_type: str = "",
        agent_id: str = "",
    ) -> Tuple[bool, str]:
        """Evaluate if a transaction is safe to proceed based on global and agent policies."""
        from guardrails import guardrails
        return guardrails.validate_transaction_safety(
            amount=amount,
            recipient=recipient,
            tx_type=tx_type,
            agent_id=agent_id
        )
        
    @classmethod
    def classify_autonomous_tx(
        cls,
        amount: float,
        tx_type: str = "",
        agent_id: str = "",
    ) -> str:
        """Classify a staged tx for the auto-executor (auto, quarantine, deny)."""
        from guardrails import guardrails
        return guardrails.classify_autonomous_tx(
            amount=amount,
            tx_type=tx_type,
            agent_id=agent_id
        )
        
    @classmethod
    def evaluate_plan(cls, plan_actions: list) -> Tuple[bool, str]:
        """Evaluate a sequence of planned actions against the policy."""
        # Future-proofing: explicitly evaluating planner outputs
        if plan_actions is None:
            return True, "Empty plan"
        if not isinstance(plan_actions, list):
            return False, "Policy violation: plan_actions must be a list"
        if not plan_actions:
            return True, "Empty plan"

        for action in plan_actions:
            if not isinstance(action, dict):
                return False, "Policy violation: planned action must be a dict"
            if action.get("tool") == "stage_usdc_transfer":
                raw_args = action.get("args")
                if not isinstance(raw_args, dict):
                    return False, "Policy violation in planned transfer: invalid args"
                raw_amount = raw_args.get("amount", 0)
                if isinstance(raw_amount, bool):
                    return False, "Policy violation in planned transfer: invalid amount"
                try:
                    amount = float(raw_amount)
                except (TypeError, ValueError):
                    return False, "Policy violation in planned transfer: invalid amount"
                if not math.isfinite(amount) or amount < 0.0:
                    return False, "Policy violation in planned transfer: non-finite or negative amount"
                recipient = str(raw_args.get("recipient", "") or "")
                tx_type = str(raw_args.get("tx_type", "") or "")

                safe, reason = cls.evaluate_transaction(amount, recipient, tx_type)
                if not safe:
                    return False, f"Policy violation in planned transfer: {reason}"

        return True, "Plan is policy compliant"

    # ------------------------------------------------------------------
    # B5 — per-tool gate (Automaton policy-engine.ts parity).
    # core.act() calls this BEFORE execute_tool for EVERY decision:
    #   deny (hard block) > quarantine (needs human) > allow.
    # Every verdict is audit-logged with argsHash + authority + risk.
    # ------------------------------------------------------------------

    @classmethod
    def evaluate_tool(
        cls,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        *,
        task_type: str = "",
        source: str = "",
        agent_id: str = "",
        estimated_cost_usd: float = 0.0,
        provenance: Optional[Any] = None,
        is_authenticated: bool = False,
        authenticated_author: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Evaluate ONE tool call. Returns (verdict, reason).

        Verdicts: "allow" | "quarantine" | "deny".
        Never raises — unknown/error paths deny fail-closed.
        """
        from agent_core.tools import ALLOWED_TOOLS, BLOCKED_TOOLS
        from agent_core.injection_defense import ContentOrigin, InjectionDefense

        args = dict(arguments) if isinstance(arguments, dict) else {}
        if isinstance(estimated_cost_usd, bool):
            safe_cost_usd = 0.0
        else:
            try:
                safe_cost_usd = float(estimated_cost_usd)
                if not math.isfinite(safe_cost_usd) or safe_cost_usd < 0.0:
                    safe_cost_usd = 0.0
            except (TypeError, ValueError):
                safe_cost_usd = 0.0
        risk = tool_risk_level(tool_name)

        # Resolve explicit authenticated provenance.
        # Fase 22: provenance is ONLY elevated via explicit ContentOrigin passed
        # by a verified entry point (core.act -> get_effective_provenance).
        # keyword-based author inspection has been removed.
        defense = InjectionDefense()
        if provenance is not None:
            effective_prov = defense.classify_origin(provenance)
        else:
            # Fase 24: Unverified strings (task_type, source) can NEVER grant user_input.
            # Without explicit verified provenance passed by application code,
            # provenance is strictly EXTERNAL_CONTENT (fail-closed).
            effective_prov = ContentOrigin.EXTERNAL_CONTENT

        arg_origin = effective_prov.value if hasattr(effective_prov, "value") else str(effective_prov)
        authority = derive_authority(
            task_type,
            source,
            is_authenticated=is_authenticated,
            authenticated_author=authenticated_author,
            provenance=effective_prov,
        )
        reason = ""
        verdict = "allow"
        try:
            injection = None
            if tool_name in BLOCKED_TOOLS or tool_name not in ALLOWED_TOOLS:
                verdict, reason = "deny", f"Tool '{tool_name}' not whitelisted."
            elif (injection := _injection_block_reason(args, arg_origin)) is not None:
                # P4: deny > quarantine — a poisoned call is never staged.
                verdict, reason = "deny", injection
            elif risk == "HIGH":
                # HIGH-risk cognitive tools never run from cognition alone:
                # they need the staged human-approval flow (wallet module).
                verdict, reason = (
                    "quarantine",
                    f"Tool '{tool_name}' is HIGH risk — staged approval required.",
                )
            elif authority == "external" and risk == "MEDIUM":
                # Least-privilege: autonomous ticks may read freely but
                # external writes/network go through the spend gate first.
                verdict, reason = "allow", "External MEDIUM tool — spend gate decides."
            else:
                verdict, reason = "allow", "Policy checks passed."
            # Pre-spend gate for anything that costs: inference accounting
            # for the decision itself is enforced by the caller budget, but
            # MEDIUM network tools also consume the tool envelope.
            if verdict == "allow" and risk == "MEDIUM" and (
                tool_name in ("web_research", "query_structured_api") or "research" in tool_name
            ):
                try:
                    from economic_core.spend import (
                        check_limit, CATEGORY_TOOL,
                    )
                    gate = check_limit(0.001, CATEGORY_TOOL, agent_id or None)
                    if not gate.get("allowed"):
                        verdict = "deny"
                        reason = f"Spend gate: {gate.get('reason')}"
                except Exception as _e:
                    import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")  # gate failures are advisory here; ledger is authoritative
        except Exception as exc:  # noqa: BLE001 — gate never crashes cognition
            verdict, reason = "deny", f"Policy gate error (fail-closed): {exc}"
        try:
            from policy.policy_audit import log_policy_decision

            log_policy_decision(
                decision="ALLOW" if verdict == "allow" else "DENY",
                reason_code=f"{verdict.upper()}:{risk}:{authority}",
                message=f"{tool_name}: {reason}",
                task_id="",
                actor=agent_id or "agent_core",
                details={
                    "tool": tool_name, "verdict": verdict, "risk": risk,
                    "authority": authority, "argument_origin": arg_origin,
                    "args_hash": _args_hash(args),
                    "task_type": task_type, "source": source,
                    "estimated_cost_usd": safe_cost_usd,
                },
            )
        except Exception:  # noqa: BLE001 — audit never blocks
            logger.warning("Failed to record per-tool policy audit trail.")
        return verdict, reason

policy_engine = PolicyEngine()
