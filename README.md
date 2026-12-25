# 🚀 CONWAY Autonomous Agent — Mainnet Mode

<div align="center">
  <img src="https://img.shields.io/badge/Python-3.11+-blue.svg" alt="Python Version">
  <img src="https://img.shields.io/badge/FastAPI-0.103.1-009688.svg" alt="FastAPI">
  <img src="https://img.shields.io/badge/Solana-Mainnet-orange.svg" alt="Solana Mainnet">
  <img src="https://img.shields.io/badge/SQLite-Database-003B57.svg" alt="SQLite">
  <img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License MIT">
  <img src="https://img.shields.io/badge/AUTONOMOUS_MODE-ON-red.svg" alt="Autonomous Mode">
</div>

<br/>

> ⚠️ **DISCLAIMER / WARNING:** This software operates in **MAINNET AUTONOMOUS MODE** with real funds when `MAINNET_AUTOMATON_MODE=true`. Before enabling:
>
> 1. **Remote signer REQUIRED** — keys NEVER in this app (HSM/KMS/air-gapped)
> 2. **Multisig MANDATORY** — `MT_MULTISIG_REQUIRED >= 2` + operator pubkeys configured
> 3. **Spend caps REQUIRED** — set `PER_TX_LIMIT_USD`, `HOURLY_LIMIT_USD`, `DAILY_LIMIT_USD`
> 4. **Test on devnet first** — use `.env.example` (devnet mode) before mainnet
> 5. **Survival Contract** — `RENTAL_ENFORCE=true` means the agent must pay `RENTAL_DAILY_USDC` per day or dies (REAL death, not simulation)

An autonomous AI agent that manages its own Solana wallet, executes on-chain transactions, learns from every cycle, and operates autonomously on mainnet.

---

## 📖 Overview

CONWAY is a production-grade autonomous agent built on Solana. Unlike traditional bots, it:

- 🧠 **Reads its own on-chain balance** via Solana JSON-RPC and adjusts cognitive load (`NORMAL` → `LOW_COMPUTE` → `CRITICAL` → `DEAD`) based on available liquidity.
- 🛡️ **Executes mainnet transactions** with multisig, spend caps, whitelist, and remote signer.
- 🔄 **Learns from every cycle** — episodic self-reflection, procedural memory, and tool-learned skills, persisted in SQLite.
- 📉 **Fail-Closed Architecture** — default states always reject operations if invariants are broken.
- 🔑 **Remote Signer** — private keys NEVER in this app; external HSM/KMS/air-gapped signer signs transactions via HTTPS.
- 👥 **Multisig Gate** — `MT_MULTISIG_REQUIRED >= 2` operator approvals required on mainnet.

---

## 🔐 How It Survives — Survival Contract

The agent's existence is paid for. It **must** pay `RENTAL_DAILY_USDC` per day to its creator — otherwise it **dies (REAL death, process kills itself)**. This mirrors the original [Conway Research automaton](https://github.com/Conway-Research/automaton) design: survival is bought with real income, not simulation.

| Tier | Balance (USDC) | Behavior |
|---|---|---|
| `NORMAL` | ≥ `RENTAL_DAILY_USDC` | Full cognition: trading + learning + reflection |
| `LOW_COMPUTE` | 0.5× to 1× daily rent | Trading paused, learning throttled, survival scan active |
| `CRITICAL` | < 0.5× daily rent | Cognition hibernated — only survival scans remain |
| `DEAD` | Rental unpaid for `RENTAL_GRACE_DAYS` | **Process terminates (`kill_main`)**: the agent is dead. |

**The $5,000 creator contract:** `CREATOR_GOAL_USDC=5000` (30-day horizon). The agent's `profit_remit.py` enforces **EARN-FIRST** — it never remits working capital or phantom ledger profit. Only **real, realized PnL** (PnL 7d > 0 AND live balance covers it) triggers remittance. The original bug (sending $5/day from $0.23 capital) is now locked: auto-remit is `false` unless PnL turns green.

---

## 🏗️ Architecture

