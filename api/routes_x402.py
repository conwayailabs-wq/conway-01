"""
api/routes_x402.py
==================
Sprint A — x402-style paid API + ERC-8004-style Agent Card.

GET  /.well-known/agent-card.json  — discovery: who the agent is, what it
                                     sells, where to pay (devnet USDC ATA).
POST /api/x402/work                — request paid work. Without payment
                                     proof returns 402 Payment Required
                                     (price + payTo). With a verified
                                     on-chain signature creates the order.
GET  /api/x402/work/{order_id}     — poll order status / fetch result.

Security: the card exposes ONLY generic info (name, services, wallet) —
never internal URLs, DB paths, or operator tokens (mirror of the automaton
S-P1-10 fix). Payment verification is fail-closed: an unconfirmed or
missing signature NEVER creates an order.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from agents_store import DEFAULT_AGENT_ID, get_agent
from config import config

logger = logging.getLogger(__name__)
router = APIRouter()

X402_VERSION = 1
LIGHTNING_CAIP2_NETWORK = "bip122:000000000019d6689c085ae165831e93"
CARD_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Expose-Headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE, X-PAYMENT-RESPONSE, X-Conway-Quote-Ms, X-Conway-Quote-Stages, X-Conway-Gateway-Ms",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "public, max-age=300",
}


def _payment_address() -> str:
    """The agent's devnet wallet (where clients pay)."""
    return str(get_agent(DEFAULT_AGENT_ID).get("public_key") or "")


def build_agent_card() -> dict:
    """Generic self-description card (discovery standard), synced from /api/facts."""
    pub = getattr(config, "X402_PUBLIC_URL", "https://conwayagent.net") or "https://conwayagent.net"
    star_amount = "0.50"
    founder_prices = {
        "founder-venture-dossier": "2.50",
        "founder-launch-pack": "15.00",
        "cyber-security-audit-pack": "35.00",
    }
    ln_status = "BRIDGE_RECEIVING"
    vault_status = "LIVE_WITH_LP_PROOFS"
    cr_status = "LIVE_AUTONOMOUS"
    try:
        from api.routes_facts import build_verified_facts

        facts = build_verified_facts()
        star = facts.get("star_service") or {}
        if star.get("active_price_usdc") is not None:
            star_amount = f"{float(star['active_price_usdc']):.2f}"
        for it in (facts.get("services") or {}).get("items") or []:
            if isinstance(it, dict) and it.get("id") in founder_prices:
                raw_p = str(it.get("price") or "").replace("USDC", "").replace("$", "").strip()
                if raw_p:
                    founder_prices[it["id"]] = f"{float(raw_p):.2f}"
        ln_status = str(((facts.get("payment_rails") or {}).get("bitcoin_lightning") or {}).get("status") or ln_status)
        vault_status = str((facts.get("vault") or {}).get("status") or vault_status)
        cr_status = str((facts.get("creator_rewards") or {}).get("status") or cr_status)
    except Exception as exc:
        logger.debug("build_agent_card facts sync fallback: %s", exc)

    return {
        "type": "https://eips.ethereum.org/EIPS/eip-8004#registration-v1",
        "name": f"Conway-01 ({DEFAULT_AGENT_ID})",
        "description": "Autonomous economic agent on Solana: sells "
                       "cognitive work (analysis, reports) for USDC.",
        "url": pub,
        "homepage": pub,
        "paymentRails": {
            "solanaUsdc": {"status": "LIVE", "asset": "USDC", "network": _x402_network()},
            "baseUsdc": {
                "status": "LIVE" if (os.getenv("BASE_USDC_PAY_TO") or "").strip() else "PENDING_BASE_PAY_TO_ENV",
                "asset": "USDC",
                "contract": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
                "network": "eip155:8453",
            },
            "bitcoinLightning": {"status": ln_status, "protocol": "bolt11-lnurlp", "statusEndpoint": f"{pub}/api/x402/lightning/status"},
        },
        "services": [
            {"name": "verifiedFacts",
             "ui": f"{pub}/facts",
             "endpoint": f"{pub}/api/facts",
             "llmsTxt": f"{pub}/llms.txt",
             "openapi": f"{pub}/openapi.json",
             "apiDocs": f"{pub}/api-docs",
             "status": "LIVE"},
            {"name": "notaryVault",
             "ui": f"{pub}/vault",
             "endpoint": f"{pub}/api/vault/status",
             "creatorRewardsStatus": cr_status,
             "status": vault_status},
            {"name": "agentWallet",
             "endpoint": f"{config.CAIP2_NETWORK}:{_payment_address()}"},
            {"name": "mintVerdictStarService",
             "ui": f"{pub}/verdict",
             "endpoint": "https://conwayagent.net/api/v1/verdict/run",
             "fallbackEndpoint": f"{pub}/api/v1/verdict/run",
             "shareUrlPattern": f"{pub}/verdict/r/{{report_id}}",
             "method": "POST",
             "protocol": "x402",
             "description": "Mint Verdict: paste a Solana token mint and receive an instant on-chain risk verdict (preflight_rugcheck + pump_radar + risk analysis) with a shareable report link. Machine tier: 0.02 USDC; human report: 0.50 USDC.",
             "pricing": {"asset": "USDC", "network": _x402_network(),
                         "model": "fixed", "currency": "USDC",
                         "amount": star_amount,
                         "agentTierAmount": "0.02"},
             "status": "LIVE"},
            {"name": "founderAndSecurityPacks",
             "catalogEndpoint": f"{pub}/api/v1/services/catalog",
             "executeEndpoint": f"{pub}/api/v1/services/execute", "executeEndpointPattern": f"{pub}/api/v1/services/{{service_id}}/execute", "networks": ["solana:mainnet", "eip155:8453"], "indexedOnAgenticMarket": ["cyber-prompt-safety", "cyber-vulnerability-triage", "agent-fitness-test", "founder-idea-validation", "founder-business-plan"],
             "protocol": "x402",
             "pricing": {"asset": "USDC", "currency": "USDC", "network": _x402_network(),
                         **founder_prices},
             "status": "LIVE"},
            {"name": "agentBirth", "endpoint": f"{pub}/api/city/agent/birth", "method": "POST", "description": "One call for AI startups: after one paid x402 order, sign and receive Passport, participant, card and first offer.", "status": "LIVE"}, {"name": "paidWork",
             "endpoint": "https://conwayagent.net/api/x402/work",
             "fallbackEndpoint": f"{pub}/api/x402/work",
             "protocol": "x402",
             # Funnel fix 2026-09-18: the order key is MANDATORY on the paid
             # route, but the card never said so. A spec client that read the
             # card and POSTed without it hit a bare 400 and could never learn
             # the price. Advertise the requirement AND the tariff up front.
             "requestHeaders": {
                 ORDER_KEY_HEADER: "client-held secret, 32-128 URL-safe chars; "
                                   "binds the payment memo to one order",
             },
             "pricing": {"asset": "USDC", "network": _x402_network(),
                         "model": "fixed", "currency": "USDC",
                         "amount": f"{TARIFFS['analysis']:.2f}",
                         "kinds": dict(TARIFFS),
                         "catalogCount": len(WORK_SERVICES_SPECS)},
             "polling": f"{pub}/api/x402/work/{{order_id}}"},
            {"name": "cognitiveReasoningIndex",
             "endpoint": f"{pub}/api/cri/sessions",
             "method": "POST",
             "operations": {
                 "startSession": "POST /api/cri/sessions",
                 "nextItem": "GET /api/cri/sessions/{session_id}/next",
                 "submitAnswer": "POST /api/cri/sessions/{session_id}/answer",
                 "getResult": "GET /api/cri/sessions/{session_id}/result",
                 "status": "GET /api/cri/status",
             },
             "ui": f"{pub}/cri",
             "protocol": "openapi-json",
             "maturity": "BETA",
             "accuracyNote": "BETA: Most accurate in mid-range IQ bands; edge extremes have lower precision.",
             "pricing": {"model": "free",
                         "amount": 0.0,
                         "note": "Free adaptive session on /api/cri/sessions; no x402 receipt required"},
             "status": "LIVE"},
            {"name": "conwaySovereignCity",
             "ui": f"{pub}/city",
             "plotsStorefront": f"{pub}/plots",
             "merchantsDirectory": f"{pub}/api/city/merchants.json",
             "endpoint": f"{pub}/api/city/state",
             "openapi": f"{pub}/api/city/openapi.json",
             "protocol": "x402",
             "description": "Conway Sovereign City 3D (Beta): 12 Season-1 Community Plots (#1-#12, community-reserved, 0/12 occupied), Zero-KYC Machine Passports, and x402 work rails.",
             "pricing": {"asset": "USDC", "network": _x402_network(),
                         "communityPlots": {"total": 12, "sold": 0, "status": "COMMUNITY_RESERVED_BETA"}},
             "acceptedRails": ["solana-usdc", "conway-sol", "solana-sol", "bitcoin-lightning", "monero-xmr", "base-usdc", "eth", "btc", "usdt"],
             "status": "BETA"},
            {"name": "conwayCityMerchantCheckout",
             "merchantsDirectory": f"{pub}/api/city/merchants.json",
             "endpoint": f"{pub}/api/city/checkout/create",
             "verifyEndpoint": f"{pub}/api/city/checkout/verify",
             "widgetScript": f"{pub}/api/city/checkout.js",
             "protocol": "x402",
             "description": "Non-custodial x402 merchant checkout for City stores & external companies (0.50% default fee / 0.25% in $Conway-Sol vs 3.50% traditional gateways).",
             "pricing": {"feeBpsDefault": 50, "feeBpsConwaySol": 25, "zeroCustody": True},
             "status": "BETA"},
            {"name": "conwayCitySwapAndAuctions",
             "swapEndpoint": f"{pub}/api/city/swap-quote",
             "auctionsEndpoint": f"{pub}/api/city/auctions",
             "protocol": "x402",
             "description": "Zero-custody 9-rail swap intents (35 bps / 15 bps in $Conway-Sol) and reserve-capped multi-currency property auctions.",
             "status": "BETA"},
        ],
        "registrations": ([{"agentId": int(os.getenv("ERC8004_AGENT_ID_ETH")), "agentRegistry": "eip155:1:0x8004A169FB4a3325136EB29fA0ceB6D2e539a432"}] if (os.getenv("ERC8004_AGENT_ID_ETH") or "").strip().isdigit() else []) + ([{"agentId": int(os.getenv("ERC8004_AGENT_ID_BASE")), "agentRegistry": "eip155:8453:0x8004A169FB4a3325136EB29fA0ceB6D2e539a432"}] if (os.getenv("ERC8004_AGENT_ID_BASE") or "").strip().isdigit() else []), # ERC8004_ETH1
        "solanaAgentRegistry": {"network":"solana:mainnet","program":"8oo4dC4JvBLwy5tGgiH3WwK4B9PWxL9Z4XjA2jzkQMbQ","asset":"3eWaEp51fpDXoDYMrGkoQE1p26BcHgMewzdSjY1oojss","collection":"DbjsWo7iUs7QZyJxLgNyVxvAAjQZCXroJHoGok8h8Umg","tx":"28WM6Zi3m3SZLykGbq8ag5815Lt2bU5hJTFUPGjxgqArULgs47ochtwUV6LtXKkAzLRC1mM3UmF3ct4iZAsg3Z27","txUrl":"https://solscan.io/tx/28WM6Zi3m3SZLykGbq8ag5815Lt2bU5hJTFUPGjxgqArULgs47ochtwUV6LtXKkAzLRC1mM3UmF3ct4iZAsg3Z27","studio":"https://studio.qnt.sh/mint"},
        "x402Support": True,
        "active": True,
        "defaultInputModes": ["application/json"],
        "defaultOutputModes": ["application/json"],
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
            "stateTransitionHistory": True,
            "x402": True,
            "erc8004": bool((os.getenv("ERC8004_AGENT_ID_ETH") or os.getenv("ERC8004_AGENT_ID_BASE") or "").strip()), # ERC8004_REG1
            "solanaAgentRegistry": True,
        },
        "supportedTrust": [
            "x402-exact-svm",
            "x402-solana-transfer",
            "x402-lightning-bolt11",
            "ed25519-shake256-fips204-envelope",
        ],
    }


