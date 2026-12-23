"""Canonical Roster of All 100 Unique Technical & Domain Specialists in Conway City.

Each of the 100 agents (#001..#100) holds a distinct specialty covering every
technology, protocol, quantitative engine, security control, legal guardrail,
DePIN daemon, growth channel, and cognitive component required to operate Conway,
explicitly linked to its real system module.
"""
from __future__ import annotations

from typing import Any, Dict, List

PERSONA_DEFINITIONS: List[Dict[str, str]] = [
    {
        "id": "protocol_builder",
        "name": "Builders & Protocol Engineers",
        "short": "Builders",
        "thinking_style": "First-Principles Systems Architecture & Latency",
        "color": "#38bdf8",
    },
    {
        "id": "adversarial_redteam",
        "name": "Adversarial Red-Team Security",
        "short": "Red-Team",
        "thinking_style": "Zero-Trust Threat Modeling & Anti-Sybil",
        "color": "#f43f5e",
    },
    {
        "id": "quant_economist",
        "name": "Quantitative Economists",
        "short": "Economists",
        "thinking_style": "Monte Carlo, Kelly Criterion & Solvency First",
        "color": "#f59e0b",
    },
    {
        "id": "ux_hormozi_critic",
        "name": "Product & UX Hormozi Critics",
        "short": "UX Critics",
        "thinking_style": "Value Equation & Zero-Friction Conversion",
        "color": "#14f195",
    },
    {
        "id": "legal_rwa_auditor",
        "name": "Legal & RWA Compliance",
        "short": "Legal/RWA",
        "thinking_style": "Zero-Custody Civil Law & Geodesic Proofs",
        "color": "#a78bfa",
    },
    {
        "id": "depin_operator",
        "name": "DePIN Hardware Operators",
        "short": "DePIN Ops",
        "thinking_style": "Watt/Hash Efficiency & Physical Uptime",
        "color": "#22d3ee",
    },
    {
        "id": "growth_strategist",
        "name": "Growth & Community Strategists",
        "short": "Growth",
        "thinking_style": "Organic Distribution & Holder Retention",
        "color": "#fb923c",
    },
    {
        "id": "metacog_auditor",
        "name": "Systems & Metacognition Auditors",
        "short": "Metacog",
        "thinking_style": "Bayesian Calibration & Counterfactual Regret",
        "color": "#c084fc",
    },
]

_PERSONA_LOOKUP: Dict[str, Dict[str, str]] = {p["id"]: p for p in PERSONA_DEFINITIONS}

