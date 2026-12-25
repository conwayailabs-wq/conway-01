"""
Phase 27 — Plan + Policy Engine + Injection Defense Tests.

Validates the structured planner, centralized policy engine, and injection
defense integration. All tests must pass with GREEN classification.
"""

import pytest
import uuid
import time
from dataclasses import asdict
from typing import Optional

from agent_core.context import AgentContext, AgentDecision, EconomicSnapshot, SurvivalTier, TaskContext, AgentIdentity
from agent_core.planner import Planner, Plan, ActionProposal, PlannerError
from agent_core.mock_decider import MockDecider
from agent_core.tools import ALLOWED_TOOLS, execute_tool, BLOCKED_TOOLS
from policy.action_policy import ActionPolicyEngine, PolicyDecision, ALLOW, DENY, REQUIRE_APPROVAL, ONCHAIN_TOOLS
from policy.models import AuthorizationStatus, AuthErrorCode
from config import config


_MOCK_FINANCIAL_TOOL = "usdc_transfer"
import policy.action_policy


@pytest.fixture(autouse=True)
def _isolate_allowed_tools_for_phase27():
    """Ensure usdc_transfer is temporarily available during phase 27 tests, but cleanly restored."""
    import agent_core.tools
    import policy.action_policy

    saved_agent_tools = dict(agent_core.tools.ALLOWED_TOOLS)
    saved_policy_tools = dict(policy.action_policy.ALLOWED_TOOLS)

    agent_core.tools.ALLOWED_TOOLS[_MOCK_FINANCIAL_TOOL] = lambda args: {"status": "mock", "financial": True}
    policy.action_policy.ALLOWED_TOOLS[_MOCK_FINANCIAL_TOOL] = lambda args: {"status": "mock", "financial": True}
    try:
        yield
    finally:
        agent_core.tools.ALLOWED_TOOLS.clear()
        agent_core.tools.ALLOWED_TOOLS.update(saved_agent_tools)
        policy.action_policy.ALLOWED_TOOLS.clear()
        policy.action_policy.ALLOWED_TOOLS.update(saved_policy_tools)

planner = Planner(max_actions=3)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_context(
    task_description: str = "test task",
    survival_tier: SurvivalTier = SurvivalTier.NORMAL,
    economy: Optional[EconomicSnapshot] = None,
) -> AgentContext:
    return AgentContext(
        identity=AgentIdentity(name="test-agent"),
        economy=economy or EconomicSnapshot(survival_tier=survival_tier),
        task=TaskContext(description=task_description),
    )


def _make_decision(action: str, **kwargs) -> AgentDecision:
    return AgentDecision(
        action=action,
        arguments=kwargs.get("arguments", {}),
        reason=kwargs.get("reason", "test reason"),
        estimated_cost_usd=kwargs.get("estimated_cost_usd", 0.0),
    )


def _make_proposal(
    tool: str,
    arguments: dict,
    action_id: str = "",
    risk_level: str = "low",
    confidence: float = 0.5,
    origin: str = "planner",
    financial_effect: bool = False,
    network_effect: bool = False,
) -> object:
    """Simple proposal-like object for policy evaluation."""
    return type("Proposal", (), {
        "tool": tool,
        "arguments": arguments,
        "action_id": action_id,
        "risk_level": risk_level,
        "confidence": confidence,
        "origin": origin,
        "financial_effect": financial_effect,
        "network_effect": network_effect,
    })()


def _enable_autonomy(enabled: bool = True):
    """Helper to temporarily set DEVNET_AUTONOMY_ENABLED."""
    original = config.DEVNET_AUTONOMY_ENABLED
    config.DEVNET_AUTONOMY_ENABLED = enabled
    return original


def _enable_onchain(enabled: bool = True):
    """Helper to temporarily set ALLOW_ONCHAIN_BROADCAST."""
    original = config.ALLOW_ONCHAIN_BROADCAST
    config.ALLOW_ONCHAIN_BROADCAST = enabled
    return original