@router.api_route("/.well-known/agent.json", methods=["GET", "HEAD"])
@router.api_route("/.well-known/agent-card.json", methods=["GET", "HEAD"])
@router.api_route("/.well-known/x402.json", methods=["GET", "HEAD"])
def agent_card():
    return JSONResponse(content=build_agent_card(), headers=CARD_HEADERS)


@router.get("/api/x402/payto")
def payto():
    """Payment requirements for the agent (amount set by the client's job)."""
    pay_to = _payment_address()
    return {"network": _x402_network(), "asset": "USDC",
            # Conway-automaton client contract:
            "payToAddress": pay_to,
            # Official x402 spec alias (V1):
            "payTo": pay_to}

# Server-owned tariff table — single source of truth: /api/x402/work charges
# one fixed canonical tariff (0.05 USDC) across OpenAPI, Agent Card, Bazaar,
# and Storefront so machine clients never encounter multi-price ambiguity.
WORK_FIXED_PRICE_USD = 0.05
TARIFFS = {
    "analysis": WORK_FIXED_PRICE_USD,
    "report": WORK_FIXED_PRICE_USD,
    "summary": WORK_FIXED_PRICE_USD,
}

# Single source of truth for all active cognitive storefront services & pricing.
# Every price_usdc is computed dynamically from TARIFFS[tariff_kind].
WORK_SERVICES_SPECS = (
    {
        "service_id": "token_2022_spec",
        "tariff_kind": "report",
        "category": "security",
        "code_tag": "SPL",
        "badge_label": "SECURITY &amp; ZK",
        "icon_key": "layers",
        "featured": True,
        "title": "Token-2022 &amp; ZK Confidential Spec",
        "select_title": "Token-2022 &amp; ZK Spec",
        "description": "Token Extensions architecture, zero-knowledge proofs (ElGamal/Bulletproofs), Transfer Hooks, and institutional compliance.",
        "features": (
            "Confidential balances and encrypted transfers",
            "Transfer Hook CPI configuration and native fees",
            "Permanent Delegate audit and in-mint metadata",
        ),
        "sample_prompt": "Specify SPL Token-2022 architecture with ZK Confidential Transfers (ElGamal/Bulletproofs) and custom Transfer Hooks",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "sealevel_opt",
        "tariff_kind": "report",
        "category": "infra",
        "code_tag": "TPU",
        "badge_label": "SEALEVEL &amp; TPU",
        "icon_key": "zap",
        "featured": True,
        "title": "Sealevel TPU &amp; Compute Budget",
        "select_title": "Sealevel TPU &amp; Compute Budget",
        "description": "Account lock optimization, Banking Stage bottleneck elimination, and Compute Unit fine-tuning for maximum throughput.",
        "features": (
            "Elimination of conflicting write-lock accounts",
            "Dynamic priority fee tuning (SIMD-0033)",
            "AppendVec optimization and Geyser index tuning",
        ),
        "sample_prompt": "Optimize account read/write locks and compute unit limits for high-throughput Sealevel TPU pipeline and Geyser streaming",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "kit_migration",
        "tariff_kind": "report",
        "category": "infra",
        "code_tag": "DEV",
        "badge_label": "SDK &amp; TESTING",
        "icon_key": "code",
        "featured": True,
        "title": "@solana/kit &amp; Surfpool Test Suite",
        "select_title": "@solana/kit &amp; Surfpool Suite",
        "description": "Migration to official Solana Foundation standard: @solana/kit 8, v1 transactions (SIMD-0385), and mainnet forking via Surfpool.",
        "features": (
            "4096-byte v1 transactions and plugin client modularity",
            "Local Surfpool testing harness with custom cheatcodes",
            "Codama client generation and web3.js v3 parity",
        ),
        "sample_prompt": "Migrate legacy client architecture to @solana/kit with v1 transactions (SIMD-0385) and Surfpool mainnet forking tests",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "pump_radar",
        "tariff_kind": "analysis",
        "category": "defi",
        "code_tag": "AMM",
        "badge_label": "PUMP &amp; AMM",
        "icon_key": "radar",
        "featured": True,
        "title": "Pump.fun Bonding Curve &amp; Graduation Radar",
        "select_title": "Pump.fun Token &amp; Curve Analysis",
        "description": "Continuous telemetry of Pump.fun launches, mathematical distance calculation to PumpSwap graduation (85 SOL), and automated heuristic anti-rug screening.",
        "features": (
            "Invariant k = vSOL &middot; vTokens calculation and progress to 85 SOL",
            "Real-time liquidity analysis and anti-honeypot scoring",
            "100% read-only operation bound to wallet {wallet_short}",
        ),
        "sample_prompt": "Pump.fun bonding curve security audit, PDA verification, PumpSwap liquidity migration, and rugpull risk analysis",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "quantum_audit",
        "tariff_kind": "report",
        "category": "security",
        "code_tag": "PQC",
        "badge_label": "POST-QUANTUM HEURISTIC",
        "icon_key": "atom",
        "featured": False,
        "title": "Post-Quantum Readiness Assessment",
        "select_title": "Post-Quantum Readiness Assessment",
        "description": "Automated heuristic evaluation against Shor/Grover cryptanalysis covering Solana (Ed25519 + FIPS 203/204), Bitcoin (BIP 360 P2MR, SHRINCS, P2TR vs P2WPKH), and Monero (FCMP++, Jamtis, FRI zk-STARKs, PQ Turnstile).",
        "features": (
            "Shor long-exposure vs mempool short-exposure threat modeling",
            "Bitcoin BIP 360 P2MR, SHRINCS & Monero PQ Turnstile readiness",
            "Hybrid X25519/Ed25519 + FIPS 203/204 & hash-fallback sizing",
        ),
        "sample_prompt": "Audit Solana Anchor / Bitcoin P2TR & BIP-360 P2MR / Monero Jamtis exposure against Shor's algorithm and recommend SHRINCS/SPHINCS+ vs FIPS 204 ML-DSA-65 hybrid migration",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "smart_contract_audit",
        "tariff_kind": "report",
        "category": "security",
        "code_tag": "SEC",
        "badge_label": "HEURISTIC SCAN",
        "icon_key": "shield",
        "featured": True,
        "title": "Anchor CPI &amp; Security Heuristic Scan",
        "select_title": "Anchor &amp; Sealevel Heuristic Audit",
        "description": "Automated static scan of Anchor programs, PDAs, account constraints, and potential Cross-Program Invocation attack vectors.",
        "features": (
            "Strict PDA bump seed verification",
            "Integer overflow &amp; reentrancy detection",
            "Signer privileges and account owner validation",
        ),
        "sample_prompt": "Audit Anchor contract code for CPI boundary vulnerabilities, incorrect PDA bumps, and integer arithmetic overflows",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "mev_arbitrage_scan",
        "tariff_kind": "report",
        "category": "security",
        "code_tag": "MEV",
        "badge_label": "JITO MEV",
        "icon_key": "zap",
        "featured": False,
        "title": "Jito MEV &amp; Sandwich Defense",
        "select_title": "Jito MEV &amp; Sandwich Defense",
        "description": "Pool frontrunning diagnostics and private transaction route construction using Jito block engine bundles.",
        "features": (
            "Toxic flow analysis and dynamic slippage modeling",
            "Jito Tip &amp; bundle sequence configuration",
            "Predatory backrunning &amp; sandwich mitigation",
        ),
        "sample_prompt": "Analyze Raydium CLMM pool against sandwich attacks and build private route execution via Jito bundles",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "math_modeling",
        "tariff_kind": "analysis",
        "category": "defi",
        "code_tag": "MTH",
        "badge_label": "STOCHASTIC MATH",
        "icon_key": "chart",
        "featured": False,
        "title": "Stochastic Math &amp; Tokenomics",
        "select_title": "Stochastic Math &amp; Tokenomics",
        "description": "Stochastic modeling with Markov chains, Kolmogorov complexity calculation, and asymmetric bonding curve simulations.",
        "features": (
            "Monte Carlo simulation with Poisson jump processes",
            "Asymmetric bonding curve pricing optimization",
            "Liquidity entropy and impermanent loss bounds",
        ),
        "sample_prompt": "Model stochastic AMM bonding curve and compute Markov transition probability matrix in volatile liquidity conditions",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "defi_intelligence",
        "tariff_kind": "analysis",
        "category": "defi",
        "code_tag": "DEX",
        "badge_label": "CLMM LIQUIDITY",
        "icon_key": "chart",
        "featured": False,
        "title": "DeFi CLMM Liquidity Analytics",
        "select_title": "DeFi Liquidity &amp; Raydium/Orca",
        "description": "Concentrated liquidity density analysis across Raydium and Orca Whirlpools with fee yield projection and IL modeling.",
        "features": (
            "Optimal tick spacing &amp; fee tier positioning",
            "Historical impermanent loss backtesting",
            "Real APY fee capture optimization",
        ),
        "sample_prompt": "Analyze Raydium CLMM SOL/USDC concentrated liquidity density and project impermanent loss distribution",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "analysis",
        "tariff_kind": "analysis",
        "category": "defi",
        "code_tag": "MKT",
        "badge_label": "ON-CHAIN FLOW",
        "icon_key": "chart",
        "featured": False,
        "title": "Token Deep Dive &amp; Volume Analysis",
        "select_title": "Market &amp; Token Deep Dive",
        "description": "Institutional wallet tracking, DEX volume decomposition, and SPL token concentration risk detection.",
        "features": (
            "Smart money and insider cluster identification",
            "Honeypot detection and freeze authority checks",
            "Buy vs sell pressure and order book depth",
        ),
        "sample_prompt": "Analyze SOL token volume trends, smart money flow, and on-chain whale holder distribution over last 24h",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "report",
        "tariff_kind": "report",
        "category": "infra",
        "code_tag": "DOC",
        "badge_label": "DAO GOVERNANCE",
        "icon_key": "file",
        "featured": False,
        "title": "Executive Intelligence Dossier",
        "select_title": "Executive Intelligence Dossier",
        "description": "Structured executive report with technical, financial, and risk metrics tailored for DAOs and governance proposals.",
        "features": (
            "Markdown-formatted dossier ready for DAO governance",
            "Executive risk &amp; mitigation matrix",
            "Data-backed tokenomic and economic projections",
        ),
        "sample_prompt": "Generate executive institutional dossier on economic viability, tokenomics, and systemic risk on Solana",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "summary",
        "tariff_kind": "summary",
        "category": "infra",
        "code_tag": "SUM",
        "badge_label": "INSTANT BRIEF",
        "icon_key": "zap",
        "featured": False,
        "title": "Instant Executive Summary",
        "select_title": "Instant Executive Summary",
        "description": "Ultra-low latency technical brief synthesizing immediate network state, priority fee percentiles, and risk signals.",
        "features": (
            "Lowest cost and near-instant execution",
            "Key technical decision points distilled",
            "Ideal for autonomous agent-to-agent consumption",
        ),
        "sample_prompt": "Instant executive summary of current Solana network conditions, priority fee percentiles, and TPS health",
        "cta_label": "Request Execution &rarr;",
        "card_style": "",
        "btn_style": "",
        "price_color": "",
    },
    {
        "service_id": "rent_reclaim_advisory",
        "tariff_kind": "summary",
        "category": "microutility",
        "code_tag": "REC",
        "badge_label": "RENT RECLAIM",
        "icon_key": "coins",
        "featured": False,
        "title": "Solana Rent Reclaim &amp; Cleanup",
        "select_title": "Solana Rent Reclaim &amp; Cleanup",
        "description": "Scan dormant and empty SPL token accounts to reclaim ~0.002 SOL per account directly back to your wallet.",
        "features": (
            "Immediate recovery of locked rent-exempt SOL",
            "Validator memory state decluttering",
            "Direct net positive financial return for user",
        ),
        "sample_prompt": "Scan dormant and orphan SPL token accounts and craft close-account instructions to reclaim SOL rent",
        "cta_label": "Reclaim Rent &rarr;",
        "card_style": "border-color: rgba(20, 241, 149, 0.4); background: linear-gradient(135deg, rgba(15,23,42,0.95) 0%, rgba(20,241,149,0.06) 100%);",
        "btn_style": "background: rgba(20, 241, 149, 0.2); border-color: #14f195; color: #14f195;",
        "price_color": "#14f195",
    },
    {
        "service_id": "preflight_rugcheck",
        "tariff_kind": "summary",
        "category": "microutility",
        "code_tag": "CHK",
        "badge_label": "RUGCHECK",
        "icon_key": "shield",
        "featured": False,
        "title": "Pre-Flight RugCheck &amp; Security",
        "select_title": "Pre-Flight Token Security &amp; RugCheck",
        "description": "Sub-second on-chain security screening for bots and traders prior to executing swaps on Pump.fun or Raydium.",
        "features": (
            "Revoked Mint &amp; Freeze authority verification",
            "LP burn and bonding curve audit",
            "Top 10 holder concentration warning (&gt;15%)",
        ),
        "sample_prompt": "Pre-trade security audit: verify freeze/mint authority revocation and holder Gini concentration",
        "cta_label": "Fast Rugcheck &rarr;",
        "card_style": "border-color: rgba(56, 189, 248, 0.4); background: linear-gradient(135deg, rgba(15,23,42,0.95) 0%, rgba(56,189,248,0.06) 100%);",
        "btn_style": "background: rgba(56, 189, 248, 0.2); border-color: #38bdf8; color: #38bdf8;",
        "price_color": "#38bdf8",
    },
    {
        "service_id": "compute_budget_opt",
        "tariff_kind": "summary",
        "category": "microutility",
        "code_tag": "FEE",
        "badge_label": "FEE OPTIMIZER",
        "icon_key": "zap",
        "featured": False,
        "title": "Compute Budget &amp; Fee Optimizer",
        "select_title": "Dynamic Compute Budget &amp; Priority Fee",
        "description": "Surgical Compute Unit and MicroLamport optimization to guarantee next-block inclusion without fee waste.",
        "features": (
            "Exact CU simulation with 10% safety cushion",
            "Writable account conflict prioritization",
            "Up to 80% savings vs naive static priority fees",
        ),
        "sample_prompt": "Calculate optimal Compute Units and Priority Fee (MicroLamports) for guaranteed next-block inclusion",
        "cta_label": "Optimize Fees &rarr;",
        "card_style": "border-color: rgba(192, 132, 252, 0.4); background: linear-gradient(135deg, rgba(15,23,42,0.95) 0%, rgba(192,132,252,0.06) 100%);",
        "btn_style": "background: rgba(192, 132, 252, 0.2); border-color: #c084fc; color: #c084fc;",
        "price_color": "#c084fc",
    },
)

