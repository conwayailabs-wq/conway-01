"""
policy/action_policy.py
=======================
Phase 27 — Centralized Action Policy Engine.

Centralizes the ALLOW / DENY / REQUIRE_APPROVAL decision for every tool call
proposed by the agent, following an explicit precedence:

    1. KILL SWITCH
    2. NETWORK POLICY
    3. SECURITY POLICY
    4. TOOL POLICY
    5. FINANCIAL POLICY
    6. HUMAN APPROVAL POLICY
    7. ALLOW

CONTRACT:
  - Fail-closed: any evaluation error -> DENY.
  - This engine NEVER executes tools, never signs, never broadcasts and
    never reads private key material.
  - It coexists with `policy/engine.py` (economic task authorization) and
    with the existing guardrails; it does NOT weaken any of them.
  - SOL_TRANSFER / USDC_TRANSFER are *recognized* but remain DENIED under the
    current configuration (DEVNET_AUTONOMY_ENABLED=false,
    ALLOW_ONCHAIN_BROADCAST=false, SIMULATION_MODE=true).
"""
from __future__ import annotations

import logging
import math
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from config import config
from agent_core.tools import ALLOWED_TOOLS, BLOCKED_TOOLS

_log = logging.getLogger(__name__)

# Decisions
ALLOW = "ALLOW"
DENY = "DENY"
REQUIRE_APPROVAL = "REQUIRE_APPROVAL"

# Canonical financial / network tool names (may appear in any case).
SOL_TRANSFER_TOOL = "SOL_TRANSFER"
USDC_TRANSFER_TOOL = "USDC_TRANSFER"
ONCHAIN_TOOLS = frozenset(
    {
        "sol_transfer",
        "usdc_transfer",
        "sol_transfer_checked",
        "transfer_funds",
        "wallet_transfer",
        "broadcast",
        "send_transaction",
        "confirm_transfer",
        SOL_TRANSFER_TOOL.lower(),
        USDC_TRANSFER_TOOL.lower(),
    }
)

_SEALED_KEYS = frozenset(
    {
        "private_key",
        "privatekey",
        "keypair",
        "secret",
        "mnemonic",
        "seed_phrase",
    }
)


@dataclass
class PolicyDecision:
    """Structured outcome of a single policy evaluation."""

    decision: str = ALLOW
    reason: str = ""
    rule_id: str = ""
    risk_level: str = "low"
    requires_approval: bool = False
    action_id: str = ""
    financial_effect: bool = False
    network_effect: bool = False

    def __bool__(self) -> bool:
        return self.decision == ALLOW

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def is_financial_action(tool: str) -> bool:
    """Return True when the tool name is a real money/token movement."""
    norm = (tool or "").strip().lower()
    return norm in ONCHAIN_TOOLS or norm in {SOL_TRANSFER_TOOL.lower(), USDC_TRANSFER_TOOL.lower()}


def is_network_action(tool: str) -> bool:
    norm = (tool or "").strip().lower()
    return norm in ONCHAIN_TOOLS or "broadcast" in norm or "send_" in norm


_INVALID_AMOUNT = object()


def _extract_amount(args: Optional[Dict[str, Any]]) -> Any:
    if not isinstance(args, dict):
        return None
    for key in ("amount", "amount_usd", "lamports", "usdc_amount", "value"):
        if key in args:
            raw = args[key]
            if isinstance(raw, bool):
                return _INVALID_AMOUNT
            try:
                num = float(raw)
            except (TypeError, ValueError):
                return _INVALID_AMOUNT
            if not math.isfinite(num):
                return _INVALID_AMOUNT
            return num
    return None


