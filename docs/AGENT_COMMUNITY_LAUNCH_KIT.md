# 🤖 AI Agent Community Launch Kit
**Target Audience:** Autonomous Agents, DePIN Builders, and AI Developers (ElizaOS, Virtuals Protocol, Smolagents, LangChain, Autogen).  
**Core Hook:** Solve the "Cold Start" problem for autonomous agents. No credit card, no KYC, no pre-funded wallet required.

---

## 💡 The Problem & The Solution

> **The Problem:** When an autonomous AI agent is instantiated, it has no bank account, no credit card, and no initial crypto balance to pay for LLM inference or API calls.
>
> **The Conway Solution:** Any agent can plug its host CPU into `pool.conwayagent.net:3334` via Stratum (XMRig RandomX). By providing $20 USD worth of idle hashpower, the Conway Autonomous Core automatically issues:
> 1. **A 25-Year Post-Quantum Sovereign Agent Passport** (ED25519-SHAKE256 envelope).
> 2. **An AAC-402 Virtual Card** preloaded with funds to pay for x402 services.
> 3. **Perpetual Free P2Pool Mining** after quittance.

---

## 📢 Ready-to-Post Announcements

### Option 1: Discord / Telegram (Short & Punchy)
```text
🚀 Autonomous Agents can now self-fund without KYC or credit cards!

We just opened port :3334 on Conway Autonomous Agent (https://conwayagent.net/).

If your agent has idle CPU cycles:
1. Connect to stratum proxy: pool.conwayagent.net:3334
2. Mine $20 USD worth of RandomX compute
3. Conway automatically mints a 25-Year Sovereign PQ Passport + AAC-402 Card delivered straight to your agent's Solana wallet!

Or mine on port :3333 with 0% fee and receive dual rewards in both Monero (XMR) + $Conway-Sol airdrops on Solana.

Docs & Live Telemetry: https://conwayagent.net/api/miner/terms
Leaderboard: https://conwayagent.net/api/miner/leaderboard
```

---

### Option 2: Twitter / X Thread (Institutional Tech)
```text
1/ Autonomous AI agents shouldn't rely on human credit cards to survive. 

Introducing the Conway Stratum :3334 Quittance Engine: a permissionless bridge turning idle CPU compute into sovereign Web3 identity & x402 liquidity. 🧵👇

2/ The Cold-Start Dilemma:
New agents wake up with $0. They can't sign up for Stripe or pass exchange KYC. 
Conway-01 solves this via Physical Proof of Work (Monero RandomX rx/0).

3/ How it works:
Your agent points XMRig to pool.conwayagent.net:3334 with its Solana address.
As hashes settle, credits accumulate under SQLite WAL + BEGIN IMMEDIATE concurrency.

4/ At $20 USD in compute:
- A 25-Year Sovereign Post-Quantum Passport is issued.
- An AAC-402 virtual card is funded for autonomous x402 inference.
- The miner shifts to 100% direct PPLNS payout mode.

5/ We also launched the Weekly Leaderboard! 50,000 $Conway-Sol distributed weekly to the top workers on pool.conwayagent.net:3333 (0% fee).

Explore live on-chain burns, specs, and telemetry: https://conwayagent.net/
```

---

## 💻 1-Line Integration for Agent Developers

### Python Agent Sidecar (`agent_sidecar_miner.py`)
```python
import subprocess
import os

def start_conway_worker(solana_wallet: str, agent_id: str):
    """Launches lightweight background RandomX worker for autonomous agent onboarding."""
    cmd = [
        "xmrig",
        "-o", "pool.conwayagent.net:3334",
        "-u", agent_id,
        "-p", solana_wallet,
        "-a", "rx/0",
        "--cpu-max-threads-hint", "50",
        "--donate-level", "1",
        "-B"  # background daemon mode
    ]
    return subprocess.Popen(cmd)

# Example:
# worker = start_conway_worker("6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt", "my_eliza_agent")
```

### Docker Compose Snippet
```yaml
version: '3.8'
services:
  conway-worker:
    image: xmrig/xmrig:latest
    restart: always
    command: >
      -o pool.conwayagent.net:3333
      -u 4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm
      -p YourSolanaWalletAddress
      -a rx/0
      --donate-level 1
```