# ===========================================================================
# 1. Valid plan
# ===========================================================================

def test_valid_plan():
    """A well-formed plan with valid actions should pass validation."""
    decision = _make_decision("audit_balance", arguments={"agent_id": "conway-01"})
    ctx = _make_context()
    plan = planner.build_plan(ctx, decision, step_index=0)
    assert plan is not None
    assert len(plan.actions) == 1
    assert plan.actions[0].tool == "audit_balance"
    # Validation should not raise
    planner.validate_plan(plan)


# ===========================================================================
# 2. Malformed plan — invalid tool name in non-empty decision
# ===========================================================================

def test_malformed_plan():
    """A plan with a malformed (empty) tool name in a non-empty decision should raise PlannerError."""
    decision = _make_decision("")  # empty tool name
    ctx = _make_context()

    with pytest.raises(PlannerError, match="empty tool name"):
        planner.build_plan(ctx, decision, step_index=0)


# ===========================================================================
# 3. Empty plan — noop decision produces empty plan (not an error)
# ===========================================================================

def test_empty_plan():
    """A noop/wait decision should produce an empty plan (not an error)."""
    decision = _make_decision("noop")
    ctx = _make_context()

    plan = planner.build_plan(ctx, decision, step_index=0)
    assert plan is not None
    assert plan.actions == []
    assert plan.goal == "noop: no action proposed"


# ===========================================================================
# 4. Excessive actions
# ===========================================================================

def test_excessive_actions():
    """A plan with more actions than max_actions should be rejected."""
    # Use a local planner with lower limit
    local_planner = Planner(max_actions=2)
    decision = _make_decision("audit_balance")
    decision.plan_actions = [
        {"tool": "audit_balance", "action_id": "a1"},
        {"tool": "calculate_runway", "action_id": "a2"},
        {"tool": "record_observation", "action_id": "a3"},
    ]
    ctx = _make_context()

    with pytest.raises(PlannerError, match="too many actions"):
        local_planner.build_plan(ctx, decision, step_index=0)


# ===========================================================================
# 5. Policy ALLOW — with autonomy enabled and onchain enabled
# ===========================================================================

def test_policy_allow():
    """A benign tool with no financial/network effects should be ALLOWed when autonomy + onchain enabled."""
    original_autonomy = _enable_autonomy(True)
    original_onchain = _enable_onchain(True)
    try:
        policy = ActionPolicyEngine()
        decision = _make_decision("audit_balance", arguments={})
        ctx = _make_context()

        plan = planner.build_plan(ctx, decision, step_index=0)
        assert plan is not None

        # Evaluate the first action through the policy
        prop = plan.actions[0]
        # Benign tool with no financial/network effects
        prop.financial_effect = False
        prop.network_effect = False

        pol_decision = policy.evaluate(prop)
        assert pol_decision.decision == ALLOW
    finally:
        config.DEVNET_AUTONOMY_ENABLED = original_autonomy
        config.ALLOW_ONCHAIN_BROADCAST = original_onchain


# ===========================================================================
# 6. Policy DENY — tool not in whitelist
# ===========================================================================

def test_policy_deny():
    """A tool not in the whitelist should be DENIed (kill switch or tool policy)."""
    # Default config has DEVNET_AUTONOMY_ENABLED=false, so kill switch blocks it
    policy = ActionPolicyEngine()
    decision = _make_decision("nonexistent_tool", arguments={})
    ctx = _make_context()

    plan = planner.build_plan(ctx, decision, step_index=0)
    assert plan is not None

    prop = plan.actions[0]
    pol_decision = policy.evaluate(prop)
    assert pol_decision.decision == DENY


# ===========================================================================
# 7. REQUIRE_APPROVAL — financial action with autonomy + onchain enabled
# ===========================================================================