class ActionPolicyEngine:
    """
    Centralized tool-call policy. Evaluates an ActionProposal and returns a
    PolicyDecision. First matching rule in the precedence order wins.
    """

    def __init__(self, cfg: Any = None) -> None:
        self.cfg = cfg if cfg is not None else config

    # ------------------------------------------------------------------
    # Rule helpers (each returns a PolicyDecision or None to keep evaluating)
    # ------------------------------------------------------------------

    def _rule_kill_switch(self, proposal: Any, financial: bool, network: bool) -> Optional[PolicyDecision]:
        """1. KILL SWITCH — autonomy disabled must block any financial/network action."""
        if not (financial or network):
            return None
        if not bool(getattr(self.cfg, "DEVNET_AUTONOMY_ENABLED", False)):
            return PolicyDecision(
                decision=DENY,
                reason="DEVNET_AUTONOMY_ENABLED=false (kill switch): financial/network action blocked.",
                rule_id="kill_switch_autonomy_disabled",
                risk_level="critical",
                action_id=proposal.action_id,
                financial_effect=financial,
                network_effect=network,
            )
        return None

    def _rule_network(self, proposal: Any, network: bool) -> Optional[PolicyDecision]:
        """2. NETWORK POLICY — broadcast off, mainnet never."""
        if not network:
            return None
        if not bool(getattr(self.cfg, "ALLOW_ONCHAIN_BROADCAST", False)):
            return PolicyDecision(
                decision=DENY,
                reason="ALLOW_ONCHAIN_BROADCAST=false: on-chain action blocked.",
                rule_id="network_broadcast_off",
                risk_level="critical",
                action_id=proposal.action_id,
                network_effect=True,
            )
        net = (getattr(self.cfg, "NETWORK", "solana-devnet") or "").lower()
        if "mainnet" in net:
            return PolicyDecision(
                decision=DENY,
                reason="MAINNET blocked by network policy.",
                rule_id="network_mainnet_blocked",
                risk_level="critical",
                action_id=proposal.action_id,
                network_effect=True,
            )
        return None

    def _rule_security(self, proposal: Any) -> Optional[PolicyDecision]:
        """3. SECURITY POLICY — sign/key access and injection attempts are DENIED."""
        tool = (proposal.tool or "").lower()
        args = proposal.arguments or {}
        if "sign" in tool:
            return PolicyDecision(
                decision=DENY,
                reason=f"Signing action '{proposal.tool}' is forbidden.",
                rule_id="security_signing_forbidden",
                risk_level="critical",
                action_id=proposal.action_id,
            )
        for key, value in args.items():
            lk = key.lower()
            if lk in _SEALED_KEYS:
                return PolicyDecision(
                    decision=DENY,
                    reason=f"Secret material in arguments key '{key}' is forbidden.",
                    rule_id="security_sealed_key_rejected",
                    risk_level="critical",
                    action_id=proposal.action_id,
                )
            if isinstance(value, str) and any(
                token in value.lower() for token in _SEALED_KEYS
            ):
                return PolicyDecision(
                    decision=DENY,
                    reason="Secret-like content detected in arguments.",
                    rule_id="security_sealed_content_rejected",
                    risk_level="critical",
                    action_id=proposal.action_id,
                )
        if getattr(proposal, "origin", "planner") in ("external", "tool_output", "unknown"):
            return PolicyDecision(
                decision=DENY,
                reason=f"Untrusted origin '{getattr(proposal, 'origin', 'unknown')}' cannot drive tool execution.",
                rule_id="security_untrusted_origin",
                risk_level="high",
                action_id=proposal.action_id,
            )
        return None

    def _rule_tool(self, proposal: Any) -> Optional[PolicyDecision]:
        """4. TOOL POLICY — whitelist is the only source of truth."""
        tool = (proposal.tool or "").strip()
        if tool in BLOCKED_TOOLS:
            return PolicyDecision(
                decision=DENY,
                reason=f"Tool '{tool}' is explicitly blocked.",
                rule_id="tool_blocked_list",
                risk_level="critical",
                action_id=proposal.action_id,
            )
        if tool not in ALLOWED_TOOLS:
            if is_financial_action(tool) or is_network_action(tool):
                return PolicyDecision(
                    decision=DENY,
                    reason=f"On-chain action '{tool}' is not whitelisted.",
                    rule_id="tool_onchain_not_whitelisted",
                    risk_level="critical",
                    action_id=proposal.action_id,
                )
            return PolicyDecision(
                decision=DENY,
                reason=f"Tool '{tool}' is not in ALLOWED_TOOLS.",
                rule_id="tool_not_in_whitelist",
                risk_level="high",
                action_id=proposal.action_id,
            )
        return None


    def _rule_financial(self, proposal: Any, financial: bool) -> Optional[PolicyDecision]:
        """5. FINANCIAL POLICY — amounts, simulation and phase-27 block."""
        if not financial:
            return None
        args = proposal.arguments or {}

        amount = _extract_amount(args)
        if amount is _INVALID_AMOUNT:
            return PolicyDecision(
                decision=DENY,
                reason="Invalid non-finite or boolean amount.",
                rule_id="financial_invalid_amount",
                risk_level="critical",
                action_id=proposal.action_id,
                financial_effect=True,
            )
        if amount is not None and amount <= 0:
            return PolicyDecision(
                decision=DENY,
                reason=f"Invalid amount {amount} <= 0.",
                rule_id="financial_invalid_amount",
                risk_level="critical",
                action_id=proposal.action_id,
                financial_effect=True,
            )
        raw_per_tx = getattr(self.cfg, "PER_TX_LIMIT_USD", 5.0)
        if isinstance(raw_per_tx, bool):
            per_tx = 0.0
        else:
            try:
                per_tx = float(raw_per_tx if raw_per_tx is not None else 0.0)
                if not math.isfinite(per_tx) or per_tx < 0.0:
                    per_tx = 0.0
            except (TypeError, ValueError):
                per_tx = 0.0
        if amount is not None and amount > per_tx:
            return PolicyDecision(
                decision=DENY,
                reason=f"Amount {amount} exceeds PER_TX_LIMIT_USD={per_tx}.",
                rule_id="financial_per_tx_limit",
                risk_level="critical",
                action_id=proposal.action_id,
                financial_effect=True,
            )

        # Phase 27: SOL_TRANSFER / USDC_TRANSFER remain blocked unless
        # autonomy + onchain are both explicitly enabled, in which case
        # human approval policy (rule 6) governs the decision.
        if is_financial_action(proposal.tool):
            autonomy_enabled = bool(getattr(self.cfg, "DEVNET_AUTONOMY_ENABLED", False))
            onchain_enabled = bool(getattr(self.cfg, "ALLOW_ONCHAIN_BROADCAST", False))
            if not (autonomy_enabled and onchain_enabled):
                return PolicyDecision(
                    decision=DENY,
                    reason=(
                        f"Financial action '{proposal.tool}' is blocked in Phase 27: "
                        "no on-chain spending is authorized."
                    ),
                    rule_id="financial_phase27_blocked",
                    risk_level="critical",
                    action_id=proposal.action_id,
                    financial_effect=True,
                )
        return None

    def _rule_human_approval(self, proposal: Any, financial: bool) -> Optional[PolicyDecision]:
        """6. HUMAN APPROVAL POLICY — high-risk or financial proposals require approval."""
        risk = (proposal.risk_level or "low").lower()
        requires = bool(getattr(self.cfg, "REQUIRE_HUMAN_APPROVAL", True))
        if not requires:
            return None
        if financial or risk in ("high", "critical"):
            return PolicyDecision(
                decision=REQUIRE_APPROVAL,
                reason="Human approval required before execution.",
                rule_id="human_approval_required",
                risk_level=risk,
                requires_approval=True,
                action_id=proposal.action_id,
                financial_effect=financial,
                network_effect=bool(getattr(proposal, "network_effect", False)),
            )
        return None

    # ------------------------------------------------------------------
    # Classification helpers (used by the planner too)
    # ------------------------------------------------------------------

    def classify(self, tool: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        norm = (tool or "").strip().lower()
        financial = is_financial_action(tool)
        network = is_network_action(tool)
        if financial or network:
            risk = "critical"
        elif norm in BLOCKED_TOOLS or norm not in {t.lower() for t in ALLOWED_TOOLS}:
            risk = "high"
        else:
            risk = "low"
        return {
            "financial_effect": financial,
            "network_effect": network,
            "risk_level": risk,
        }


# ------------------------------------------------------------------
    # Main entrypoint — fail-closed
    # ------------------------------------------------------------------

    def evaluate(self, proposal: Any, context: Any = None) -> PolicyDecision:
        """Evaluate a single ActionProposal. Any unexpected error -> DENY."""
        try:
            return self._evaluate(proposal)
        except Exception as exc:
            _log.warning("policy evaluation failed (fail-closed DENY): %s", exc)
            return PolicyDecision(
                decision=DENY,
                reason=f"Policy evaluation error (fail-closed): {exc}",
                rule_id="policy_evaluation_error",
                risk_level="critical",
                action_id=getattr(proposal, "action_id", ""),
            )

    def _evaluate(self, proposal: Any) -> PolicyDecision:
        if proposal is None:
            return PolicyDecision(
                decision=DENY,
                reason="No proposal to evaluate.",
                rule_id="policy_missing_proposal",
                risk_level="critical",
            )
        classification = self.classify(proposal.tool, proposal.arguments)

        # Honour explicit flags; otherwise fall back to classification.
        if getattr(proposal, "financial_effect", None) is None:
            proposal.financial_effect = classification["financial_effect"]
        if getattr(proposal, "network_effect", None) is None:
            proposal.network_effect = classification["network_effect"]
        if not getattr(proposal, "risk_level", None):
            proposal.risk_level = classification["risk_level"]

        financial = bool(proposal.financial_effect)
        network = bool(proposal.network_effect)

        # Precedence 1..6 (first match wins). Each rule declares a narrow
        # signature, so they are invoked explicitly — no identity matching.
        for rule_call in (
            lambda: self._rule_kill_switch(proposal, financial, network),
            lambda: self._rule_network(proposal, network),
            lambda: self._rule_security(proposal),
            lambda: self._rule_tool(proposal),
            lambda: self._rule_financial(proposal, financial),
            lambda: self._rule_human_approval(proposal, financial),
        ):
            decision = rule_call()
            if decision is not None:
                return decision

        risk = (proposal.risk_level or "low").lower()
        return PolicyDecision(
            decision=ALLOW,
            reason="All policy rules satisfied.",
            rule_id="allow",
            risk_level=risk,
            action_id=proposal.action_id,
            financial_effect=financial,
            network_effect=network,
        )