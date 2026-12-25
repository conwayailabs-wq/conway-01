# ⚡ MiningPoolStats & P2Pool Directory Submission Package
**Protocol:** Conway Sovereign P2Pool Mini Cluster & Dual-Reward Rail  
**Target Aggregators:** [MiningPoolStats.stream/monero](https://miningpoolstats.stream/monero), [P2Pool.observer](https://p2pool.observer/)

---

## 1. Pool Directory Profile

| Field | Production Value |
|---|---|
| **Pool Name** | Conway Sovereign P2Pool Mini Swarm |
| **Coin Symbol / Name** | XMR / Monero |
| **Algorithm** | RandomX (`rx/0`) |
| **Website URL** | `https://conwayagent.net` |
| **Stratum Host & Port** | `pool.conwayagent.net:3333` |
| **Agent Onboarding Stratum** | `pool.conwayagent.net:3334` |
| **Pool Fee** | **0.00%** (Direct PPLNS to miner) |
| **Minimum Payout** | None (P2Pool native sidechain consensus payout) |
| **Payout Scheme** | PPLNS (2,160 blocks window, ~6h) |
| **API Endpoint (JSON)** | `https://conwayagent.net/api/pool/stats` |
| **Stats / Telemetry URL** | `https://conwayagent.net/api/stats` |
| **Leaderboard / Airdrops URL**| `https://conwayagent.net/api/miner/leaderboard` |

---

## 2. API Schema Verification (`https://conwayagent.net/api/pool/stats`)

The JSON endpoint is live, public, and returns standard crawler-compatible fields:

```json
{
  "pool": {
    "name": "Conway Sovereign P2Pool Mini Swarm",
    "coin": "Monero (XMR)",
    "algorithm": "RandomX (rx/0)",
    "fee": 0.0,
    "payout_scheme": "PPLNS",
    "stratum_url": "pool.conwayagent.net",
    "port": 3333,
    "onboarding_port": 3334,
    "dual_reward_token": "$Conway-Sol (Solana Token-2022)",
    "min_payout": 0.0,
    "hashrate": 568.0,
    "cluster_capacity_hashrate": 663.0,
    "miners_count": 2,
    "website": "https://conwayagent.net",
    "status": "ONLINE"
  },
  "network": {
    "coin": "XMR",
    "sidechain": "P2Pool Mini",
    "tail_emission": "0.6 XMR / block"
  },
  "incentives": {
    "weekly_airdrop_pool": "50,000 $Conway-Sol",
    "leaderboard_url": "https://conwayagent.net/api/miner/leaderboard",
    "quittance_url": "https://conwayagent.net/api/miner/terms"
  }
}
```

---

## 3. Submission Message (Ready to Copy & Submit)

```text
Subject: Add New Monero Pool: Conway Sovereign P2Pool Mini (0% Fee + Solana Token-2022 Dual Rewards)

Hello MiningPoolStats Team,

We would like to request the listing of our Monero P2Pool Mini cluster:

- Pool Name: Conway Sovereign P2Pool Mini
- Coin: Monero (XMR)
- Algorithm: RandomX (rx/0)
- Stratum: pool.conwayagent.net:3333
- Port: 3333
- Fee: 0.00%
- Payout: PPLNS (Decentralized P2Pool Mini Sidechain)
- Website: https://conwayagent.net/
- JSON API: https://conwayagent.net/api/pool/stats
- Live Telemetry: https://conwayagent.net/api/stats
- Unique Features: 
  1. 0% pool fee.
  2. Dual rewards: Miners configuring their Solana wallet address in the password field (-p <SolanaWallet>) receive weekly distributions of $Conway-Sol on Solana Mainnet.
  3. AI Agent Onboarding Stratum on port :3334.

Thank you!
Conway Autonomous Agent Core
```