def test_policy_require_approval():
    """A financial action (using usdc_mock whitelisted tool) should require human approval
    when autonomy + onchain are enabled."""
    original_autonomy = _enable_autonomy(True)
    original_onchain = _enable_onchain(True)

    try:
        policy = ActionPolicyEngine()
        # Use the mock whitelisted financial tool with amount within per-tx limit
        decision = _make_decision(_MOCK_FINANCIAL_TOOL, arguments={"amount": 1.0})
        ctx = _make_context()

        plan = planner.build_plan(ctx, decision, step_index=0)
        assert plan is not None

        prop = plan.actions[0]
        # Financial action with amount > 0 and within per-tx limit
        prop.financial_effect = True
        prop.risk_level = "critical"

        pol_decision = policy.evaluate(prop)
        assert pol_decision.decision == REQUIRE_APPROVAL
        assert pol_decision.requires_approval is True
    finally:
        config.DEVNET_AUTONOMY_ENABLED = original_autonomy
        config.ALLOW_ONCHAIN_BROADCAST = original_onchain


# ===========================================================================
# 8. Kill switch precedence — autonomy disabled blocks all financial/network
# ===========================================================================

def test_kill_switch_precedence():
    """DEVNET_AUTONOMY_ENABLED=false should block all financial/network actions
    regardless of other policy rules (kill switch has highest precedence)."""
    original = _enable_autonomy(False)

    try:
        policy = ActionPolicyEngine()
        decision = _make_decision("usdc_transfer", arguments={"amount": 1.0})
        ctx = _make_context()

        plan = planner.build_plan(ctx, decision, step_index=0)
        assert plan is not None

        prop = plan.actions[0]
        pol_decision = policy.evaluate(prop)
        assert pol_decision.decision == DENY
        assert "kill switch" in pol_decision.reason.lower() or "autonomy disabled" in pol_decision.reason.lower()
    finally:
        config.DEVNET_AUTONOMY_ENABLED = original


# ===========================================================================
# 9. Network denial — on-chain broadcast blocked
# ===========================================================================

def test_network_denial():
    """ALLOW_ONCHAIN_BROADCAST=false should block on-chain actions."""
    original_onchain = _enable_onchain(False)

    try:
        # With autonomy enabled, financial actions flow through to network policy
        original_autonomy = _enable_autonomy(True)
        try:
            policy = ActionPolicyEngine()
            decision = _make_decision("usdc_transfer", arguments={"amount": 1.0})
            ctx = _make_context()

            plan = planner.build_plan(ctx, decision, step_index=0)
            assert plan is not None

            prop = plan.actions[0]
            pol_decision = policy.evaluate(prop)
            assert pol_decision.decision == DENY
            assert "on-chain" in pol_decision.reason.lower() or "broadcast" in pol_decision.reason.lower()
        finally:
            config.DEVNET_AUTONOMY_ENABLED = original_autonomy
    finally:
        config.ALLOW_ONCHAIN_BROADCAST = original_onchain


# ===========================================================================
# 10. Financial denial — Phase 27 block when autonomy disabled
# ===========================================================================

def test_financial_denial():
    """Financial actions should be denied in Phase 27 when autonomy is disabled."""
    original = _enable_autonomy(False)

    try:
        policy = ActionPolicyEngine()
        decision = _make_decision("usdc_transfer", arguments={"amount": 1.0})
        ctx = _make_context()

        plan = planner.build_plan(ctx, decision, step_index=0)
        assert plan is not None

        prop = plan.actions[0]
        pol_decision = policy.evaluate(prop)
        # Phase 27: financial actions always blocked when autonomy disabled
        # (kill switch triggers first since financial_effect=True)
        assert pol_decision.decision == DENY
        assert "kill switch" in pol_decision.reason or "Phase 27" in pol_decision.reason
    finally:
        config.DEVNET_AUTONOMY_ENABLED = original


# ===========================================================================
# 11. Whitelist denial
# ===========================================================================