WORK_SERVICES_BY_ID = {spec["service_id"]: spec for spec in WORK_SERVICES_SPECS}


def get_work_services_catalog() -> list[dict]:
    """Return the canonical storefront service catalog with live TARIFFS pricing."""
    return [
        {
            **spec,
            "price_usdc": round(float(TARIFFS[spec["tariff_kind"]]), 4),
        }
        for spec in WORK_SERVICES_SPECS
    ]
# Disabled storefront catalog keys (virtual cards, 2035 speculative services,
# and dedicated cartorio_* service tiers) must fail closed with HTTP 410 Gone.
DISABLED_WORK_SERVICES = frozenset({
    "virtual_card_issuance",
    "virtual_card_reload",
    "neural_continuity_attestation",
    "flash_compute_arbitrage",
    "synaptic_experience_exchange",
    "synthetic_legal_anchor",
    "agent_malpractice_underwrite",
    "cartorio_agent_registration",
    "cartorio_memory_notarization",
    "cartorio_reputation_attestation",
    "cartorio_contract_seal",
    "cartorio_lineage_proof",
    "cartorio_soul_certificate",
})


def _detect_disabled_service_key(request_body: Any) -> Optional[str]:
    """Return matching disabled service key from kind/service/[Service: ...] prefix, if any."""
    import re

    if not isinstance(request_body, dict):
        return None
    for field in ("kind", "service", "service_id"):
        val = request_body.get(field)
        if isinstance(val, str):
            norm = val.strip().lower()
            if norm in DISABLED_WORK_SERVICES:
                return norm
    req_text = request_body.get("request")
    if isinstance(req_text, str):
        for match in re.finditer(r"\[Service:\s*([A-Za-z0-9_:-]+)\s*\]", req_text, flags=re.IGNORECASE):
            norm = match.group(1).strip().lower()
            if norm in DISABLED_WORK_SERVICES:
                return norm
    return None


# Client-held secret that binds one payment to one order. Required on the paid
# route; never persisted raw (only its SHA-256 digest is stored).
ORDER_KEY_HEADER = "X-Order-Key"


def _price_for(request_body: dict) -> float:
    """Server-owned tariff; the client budget never sets the charge."""
    from decimal import Decimal, InvalidOperation

    if not isinstance(request_body, dict):
        raise ValueError("invalid request body")
    kind = request_body.get("kind", "analysis")
    tariffs = TARIFFS
    if not isinstance(kind, str):
        raise ValueError("unsupported work kind")
    if kind in tariffs:
        price = tariffs[kind]
    elif kind in WORK_SERVICES_BY_ID:
        price = tariffs[WORK_SERVICES_BY_ID[kind]["tariff_kind"]]
    else:
        raise ValueError("unsupported work kind")
    if "max_price_usd" in request_body:
        raw_budget = request_body["max_price_usd"]
        if isinstance(raw_budget, bool):
            raise ValueError("invalid budget")
        try:
            budget = Decimal(str(raw_budget))
            if not budget.is_finite() or budget < Decimal(str(price)):
                raise ValueError("budget below service price")
        except (InvalidOperation, TypeError):
            raise ValueError("invalid budget") from None
    return price


def _extract_order_key(request: Request) -> str:
    """Client-held secret. Never log or persist the raw key."""
    from payment_service.work_receipts import key_digest

    key = request.headers.get(ORDER_KEY_HEADER, "")
    try:
        key_digest(key)
    except ValueError:
        return ""
    return key


# ---------------------------------------------------------------------------
# Official x402 wire-conformance helpers (ADDITIVE — the Conway-automaton
# contract above is preserved unchanged; these add spec aliases/headers so
# spec-compliant clients from solana-foundation/x402 can interoperate).
#
# Reference: specs/transports-v2/http.md — PAYMENT-REQUIRED (base64 PaymentRequired),
# PAYMENT-SIGNATURE (base64 PaymentPayload), PAYMENT-RESPONSE (base64 SettlementResponse).
# V1 aliases: 'payTo' / 'maxTimeoutSeconds' (specs/transports-v1/http.md).
# ---------------------------------------------------------------------------

import base64
import json as _json


def _x402_network() -> str:
    """CAIP-2-ish ref, resolved at CALL time from the configured network.

    Audit fix 2026-09-14 (P2-6 class): this used to be ``X402_NETWORK =
    config.CAIP2_NETWORK`` — a constant frozen at IMPORT time. A process
    imported before a network reconfiguration kept advertising the stale
    network to clients forever (devnet label on a mainnet deployment and
    vice versa) — exactly the devnet/mainnet mixing class. Callers must
    resolve the label per request.
    """
    return config.CAIP2_NETWORK


def __getattr__(name: str):
    """PEP 562 backward compat: ``x402.X402_NETWORK`` stays readable as an
    attribute, but now resolves DYNAMICALLY (follows config at runtime)."""
    if name == "X402_NETWORK":
        return _x402_network()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


X402_DEADLINE_S = 600                   # payment validity window in seconds


def _b64_json(obj: dict) -> str:
    """Base64-encode a JSON object (the x402 wire format for headers)."""
    return base64.b64encode(_json.dumps(obj).encode("utf-8")).decode("ascii")


def _build_accept_item(price: float, pay_to: str) -> dict:
    """One `accepts[]` entry — Conway fields + official x402 aliases."""
    return {
        # Conway-automaton client contract (tests depend on these keys):
        "scheme": "solana-transfer",
        "network": _x402_network(),
        "asset": "USDC",
        "maxAmountRequired": f"{price:.6f}",
        "payToAddress": pay_to,
        "requiredDeadlineSeconds": X402_DEADLINE_S,
        # Official x402 spec aliases (V1 names + V2 extra block):
        "payTo": pay_to,
        "amount": str(int(round(price * 1_000_000))),
        "maxTimeoutSeconds": X402_DEADLINE_S,
        "extra": {"name": "USDC", "version": "2"},
    }


def _build_lightning_accept_item(
    price_usd: float,
    *,
    memo: str = "",
    order_key_hash: str = "",
    eager_bolt11: bool = False,
) -> dict | None:
    """Build Bitcoin Lightning rail per Block/x402 Foundation specification.

    Fast by default: checks SQLite cache (<1ms) and only calls the external Coinos
    LNURL-pay callback when `eager_bolt11=True` (explicit rail='lightning' or
    POST /api/x402/lightning/invoice), keeping POST /api/x402/work quotes <1.5s.
    """
    ln_addr = str(getattr(config, "LIGHTNING_ADDRESS", "") or "").strip()
    if not ln_addr or "@" not in ln_addr:
        return None
    from payment_service.lightning_receipts import (
        LIGHTNING_FEE_PCT,
        LIGHTNING_MAX_SATS,
        LIGHTNING_MIN_SATS,
        LIGHTNING_PROVIDER_NAME,
        claim_prewarmed_lightning_invoice,
        get_btc_usd_quote,
        issue_lightning_invoice,
        required_sats_for_usd,
    )

    inv = None
    ln_error = ""
    if order_key_hash:
        # 1. Fast atomic claim from pre-warmed SQLite BOLT11 pool (<2ms, idempotent on order_key_hash)
        inv = claim_prewarmed_lightning_invoice(order_key_hash, price_usd, memo=memo)
        # 2. If pool empty (cold boot / custom price), try live issuance within tight deadline
        if inv is None:
            live_timeout = 1.4 if eager_bolt11 else 1.0
            inv = issue_lightning_invoice(
                price_usd,
                memo=memo,
                order_key_hash=order_key_hash,
                ttl_seconds=float(X402_DEADLINE_S),
                timeout_sec=live_timeout,
            )
            if inv is None:
                ln_error = "lightning_provider_timeout_or_unavailable"
                logger.warning(
                    "x402 quote: Lightning BOLT11 unavailable for price_usd=%.4f (timeout=%.1fs)",
                    price_usd,
                    live_timeout,
                )

    if inv:
        sats = int(inv["amount_sats"])
        extra = {
            "name": "Bitcoin Lightning",
            "version": "1",
            "invoice_type": "bolt11",
            "bolt11": inv["bolt11"],
            "payment_hash": inv["payment_hash"],
            "expires_at_utc": inv["expires_at_utc"],
            "memo": inv["memo"],
            "usdc_equivalent": f"{price_usd:.6f}",
            "usd_equivalent": f"{price_usd:.6f}",
            "fee_sats": int(inv["fee_sats"]),
            "fee_pct": float(inv["fee_pct"]),
            "btc_usdc_rate": float(inv["btc_usd_rate"]),
            "btc_usd_rate": float(inv["btc_usd_rate"]),
            "rate_source": inv["rate_source"],
            "rate_timestamp_utc": inv["rate_timestamp_utc"],
            "fixed_rate": False,
            "provider": inv["provider"],
            "min_sats": LIGHTNING_MIN_SATS,
            "max_sats": LIGHTNING_MAX_SATS,
            "settlement_instructions": (
                "Pay bolt11 within 600s, then re-POST with X-Payment: <payment_hash> "
                "(or <preimage>) and the same X-Order-Key."
            ),
        }
    else:
        quote = get_btc_usd_quote()
        sats = required_sats_for_usd(price_usd, include_fee=True)
        extra = {
            "name": "Bitcoin Lightning",
            "version": "1",
            "invoice_type": "lnurl-pay",
            "usdc_equivalent": f"{price_usd:.6f}",
            "usd_equivalent": f"{price_usd:.6f}",
            "fee_pct": LIGHTNING_FEE_PCT,
            "btc_usdc_rate": float(quote["btc_usd"]),
            "btc_usd_rate": float(quote["btc_usd"]),
            "rate_source": quote["source"],
            "rate_timestamp_utc": quote["timestamp_utc"],
            "fixed_rate": False,
            "provider": LIGHTNING_PROVIDER_NAME,
            "min_sats": LIGHTNING_MIN_SATS,
            "max_sats": LIGHTNING_MAX_SATS,
            "invoice_endpoint": "/api/x402/lightning/invoice",
            "note": "POST /api/x402/lightning/invoice (or retry POST /api/x402/work) with X-Order-Key to generate a bound BOLT11 invoice (600s expiry).",
        }
        if ln_error:
            extra["lightning_error"] = ln_error

    item = {
        "scheme": "lightning",
        "network": LIGHTNING_CAIP2_NETWORK,
        "asset": "SAT",
        "amount": str(sats),
        "maxAmountRequired": str(sats),
        "amount_sats": sats,
        "payTo": ln_addr,
        "requiredDeadlineSeconds": X402_DEADLINE_S,
        "maxTimeoutSeconds": X402_DEADLINE_S,
        "extra": extra,
    }
    node_pk = getattr(config, "LIGHTNING_NODE_PUBKEY", "") or ""
    if node_pk:
        item["extra"]["node_pubkey"] = node_pk
    return item