```mermaid
graph TD
    %% Core Nodes
    Solana((Solana Devnet))
    UI[Dashboard UI / Human Approval]
    
    subgraph Agent Core
        Loop[Autonomy Loop]
        Engine[Survival Engine]
        Memory[(Episodic Memory)]
        Policy[Policy & Guardrails]
        Exec[Auto-Executor]
    end
    
    %% Connections
    Solana <-->|JSON-RPC / Balances| Engine
    Engine -->|Cognitive Load| Loop
    Loop -->|Self-Reflection| Memory
    Loop -->|Proposes Action| Policy
    Policy -->|Validates limits| Exec
    Exec -.->|Quarantine| UI
    UI -->|Approves| Exec
    Exec -->|Broadcasts Tx| Solana

    %% Styling
    style Solana fill:#14F195,stroke:#000,stroke-width:2px,color:#000
    style UI fill:#009688,stroke:#fff,color:#fff
    style Memory fill:#003B57,stroke:#fff,color:#fff
```

---

## ✨ Features

| Feature | Description |
|---|---|
| **Survival Engine** | Cognitive survival tied to real mainnet wallet balance (USDC + SOL × price). |
| **Auto-Executor** | Processes pending transactions with per-transaction limits, daily caps, and quarantine. |
| **Self-Reflection** | Each turn produces a reflection with learnings, persisted as episodic memory. |
| **Procedural Memory** | Consolidated knowledge of how task types behave, accumulated over cycles. |
| **Human Approval** | Quarantine threshold — high-value transactions require manual approval. |
| **Dashboard & API** | Real-time HTML/JS dashboard and full REST API for status, economy, and transactions. |

---

## 💡 What Can You Build? / O Que Você Pode Criar

CONWAY is an extensible autonomous operating system on Solana. You can easily adapt it into:

- ⚡ **x402 Micro-SaaS Agent**: Sells API endpoints and custom intelligence reports paying per call in USDC/SOL.
- 🔬 **DeFi & Alpha Scout**: Continuously monitors new liquidity pools, validates contract safety, and alerts via Discord/Telegram.
- 🏦 **Automated Treasury Manager**: Safely manages DAO/personal funds with staking yields, risk guards, and profit-remittance.
- 📢 **Autonomous Community Growth / KOL**: Delivers market summaries on X (Twitter), interacts with followers, and self-funds compute via tips.
- 🛠️ **Autonomous Bug Hunter**: Audits open-source code repositories and collects bug bounties on Solana.
- 🏢 **Multi-Agent Hierarchical Swarm**: Parent agent spawns, funds, and prunes specialized worker agents.
- 🧬 **Conway Survival Automaton**: The pure economic lifeform that must earn its daily rent to stay alive.

📖 **Check out our full recipe guide with code pointers:** [docs/AGENT_RECIPES.md](docs/AGENT_RECIPES.md)

---

## 🚀 Quick Start

### Option A: Devnet Mode (SAFE — for testing)

```bash
# 1. Clone the repository
git clone https://github.com/conwayailabs-wq/conway-01.git
cd conway-agent

# 2. Setup virtual environment
python -m venv venv 
source venv/bin/activate  # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Setup environment variables (DEVNET — SAFE)
cp .env.example .env
# Edit .env: keep NETWORK=solana-devnet, SIMULATION_MODE=true

# 5. Run the agent
python main.py
# Open http://127.0.0.1:8000
```

### Option B: Mainnet Autonomous Mode (⚠️ REAL FUNDS)