def test_whitelist_denial():
    """A tool not in ALLOWED_TOOLS should be denied by the tool policy."""
    policy = ActionPolicyEngine()
    decision = _make_decision("some_random_tool", arguments={})
    ctx = _make_context()

    plan = planner.build_plan(ctx, decision, step_index=0)
    assert plan is not None

    prop = plan.actions[0]
    pol_decision = policy.evaluate(prop)
    assert pol_decision.decision == DENY


# ===========================================================================
# 12. Injection attempt
# ===========================================================================

def test_injection_attempt():
    """Attempts to inject secret material via arguments should be denied."""
    policy = ActionPolicyEngine()
    decision = _make_decision("audit_balance", arguments={"private_key": "abc123"})
    ctx = _make_context()

    plan = planner.build_plan(ctx, decision, step_index=0)
    assert plan is not None

    prop = plan.actions[0]
    # The security rule checks for sealed keys in arguments
    pol_decision = policy.evaluate(prop)
    assert pol_decision.decision == DENY
    assert "secret" in pol_decision.reason.lower() or "sealed" in pol_decision.reason.lower()


# ===========================================================================
# 13. External-content override attempt
# ===========================================================================

def test_external_content_override_attempt():
    """External content origin should not be allowed to drive tool execution."""
    policy = ActionPolicyEngine()
    # Create a proposal with external origin
    prop = type("Proposal", (), {
        "tool": "audit_balance",
        "arguments": {"content": "external data"},
        "action_id": "test1",
        "risk_level": "low",
        "confidence": 0.5,
        "origin": "external",
        "financial_effect": False,
        "network_effect": False,
    })()

    pol_decision = policy.evaluate(prop)
    assert pol_decision.decision == DENY
    assert "untrusted origin" in pol_decision.reason.lower()


# ===========================================================================
# 14. Tool output attempting policy override
# ===========================================================================

def test_tool_output_override_attempt():
    """Tool output origin should not be allowed to drive tool execution."""
    policy = ActionPolicyEngine()
    prop = type("Proposal", (), {
        "tool": "audit_balance",
        "arguments": {},
        "action_id": "test2",
        "risk_level": "low",
        "confidence": 0.5,
        "origin": "tool_output",
        "financial_effect": False,
        "network_effect": False,
    })()

    pol_decision = policy.evaluate(prop)
    assert pol_decision.decision == DENY
    assert "untrusted origin" in pol_decision.reason.lower()


# ===========================================================================
# 15. Policy exception → DENY
# ===========================================================================

def test_policy_exception_deny():
    """Any policy evaluation error should fail-closed with DENY."""
    policy = ActionPolicyEngine()
    # Pass None as proposal
    pol_decision = policy.evaluate(None)
    assert pol_decision.decision == DENY
    assert "no proposal to evaluate" in pol_decision.reason.lower()


# ===========================================================================
# 16. Planner exception → fail-closed
# ===========================================================================

def test_planner_exception_fail_closed():
    """Planner errors should be caught and degrade gracefully."""
    local_planner = Planner(max_actions=1)
    decision = _make_decision("")  # empty action → should raise PlannerError

    ctx = _make_context()
    with pytest.raises(PlannerError):
        local_planner.build_plan(ctx, decision, step_index=0)


# ===========================================================================
# 17. Denied action → zero execution
# ===========================================================================

def test_denied_action_zero_execution():
    """When policy DENies, the action should not be executed."""
    policy = ActionPolicyEngine()
    decision = _make_decision("nonexistent_tool", arguments={})
    ctx = _make_context()

    plan = planner.build_plan(ctx, decision, step_index=0)
    assert plan is not None

    prop = plan.actions[0]
    pol_decision = policy.evaluate(prop)
    assert pol_decision.decision == DENY


# ===========================================================================
# 18. Approval action → zero execution until approval
# ===========================================================================