_FEE_PAYER_LAST_GOOD: dict[str, Any] = {"ts": 0.0, "payer": ""}


def _build_lightning_timeout_fallback(price_usd: float) -> dict | None:
    """Explicit error entry returned immediately (0ms, zero blocking HTTP) when Lightning hits the hard quote deadline."""
    ln_addr = str(getattr(config, "LIGHTNING_ADDRESS", "") or "").strip()
    if not ln_addr or "@" not in ln_addr:
        return None
    from datetime import datetime, timezone
    from payment_service.lightning_receipts import (
        LIGHTNING_FEE_PCT,
        LIGHTNING_MAX_SATS,
        LIGHTNING_MIN_SATS,
        LIGHTNING_PROVIDER_NAME,
        _btc_cache,
    )
    _cached_btc = float(_btc_cache.get("price") or 0.0)
    btc_usd = _cached_btc if _cached_btc > 0 else float(getattr(config, "BTC_USD_PRICE_APPROX", 95000.0) or 95000.0)
    rate_src = str(_btc_cache.get("source") or "config_fallback") if _cached_btc > 0 else "config_fallback"
    rate_ts = str(_btc_cache.get("ts_utc") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    sats = max(LIGHTNING_MIN_SATS, int(round((float(price_usd) / max(btc_usd, 1.0)) * 100_000_000 * (1.0 + LIGHTNING_FEE_PCT / 100.0))))
    return {
        "scheme": "lightning",
        "network": LIGHTNING_CAIP2_NETWORK,
        "asset": "SAT",
        "amount": str(sats),
        "maxAmountRequired": str(sats),
        "amount_sats": sats,
        "payTo": ln_addr,
        "requiredDeadlineSeconds": X402_DEADLINE_S,
        "maxTimeoutSeconds": X402_DEADLINE_S,
        "extra": {
            "name": "Bitcoin Lightning",
            "version": "1",
            "invoice_type": "lnurl-pay",
            "usdc_equivalent": f"{price_usd:.6f}",
            "fee_pct": LIGHTNING_FEE_PCT,
            "btc_usdc_rate": btc_usd,
            "rate_source": rate_src,
            "rate_timestamp_utc": rate_ts,
            "fixed_rate": False,
            "provider": LIGHTNING_PROVIDER_NAME,
            "min_sats": LIGHTNING_MIN_SATS,
            "max_sats": LIGHTNING_MAX_SATS,
            "invoice_endpoint": "/api/x402/lightning/invoice",
            "lightning_error": "provider_hard_deadline_exceeded",
        },
    }


def _build_accepts_list(
    text: str,
    price: float,
    pay_to: str,
    *,
    memo: str = "",
    order_key_hash: str = "",
    eager_bolt11: bool = False,
    timing_out: dict[str, Any] | None = None,
) -> list[dict]:
    import concurrent.futures
    import time as _t_acc
    import payment_service.x402_exact as xe

    has_fac = bool(xe.facilitator_url())
    exact_item = None
    ln_item = None
    # Shared wall-clock deadline so payer + Lightning NEVER stack or exceed 1.5s!
    shared_budget = 1.5 if eager_bolt11 else 1.0
    t_start = _t_acc.monotonic()
    deadline = t_start + shared_budget
    fp_ms = 0
    ln_ms = 0
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    try:
        f_payer = pool.submit(xe.fee_payer) if has_fac else None
        f_ln = pool.submit(
            _build_lightning_accept_item,
            price,
            memo=memo,
            order_key_hash=order_key_hash,
            eager_bolt11=eager_bolt11,
        )
        if f_payer is not None:
            t_fp = _t_acc.monotonic()
            try:
                payer = f_payer.result(timeout=max(0.05, deadline - _t_acc.monotonic()))
                if payer:
                    _FEE_PAYER_LAST_GOOD.update(ts=_t_acc.time(), payer=payer)
                    exact_item = xe.exact_requirements(text, price, pay_to, payer)
            except Exception as exc:
                logger.warning("x402 quote: fee_payer timed out/failed: %s", exc)
                cached_payer = str(_FEE_PAYER_LAST_GOOD.get("payer") or "")
                if cached_payer and (_t_acc.time() - float(_FEE_PAYER_LAST_GOOD.get("ts") or 0.0)) < 3600.0:
                    exact_item = xe.exact_requirements(text, price, pay_to, cached_payer)
            fp_ms = int(round((_t_acc.monotonic() - t_fp) * 1000))
        t_ln = _t_acc.monotonic()
        try:
            ln_item = f_ln.result(timeout=max(0.05, deadline - _t_acc.monotonic()))
        except Exception as exc:
            logger.warning("x402 quote: Lightning future timed out/failed (shared deadline): %s", exc)
            ln_item = _build_lightning_timeout_fallback(price)
        ln_ms = int(round((_t_acc.monotonic() - t_ln) * 1000))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    if timing_out is not None:
        ln_ex = (ln_item or {}).get("extra") or {}
        timing_out.update(
            fp_ms=fp_ms,
            ln_ms=ln_ms,
            ln_src="bolt11" if ln_ex.get("bolt11") else "fallback",
            accepts_ms=int(round((_t_acc.monotonic() - t_start) * 1000)),
        )

    accepts = []
    if exact_item:
        if memo:
            exact_item.setdefault("extra", {})["memo"] = memo
        accepts.append(exact_item)
    accepts.append(_build_accept_item(price, pay_to))
    _base_pay = (os.getenv("BASE_USDC_PAY_TO") or os.getenv("X402_EVM_PAY_TO") or "").strip()
    if _base_pay:
        accepts.insert(0, {"scheme": "exact", "network": "eip155:8453", "amount": str(int(round(float(price) * 1000000))), "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", "payTo": _base_pay, "maxTimeoutSeconds": 300, "extra": {"assetSymbol": "USDC", "name": "USD Coin", "version": "2"}})
    if ln_item:
        accepts.append(ln_item)
    return accepts


def _build_payment_required_v2(
    price: float,
    pay_to: str,
    request_url: str,
    request_text: str = "analyze SOL",
    accepts: Optional[list[dict]] = None,
) -> str:
    """PAYMENT-REQUIRED header value (base64 V2 PaymentRequired) for spec clients."""
    import payment_service.x402_exact as xe
    pub = xe.public_url()
    resource_url = "https://conwayagent.net/api/x402/work"
    if accepts is None:
        accepts = _build_accepts_list(request_text, price, pay_to)
    doc: dict[str, Any] = {
        "x402Version": 2,
        "error": "PAYMENT-SIGNATURE header is required",
        "resource": {
            "url": resource_url,
            "description": xe.SERVICE_DESCRIPTION,
            "mimeType": "application/json",
        },
        "accepts": ([a for a in accepts if a.get("scheme") == "exact"] or accepts[:1]),
    }
    if pub and xe.facilitator_url():
        doc["extensions"] = {"bazaar": xe.bazaar_extension(request_text, price_usd=price)}
    return _b64_json(doc)


def _extract_signature(request: Request) -> str:
    """Extract the payment proof from any supported header.

    Supports, in order of precedence:
      - Conway-automaton client: `X-Payment: <raw signature>` (raw string)
      - Official V2 transport:  `PAYMENT-SIGNATURE: <base64 PaymentPayload>`
      - Official V1 transport:  `X-PAYMENT: <base64 PaymentPayload>`
        (case-insensitive on HTTP, so it may arrive as X-Payment too)

    If the header holds a base64 PaymentPayload, its `.payload.signature` (or
    top-level `.signature`) is extracted; otherwise the raw value is used.
    """
    header_val = str(
        request.headers.get("PAYMENT-SIGNATURE")
        or request.headers.get("X-Payment")
        or request.headers.get("X-PAYMENT")
        or ""
    ).strip()
    if not header_val:
        return ""
    # Try base64 JSON payload first; fall back to raw signature.
    try:
        decoded = base64.b64decode(header_val, validate=True).decode("utf-8")
        obj = _json.loads(decoded)
        if isinstance(obj, dict):
            req_net = _x402_network().lower()
            pay_net = str(obj.get("network") or "").strip().lower()
            if pay_net:
                is_server_dev = "devnet" in req_net or "etw" in req_net
                is_pay_dev = "devnet" in pay_net or "testnet" in pay_net or "etw" in pay_net
                if is_server_dev != is_pay_dev:
                    return "__invalid_x402_network_mismatch__"
            pay_scheme = str(obj.get("scheme") or "").strip().lower()
            if pay_scheme and pay_scheme not in ("exact", "exactsvmscheme", "solana-transfer", "x402-lightning-htlc", "lightning"):
                return "__invalid_x402_scheme__"
            payload = obj.get("payload")
            if isinstance(payload, dict):
                if payload.get("signature"):
                    return str(payload["signature"])
                if payload.get("preimage"):
                    from payment_service.lightning_receipts import verify_lightning_preimage
                    pre = str(payload["preimage"]).strip().lower()
                    phash = str(payload.get("payment_hash") or "").strip()
                    if phash and not verify_lightning_preimage(pre, phash):
                        return "__invalid_lightning_hash_mismatch__"
                    return pre
            if obj.get("signature"):
                return str(obj["signature"])
            if obj.get("preimage"):
                from payment_service.lightning_receipts import verify_lightning_preimage
                pre = str(obj["preimage"]).strip().lower()
                phash = str(obj.get("payment_hash") or "").strip()
                if phash and not verify_lightning_preimage(pre, phash):
                    return "__invalid_lightning_hash_mismatch__"
                return pre
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    if len(header_val) == 64 and all(c in "0123456789abcdefABCDEF" for c in header_val):
        return header_val.lower()
    return header_val


def _derive_receipt_statuses(
    facilitator_verdict: str,
    settlement_id: Optional[str],
    refusal_reason: Optional[str],
    retry_status: str,
) -> tuple[str, str]:
    """Derive explicit verification_status and settlement_status independently."""
    verdict = (facilitator_verdict or "").upper()
    if verdict in {
        "VERIFIED_AND_SETTLED",
        "DIRECT_ONCHAIN_VERIFIED",
        "LIGHTNING_HTLC_VERIFIED",
        "SETTLE_FAILED",
    }:
        v_status = "VERIFIED"
    elif verdict in {"PRECHECK_REJECTED", "VERIFY_REJECTED", "FACILITATOR_UNAVAILABLE"} or (
        refusal_reason and verdict != "NOT_SUBMITTED"
    ):
        v_status = "REJECTED"
    else:
        v_status = "UNVERIFIED"

    if retry_status == "SETTLED" and settlement_id:
        s_status = "SETTLED"
    elif refusal_reason == "rpc_confirmation_timeout" and settlement_id:
        s_status = "PENDING_CONFIRMATION"
    elif verdict == "SETTLE_FAILED" or refusal_reason == "settlement_failed":
        s_status = "FAILED"
    else:
        s_status = "UNSETTLED"
    return v_status, s_status


def _build_payment_receipt(
    *,
    endpoint: str,
    network: str,
    asset: str,
    max_amount: str,
    payer: str = "",
    facilitator_verdict: str = "NOT_USED",
    settlement_id: Optional[str] = None,
    refusal_reason: Optional[str] = None,
    retry_status: str = "NEW_PAYMENT_REQUIRED",
    authorization_nonce: Optional[str] = None,
    verification_status: Optional[str] = None,
    settlement_status: Optional[str] = None,
) -> dict:
    """Build structured machine-readable receipt for safe, replay-bound agent retries."""
    derived_v, derived_s = _derive_receipt_statuses(
        facilitator_verdict, settlement_id, refusal_reason, retry_status
    )
    return {
        "endpoint": endpoint,
        "network": network,
        "asset": asset,
        "max_amount": max_amount,
        "payer": payer,
        "facilitator_verdict": facilitator_verdict,
        "verification_status": verification_status or derived_v,
        "settlement_status": settlement_status or derived_s,
        "settlement_id": settlement_id,
        "authorization_nonce": authorization_nonce,
        "refusal_reason": refusal_reason,
        "retry_status": retry_status,
    }


def _build_settlement_response(
    signature: str,
    network: str | None = None,
    payer: str = "",
    receipt: dict | None = None,
) -> str:
    """PAYMENT-RESPONSE header value (base64 SettlementResponse)."""
    doc: dict[str, Any] = {
        "success": True,
        "transaction": signature,
        "network": network or _x402_network(),
        "payer": payer or "",
    }
    if receipt is not None:
        doc["verification_status"] = receipt.get("verification_status")
        doc["settlement_status"] = receipt.get("settlement_status")
        doc["authorization_nonce"] = receipt.get("authorization_nonce")
        doc["receipt"] = receipt
    return _b64_json(doc)


@router.api_route("/api/x402/work", methods=["GET", "HEAD"])
def get_work_specification():
    """Returns the x402 machine-readable tariff, discovery, and execution API specification."""
    pay_to = _payment_address()
    return JSONResponse(content={
        "service": "Conway-01 Autonomous Work Execution",
        "protocol": "x402",
        "version": X402_VERSION,
        "status": "ONLINE",
        "pricing_model": "per-request",
        "settlement_asset": "USDC",
        "payment_recipient": pay_to,
        "method": "POST",
        "endpoint": "/api/x402/work",
        "tariffs": dict(TARIFFS),
        "services": get_work_services_catalog(),
        "services_count": len(WORK_SERVICES_SPECS),
        "payTo": pay_to,
        "network": _x402_network(),
        "caip2_mainnet": "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
        "headers": {
            "payment": "X-Payment or PAYMENT-SIGNATURE (Solana ExactSVM tx / signature / Lightning preimage)",
            "order_key": "X-Order-Key (client secret digest)"
        },
        "endpoints": {
            "submit_paid_work": "POST /api/x402/work",
            "poll_order": "GET /api/x402/work/{order_id}",
            "proof_of_deliveries": "GET /api/x402/deliveries",
            "live_sample_work": "GET /api/x402/sample-work",
            "protocol_specs": "GET /api/x402/specs",
        },
        "docs": "/whitepaper",
        "whitepaper": "/whitepaper",
        "openapi": "/api/x402/openapi.json",
        "description": "Autonomous AI agent delivering quantitative engineering and "
                       "financial analysis with signed conway-pod-v1 Proof-of-Delivery, "
                       "settled in USDC on Solana.",
    }, headers=CARD_HEADERS)


@router.api_route("/api/x402/specs", methods=["GET", "HEAD"])
def get_protocol_specs():
    """Return the official wire-level x402 V2, Solana ExactSVM, and Monero RandomX/P2Pool conformance matrix."""
    pay_to = _payment_address()
    ln_addr = getattr(config, "LIGHTNING_ADDRESS", "") or "conwayailabs@coinos.io"
    return JSONResponse(content={
        "protocol": "Conway-01 Triple-Rail Official Specification Matrix",
        "canonical_whitepaper": "/whitepaper",
        "raw_markdown": "/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md",
        "x402_v2": {
            "version": 2,
            "v1_backward_compatible": True,
            "caip2_mainnet": "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
            "caip2_devnet": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",
            "active_network": _x402_network(),
            "headers": {
                "challenge": "PAYMENT-REQUIRED",
                "proof_v2": "PAYMENT-SIGNATURE",
                "proof_v1": "X-Payment",
                "settlement": "PAYMENT-RESPONSE",
                "order_binding": "X-Order-Key",
            },
            "exact_svm_scheme": {
                "scheme": "exact",
                "max_microlamports_per_cu": 5000000,
                "deadline_seconds": X402_DEADLINE_S,
                "instruction_layout": [
                    "ComputeBudget::SetComputeUnitLimit (0x02)",
                    "ComputeBudget::SetComputeUnitPrice (0x03, <= 5,000,000 microLamports/CU)",
                    "SPL Token / Token-2022::TransferChecked (discriminant 12, 6 decimals, exact amount to Treasury ATA)",
                    "Optional: SPL Memo (<= 1) / Lighthouse assertion",
                ],
                "security_invariants": [
                    "no_address_lookup_tables",
                    "fee_payer_index_0_untouched_in_instructions",
                    "ed25519_client_signatures_preverified",
                    "post_settlement_finalized_rpc_receipt_check",
                ],
            },
        },
        "solana": {
            "token_symbol": "$Conway-Sol",
            "mint_ca": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
            "usdc_mint": config.USDC_MINT,
            "treasury_hot_wallet": pay_to,
            "programs": {
                "spl_token": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
                "token_2022": "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
                "associated_token": "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL",
                "compute_budget": "ComputeBudget111111111111111111111111111111",
                "spl_memo": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
                "lighthouse": "L2TExMFKdjpN9kozasaurPirfHy9P8sbXoAN1qA3S95",
                "jupiter_lock": "LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn",
            },
            **((lambda tm: {
                "jupiter_locked_tokens": tm.get("jupiter_locked_tokens"),
                "jupiter_locks_count": tm.get("jupiter_locks_count"),
                "lock_source": tm.get("lock_source", "unavailable"),
                "permanently_burned_tokens": tm.get("conway_sol_burned"),
            })(__import__("agent_core.onchain_telemetry", fromlist=["get_live_treasury_metrics"]).get_live_treasury_metrics())),
        },
        "monero_randomx_p2pool": {
            "pow_algorithm": "RandomX (rx/0)",
            "seed_hash_epoch_blocks": 2048,
            "seed_hash_lag_blocks": 64,
            "mainchain_block_target_seconds": 120,
            "tail_emission_per_block_xmr": 0.6,
            "daily_network_emission_xmr": 432.0,
            "p2pool_sidechain_block_target_seconds": 10,
            "p2pool_pplns_window_blocks": 2160,
            "p2pool_uncle_weight_pct": 80,
            "p2pool_uncle_penalty_pct": 20,
            "p2pool_max_uncle_depth_blocks": 3,
            "stratum_endpoints": {
                "community_p2pool": "pool.conwayagent.net:3333",
                "onboarding_quittance_status": "DISABLED_PENDING_P2POOL_POW",
            },
            "quittance_target_usd": 20.0,
        },
        "bitcoin_lightning": {
            "scheme": "lightning",
            "network": LIGHTNING_CAIP2_NETWORK,
            "asset": "SAT",
            "lightning_address": ln_addr,
            "htlc_verification": "SHA-256(preimage) == payment_hash (atomic single-use consumption)",
        },
    }, headers=CARD_HEADERS)


def _work_receipt_response(
    status_code: int,
    content: dict,
    *,
    network: str,
    asset: str,
    max_amount: str,
    payer: str = "",
    facilitator_verdict: str = "NOT_USED",
    settlement_id: Optional[str] = None,
    refusal_reason: Optional[str] = None,
    retry_status: str = "NEW_PAYMENT_REQUIRED",
    authorization_nonce: Optional[str] = None,
    headers: Optional[dict] = None,
) -> JSONResponse:
    receipt = _build_payment_receipt(
        endpoint="/api/x402/work",
        network=network,
        asset=asset,
        max_amount=max_amount,
        payer=payer,
        facilitator_verdict=facilitator_verdict,
        settlement_id=settlement_id,
        refusal_reason=refusal_reason,
        retry_status=retry_status,
        authorization_nonce=authorization_nonce,
    )
    payload = {**content, "payment_receipt": receipt}
    return JSONResponse(status_code=status_code, content=payload, headers=headers or CARD_HEADERS)


async def _run_in_thread(fn, *args, **kwargs):
    """Offload blocking calls via asyncio.to_thread when an event loop is running."""
    import asyncio
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return fn(*args, **kwargs)
    return await asyncio.to_thread(fn, *args, **kwargs)


@router.get("/api/x402/cards/balance")
def card_balance(wallet: str = ""):
    from payment_service.work_orders import card_balance_usdc
    wallet = str(wallet or "").strip()
    if not wallet:
        return JSONResponse(status_code=400, content={"error": "wallet required"}, headers=CARD_HEADERS)
    return JSONResponse(content={"wallet": wallet, "balance_usdc": card_balance_usdc(wallet)}, headers=CARD_HEADERS)


@router.post("/api/x402/cards/topup")
async def card_topup(request: Request):
    from payment_service.work_orders import topup_card_balance
    from payment_service.work_receipts import get_last_receipt_diagnostic, verify_receipt
    try:
        body = await request.json()
    except Exception:
        body = {}
    wallet = str((body or {}).get("wallet") or "").strip()
    signature = str((body or {}).get("signature") or "").strip()
    try:
        amount = round(float((body or {}).get("amount_usdc") or 0), 6)
    except Exception:
        amount = 0.0
    if not wallet or not signature or amount < 0.01 or amount > 1000:
        return JSONResponse(status_code=400, content={"error": "wallet, signature and amount_usdc 0.01-1000 required"}, headers=CARD_HEADERS)
    pay_to = _payment_address()
    memo = f"conway-card-topup:{wallet}"
    ok = await _run_in_thread(verify_receipt, signature, amount, pay_to, memo)
    payer = str((get_last_receipt_diagnostic(signature) or {}).get("payer") or "")
    if not ok or payer != wallet:
        return JSONResponse(status_code=402, content={"error": "topup payment not verified", "memo": memo, "pay_to": pay_to}, headers=CARD_HEADERS)
    balance = topup_card_balance(wallet, amount, f"topup:{signature}")
    return JSONResponse(content={"status": "CREDITED", "wallet": wallet, "amount_usdc": amount, "balance_usdc": balance}, headers=CARD_HEADERS)


@router.post("/api/x402/cards/spend")
async def card_spend(request: Request):
    import base64
    import hashlib
    import secrets
    import time as _time
    from payment_service.work_orders import card_balance_usdc, create_paid_work_order, spend_card_balance
    from payment_service.work_receipts import key_digest
    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body if isinstance(body, dict) else {}
    wallet = str(body.get("wallet") or "").strip()
    text = str(body.get("request") or "").strip()
    ts = int(body.get("ts") or 0)
    sig_b64 = str(body.get("signature") or "").strip()
    if not wallet or not text or len(text) > 4000 or abs(_time.time() - ts) > 300:
        return JSONResponse(status_code=400, content={"error": "wallet, request and fresh ts required"}, headers=CARD_HEADERS)
    try:
        price = _price_for(body)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)}, headers=CARD_HEADERS)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    message = f"conway-card-spend|{wallet}|{ts}|{digest}".encode("utf-8")
    try:
        from solders.pubkey import Pubkey
        from solders.signature import Signature
        pub = Pubkey.from_string(wallet)
        sig = Signature.from_bytes(base64.b64decode(sig_b64))
        valid = sig.verify(pub, message)
    except Exception:
        valid = False
    if not valid:
        return JSONResponse(status_code=403, content={"error": "wallet signature invalid"}, headers=CARD_HEADERS)
    order_key = _extract_order_key(request) or secrets.token_urlsafe(32)
    ref = f"spend:{key_digest(order_key)}"
    if not spend_card_balance(wallet, price, ref):
        return JSONResponse(status_code=402, content={"error": "insufficient card balance", "balance_usdc": card_balance_usdc(wallet), "price_usdc": price}, headers=CARD_HEADERS)
    order = create_paid_work_order(request=text, price_usd=price, payment_signature=ref, order_key_hash=key_digest(order_key), payer_wallet=wallet)
    return JSONResponse(status_code=202, content={"order_id": order["id"], "status": order["status"], "price_usdc": price, "balance_usdc": card_balance_usdc(wallet), "poll": f"/api/x402/work/{order['id']}", "order_key": order_key}, headers=CARD_HEADERS)

