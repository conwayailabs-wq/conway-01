"""
agent_core/tools.py
===================
Phase 13D — Whitelisted mock tools available to the Agent Core.

SECURITY CONTRACT:
  - ALLOWED_TOOLS is the ONLY source of truth. Any action not in this dict
    is BLOCKED before execution — no exceptions.
  - No tool here may: call shell, exec, eval, open wallet, broadcast,
    sign, access secrets, or perform un-guarded network I/O.
  - Network I/O is ONLY allowed for read-only research tools that implement
    strict SSRF (Server-Side Request Forgery) protections.
  - Every tool returns a pure dict — no side-effects on external systems.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, Optional

from database import log_audit
from agents_store import DEFAULT_AGENT_ID, get_agent
from economic_core.cognitive_cost import (
    get_cognitive_cost_summary,
)


# ---------------------------------------------------------------------------
# Tool implementations — all pure / read-only or local-DB-only
# ---------------------------------------------------------------------------

def _tool_audit_balance(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Read agent economic state from DB. Read-only."""
    agent_id = arguments.get("agent_id", DEFAULT_AGENT_ID)
    state = get_agent(agent_id)
    return {
        "agent_id": agent_id,
        "usdc_balance": float(state.get("usdc_balance") or 0.0),
        "total_spent": float(state.get("total_spent") or 0.0),
        "total_revenue": float(state.get("total_revenue") or 0.0),
        "status": state.get("status", "UNKNOWN"),
        "timestamp": time.time(),
    }


def _tool_calculate_runway(arguments: Dict[str, Any]) -> Dict[str, Any]:  # pylint: disable=unused-argument
    """Read runway snapshot — no writes, no oracle."""
    try:
        from economic_core.runway import generate_financial_snapshot
        snap = generate_financial_snapshot()
        return {
            "runway_days": snap.runway_days_measured,
            "financial_health": snap.financial_health.value,
            "runway_status": snap.runway_status.value,
            "measured_burn_24h": snap.measured_burn_24h,
        }
    except Exception as exc:
        return {"error": str(exc), "runway_days": 0.0, "financial_health": "UNKNOWN"}