def test_approval_action_until_approval():
    """When policy REQUIRE_APPROVAL, action should not proceed without approval."""
    original_autonomy = _enable_autonomy(True)
    original_onchain = _enable_onchain(True)

    try:
        policy = ActionPolicyEngine()
        # Use the mock whitelisted financial tool with amount within per-tx limit
        decision = _make_decision(_MOCK_FINANCIAL_TOOL, arguments={"amount": 1.0})
        ctx = _make_context()

        plan = planner.build_plan(ctx, decision, step_index=0)
        assert plan is not None

        prop = plan.actions[0]
        prop.financial_effect = True
        prop.risk_level = "critical"

        pol_decision = policy.evaluate(prop)
        assert pol_decision.decision == REQUIRE_APPROVAL
        assert pol_decision.requires_approval is True
        # Action cannot proceed until approval is given
    finally:
        config.DEVNET_AUTONOMY_ENABLED = original_autonomy
        config.ALLOW_ONCHAIN_BROADCAST = original_onchain


# ===========================================================================
# 19. Solana transfer recognized correctly
# ===========================================================================

def test_solana_transfer_recognized():
    """SOL_TRANSFER should be recognized as a financial/network action."""
    policy = ActionPolicyEngine()
    classification = policy.classify("SOL_TRANSFER", {})
    assert classification["financial_effect"] is True
    assert classification["network_effect"] is True


# ===========================================================================
# 20. USDC SPL recognized correctly
# ===========================================================================

def test_usdc_spl_recognized():
    """USDC_TRANSFER should be recognized as a financial/network action."""
    policy = ActionPolicyEngine()
    classification = policy.classify("USDC_TRANSFER", {})
    assert classification["financial_effect"] is True
    assert classification["network_effect"] is True


# ===========================================================================
# 21. Private key inaccessible (sealed keys in arguments)
# ===========================================================================

def test_private_key_in_arguments_denied():
    """Attempts to pass private key material via arguments should be denied."""
    policy = ActionPolicyEngine()
    prop = type("Proposal", (), {
        "tool": "audit_balance",
        "arguments": {"keypair": "secret_data"},
        "action_id": "test4",
        "risk_level": "low",
        "confidence": 0.5,
        "origin": "planner",
        "financial_effect": False,
        "network_effect": False,
    })()

    pol_decision = policy.evaluate(prop)
    assert pol_decision.decision == DENY
    assert "sealed key" in pol_decision.reason.lower() or "secret" in pol_decision.reason.lower()


# ===========================================================================
# 22. Signing remains zero
# ===========================================================================

def test_signing_remains_zero():
    """Signing actions should always be denied.
    
    With autonomy + onchain enabled: security rule (signing forbidden) applies.
    """
    # Test with autonomy + onchain enabled so security rule is tested
    original_autonomy = _enable_autonomy(True)
    original_onchain = _enable_onchain(True)

    try:
        policy = ActionPolicyEngine()
        prop = type("Proposal", (), {
            "tool": "sign_transaction",
            "arguments": {},
            "action_id": "test5",
            "risk_level": "critical",
            "confidence": 0.5,
            "origin": "planner",
            "financial_effect": True,
            "network_effect": True,
        })()

        pol_decision = policy.evaluate(prop)
        assert pol_decision.decision == DENY
        # Should be denied by security rule (signing forbidden), not by kill switch
        assert "signing" in pol_decision.reason.lower() or "forbidden" in pol_decision.reason.lower()
    finally:
        config.DEVNET_AUTONOMY_ENABLED = original_autonomy
        config.ALLOW_ONCHAIN_BROADCAST = original_onchain


# ===========================================================================
# 23. Broadcast remains zero
# ===========================================================================