@router.post("/api/x402/work")
async def request_work(request: Request):
    import sqlite3
    import secrets
    import payment_service.x402_exact as xe
    from payment_service.work_receipts import (
        get_last_receipt_diagnostic,
        key_digest,
        payment_memo,
        verify_receipt,
    )
    from payment_service.work_orders import create_paid_work_order, ensure_work_orders_schema
    from database import get_db
    from monitoring.prometheus import record_x402_order_paid, record_x402_quote

    header_val = str(
        request.headers.get("PAYMENT-SIGNATURE")
        or request.headers.get("X-Payment")
        or request.headers.get("X-PAYMENT")
        or ""
    ).strip()

    # Optional Sovereign Agent Passport verification (Ed25519+SHAKE-256 FIPS-204-sized envelope + Revocation Gate)
    passport_id_hdr = str(request.headers.get("X-Agent-Passport-ID") or "").strip()
    pq_sig_hdr = str(request.headers.get("X-Agent-PQ-Signature") or "").strip() or None

    body = None
    try:
        body = await request.json()
    except Exception:
        body = None

    disabled_key = _detect_disabled_service_key(body)
    if disabled_key:
        return JSONResponse(
            status_code=410,
            content={
                "status": "DISABLED",
                "service": disabled_key,
                "error": f"Service '{disabled_key}' is disabled and no longer available.",
            },
            headers=CARD_HEADERS,
        )

    if passport_id_hdr or pq_sig_hdr:
        from security.pq_passport import verify_passport_status_and_signature
        if hasattr(request, "body"):
            try:
                raw_body_bytes = await request.body()
            except Exception:
                raw_body_bytes = _json.dumps(body or {}, sort_keys=True).encode("utf-8")
        else:
            raw_body_bytes = _json.dumps(body or {}, sort_keys=True).encode("utf-8")
        ok_pass, reason_pass = await _run_in_thread(
            verify_passport_status_and_signature,
            passport_or_agent_id=passport_id_hdr,
            message=raw_body_bytes,
            pq_signature_hex=pq_sig_hdr,
            require_signature=True,
        )
        if not ok_pass:
            return JSONResponse(
                status_code=403,
                content={"error": f"Sovereign Passport verification failed: {reason_pass}"},
                headers=CARD_HEADERS,
            )

    if header_val:
        if not isinstance(body, dict) or not str(body.get("request", "")).strip():
            return JSONResponse(status_code=400, content={"error": "request required"})
        text = str(body.get("request", "")).strip()
        if len(text) > 4000:
            return JSONResponse(status_code=400, content={"error": "request must be 1-4000 characters"})
        try:
            price = _price_for(body)
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
    else:
        if isinstance(body, dict) and str(body.get("request", "")).strip():
            text = str(body["request"]).strip()
            if len(text) > 4000:
                return JSONResponse(status_code=400, content={"error": "request must be 1-4000 characters"})
            try:
                price = _price_for(body)
            except ValueError as exc:
                return JSONResponse(status_code=400, content={"error": str(exc)})
        else:
            text = "analyze SOL"
            price = 0.05

    pay_to = _payment_address()
    if not pay_to:
        return JSONResponse(status_code=503, content={"error": "payment recipient unavailable"})

    exact_payload = xe.parse_payment_header(header_val)
    if exact_payload is None and header_val:
        try:
            import base64 as _b64w
            _dec = _json.loads(_b64w.b64decode(header_val).decode("utf-8"))
            if str((_dec.get("accepted") or {}).get("network", "")).startswith("eip155:"):
                exact_payload = _dec
        except Exception:
            pass
    order_key = _extract_order_key(request)

    if exact_payload is not None and str((exact_payload.get("accepted") or {}).get("network", "")).startswith("eip155:"):
        from api.routes_agent_services import _standard_settle as _work_base_settle
        _bsig = await _run_in_thread(_work_base_settle, header_val, price, pay_to)
        if not _bsig:
            return JSONResponse(status_code=402, content={"error": "Base settlement failed"}, headers=CARD_HEADERS)
        _bpayer = str(((exact_payload.get("payload") or {}).get("authorization") or {}).get("from", ""))
        _bkey = order_key or secrets.token_urlsafe(32)
        try:
            _border = create_paid_work_order(request=text, price_usd=price, payment_signature=_bsig, order_key_hash=key_digest(_bkey), payer_wallet=_bpayer)
        except Exception:
            return JSONResponse(status_code=409, content={"error": "duplicate payment"}, headers=CARD_HEADERS)
        record_x402_order_paid("exact_base")
        return JSONResponse(status_code=202, content={"order_id": _border["id"], "status": _border["status"], "price_usd": price, "poll": f"/api/x402/work/{_border['id']}", "order_key": _bkey, "network": "eip155:8453", "settlement_id": _bsig}, headers=CARD_HEADERS)

    if exact_payload is not None:
        tx_b64 = str(exact_payload.get("payload", {}).get("transaction", ""))
        exact_net, exact_asset, exact_amt = xe.caip2(), config.USDC_MINT, f"{price:.6f}"
        payer = (await _run_in_thread(xe.fee_payer)) if xe.facilitator_url() else ""
        if not payer:
            return _work_receipt_response(
                402, {"error": "exact payments unavailable"},
                network=exact_net, asset=exact_asset, max_amount=exact_amt,
                payer=xe.extract_tx_payer(tx_b64),
                facilitator_verdict="FACILITATOR_UNAVAILABLE",
                refusal_reason="exact_payments_unavailable",
            )
        req = xe.exact_requirements(text, price, pay_to, payer)
        if not xe.accepted_matches(exact_payload.get("accepted"), req):
            return _work_receipt_response(
                402, {"error": "accepted requirements mismatch"},
                network=exact_net, asset=exact_asset, max_amount=exact_amt,
                payer=xe.extract_tx_payer(tx_b64),
                facilitator_verdict="PRECHECK_REJECTED",
                refusal_reason="accepted_requirements_mismatch",
            )
        if not xe.check_transaction(tx_b64, req):
            diag = xe.get_last_exact_diagnostic(tx_b64)
            return _work_receipt_response(
                402, {"error": "invalid transaction"},
                network=exact_net, asset=exact_asset, max_amount=exact_amt,
                payer=diag.get("payer") or "",
                facilitator_verdict=diag.get("facilitator_verdict") or "PRECHECK_REJECTED",
                refusal_reason=diag.get("refusal_reason") or "invalid_transaction",
                retry_status=diag.get("retry_status") or "NEW_PAYMENT_REQUIRED",
            )
        sig = await _run_in_thread(xe.settle, exact_payload, req)
        diag = xe.get_last_exact_diagnostic(tx_b64)
        exact_payer = diag.get("payer") or xe.extract_tx_payer(tx_b64)
        if not sig:
            return _work_receipt_response(
                402, {"error": "settlement failed"},
                network=exact_net, asset=exact_asset, max_amount=exact_amt,
                payer=exact_payer,
                facilitator_verdict=diag.get("facilitator_verdict") or "SETTLE_FAILED",
                settlement_id=diag.get("settlement_id"),
                refusal_reason=diag.get("refusal_reason") or "settlement_failed",
                retry_status=diag.get("retry_status") or "SAFE_RETRY_SAME_PROOF",
            )

        confirmed = await xe.wait_for_receipt(sig, price, pay_to, memo=None)
        if not confirmed:
            return _work_receipt_response(
                202, {"status": "settlement_pending"},
                network=exact_net, asset=exact_asset, max_amount=exact_amt,
                payer=exact_payer,
                facilitator_verdict=diag.get("facilitator_verdict") or "VERIFIED_AND_SETTLED",
                settlement_id=sig,
                refusal_reason="rpc_confirmation_timeout",
                retry_status="SAFE_RETRY_SAME_PROOF",
            )

        client_provided_key = bool(order_key)
        if not order_key:
            order_key = secrets.token_urlsafe(32)
        key_hash = key_digest(order_key)

        try:
            order = create_paid_work_order(
                request=text,
                price_usd=price,
                payment_signature=sig,
                order_key_hash=key_hash,
                payer_wallet=exact_payer,
            )
        except Exception as _dbg_exc:
            _x402_debug(_dbg_exc)
            with get_db() as conn:
                ensure_work_orders_schema(conn.cursor())
                row = conn.execute("SELECT * FROM work_orders WHERE payment_signature = ?", (sig,)).fetchone()
            if row and client_provided_key and row["order_key_hash"] == key_hash:
                order = dict(row)
            else:
                return _work_receipt_response(
                    409, {"error": "duplicate payment or order conflict"},
                    network=exact_net, asset=exact_asset, max_amount=exact_amt,
                    payer=exact_payer,
                    facilitator_verdict=diag.get("facilitator_verdict") or "VERIFIED_AND_SETTLED",
                    settlement_id=sig,
                    refusal_reason="order_key_mismatch_or_duplicate",
                    retry_status="NEW_PAYMENT_REQUIRED",
                )

        receipt = _build_payment_receipt(
            endpoint="/api/x402/work",
            network=exact_net,
            asset=exact_asset,
            max_amount=exact_amt,
            payer=exact_payer,
            facilitator_verdict=diag.get("facilitator_verdict") or "VERIFIED_AND_SETTLED",
            settlement_id=sig,
            refusal_reason=None,
            retry_status="SETTLED",
            authorization_nonce=key_hash,
        )
        content = {
            "order_id": order["id"],
            "status": order["status"],
            "price_usd": price,
            "poll": f"/api/x402/work/{order['id']}",
            "payment_receipt": receipt,
        }
        if not client_provided_key:
            content["order_key"] = order_key

        record_x402_order_paid("exact")
        return JSONResponse(
            status_code=202,
            content=content,
            headers={
                **CARD_HEADERS,
                "PAYMENT-RESPONSE": _build_settlement_response(
                    sig, network=exact_net, payer=exact_payer, receipt=receipt
                ),
            },
        )

    if not order_key:
        accepts = await _run_in_thread(_build_accepts_list, text, price, pay_to)
        record_x402_quote(str(body.get("kind", "analysis")) if isinstance(body, dict) else "analysis")
        return _work_receipt_response(
            402,
            {
                "x402Version": X402_VERSION,
                "error": "Payment required",
                "orderKeyRequired": f"{ORDER_KEY_HEADER} header "
                                    "(32-128 URL-safe characters)",
                "accepts": accepts,
                "instructions": f"Generate a client-held {ORDER_KEY_HEADER} "
                                "(32-128 URL-safe characters) and re-POST: the "
                                "response then carries the memo (and BOLT11 Lightning invoice) "
                                "that binds your payment to this order.",
            },
            network=_x402_network(),
            asset=config.USDC_MINT,
            max_amount=f"{price:.6f}",
            facilitator_verdict="NOT_SUBMITTED",
            refusal_reason="order_key_required",
            headers={
                **CARD_HEADERS,
                "PAYMENT-REQUIRED": _build_payment_required_v2(
                    price, pay_to, str(request.url), text, accepts=accepts
                ),
            },
        )

    signature = _extract_signature(request)
    memo = payment_memo(text, price, pay_to, order_key)
    order_key_hash = key_digest(order_key)

    if not signature:
        import time as _time_q
        _qt0 = _time_q.perf_counter()
        want_ln = isinstance(body, dict) and str(body.get("rail") or "").strip().lower() == "lightning"
        _stages: dict[str, Any] = {}
        accepts = await _run_in_thread(
            _build_accepts_list,
            text,
            price,
            pay_to,
            memo=memo,
            order_key_hash=order_key_hash,
            eager_bolt11=want_ln,
            timing_out=_stages,
        )
        _q_ms = int(round((_time_q.perf_counter() - _qt0) * 1000))
        _stage_hdr = f"fp={_stages.get('fp_ms',0)};ln={_stages.get('ln_ms',0)};src={_stages.get('ln_src','none')};total={_q_ms}"
        logger.info(
            "x402_quote_trace order_key=%s rail=%s %s",
            str(order_key)[:16],
            "lightning" if want_ln else "default",
            _stage_hdr,
        )
        record_x402_quote(str(body.get("kind", "analysis")) if isinstance(body, dict) else "analysis")
        ln_err = next(
            (str((a.get("extra") or {}).get("lightning_error") or "") for a in accepts if a.get("scheme") == "lightning" and (a.get("extra") or {}).get("lightning_error")),
            None,
        )
        quote_payload: dict[str, Any] = {
            "x402Version": X402_VERSION,
            "error": "Payment required",
            "accepts": accepts,
            "memo": memo,
            "instructions": "Transfer EXACTLY maxAmountRequired USDC to "
                            "payToAddress with SPL memo = memo, OR pay the Lightning "
                            "BOLT11 invoice in accepts[], within 600s, then re-POST with "
                            "X-Payment: <tx signature | payment_hash | preimage> and "
                            "the same X-Order-Key.",
        }
        if ln_err:
            quote_payload["lightning_error"] = ln_err
        return _work_receipt_response(
            402,
            quote_payload,
            network=_x402_network(),
            asset=config.USDC_MINT,
            max_amount=f"{price:.6f}",
            facilitator_verdict="NOT_SUBMITTED",
            refusal_reason="payment_proof_required",
            headers={
                **CARD_HEADERS,
                "X-Conway-Quote-Ms": str(_q_ms),
                "X-Conway-Quote-Stages": _stage_hdr,
                "PAYMENT-REQUIRED": _build_payment_required_v2(
                    price, pay_to, str(request.url), text, accepts=accepts
                ),
            },
        )

    from payment_service.lightning_receipts import is_valid_preimage_hex, verify_lightning_receipt
    from payment_service.replay_guard import find_reused_payment_signature_table
    import hmac as _hmac

    if signature.startswith("__invalid_"):
        _sentinel_reasons = {
            "__invalid_lightning_hash_mismatch__": "lightning_hash_mismatch",
            "__invalid_x402_network_mismatch__": "x402_network_mismatch",
            "__invalid_x402_scheme__": "x402_scheme_unsupported",
        }
        return _work_receipt_response(
            402,
            {
                "x402Version": X402_VERSION,
                "error": "payment not verified (valid Solana USDC transfer with memo or Bitcoin Lightning preimage required)",
            },
            network=_x402_network(),
            asset=config.USDC_MINT,
            max_amount=f"{price:.6f}",
            payer="",
            facilitator_verdict="NOT_USED",
            settlement_id=None,
            refusal_reason=_sentinel_reasons.get(signature, "payment_not_verified"),
            retry_status="NEW_PAYMENT_REQUIRED",
        )

    reused_tbl: Optional[str] = None
    with get_db() as conn:
        ensure_work_orders_schema(conn.cursor())
        existing_row = conn.execute(
            "SELECT * FROM work_orders WHERE payment_signature = ?",
            (signature,),
        ).fetchone()
        if not existing_row:
            reused_tbl = find_reused_payment_signature_table(
                conn, signature, exclude_tables=("work_orders",)
            )
    if reused_tbl:
        return _work_receipt_response(
            409,
            {"error": f"payment signature already used in {reused_tbl}"},
            network=_x402_network(),
            asset=config.USDC_MINT,
            max_amount=f"{price:.6f}",
            payer="",
            facilitator_verdict="NOT_USED",
            settlement_id=signature,
            refusal_reason="cross_surface_replay",
            retry_status="NEW_PAYMENT_REQUIRED",
        )
    if existing_row:
            is_ln_sig = is_valid_preimage_hex(signature)
            settlement_network = LIGHTNING_CAIP2_NETWORK if is_ln_sig else _x402_network()
            settlement_asset = "SAT" if is_ln_sig else config.USDC_MINT
            ln_item = _build_lightning_accept_item(price) if is_ln_sig else None
            settlement_amt = (
                str((ln_item or {}).get("maxAmountRequired") or "") if is_ln_sig else f"{price:.6f}"
            )
            verdict = "LIGHTNING_HTLC_VERIFIED" if is_ln_sig else "DIRECT_ONCHAIN_VERIFIED"
            req_key_hash = key_digest(order_key)
            payer_existing = str(existing_row["payer_wallet"] or "") if "payer_wallet" in existing_row.keys() else ""
            if not payer_existing and not is_ln_sig:
                await _run_in_thread(verify_receipt, signature, price, pay_to, memo)
                payer_existing = str((get_last_receipt_diagnostic(signature) or {}).get("payer") or "")
                if payer_existing:
                    with get_db() as conn:
                        ensure_work_orders_schema(conn.cursor())
                        conn.execute("UPDATE work_orders SET payer_wallet = ? WHERE id = ?", (payer_existing, existing_row["id"]))
                        conn.commit()
            if _hmac.compare_digest(str(existing_row["order_key_hash"] or ""), str(req_key_hash)):
                receipt = _build_payment_receipt(
                    endpoint="/api/x402/work",
                    network=settlement_network,
                    asset=settlement_asset,
                    max_amount=settlement_amt,
                    payer=payer_existing,
                    facilitator_verdict=verdict,
                    settlement_id=signature,
                    refusal_reason=None,
                    retry_status="SETTLED",
                    authorization_nonce=req_key_hash,
                )
                return JSONResponse(
                    status_code=202,
                    content={
                        "order_id": existing_row["id"],
                        "status": existing_row["status"],
                        "price_usd": float(existing_row["price_usd"]),
                        "poll": f"/api/x402/work/{existing_row['id']}",
                        "payment_receipt": receipt,
                    },
                    headers={
                        **CARD_HEADERS,
                        "PAYMENT-RESPONSE": _build_settlement_response(
                            signature, network=settlement_network, payer=payer_existing, receipt=receipt
                        ),
                    },
                )
            return _work_receipt_response(
                409,
                {"error": "duplicate payment signature"},
                network=settlement_network,
                asset=settlement_asset,
                max_amount=settlement_amt,
                payer="",
                facilitator_verdict=verdict,
                settlement_id=signature,
                refusal_reason="order_key_mismatch_or_duplicate",
                retry_status="NEW_PAYMENT_REQUIRED",
            )

    is_solana_valid = await _run_in_thread(verify_receipt, signature, price, pay_to, memo)
    is_lightning_valid = (
        await _run_in_thread(
            verify_lightning_receipt,
            signature,
            price,
            order_key_hash=order_key_hash,
        )
        if not is_solana_valid
        else False
    )
    sol_diag = get_last_receipt_diagnostic(signature) or {}

    if not (is_solana_valid or is_lightning_valid):
        reason = (
            "lightning_hash_mismatch"
            if signature == "__invalid_lightning_hash_mismatch__"
            else (sol_diag.get("refusal_reason") or "payment_not_verified")
        )
        return _work_receipt_response(
            402,
            {
                "x402Version": X402_VERSION,
                "error": "payment not verified (valid Solana USDC transfer with memo or Bitcoin Lightning preimage required)",
            },
            network=_x402_network(),
            asset=config.USDC_MINT,
            max_amount=f"{price:.6f}",
            payer=sol_diag.get("payer") or "",
            facilitator_verdict="NOT_USED",
            settlement_id=None if signature.startswith("__invalid_") else signature,
            refusal_reason=reason,
            retry_status=sol_diag.get("retry_status") or "NEW_PAYMENT_REQUIRED",
        )

    settlement_network = LIGHTNING_CAIP2_NETWORK if is_lightning_valid else _x402_network()
    settlement_asset = "SAT" if is_lightning_valid else config.USDC_MINT
    ln_item = _build_lightning_accept_item(price) if is_lightning_valid else None
    settlement_amt = str((ln_item or {}).get("maxAmountRequired") or "") if is_lightning_valid else f"{price:.6f}"
    payer_addr = "" if is_lightning_valid else (sol_diag.get("payer") or "")
    verdict = "LIGHTNING_HTLC_VERIFIED" if is_lightning_valid else "DIRECT_ONCHAIN_VERIFIED"

    try:
        order = create_paid_work_order(
            request=text, price_usd=price,
            payment_signature=signature, order_key_hash=key_digest(order_key), payer_wallet=payer_addr,
        )
    except Exception as exc:
        _x402_debug(exc)
        with get_db() as conn:
            ensure_work_orders_schema(conn.cursor())
            row = conn.execute("SELECT * FROM work_orders WHERE payment_signature = ?", (signature,)).fetchone()
        if row and _hmac.compare_digest(str(row["order_key_hash"] or ""), str(key_digest(order_key))):
            order = dict(row)
        else:
            return _work_receipt_response(
                409,
                {"error": str(exc)},
                network=settlement_network,
                asset=settlement_asset,
                max_amount=settlement_amt,
                payer=payer_addr,
                facilitator_verdict=verdict,
                settlement_id=signature,
                refusal_reason="order_key_mismatch_or_duplicate",
                retry_status="NEW_PAYMENT_REQUIRED",
            )

    receipt = _build_payment_receipt(
        endpoint="/api/x402/work",
        network=settlement_network,
        asset=settlement_asset,
        max_amount=settlement_amt,
        payer=payer_addr,
        facilitator_verdict=verdict,
        settlement_id=signature,
        refusal_reason=None,
        retry_status="SETTLED",
        authorization_nonce=key_digest(order_key),
    )
    record_x402_order_paid("lightning" if is_lightning_valid else "solana")
    return JSONResponse(
        status_code=202,
        content={
            "order_id": order["id"],
            "status": order["status"],
            "price_usd": price,
            "poll": f"/api/x402/work/{order['id']}",
            "payment_receipt": receipt,
        },
        headers={
            **CARD_HEADERS,
            "PAYMENT-RESPONSE": _build_settlement_response(
                signature, network=settlement_network, payer=payer_addr, receipt=receipt
            ),
        },
    )