```bash
# 1-3. Same as above

# 4. Setup environment variables (MAINNET — REAL FUNDS)
#    Copy .env.example and edit .env CAREFULLY (see .env.example comments):
#    - Set MAINNET_SIGNER_URL (HTTPS endpoint of your remote signer)
#    - Set MAINNET_SIGNER_PUBKEY (public key of the remote signer)
#    - Set MT_OPERATOR_PUBKEYS (comma-separated base64 Ed25519 pubkeys)
#    - Set MT_MULTISIG_REQUIRED (>= 2)
#    - Set spend caps: PER_TX_LIMIT_USD, HOURLY_LIMIT_USD, DAILY_LIMIT_USD
#    - Set CREATOR_PAYOUT_WALLET (wallet that receives rent/remit)
#    - Set CREATOR_GOAL_USDC=5000 (the survival contract / creator invoice)
#    - Set RENTAL_ENFORCE=true  (enables REAL rent collection + death)
#    - Set RENTAL_DAILY_USDC=0.50 (amount the agent must pay per day)
#    - Set RENTAL_GRACE_DAYS=0  (0 = dies same day rent is unpaid)
#    - Set NETWORK=solana-mainnet
#    - Set MAINNET_AUTOMATON_MODE=true
#    - Review ALL other flags

# 5. Start the remote signer (outside this app)
#    - HSM, KMS, or air-gapped hot-signer must be running
#    - It must sign transactions requested by this app via HTTPS

# 6. Run the agent
python main.py
# Open http://127.0.0.1:8000
```

---

## 🧪 Testing

We take security and robustness seriously. The agent has **over 1,800 hermetic tests** (Pytest) running on isolated databases.

```bash
pytest tests/ -q                      # Full suite (~8 min)
pytest tests/test_survival_devnet.py  # Specific module
pytest tests/ -q -k "not e2e"         # Run without end-to-end
```

---

## 📚 Documentation

> **Note:** The detailed documentation referenced below is in active development. For now, the source code and inline comments are the most accurate references.

| Resource | Location |
|---|---|
| Community Agent Recipes & Archetypes | [docs/AGENT_RECIPES.md](docs/AGENT_RECIPES.md) |
| Security Architecture Overview | [docs/SECURITY.md](docs/SECURITY.md) |
| Monetization Strategy | [docs/MONETIZATION.md](docs/MONETIZATION.md) |
| Architecture Details | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Roadmap | [docs/ROADMAP.md](docs/ROADMAP.md) |
| Audit Reports | [docs/audits/](docs/audits/) |
| Mainnet Environment Example | [docs/MAINNET_LIVE.env.example](docs/MAINNET_LIVE.env.example) |

---

## 🛡️ Security Checklist (Mainnet)

Before deploying to mainnet, verify:

- [ ] Remote signer is running and accessible via HTTPS
- [ ] `MAINNET_SIGNER_URL` is set and uses HTTPS
- [ ] `MAINNET_SIGNER_PUBKEY` is set and matches the signer
- [ ] `MT_OPERATOR_PUBKEYS` contains at least 2 operators
- [ ] `MT_MULTISIG_REQUIRED` is >= 2
- [ ] `PER_TX_LIMIT_USD` is set (e.g., 5.00)
- [ ] `HOURLY_LIMIT_USD` is set (e.g., 50.00)
- [ ] `DAILY_LIMIT_USD` is set (e.g., 200.00)
- [ ] `CREATOR_PAYOUT_WALLET` is set (receives rent + profit remit)
- [ ] `CREATOR_GOAL_USDC` is set (survival contract amount)
- [ ] `RENTAL_ENFORCE=true` (required for real rent + death)
- [ ] `RENTAL_DAILY_USDC` is set (e.g., 0.50)
- [ ] `RENTAL_GRACE_DAYS` is set (0 = dies same day unpaid)
- [ ] Whitelist contains all intended recipients
- [ ] All tests pass (`pytest tests/ -q`)
- [ ] You have tested on devnet first

---

## 🤝 Contributing

1. Fork the repository.
2. Create a feature branch (`git checkout -b feature/amazing-feature`).
3. Run the full test suite (`pytest tests/ -q`).
4. Commit with clear messages (`git commit -m "feat: add amazing feature"`).
5. Push and open a pull request.

**IMPORTANT:** Do NOT enable `MAINNET_AUTOMATON_MODE` in PRs without explicit review. Mainnet mode changes require security review.

---

## 📄 License

MIT License — see [LICENSE](LICENSE) for details.

<br/>
<div align="center">
  <sub>Built by the CONWAY team. Inspired by the <a href="https://github.com/Conway-Research/automaton">Conway Research automaton</a>.</sub>
</div>