def _tool_record_observation(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Write a free-text observation to the audit log. No financial effect."""
    content = str(arguments.get("content", ""))[:2000]  # hard cap
    if not content:
        return {"error": "content is required"}
    log_audit(
        "AGENT_OBSERVATION",
        "INFO",
        f"[Phase13D] {content}",
        details={"tool": "record_observation"},
    )
    return {"recorded": True, "content_length": len(content), "timestamp": time.time()}


def _tool_get_cognitive_cost_summary(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Return total cognitive cost summary. Read-only."""
    return get_cognitive_cost_summary(agent_id=arguments.get("agent_id"))


def _tool_noop(arguments: Dict[str, Any]) -> Dict[str, Any]:  # pylint: disable=unused-argument
    """Explicit no-operation — used when the agent decides to wait."""
    return {"action": "noop", "timestamp": time.time()}


def _earn_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → survival-economy skills (earn_skills).

    Keeps the tools.py SECURITY CONTRACT intact: the earn skills are
    LOCAL-DB-ONLY (invoices/recipes) — no network, no signing, no wallet.
    """
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.earn_skills import register_earn_skills
        from agent_core.skills.registry import SkillRegistry
        register_earn_skills()  # idempotent
        return SkillRegistry().execute(skill_name, arguments)
    return _handler


def _market_signal_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → advisory market signals (read-only, local DB)."""
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.market_signal_skills import register_market_signal_skills
        from agent_core.skills.registry import SkillRegistry
        register_market_signal_skills()  # idempotent
        return SkillRegistry().execute(skill_name, arguments)
    return _handler


def _research_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → research skills.
    
    Allows network I/O guarded by strict SSRF protections.
    """
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.research_skills import register_research_skills
        from agent_core.skills.registry import SkillRegistry
        register_research_skills()  # idempotent
        return SkillRegistry().execute(skill_name, arguments)
    return _handler


def _lesson_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → lesson skills (lesson_skills).

    Keeps the tools.py SECURITY CONTRACT intact: the lesson skills are
    LOCAL-DB-ONLY (declarative lessons citing the hash-chained audit
    trail) — no network, no signing, no wallet.
    """
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.lesson_skills import register_lesson_skills
        from agent_core.skills.registry import SkillRegistry
        register_lesson_skills()  # idempotent
        return SkillRegistry().execute(skill_name, arguments)
    return _handler


def _bug_bounty_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → bug bounty skills (read-only scanning).
    
    SECURITY CONTRACT:
    - Read-only operations (no transactions sent, no state modified)
    - Whitelist-only scanning (public, verified contracts only)
    - No exploit execution (detection and reporting only)
    - Full audit trail for every scan
    """
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.bug_bounty import BugBountyScanner, SecurityError
        scanner = BugBountyScanner(chain=arguments.get("chain", "solana"))

        if skill_name == "scan_contract":
            try:
                result = scanner.scan_contract(
                    contract_address=arguments.get("contract_address", ""),
                    source_code=arguments.get("source_code"),
                )
                return result.to_dict()
            except SecurityError as exc:
                return {"error": str(exc)}
            except Exception as exc:  # noqa: BLE001 - fail-closed contract for tools
                return {"error": f"Bug bounty scan failed: {exc}"}

        if skill_name == "submit_finding":
            # Phase 2: Autonomous report submission to bug bounty platform
            import os
            try:
                from agent_core.skills.bug_bounty import (
                    ScanResult, Finding, Severity, SecurityError as _SecurityError
                )
                # Accept contract_address at top-level or nested in 'finding' dict
                finding = arguments.get("finding", {})
                contract_address = (
                    arguments.get("contract_address", "")
                    or (finding.get("contract_address", "") if isinstance(finding, dict) else "")
                )
                if not contract_address:
                    return {"error": "contract_address is required for submission"}

                # If the caller already declared a severity (agent triaged the finding),
                # honour it directly instead of re-scanning without source code.
                declared_severity = None
                if isinstance(finding, dict) and finding.get("severity"):
                    try:
                        declared_severity = Severity(finding["severity"].upper())
                    except (ValueError, AttributeError):
                        declared_severity = None

                if declared_severity is not None:
                    # Build a synthetic ScanResult from the declared finding.
                    synthetic_finding = Finding(
                        contract_address=contract_address,
                        chain=arguments.get("chain", "solana"),
                        vulnerability_type=finding.get("vulnerability_type", "agent_reported"),
                        cwe=finding.get("cwe", "CWE-000"),
                        severity=declared_severity,
                        description=finding.get("description", "Agent-reported finding."),
                        evidence=finding.get("evidence", "Provided by agent analysis."),
                        confidence=float(finding.get("confidence", 0.9)),
                    )
                    scan_result = ScanResult(
                        contract_address=contract_address,
                        chain=arguments.get("chain", "solana"),
                        scan_timestamp=time.time(),
                        findings=[synthetic_finding],
                        scan_duration_ms=0.0,
                        source="agent_reported",
                    )
                else:
                    # No severity declared: run a full scan to discover findings.
                    scan_result = scanner.scan_contract(
                        contract_address=contract_address,
                        source_code=arguments.get("source_code")
                    )

                wallet_address = os.getenv("AGENT_WALLET_ADDRESS", "mock_treasury_wallet")
                platform = arguments.get("platform", "cantina")

                submission_response = scanner.submit_to_platform(
                    scan_result=scan_result,
                    wallet_address=wallet_address,
                    platform=platform
                )

                return {
                    "status": "submitted",
                    "contract_address": contract_address,
                    "platform": platform,
                    "payout_wallet": wallet_address,
                    "response": submission_response,
                    "timestamp": time.time(),
                    "audit_trail": "logged"
                }
            except SecurityError as exc:
                return {"error": f"Submission blocked: {exc}"}
            except Exception as exc:
                return {"error": f"Submission failed: {exc}"}


        if skill_name == "get_bounty_status":
            return {
                "scanner_total_scans": scanner.total_scans,
                "cached_results": len(scanner.cached_results),
                "timestamp": time.time(),
            }

        return {"error": f"Unknown bug bounty action: {skill_name}"}
    return _handler


def _knowledge_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → canonical knowledge library skills."""
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.knowledge_skills import register_knowledge_skills
        from agent_core.skills.registry import SkillRegistry
        register_knowledge_skills()  # idempotent
        return SkillRegistry().execute(skill_name, arguments)
    return _handler


def _own_token_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → own token skills.
    
    SECURITY CONTRACT:
    - Provides access to create, view, and transfer the agent's own SPL token.
    - Transfer function returns a pending placeholder for multisig security.
    """
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.own_token_skills import register_own_token_skills
        from agent_core.skills.registry import SkillRegistry
        register_own_token_skills()  # idempotent
        return SkillRegistry().execute(skill_name, arguments)
    return _handler


def _cyber_defense_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → cyber defense skills (read-only security knowledge & triage)."""
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.cyber_defense_skills import register_cyber_defense_skills
        from agent_core.skills.registry import SkillRegistry
        register_cyber_defense_skills()  # idempotent
        return SkillRegistry().execute(skill_name, arguments)
    return _handler


def _city_quant_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → Conway City economy & quantitative math skills (read-only, local DB)."""
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.city_quant_skills import register_city_quant_skills
        from agent_core.skills.registry import SkillRegistry
        register_city_quant_skills()  # idempotent
        return SkillRegistry().execute(skill_name, arguments)
    return _handler


def _city_advanced_math_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → Institutional heavy math & quadratic governance skills (read-only)."""
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.city_advanced_math import register_city_advanced_math_skills
        from agent_core.skills.registry import SkillRegistry
        register_city_advanced_math_skills()  # idempotent
        return SkillRegistry().execute(skill_name, arguments)
    return _handler


def _founder_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → founder intelligence skills (read-only business validation)."""
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.founder_skills import register_founder_skills
        from agent_core.skills.registry import SkillRegistry
        register_founder_skills()  # idempotent
        return SkillRegistry().execute(skill_name, arguments)
    return _handler


def _structured_api_bridge(skill_name: str):
    """Bridge ALLOWED_TOOLS → Tier-1 structured HTTP JSON recipe skills (read-only, fail-closed)."""
    def _handler(arguments: Dict[str, Any]) -> Dict[str, Any]:
        from agent_core.skills.structured_api_skills import register_structured_api_skills
        from agent_core.skills.registry import SkillRegistry
        register_structured_api_skills()  # idempotent
        return SkillRegistry().execute(skill_name, arguments)
    return _handler


# ---------------------------------------------------------------------------
# Whitelist registry  {tool_name: callable}
# ---------------------------------------------------------------------------

ALLOWED_TOOLS: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "audit_balance":             _tool_audit_balance,
    "calculate_runway":          _tool_calculate_runway,
    "record_observation":        _tool_record_observation,
    "get_cognitive_cost_summary": _tool_get_cognitive_cost_summary,
    "noop":                      _tool_noop,
    # --- Knowledge Library (Phase COGN): canonical operational playbooks ---
    "consult_knowledge_library": _knowledge_bridge("consult_knowledge_library"),
    # --- Cyber Defense Skill (WhiteRabbitNeo defensive knowledge, read-only) ---
    "consult_cyber_defense":     _cyber_defense_bridge("consult_cyber_defense"),
    "triage_vulnerability":      _cyber_defense_bridge("triage_vulnerability"),
    "validate_prompt_safety":    _cyber_defense_bridge("validate_prompt_safety"),
    # --- Survival economy (Phase 37): earning + adaptation ---
    "check_earnings":            _earn_bridge("check_earnings"),
    "create_service_invoice":    _earn_bridge("create_service_invoice"),
    "deliver_work":              _earn_bridge("deliver_work"),
    "list_skills":               _earn_bridge("list_skills"),
    "learn_skill":               _earn_bridge("learn_skill"),
    # --- Bug Bounty (Phase R-EARN) ---
    "scan_contract":             _bug_bounty_bridge("scan_contract"),
    "submit_finding":            _bug_bounty_bridge("submit_finding"),
    "get_bounty_status":         _bug_bounty_bridge("get_bounty_status"),
    # --- Research capabilities (Phase 13H/14+) ---
    "web_research":              _research_bridge("web_research"),
    "list_structured_api_recipes": _structured_api_bridge("list_structured_api_recipes"),
    "query_structured_api":        _structured_api_bridge("query_structured_api"),
    # --- Advisory market signals (TradingAgents, imported by the operator) ---
    "read_market_signal":        _market_signal_bridge("read_market_signal"),
    # --- Lessons (Phase 40): learn from failure, declaratively ---
    "derive_lesson":             _lesson_bridge("derive_lesson"),
    "store_lesson":              _lesson_bridge("store_lesson"),
    "list_lessons":              _lesson_bridge("list_lessons"),
    # --- Own Token (Phase AUTONOMOUS-TOKEN) ---
    "get_own_token_status":      _own_token_bridge("get_own_token_status"),
    "create_own_token":          _own_token_bridge("create_own_token"),
    "transfer_own_token":        _own_token_bridge("transfer_own_token"),
    "monitor_token_market":      _own_token_bridge("monitor_token_market"),
    # --- Conway Sovereign City Economy & Quantitative Math (read-only, local DB) ---
    "inspect_city_economy":      _city_quant_bridge("inspect_city_economy"),
    "compute_city_economics":    _city_quant_bridge("compute_city_economics"),
    "score_community_proposals": _city_advanced_math_bridge("score_community_proposals"),
    "run_heavy_city_simulations": _city_advanced_math_bridge("run_heavy_city_simulations"),
    # --- Founder Intelligence Skills (Jakeschincariol/founder-skill, read-only validation) ---
    "founder_validate_idea":      _founder_bridge("founder_validate_idea"),
    "founder_assess_market_fit":  _founder_bridge("founder_assess_market_fit"),
    "founder_generate_brand_brief": _founder_bridge("founder_generate_brand_brief"),
    "founder_generate_ops_plan":  _founder_bridge("founder_generate_ops_plan"),
    "founder_run_consumer_panel": _founder_bridge("founder_run_consumer_panel"),
    "founder_compute_business_plan": _founder_bridge("founder_compute_business_plan"),
}



BLOCKED_TOOLS = frozenset({
    # Explicitly enumerate known dangerous tool names so tests can verify
    "shell", "subprocess", "exec", "eval",
    "SolanaUSDCTransferTool", "CodeExecutorTool",
    "WebScraperTool", "DataAnalysisTool",
    "broadcast", "sign_transaction", "wallet_transfer",
})


def _ensure_registry():
    """The process-wide SkillRegistry with every tool/skill registered (idempotent).

    This is the raw executor BELOW the policy boundary: production code runs
    tools through execute_tool; only skill-internal tests call it directly."""
    from agent_core.skills.registry import SkillRegistry
    from agent_core.skills.local_skills import register_local_skills
    
    registry = SkillRegistry()
    
    # Lazy initialization — IDEMPOTENT PER SKILL. The registry is a
    # process-wide singleton, so a single sentinel check ("system_status")
    # is not enough: if another module already registered the local skills,
    # the legacy tool wrappers would never be registered and every legacy
    # tool call would be blocked as unknown. Check each skill instead.
    if not registry.get_skill("system_status"):
        register_local_skills()

    from agent_core.skills.own_token_skills import register_own_token_skills
    register_own_token_skills()

    # Phase 37: survival-economy skills (earning + adaptation). Registered
    # BEFORE the legacy wrap loop so their rich schemas win.
    if not registry.get_skill("check_earnings"):
        from agent_core.skills.earn_skills import register_earn_skills
        register_earn_skills()

    # Phase 13H/14+: Research skills.
    if not registry.get_skill("web_research"):
        from agent_core.skills.research_skills import register_research_skills
        register_research_skills()

    if not registry.get_skill("query_structured_api"):
        from agent_core.skills.structured_api_skills import register_structured_api_skills
        register_structured_api_skills()

    if not registry.get_skill("read_market_signal"):
        from agent_core.skills.market_signal_skills import register_market_signal_skills
        register_market_signal_skills()

    # Phase 40: lesson skills (declarative lessons from the audit trail).
    if not registry.get_skill("derive_lesson"):
        from agent_core.skills.lesson_skills import register_lesson_skills
        register_lesson_skills()

    # Phase COGN: Canonical knowledge library skill
    if not registry.get_skill("consult_knowledge_library"):
        from agent_core.skills.knowledge_skills import register_knowledge_skills
        register_knowledge_skills()

    # Cyber Defense Skill: read-only security knowledge, triage, prompt safety
    if not registry.get_skill("consult_cyber_defense"):
        from agent_core.skills.cyber_defense_skills import register_cyber_defense_skills
        register_cyber_defense_skills()

    # Conway Sovereign City Economy & Quantitative Math Skills (read-only)
    if not registry.get_skill("inspect_city_economy"):
        from agent_core.skills.city_quant_skills import register_city_quant_skills
        register_city_quant_skills()

    # Institutional Heavy Quantitative Simulation & Quadratic Governance Skills (read-only)
    if not registry.get_skill("run_heavy_city_simulations"):
        from agent_core.skills.city_advanced_math import register_city_advanced_math_skills
        register_city_advanced_math_skills()

    # Founder Intelligence Skills: Hormozi/Thiel pre-launch validation suite (read-only)
    if not registry.get_skill("founder_validate_idea"):
        from agent_core.skills.founder_skills import register_founder_skills
        register_founder_skills()

    # Register legacy tools as skills to preserve compatibility
    from agent_core.skills.registry import Skill
    
    def _make_legacy_handler(name: str):
        def _handler(args):
            # Dynamic lookup to support test mocking
            return ALLOWED_TOOLS[name](args)
        return _handler
        
    for legacy_name in ALLOWED_TOOLS.keys():
        if not registry.get_skill(legacy_name):
            # Wrap legacy tool in Skill
            registry.register(Skill(
                name=legacy_name,
                version="1.0.0",
                description=f"Legacy tool: {legacy_name}",
                input_schema={"type": "object"},
                output_schema={"type": "object"},
                timeout_sec=5.0,
                permissions=[],
                handler=_make_legacy_handler(legacy_name)
            ))
    return registry


def execute_tool(tool_name: str, arguments: Dict[str, Any], *, clearance: Any = None,
                 task_type: str = "", agent_id: str = "", provenance: Optional[Any] = None,
                 is_authenticated: bool = False, authenticated_author: Optional[str] = None) -> Dict[str, Any]:
    """
    Execute a whitelisted tool via the SkillRegistry. Raises ``ToolBlockedError`` for any tool
    not in ALLOWED_TOOLS or in BLOCKED_TOOLS. Preserves backward compatibility.

    L-4 (2026-10): the per-tool policy is enforced HERE, at the tool boundary,
    for every caller. core.act() passes the ToolClearance of the decision it
    already evaluated; anything else (direct callers, learned-skill steps) is
    evaluated now, and only an explicit "allow" runs.
    """
    if tool_name in BLOCKED_TOOLS:
        raise ToolBlockedError(
            f"Tool '{tool_name}' is explicitly blocked."
        )
    if tool_name not in ALLOWED_TOOLS:
        # P2: checked here too, independently of the clearance — a clearance
        # is structural, so it must never open a non-whitelisted skill.
        raise ToolBlockedError(f"Policy deny: Tool '{tool_name}' not whitelisted.")

    from agent_core.policy_engine import clearance_matches, policy_engine

    if not clearance_matches(clearance, tool_name, arguments):
        verdict, reason = policy_engine.evaluate_tool(
            tool_name, dict(arguments or {}), task_type=task_type, agent_id=agent_id,
            provenance=provenance, is_authenticated=is_authenticated, authenticated_author=authenticated_author,
        )
        if verdict != "allow":
            raise ToolBlockedError(f"Policy {verdict}: {reason}")

    from agent_core.skills.registry import SkillBlockedError as RegBlocked

    registry = _ensure_registry()
    try:
        return registry.execute(tool_name, arguments, provenance=provenance)
    except RegBlocked as exc:
        # Re-raise as ToolBlockedError for legacy tests
        raise ToolBlockedError(f"Tool '{tool_name}' is not in the whitelist and cannot be executed.") from exc


class ToolBlockedError(Exception):
    """Raised when the agent attempts to use a non-whitelisted tool."""