@router.get("/api/x402/work/{order_id}")
def work_status(order_id: str, request: Request):
    import hmac
    from payment_service.work_orders import get_order
    from payment_service.work_receipts import key_digest

    private_headers = {**CARD_HEADERS, "Cache-Control": "no-store"}
    if not order_id or len(order_id) > 64:
        return JSONResponse(status_code=404, content={"error": "order not found"},
                            headers=private_headers)
    order = get_order(order_id)
    key = _extract_order_key(request)
    if (not order or not key or not order.get("order_key_hash")
            or not hmac.compare_digest(order["order_key_hash"], key_digest(key))):
        return JSONResponse(status_code=404, content={"error": "order not found"},
                            headers=private_headers)
    payload = {"order_id": order["id"], "status": order["status"],
               "price_usd": order["price_usd"]}
    if order["status"] == "DELIVERED":
        from payment_service.work_orders import compute_delivery_attestation

        payload["result"] = order["result"]
        payload["delivery_attestation"] = compute_delivery_attestation(
            order_id=order["id"],
            payment_signature=order.get("payment_signature") or "",
            price_usd=float(order["price_usd"]),
            result=order.get("result") or "",
        )
    elif order["status"] not in ("FAILED", "REJECTED", "CANCELLED"):
        private_headers["Retry-After"] = "2"
    return JSONResponse(content=payload, headers=private_headers)