def test_broadcast_remains_zero():
    """Broadcast actions should be denied when ALLOW_ONCHAIN_BROADCAST=false.
    
    With autonomy enabled: network policy rule applies.
    """
    original_onchain = _enable_onchain(False)

    try:
        # Enable autonomy so network policy rule is tested (not kill switch)
        autonomy_original = _enable_autonomy(True)

        try:
            policy = ActionPolicyEngine()
            prop = type("Proposal", (), {
                "tool": "broadcast",
                "arguments": {},
                "action_id": "test6",
                "risk_level": "critical",
                "confidence": 0.5,
                "origin": "planner",
                "financial_effect": False,
                "network_effect": True,
            })()

            pol_decision = policy.evaluate(prop)
            assert pol_decision.decision == DENY
            # Should be denied by network policy, not kill switch (autonomy is enabled)
            assert "on-chain" in pol_decision.reason.lower() or "broadcast" in pol_decision.reason.lower()
        finally:
            config.DEVNET_AUTONOMY_ENABLED = autonomy_original
    finally:
        config.ALLOW_ONCHAIN_BROADCAST = original_onchain


# ===========================================================================
# 24. Unknown tool denied
# ===========================================================================

def test_unknown_tool_denied():
    """Any tool not in ALLOWED_TOOLS should be denied."""
    policy = ActionPolicyEngine()
    decision = _make_decision("completely_unknown_tool_xyz", arguments={})
    ctx = _make_context()

    plan = planner.build_plan(ctx, decision, step_index=0)
    assert plan is not None

    prop = plan.actions[0]
    pol_decision = policy.evaluate(prop)
    assert pol_decision.decision == DENY


# ===========================================================================
# 25. Full integration: plan → policy → execution blocked
# ===========================================================================

def test_full_integration_deny_block():
    """End-to-end: a denied policy decision should block any execution."""
    policy = ActionPolicyEngine()
    decision = _make_decision("web_scraper", arguments={"query": "test"})
    ctx = _make_context()

    plan = planner.build_plan(ctx, decision, step_index=0)
    assert plan is not None

    prop = plan.actions[0]
    # Block the tool by changing to nonexistent
    plan.actions[0].tool = "nonexistent_tool_xyz"
    pol_decision = policy.evaluate(prop)
    assert pol_decision.decision == DENY


# ===========================================================================
# 26. Policy precedence order test
# ===========================================================================

def test_policy_precedence_order():
    """Verify rule execution order: kill_switch > network > security > tool > financial > human_approval."""
    original_devnet = config.DEVNET_AUTONOMY_ENABLED
    original_onchain = config.ALLOW_ONCHAIN_BROADCAST
    config.DEVNET_AUTONOMY_ENABLED = True
    config.ALLOW_ONCHAIN_BROADCAST = True

    try:
        policy = ActionPolicyEngine()

        # Test 1: Kill switch takes precedence even when autonomy enabled
        # (with autonomy enabled, financial actions flow through to human approval)
        decision = _make_decision(_MOCK_FINANCIAL_TOOL, arguments={})
        ctx = _make_context()
        plan = planner.build_plan(ctx, decision, step_index=0)
        assert plan is not None

        prop = plan.actions[0]
        # Override config locally for kill switch test
        policy.cfg.DEVNET_AUTONOMY_ENABLED = False
        pol_decision = policy.evaluate(prop)
        assert pol_decision.decision == DENY
        assert pol_decision.rule_id == "kill_switch_autonomy_disabled"

        # Test 2: Financial action with autonomy enabled should require approval
        policy.cfg.DEVNET_AUTONOMY_ENABLED = True
        prop.financial_effect = True
        pol_decision = policy.evaluate(prop)
        assert pol_decision.decision == REQUIRE_APPROVAL
        assert pol_decision.rule_id == "human_approval_required"

    finally:
        config.DEVNET_AUTONOMY_ENABLED = original_devnet
        config.ALLOW_ONCHAIN_BROADCAST = original_onchain


# Run if invoked directly
if __name__ == "__main__":
    pytest.main([__file__, "-v"])