# 100 distinct specs: (profession, technology, linked_system_module, persona_id)
_RAW_SPECIALISTS_100 = [
    # --- 1. Builders & Protocol Engineers (#001..#013) ---
    ("Solana Token-2022 Mint & TransferChecked Architect", "Solana SPL Token-2022", "scripts/distribute_1m_to_holders.py", "protocol_builder"),
    ("FastAPI Async Router & Concurrency Architect", "Python FastAPI / Uvicorn ASGI", "main.py", "protocol_builder"),
    ("Public Gateway Allowlist & Rate-Limit Engineer", "Reverse Proxy Security Gateway", "scripts/public_gateway.py", "protocol_builder"),
    ("SQLite WAL & B-Tree Index Engineer", "SQLite 3 WAL + PRAGMA Synchronous", "database.py", "protocol_builder"),
    ("Cloudflare Tunnel & Zero-Trust Ingress Specialist", "Cloudflare Argo Tunnel (cloudflared)", "scripts/run_gateway.py", "protocol_builder"),
    ("Windows HA Daemon & Auto-Start Supervisor Engineer", "PowerShell Supervisor & Task Scheduler", "scripts/reiniciar_servidor.ps1", "protocol_builder"),
    ("x402 V2 HTTP 402 Settlement Protocol Engineer", "x402 Machine-to-Machine Payment Spec", "api/routes_x402.py", "protocol_builder"),
    ("YouPI-PG Micro-Cent Bijection Architect", "Deterministic Integer Offset Delta [1..99c]", "api/routes_city.py", "protocol_builder"),
    ("PIX BRCode EMV & CRC16-CCITT Checksum Engineer", "EMV QRCPS + CRC16-CCITT (0x1021)", "api/routes_city.py", "protocol_builder"),
    ("Solana Multi-RPC Failover & Non-Blocking Telemetry Engineer", "Async Cache + Exponential Backoff RPC", "agent_core/onchain_telemetry.py", "protocol_builder"),
    ("u8/12-Bit State Quantization & ETag 304 Engineer", "Binary Quantized Payload Compression", "api/routes_city.py", "protocol_builder"),
    ("WebSocket Live Stream & Event Bus Engineer", "FastAPI WebSockets + Real-Time Sync", "frontend/city/websocket.js", "protocol_builder"),
    ("A2A Agent-Card & MCP Interop Protocol Engineer", "Agent2Agent /.well-known/agent-card.json", "scripts/conway_mcp_a2a_client.py", "protocol_builder"),

    # --- 2. Adversarial Red-Team Security (#014..#026) ---
    ("Cross-Table Anti-Replay HTTP 409 Specialist", "Cross-Rail Reference & Signature Dedup", "api/routes_city.py", "adversarial_redteam"),
    ("Ed25519 Cryptographic Signature & Passport Auditor", "PyNaCl Ed25519 Keypair Verification", "api/routes_city.py", "adversarial_redteam"),
    ("HMAC-SHA256 Constant-Time Webhook Security Auditor", "RFC 2104 HMAC + hmac.compare_digest", "api/routes_city.py", "adversarial_redteam"),
    ("Anti-Sybil & Pump.fun Bot/Wash-Trader Filter Engineer", "Heuristic Sybil & Wash-Trade Scoring", "api/routes_airdrop.py", "adversarial_redteam"),
    ("Solana Hot/Cold Signer Key Isolation Specialist", "Segregated Keypairs (Hot Signer vs Cold Notary)", "config.py", "adversarial_redteam"),
    ("WorldStateSimulator Spend-Cap & 0.015 SOL Floor Auditor", "Pre-Execution Safety Constraint Solver", "agent_core/cognitive/reasoning_engine.py", "adversarial_redteam"),
    ("Prompt Injection & Input Sanitization Red-Teamer", "Adversarial Boundary & Schema Filtering", "agent_core/cognitive/brain.py", "adversarial_redteam"),
    ("Frontend XSS & DOM Escaping Security Specialist", "Strict HTML Entity Escaping (escapeHtml)", "frontend/city/ui_inspector.js", "adversarial_redteam"),
    ("Token-2022 ATA Rent & PDA Off-Curve Exclusion Auditor", "Ed25519 On-Curve Pubkey Validation", "scripts/distribute_1m_to_holders.py", "adversarial_redteam"),
    ("Jupiter Lock v2 Escrow Program Offset Verifier", "Binary Memcmp Offset 40 Mint Layout Audit", "agent_core/onchain_telemetry.py", "adversarial_redteam"),
    ("DDoS & Static-Asset Quota Isolation Specialist", "Per-IP Sliding Window + Static Exemption", "scripts/public_gateway.py", "adversarial_redteam"),
    ("Zero-Custody Escrow Dispute & Fraud Preventer", "Non-Custodial P2P Reference Verification", "api/routes_city.py", "adversarial_redteam"),
    ("Automated Forensic Pentest & Regression Suite Engineer", "Hermetic Pytest & Security Regression Matrix", "tests/test_community_100_synthesis.py", "adversarial_redteam"),

    # --- 3. Quantitative Economists (#027..#039) ---
    ("500-Path 90-Day Monte Carlo & CVaR(5%) Quant", "Stochastic Log-Normal Treasury Simulator", "agent_core/skills/city_advanced_math.py", "quant_economist"),
    ("Closed-Loop PID Urban Health Controller Quant", "Proportional-Integral-Derivative Control (Kp/Ki/Kd)", "agent_core/skills/city_advanced_math.py", "quant_economist"),
    ("Quarter-Kelly Treasury Allocation & Reserve Quant", "Fractional Kelly Ruin-Minimization Criterion", "agent_core/skills/city_advanced_math.py", "quant_economist"),
    ("Vickrey Optimal Auction Reserve & Elasticity Economist", "Second-Price Sealed-Bid & Log-Linear Elasticity", "agent_core/skills/city_advanced_math.py", "quant_economist"),
    ("HHI Revenue Concentration & Shannon Entropy Analyst", "Herfindahl-Hirschman Index & Diversity Entropy", "agent_core/skills/city_advanced_math.py", "quant_economist"),
    ("Quadratic Voting sqrt(v) & Wilson 95% Lower-Bound Economist", "Quadratic Governance & Statistical Ranking", "agent_core/cognitive/brain.py", "quant_economist"),
    ("LAW_04 80/20 Deflationary Burn & Buyback Tokenomics Quant", "Supply Contraction & Sovereign Split Math", "economic_core/solana_rent_sweeper.py", "quant_economist"),
    ("Genesis Plot Multi-Factor Real Estate Valuation Quant", "Dynamic Storefront & District Valuation V(p)", "api/routes_city.py", "quant_economist"),
    ("Solana Rent Incinerator Micro-SOL Reclaim Economist", "Dormant ATA Lamport Sweep & 20% Burn", "economic_core/solana_rent_sweeper.py", "quant_economist"),
    ("Net-Profit Airdrop Profitability Gatekeeper", "Founder Profit-Verified Distribution Policy", "agent_core/cognitive/brain.py", "quant_economist"),
    ("Raydium CPMM/DLMM Liquidity & Slippage Economist", "Constant-Product AMM & 50bps Slippage Guard", "ts_executor/build_cpmm_tx.ts", "quant_economist"),
    ("Daily Financial Reconciliation & SHA-256 Ledger Auditor", "Cryptographically Sealed Daily P&L Ledger", "miner_onboarding/routes_miner.py", "quant_economist"),
    ("Multi-Rail Fee Arbitrage Analyst (PIX/UPI/LN/USDC/CONWAY)", "Cross-Rail Basis Points Optimization", "agent_core/skills/city_quant_skills.py", "quant_economist"),

    # --- 4. Product & UX Hormozi Critics (#040..#052) ---
    ("Three.js WebGL 3D Metropolis Engine Architect", "WebGL PBR Camera & Scene Graph Engine", "frontend/city/renderer.js", "ux_hormozi_critic"),
    ("InstancedMesh 100-Citizen & Traffic PBR Shader Artist", "GPU Instanced Rendering & Procedural Shaders", "frontend/city/traffic.js", "ux_hormozi_critic"),
    ("Dynamic Day/Night Atmosphere & Wet-Asphalt PBR Engineer", "Dynamic Roughness & Skybox Lighting", "frontend/city/weather.js", "ux_hormozi_critic"),
    ("3D Urban Grid, Architecture & Plot Renderer", "Squared District Grid & Procedural Towers", "frontend/city/city_plots.js", "ux_hormozi_critic"),
    ("3D Avenue Neon Billboards & Jumbotron Specialist", "Dynamic CanvasTextures & Live Jumbotron", "frontend/city/city_plots.js", "ux_hormozi_critic"),
    ("Cadenced Comic Speech Bubble & Typewriter UX Designer", "10.5s Turn Typewriter & Bubble Positioning", "frontend/city/traffic.js", "ux_hormozi_critic"),
    ("Hormozi Value Equation Funnel Optimizer", "(Dream * Likelihood) / (Delay * Effort)", "frontend/city/ui_inspector.js", "ux_hormozi_critic"),
    ("1-Click Fiat On-Ramp & /pay/{id} Checkout UX Designer", "Direct UPI/PIX QR + Wise/Jupiter Action Links", "api/routes_city.py", "ux_hormozi_critic"),
    ("Phantom & Solflare Wallet Standard Integration Engineer", "Read-Only Browser Wallet Adapter", "frontend/city/wallet.js", "ux_hormozi_critic"),
    ("Lateral Sidebar & Non-Blocking 3D Canvas Layout Designer", "Responsive Docked Inspector & Claim Sidebar", "frontend/conway_city.html", "ux_hormozi_critic"),
    ("Low-Graphics Mode & Mobile Viewport Performance Specialist", "Adaptive Draw-Call & Shadow Reduction", "frontend/city/renderer.js", "ux_hormozi_critic"),
    ("API In-Flight GET Deduplication & Cache UX Engineer", "Promise Dedup & Tab-Hidden Poll Gating", "frontend/city/api.js", "ux_hormozi_critic"),
    ("Visual Poster & OpenGraph Social Card Designer", "Pillow 1600x900 PNG & Twitter Meta Cards", "static/holders_1m_proof_poster.png", "ux_hormozi_critic"),

    # --- 5. Legal & RWA Compliance (#053..#064) ---
    ("WGS84 Geodesic Gauss Shoelace Polygon Mathematician", "Spherical Earth Polygon Area & Centroid Lock", "api/routes_city.py", "legal_rwa_auditor"),
    ("Copernicus Satellite RWA Land Verification Auditor", "Sentinel-2 Bounding-Box & Null-Island Block", "api/routes_city.py", "legal_rwa_auditor"),
    ("Brazilian Civil Code Art. 462 Zero-Custody Legal Specialist", "Option & Precedence Non-Custodial Contract", "api/routes_city.py", "legal_rwa_auditor"),
    ("Land Registry RGI Art. 108 & Public Auctioneer Separator", "Statutory Boundaries vs Direct P2P Transfers", "api/routes_city.py", "legal_rwa_auditor"),
    ("Digital Notary SHA3-256 Deed & Act Attestation Specialist", "Immutable SHA3-256 Urban Registry Ledger", "api/routes_city.py", "legal_rwa_auditor"),
    ("Anonymous Zero-KYC Privacy & GDPR/LGPD Shield Counsel", "Zero-PII Cryptographic Identity Architecture", "frontend/conway_city.html", "legal_rwa_auditor"),
    ("15-Day Physical Buyer Inspection Escrow Protocol Counsel", "Inspection Window & Fraud Recourse SLA", "frontend/conway_city.html", "legal_rwa_auditor"),
    ("Sovereign Startup Incorporation & Corporate Deed Specialist", "Digital Entity Deed Hash & Token Registry", "api/routes_city.py", "legal_rwa_auditor"),
    ("Cross-Border Non-Custodial P2P Payment Compliance Counsel", "Direct Merchant Settlement Without Money Transmission", "api/routes_city.py", "legal_rwa_auditor"),
    ("Ed25519 Signed Work-Receipt Evidence & Auditability Counsel", "Cryptographic Fulfillment Attestation", "api/routes_x402.py", "legal_rwa_auditor"),
    ("Public Claims Accuracy & Anti-Hallucination Transparency Auditor", "Verified Metrics & Claims Manifest Checker", "docs/public_claims.json", "legal_rwa_auditor"),
    ("On-Chain Burn & Jupiter Lock Verifiability Auditor", "Solscan Token-2022 & Escrow Balance Proof", "agent_core/onchain_telemetry.py", "legal_rwa_auditor"),

    # --- 6. DePIN Hardware Operators (#065..#076) ---
    ("Monero RandomX rx/0 Algorithm & Cache Optimizer", "RandomX CPU-Mineable PoW Execution", "miner_onboarding/routes_miner.py", "depin_operator"),
    ("P2Pool Mini 0% Fee PPLNS Stratum :3333 Operator", "Decentralized Stratum Share Pool", "api/routes_city.py", "depin_operator"),
    ("Machine Onboarding & Share-Settlement Engineer", "Zero-KYC Rig Verification & $20 Floor", "miner_onboarding/routes_miner.py", "depin_operator"),
    ("25W Eco-Node TDP & Power-Efficiency Hardware Engineer", "Ultra-Low Wattage Hash/Watt Profiling", "frontend/conway_city.html", "depin_operator"),
    ("Monerod Full-Node P2P Sync & Pruned Storage Operator", "Monero Daemon Block Sync & RPC Probe", "api/routes_city.py", "depin_operator"),
    ("XMRig Thread Affinity, HugePages & MSR Tuning Specialist", "CPU Thread Scheduling & Donate-Level Tuning", "frontend/conway_city.html", "depin_operator"),
    ("Kinetic Energy Grid Exponential Decay & Anti-Bot Physicist", "Half-Life 600s Decay & Hyperbolic Damping", "api/routes_city.py", "depin_operator"),
    ("Bitcoin Lightning Network SAT Rail & Coinos Operator", "Instant Satoshi Micro-Settlement Rail", "api/routes_x402.py", "depin_operator"),
    ("DePIN Fleet Hashrate & Wattage Telemetry Simulator", "Real-Time Fleet Cluster Compute Modeling", "frontend/city/ui_inspector.js", "depin_operator"),
    ("Local Ollama LLM Inference & Edge GPU/CPU Ops Engineer", "Local llama3.2:1b Model Serving (:11434)", "agent_core/llm_adapter.py", "depin_operator"),
    ("Zero-Downtime SQLite WAL Backup & Disaster Recovery Ops", "Atomic Hot SQLite Backup & Retention", "scripts/instalar_autostart_windows.ps1", "depin_operator"),
    ("Multi-Daemon Health Watchdog & Uptime SRE", "/health & /metrics SLA Readiness Monitor", "main.py", "depin_operator"),

    # --- 7. Growth & Community Strategists (#077..#088) ---
    ("Genesis Storefront Merchant Acquisition Strategist", "12 Genesis Slots & Storefront Customization", "frontend/city/city_plots.js", "growth_strategist"),
    ("Sovereign Startup Incubator Ecosystem Growth Lead", "Startup-in-a-Box USDC/CONWAY Launchpad", "api/routes_city.py", "growth_strategist"),
    ("Conway Live Shop 85/14.5/0.25 Host Commerce Strategist", "Creator-Hosted Livestream Checkout Splits", "api/routes_city.py", "growth_strategist"),
    ("Founder Intelligence 4-in-1 Validator Product Lead", "Founder Market Fit & Viability Diagnostic", "api/routes_agent_services.py", "growth_strategist"),
    ("Synthetic Buyer & Executive Dossier Venture Analyst", "Simulated Customer & RWA Appraisal Engine", "api/routes_agent_services.py", "growth_strategist"),
    ("Top-1000 Solana Memecoin Trader Intelligence Strategist", "Pump.fun Alpha Cohort & Tier Allocation", "api/routes_airdrop.py", "growth_strategist"),
    ("SPL Memo-Invite Low-Cost On-Chain Discovery Specialist", "MemoSq4 15-Wallet Batched Invitations", "api/routes_airdrop.py", "growth_strategist"),
    ("Holder Retention & Organic Community Narrative Lead", "256 Verified Holders Proof & X Campaigning", "static/holders_1m_proof_poster.png", "growth_strategist"),
    ("Telegram CEO Bot & Constituent Portal Ops Manager", "Bot Inline Governance & AAC-402 Auth Flow", "agent_core/community_bot.py", "growth_strategist"),
    ("Dev Guild AI Bounty & Developer Onboarding Lead", "SLA Escrow Services & Developer Registry", "api/routes_city.py", "growth_strategist"),
    ("External AI Agent Discovery (/llms.txt & /catalog) Evangelist", "Machine-Readable Storefront & Specs", "api/storefront_page.py", "growth_strategist"),
    ("CoinGecko, Solscan & x402scan Listing & Distribution Lead", "Public Explorer Metadata & Supply Transparency", "docs/public_claims.json", "growth_strategist"),

    # --- 8. Systems & Metacognition Auditors (#089..#100) ---
    ("UCBE v2.6 Unified Cognitive Brain Orchestrator", "Master Cognitive Executive Controller", "agent_core/cognitive/brain.py", "metacog_auditor"),
    ("Bayesian Brier Score & Epistemic Calibration Scientist", "Uncertainty & Overconfidence Penalty Calibrator", "agent_core/cognitive/metacognition.py", "metacog_auditor"),
    ("Sparse TF-IDF Associative Knowledge Graph Scientist", "Dynamic Semantic Topology & Similarity Graph", "agent_core/cognitive/semantic_graph.py", "metacog_auditor"),
    ("Spreading Activation & Cross-Domain Bridge Researcher", "Collins-Loftus Decayed Graph Recall", "agent_core/cognitive/semantic_graph.py", "metacog_auditor"),
    ("Tree-of-Thought Deliberate Search & Pruning Scientist", "Multi-Branch Rollout & Safety Pruning", "agent_core/cognitive/reasoning_engine.py", "metacog_auditor"),
    ("Pearl Counterfactual Credit Assignment Scientist", "Regret Attribution V* - V_chosen Backprop", "agent_core/cognitive/reasoning_engine.py", "metacog_auditor"),
    ("Actor-Critic Neural Policy & TD(0) RL Scientist", "Lightweight On-Loop Policy & Value Network", "agent_core/cognitive/neural_policy.py", "metacog_auditor"),
    ("ER-EWC Fisher Matrix Continual Learning Scientist", "Elastic Weight Consolidation Anti-Forgetting", "agent_core/cognitive/neural_policy.py", "metacog_auditor"),
    ("Hippocampal-Neocortical Cognitive Sleep Scientist", "Dual-Store Episodic-to-Semantic Sleep Cycle", "agent_core/cognitive/consolidator.py", "metacog_auditor"),
    ("CRI 2PL Item Response Theory Psychometrician", "Two-Parameter Logistic Cognitive Ability Scoring", "api/routes_city.py", "metacog_auditor"),
    ("AutoLearner Outcome Evaluation & Feedback Loop Engineer", "Closed-Loop Delta Evaluation & Suggestions", "agent_core/learner.py", "metacog_auditor"),
    ("11-Dimension A/B Cognitive Benchmark Evaluator", "Composite IQ & Retention Regression Tester", "agent_core/cognitive/evaluator.py", "metacog_auditor"),
]