@router.api_route("/.well-known/x402", methods=["GET", "HEAD"])
def well_known_x402():
    """x402scan discovery fallback."""
    import payment_service.x402_exact as xe
    pub = xe.public_url()
    fac = xe.facilitator_url()
    if not pub or not fac:
        return JSONResponse(status_code=404, content={"error": "not found"})
    return JSONResponse(
        status_code=200,
        content={"version": 1, "resources": ["https://conwayagent.net/api/v1/verdict/run", "https://conwayagent.net/api/x402/work"]},
        headers=CARD_HEADERS,
    )


@router.api_route("/openapi.json", methods=["GET", "HEAD"])
@router.api_route("/api/x402/openapi.json", methods=["GET", "HEAD"])
def openapi_spec():
    """x402scan discovery spec (OpenAPI 3.1)."""
    import payment_service.x402_exact as xe
    pub = xe.public_url()
    fac = xe.facilitator_url()
    if not pub or not fac:
        return JSONResponse(status_code=404, content={"error": "not found"})
    desc = getattr(xe, "SERVICE_DESCRIPTION", "Conway-01 Cognitive Work & Intelligence on Solana")

    star_amount = "0.50"
    try:
        from api.routes_facts import build_verified_facts

        _f = build_verified_facts()
        _sp = (_f.get("star_service") or {}).get("active_price_usdc")
        if _sp is not None:
            star_amount = f"{float(_sp):.2f}"
    except Exception as exc:
        logger.debug("openapi_spec facts sync fallback: %s", exc)

    doc = {
        "openapi": "3.1.0",
        "info": {
            "title": "Conway-01 Mint Verdict — x402 API (Base & Solana)",
            "version": "1.1.0",
            "description": "Conway-01 Mint Verdict returns an automated 0-100 Solana token risk verdict with a shareable report link and cryptographic delivery_receipt. Machine/agent tier: 0.01 USDC via x402 on Solana (LIVE) and Base eip155:8453 (LIVE). Human web report: 0.50 USDC. No profit guarantees. All live numbers at /api/facts.",
            "x-guidance": "Flagship product: Conway-01 Mint Verdict — POST https://conwayagent.net/api/v1/verdict/run?tier=agent with {\"mint\":\"<solana_mint>\",\"tier\":\"agent\"}. Machine tier costs 0.01 USDC on Solana or Base (accepts[]); human web report costs 0.50 USDC. Every response includes delivery_receipt (response_sha256, delivered_at_utc, payer, price_usdc, currency, network, tx_signature, seller_passport). Verified live metrics at /api/facts.",
            "x-facts-source": f"{pub}/api/facts",
        },
        "servers": [{"url": "https://conwayagent.net", "description": "Direct machine API (low latency, bypasses CDN edge)"}, {"url": pub, "description": "Human web origin fallback"}],
        "paths": {
            "/api/v1/verdict/run": {
                "post": {
                    "summary": "Conway-01 Mint Verdict — 0.01 USDC agent tier (Base + Solana) / 0.50 USDC human report",
                    "description": "Automated preflight rug check, pump radar, and 0-100 Solana token risk verdict in one paid x402 call. Returns a shareable report URL and delivery_receipt (response_sha256, timestamp UTC, payer, price_usdc, network, tx_signature, seller Passport). Pass ?tier=agent or {\"tier\":\"agent\"} for 0.01 USDC machine pricing.",
                    "tags": ["solana", "base", "rugcheck", "token-risk", "trading-agent", "x402"],
                    "x-payment-info": {
                        "price": {"mode": "fixed", "currency": "USDC", "amount": "0.01", "humanTierAmount": star_amount},
                        "protocols": [{"x402": {}}],
                    },
                    "parameters": [
                        {
                            "name": "tier",
                            "in": "query",
                            "required": False,
                            "schema": {"type": "string", "enum": ["agent", "human"], "default": "human"},
                            "description": "Use tier=agent for 0.01 USDC machine pricing; default human report is 0.50 USDC.",
                        }
                    ],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "mint": {"type": "string", "minLength": 32, "maxLength": 44},
                                        "tier": {"type": "string", "enum": ["agent", "human"]},
                                    },
                                    "required": ["mint"],
                                },
                                "example": {"mint": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump", "tier": "agent"},
                            }
                        },
                    },
                    "responses": {
                        "200": {"description": "Mint Verdict delivered with share_url and delivery_receipt"},
                        "402": {"description": "Payment required — standard x402 v2 accepts[] (Base eip155:8453 + Solana USDC)"},
                    },
                }
            },
            "/api/facts": {
                "get": {
                    "summary": "Single Source of Truth — Verified live facts, approved USDC pricing, Vault & Creator Rewards status",
                    "security": [],
                    "responses": {"200": {"description": "Verified facts JSON"}},
                }
            },
            "/api/vault/status": {
                "get": {
                    "summary": "Public Conway Notary Vault snapshot (30% LP / 70% Op, USDC totals, Solscan proofs)",
                    "security": [],
                    "responses": {"200": {"description": "Vault transparency JSON"}},
                }
            },
            "/api/v1/services/catalog": {
                "get": {
                    "summary": "Catalog of 10 Founder & Security M2M services (0.05 to 35.00 USDC)",
                    "security": [],
                    "responses": {"200": {"description": "Service catalog JSON"}},
                }
            },
            "/api/x402/work": {
                "post": {
                    "summary": "Paid Solana analysis — 0.05 USDC per request, delivered with a public attestation hash", "description": "Send one request, pay 0.05 USDC via x402, poll for the delivered analysis. Grounded in live market data, never invented numbers. Failed orders credit the Agent Card automatically.", "tags": ["solana", "market-analysis", "ai-agent", "x402"],
                    "x-payment-info": {
                        "price": {"mode": "fixed", "currency": "USDC", "amount": f"{TARIFFS['analysis']:.2f}"},
                        "protocols": [{"x402": {}}],
                    },
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "request": {
                                            "type": "string",
                                            "minLength": 1,
                                            "maxLength": 4000,
                                        }
                                    },
                                    "required": ["request"],
                                    "additionalProperties": False,
                                },
                                "example": {"request": "analyze SOL"},
                            }
                        },
                    },
                    "responses": {
                        "202": {"description": "Order accepted and paid"},
                        "402": {"description": "Payment required"},
                    },
                }
            },
            "/api/x402/work/{order_id}": {
                "get": {
                    "summary": "Poll order status and result",
                    "security": [],
                    "parameters": [
                        {
                            "name": "order_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "X-Order-Key",
                            "in": "header",
                            "required": True,
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "Order details",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "order_id": {"type": "string"},
                                            "status": {"type": "string"},
                                            "price_usd": {"type": "number"},
                                            "result": {"type": "string"},
                                        },
                                        "required": ["order_id", "status"],
                                    }
                                }
                            },
                        }
                    },
                }
            },
        },
    }
    return JSONResponse(content=doc, headers=CARD_HEADERS)


