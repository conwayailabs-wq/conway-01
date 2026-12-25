"""Commercial packaging for Conway SaaS. Not an investment product."""

from __future__ import annotations

from typing import Any, Dict, List


FORBIDDEN_PATHS: List[Dict[str, str]] = [
    {
        "id": "mainnet_autonomous_profit",
        "title": "Enable Mainnet and let the agent earn on its own",
        "reason": "No custody, soak, multisig, nor compliance.",
    },
    {
        "id": "guaranteed_returns",
        "title": "Promising guaranteed returns / risk-free trading",
        "reason": "Misleading and outside the product model.",
    },
    {
        "id": "primary_wallet_real_funds",
        "title": "Using the main wallet or real funds without controls",
        "reason": "Total-loss risk; violates the Go/No-Go policy.",
    },
]


PLANS: List[Dict[str, Any]] = [
    {
        "id": "lab",
        "name": "Lab",
        "price_usd_month": 0,
        "currency": "USD",
        "agents_included": 1,
        "billable": False,
        "network_scope": ["mock-devnet-sim"],
        "includes": [
            "1 local mock agent",
            "2 USDC demo with human approval",
            "Local hash-chain audit",
            "Kill switch / pause",
        ],
        "excludes": ["Mainnet", "Fund custody", "Financial returns"],
    },
    {
        "id": "pilot",
        "name": "Pilot",
        "price_usd_month": 149,
        "currency": "USD",
        "agents_included": 3,
        "billable": True,
        "network_scope": ["mock-devnet-sim", "devnet-prep"],
        "includes": [
            "Up to 3 mock agents",
            "Whitelist and limits",
            "Audit export",
            "Async pilot support",
        ],
        "excludes": ["Mainnet", "Promised ROI", "Automatic on-chain broadcast"],
    },
    {
        "id": "ops",
        "name": "Ops Team",
        "price_usd_month": 499,
        "currency": "USD",
        "agents_included": 10,
        "billable": True,
        "network_scope": ["mock-devnet-sim", "devnet-prep"],
        "includes": [
            "Up to 10 agents",
            "Operator roles",
            "90-day log retention",
            "Guided onboarding",
        ],
        "excludes": ["Fund custody do cliente", "Mainnet"],
    },
    {
        "id": "enterprise",
        "name": "Enterprise",
        "price_usd_month": None,
        "currency": "USD",
        "agents_included": None,
        "billable": True,
        "network_scope": ["mock-devnet-sim", "devnet-prep", "private-deploy"],
        "includes": ["SSO", "VPC / deploy privado", "SLA", "White-label"],
        "excludes": ["Yield guarantee"],
        "price_label": "Custom",
    },
]


def product_catalog() -> Dict[str, Any]:
    return {
        "product": "Conway Solana Agent Cockpit",
        "commercial_model": "saas_software",
        "not_an_investment_product": True,
        "mainnet_enabled": False,
        "guaranteed_returns": False,
        "value_proposition": (
            "Safe cockpit for autonomous agents: autonomy with human approval, "
            "limits, whitelist and audit. We bill the software, not the mock balance."
        ),
        "icp": {
            "primary": "Crypto FinOps/ops teams of 2-15 needing approval and audit",
            "secondary": "Agent founders who want white-label guardrails",
            "anti_icp": "Anyone seeking an auto-enrichment bot or Mainnet on day 1",
        },
        "forbidden_paths": FORBIDDEN_PATHS,
        "plans": PLANS,
        "pilot_target_90d": {
            "paid_design_partners": 3,
            "mrr_usd_min": 447,
            "mrr_usd_max": 1497,
            "mainnet_incidents": 0,
        },
        "roadmap_order": [
            "mock_stable",
            "saas_packaging",
            "paid_pilots",
            "devnet_disposable_wallet",
            "mainnet_min_capital_multisig",
        ],
    }


def unified_catalog_summary() -> Dict[str, Any]:
    """Single read-only catalog surface combining SaaS plans, x402 work tariffs, and capabilities."""
    from api.routes_catalog import get_catalog
    from api.routes_x402 import TARIFFS

    return {
        "saas_plans": list(PLANS),
        "x402_tariffs": dict(TARIFFS),
        "marketplace_capabilities": list(get_catalog().get("capabilities") or []),
    }
