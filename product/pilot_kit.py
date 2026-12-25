"""Pilot sales kit payloads — commercial ops, not on-chain."""

from __future__ import annotations

from typing import Any, Dict, List


def pilot_kit() -> Dict[str, Any]:
    return {
        "goal": {
            "paid_partners": 3,
            "price_usd_month": 149,
            "mrr_target_usd": 447,
            "window_days": 90,
            "mainnet": False,
        },
        "one_pager": {
            "headline": "Safe cockpit for agents with human approval",
            "offer": "Pilot $149/month - up to 3 mock agents - audit - 1-call onboarding",
            "not_included": [
                "Mainnet",
                "Fund custody",
                "ROI / guaranteed returns",
                "Risk-free automated trading",
            ],
            "cta": "30-day pilot in the client's local/VM environment. Monthly invoice. No Mainnet.",
        },
        "outreach_script": (
            "Hi {Name},\n\n"
            "I saw you run USDC/crypto ops flows. We are opening 3 design-partner slots "
            "in Conway: an agent dashboard with approval queue, whitelist and audit - in safe "
            "simulation (no Mainnet).\n\n"
            "Pilot plan: $149/month, up to 3 agents, onboarding in 1 call.\n\n"
            "If it makes sense, I can book 20 min this week for a 5-minute demo "
            "(task -> approval -> auditable log).\n\n"
            "Best,\n{Your name}"
        ),
        "qualification": [
            {"q": "Team of 2-15 with ops/finops?", "ideal": "sim"},
            {"q": "Need human approval?", "ideal": "sim"},
            {"q": "OK to start in mock (no Mainnet)?", "ideal": "sim"},
            {"q": "Asking for guaranteed ROI / rich bot?", "ideal": "no - disqualify"},
        ],
        "onboarding_7d": [
            "Day 0: Pilot invoice + scope alignment",
            "Day 1: 30-min call + operator tokens",
            "Day 2: local/VM deploy",
            "Day 3: 2-USDC demo + audit export",
            "Day 5: Devnet Prep checklist (read-only)",
            "Day 7: feedback + month-2 renewal",
        ],
        "weekly_targets": {
            "outreaches": 10,
            "demos": 3,
            "closes": 1,
        },
        "invoice_template": {
            "item": "Conway Pilot — Agent Cockpit (SaaS software)",
            "amount_usd": 149,
            "scope": "mock/devnet-prep - no Mainnet - no custody - no yield guarantee",
        },
    }


STATUS_OPTIONS: List[str] = [
    "prospect",
    "contacted",
    "demo_scheduled",
    "demo_done",
    "negotiation",
    "closed_won",
    "closed_lost",
]