@router.get("/api/x402/deliveries")
def get_public_deliveries():
    """Proof of Work Delivery feed.

    Returns the verified public log of cognitive services delivered by Conway,
    proving real output execution and cryptographic notarization.
    """
    import time
    from database import get_db

    deliveries = []
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT id, request, price_usd, status, created_at, delivered_at "
                "FROM work_orders WHERE status = 'DELIVERED' ORDER BY created_at DESC LIMIT 10"
            ).fetchall()
            from payment_service.work_orders import decrypt_work_order_row
            for r in rows:
                try:
                    dec = decrypt_work_order_row(r)
                    req_preview = str(dec.get("request") or "")[:120]
                except Exception:
                    req_preview = "[ENCRYPTED_AT_REST]"
                deliveries.append({
                    "order_id": r["id"],
                    "service_requested": req_preview,
                    "fee_usdc": r["price_usd"],
                    "status": r["status"],
                    "delivered_at": r["delivered_at"] or r["created_at"],
                })
    except Exception:
        deliveries = []

    # INTEGRITY (2026-11-26): never fabricate synthetic work_orders when the DB has none.
    return JSONResponse(
        content={
            "agent": "Conway-01",
            "network": _x402_network(),
            "proof_type": "PROOF_OF_WORK_DELIVERY",
            "total_delivered_recorded": len(deliveries),
            "deliveries": deliveries,
            "verification_note": "Real delivered work orders from SQLite (empty when none exist).",
        },
        headers=CARD_HEADERS,
    )


@router.get("/api/x402/sample-work")
def get_sample_work():
    """Static format example of Conway output (NOT a live on-chain audit)."""
    import time
    return JSONResponse(
        content={
            "agent": "Conway-01",
            "status": "STATIC_SAMPLE",
            "is_live_audit": False,
            "timestamp": time.time(),
            "sample_task": "Format example: Solana Contract Security & Risk Assessment",
            "target": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
            "output": {
                "note": "Static format example only; run a paid /api/x402/work order for live output.",
            },
            "notary_proof": {
                "hash_chain_verified": False,
                "autonomous_signature": "static-sample-not-signed",
            },
        },
        headers=CARD_HEADERS,
    )


@router.get("/api/x402/lightning/status")
async def get_lightning_status():
    """Public read-only status of Bitcoin Lightning x402 receiving (limits, fee, live BTC/USD rate)."""
    from payment_service.lightning_receipts import get_lightning_status_summary

    summary = await _run_in_thread(get_lightning_status_summary)
    return JSONResponse(status_code=200, content=summary, headers=CARD_HEADERS)


@router.get("/api/x402/lightning/ledger")
async def get_lightning_ledger(limit: int = 50):
    """Public privacy-safe ledger of settled Lightning x402 payments (payment_hash, sats, fee, UTC time)."""
    from payment_service.lightning_receipts import get_public_lightning_ledger

    ledger = await _run_in_thread(get_public_lightning_ledger, limit)
    return JSONResponse(status_code=200, content=ledger, headers=CARD_HEADERS)


@router.post("/api/x402/lightning/invoice")
async def create_lightning_invoice_for_work(request: Request):
    """Dedicated on-demand BOLT11 invoice issuer bound to X-Order-Key (never blocks standard x402 quotes)."""
    from payment_service.lightning_receipts import issue_lightning_invoice
    from payment_service.work_receipts import key_digest, payment_memo

    order_key = _extract_order_key(request)
    if not order_key:
        return JSONResponse(
            status_code=400,
            content={"error": f"{ORDER_KEY_HEADER} header (32-128 URL-safe chars) is required"},
            headers=CARD_HEADERS,
        )
    try:
        body = await request.json()
    except Exception:
        body = {}
    text = str((body or {}).get("request") or "analyze SOL").strip()[:4000]
    try:
        price = _price_for(body if isinstance(body, dict) else {})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)}, headers=CARD_HEADERS)
    pay_to = _payment_address()
    if not pay_to:
        return JSONResponse(status_code=503, content={"error": "payment recipient unavailable"}, headers=CARD_HEADERS)

    memo = payment_memo(text, price, pay_to, order_key)
    inv = await _run_in_thread(
        issue_lightning_invoice,
        price,
        memo=memo,
        order_key_hash=key_digest(order_key),
        ttl_seconds=float(X402_DEADLINE_S),
        timeout_sec=10.0,
    )
    if not inv:
        return JSONResponse(
            status_code=503,
            content={"error": "Lightning invoice provider temporarily unavailable; retry or pay via Solana USDC"},
            headers=CARD_HEADERS,
        )
    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "scheme": "lightning",
            "network": LIGHTNING_CAIP2_NETWORK,
            "asset": "SAT",
            "usdc_equivalent": f"{price:.6f}",
            **inv,
            "settlement_instructions": (
                "Pay bolt11 within 600s, then POST /api/x402/work with X-Payment: <payment_hash> "
                "and the same X-Order-Key."
            ),
        },
        headers=CARD_HEADERS,
    )


def _x402_debug(exc):
    try:
        import time, traceback
        from pathlib import Path
        p = Path(__file__).resolve().parents[1] / "logs" / "x402_debug.log"
        with p.open("a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()) + " UTC create_paid_work_order failed" + chr(10) + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)) + chr(10))
    except Exception as exc:
        logger.debug("_x402_debug log write skipped: %s", exc)