SPECIALIST_ROSTER_100: List[Dict[str, Any]] = [
    {
        "agent_number": idx,
        "agent_id": f"specialist_{idx:03d}",
        "profession": prof,
        "technology": tech,
        "linked_system_module": mod,
        "persona_id": pid,
        "persona_name": _PERSONA_LOOKUP[pid]["name"],
        "persona_short": _PERSONA_LOOKUP[pid]["short"],
        "thinking_style": _PERSONA_LOOKUP[pid]["thinking_style"],
        "color": _PERSONA_LOOKUP[pid]["color"],
    }
    for idx, (prof, tech, mod, pid) in enumerate(_RAW_SPECIALISTS_100, start=1)
]


def get_specialist_roster(n_agents: int = 100) -> List[Dict[str, Any]]:
    """Return `n_agents` system-linked specialist profiles (exact 100 unique roster for n=100)."""
    count = max(1, int(n_agents))
    total = len(SPECIALIST_ROSTER_100)
    if count <= total:
        return [dict(item) for item in SPECIALIST_ROSTER_100[:count]]
    out = [dict(item) for item in SPECIALIST_ROSTER_100]
    for extra_i in range(total, count):
        base = dict(SPECIALIST_ROSTER_100[extra_i % total])
        base["agent_number"] = extra_i + 1
        base["agent_id"] = f"specialist_{extra_i + 1:03d}"
        out.append(base)
    return out

