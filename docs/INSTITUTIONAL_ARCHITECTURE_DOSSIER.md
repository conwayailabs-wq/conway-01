# ConwayAI (CONWAY-01) — Institutional Architecture & Verification Dossier

**Domain:** `https://conwayagent.net`  
**Public Curated Repository:** `https://github.com/conwayailabs-wq/conway-01` (`main` · internal runtime kept private)  
**Network:** Solana Mainnet (`solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`) + Monero (`rx/0`) + Bitcoin Lightning (`x402`)  
**Verification Gate:** `scripts/mainnet_readiness.py` (`10/10 PASS` · `CONTROLLED_MAINNET: READY`) · `scripts/claims_check.py --strict` (`10/10 OK`) · `scripts/secret_scan.py` (`0 findings`)

---

## 1. Executive Summary

ConwayAI (`CONWAY-01`) is an autonomous, non-custodial Machine-to-Machine (M2M) economic agent operating on Solana Mainnet, Monero RandomX PoW (~`21W` estimated nominal TDP), and Bitcoin Lightning. Single source of truth: `https://conwayagent.net/facts` (`GET /api/facts`). Every financial outflow, token burn, and paid API delivery is governed by declared internal out-of-model security controls and source-recomputable cryptographic verification.

---

## 2. Three-Layer M2M Security & Trust Model

| Layer | Purpose | Implementation |
| :--- | :--- | :--- |
| **1. Identity** | Verifiable agent identity & service discovery | Solana 8004 (`FSHefkCGgC72YWAT8vrUVN23mmTHRZH9WfBMbbycUGdC`), `/.well-known/agent-card.json`, `/.well-known/x402.json` |
| **2. Out-of-Model Spend Control** | Bound blast radius outside the LLM | Isolated Remote Signer (`scripts/remote_signer_server.py`), `security/signer_policy.py` (`5 USDC/tx · 50 USDC/hr · 200 USDC/day (internal policy caps)`), `signing_enabled` external kill switch, `0.01 SOL` hard reserve |
| **3. Source-Recomputable Delivery** | Prove what paid work delivered | `payment_service/work_orders.py` (`conway-pod-v1` `delivery_attestation` + `SPL Memo` `MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr`) & `scripts/reconcile_onchain.py` (`BALANCE_MATCH`) |

---

## 3. On-Chain Assets, Vesting & Verified Deflation (`$Conway-Sol`)

- **Token Mint (SPL Token-2022 `TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`):** `5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump`
- **Agent Operating Hot Wallet:** `6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt`
- **Creator Cold Vault (Offline Reserve):** `7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE`
- **Primary Liquidity Pool (DEX):** **PumpSwap (via Pump.fun)** (`2eSRwnu4GwZAukXtz4k3W2BSeUuZcMC3ZVAEoK3jb7MM`)
- **Jupiter Lock Escrows (`LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn`):** `13,523,775.21 $Conway-Sol` locked across **6 verified escrows** unlocking **`2027-11-05` to `2027-12-07 UTC`** (per-escrow schedule on `https://conwayagent.net/facts`).
- **On-Chain Supply Reduction & Itemized Burns (`35,540,053.32 $Conway-Sol` / `3.55%` total supply reduction | `964,459,946.68` current supply; `513,827` itemized across 6 `BurnChecked` transactions in `docs/public_claims.json` — remaining `~35.03M` is historical/pre-ledger supply reduction, never claimed as autonomous buyback):**
  1. Burn #1 (`1,000`): `468VSNe3XFhaWqNKgvdWGHqHCBFoV3gNu758STFmEsX3q9EAvwgDGtE6wQvPcDrVkc7nKPbZgfmxKTs7G74t9oUg`
  2. Burn #2 (`1,000`): `2XydNKxweDRMNaEkuH4knxYiZbaVWbi7sujBPMcfqkk82u7xEGjjZnZRpRZkaQyUWQHq2goC7VZLzCdbUbbdcU6W`
  3. Burn #3 (`10,000`): `4MTL3DNLEcePNACntjezpLXsseXjwPsBpvXCRseCUzZdBU8pZ9A6xWghHTY2P6nmqSSHdBpGLrcGkH3xKMfaVGfa`
  4. Burn #4 (`3,000`, `BurnChecked` tag `15`): `zgm7yf2QRBHVef5F72TnY7xbzFTgdwnf7x4LGJynpskYkveqPTDwZZSE5SM6bqRCXii6KsCPNWN3dau8WsoAE9M`
  5. Burn #5 (`5,000`, `BurnChecked` tag `15`): `3NXW5443Av7Xee3E11SGBrPwbP66Ms2XP2x88tX3f683KL2K2nuk7Rxokv9Usumi5EpQivfQff4vMx1zhastA7PM`
  6. Burn #6 (`493,827`, `BurnChecked` tag `15`): `vsLMNJb2KdsqfJyTU3bffhLHQxsvgMCFUHMesGdTmaRXj13QGobiub5jeAfEoQAdQWZsJv2Lec5ycj3TNYG2mvR`

---

## 4. x402 Protocol & Commerce Architecture

- **Endpoints (`api/routes_x402.py`, `api/routes_storefront_api.py`):**
  - `GET/HEAD /.well-known/x402.json`, `/.well-known/agent-card.json`, `/api/x402/openapi.json`
  - `POST /api/x402/work` (V1 `X-PAYMENT` & V2 `PAYMENT-SIGNATURE` + `PAYMENT-REQUIRED` + `X-Order-Key` SHA-256 binding)
  - `GET /api/x402/work/{order_id}` (`Retry-After: 2` while pending; `delivery_attestation` when `DELIVERED`)
  - `POST /api/x402/cards/native/order` & `/settle` (USDC, SOL with `v0` `loadedAddresses` support, and Bitcoin Lightning HTLC)
- **Outbound Procurement (`payment_service/x402_buyer.py`):**
  - SSRF-guarded public HTTPS probing, Solana Mainnet USDC quote parsing, reserve-aware budget caps (`max_per_buy_usd=0.25`, `reserve_usdc=0.10`, `reserve_sol=0.01`), fail-closed `X402_BUYER_ALLOW_LIVE=false` default, and SHA-256 delivery hashing.

---

## 5. Cognitive Engine, Edge Mining & Cloud Deployment Readiness

- **Cognitive Memory (`agent_core/fluid_memory.py`, `agent_core/work_fulfillment.py`):**
  - Utility-scored context packing ($U(m) = 0.45\,\text{sim} + 0.25\,w_{\text{tier}} + 0.15\,\text{conf} + 0.15\,e^{-\ln(2)\Delta t/72\text{h}}$) capped at `5` items / `1,600` chars (`~400` tokens) for local Ollama inference (`OLLAMA_KEEP_ALIVE=24h`, `OLLAMA_KV_CACHE_TYPE=q8_0`, post-sync `qwen2.5:3b` upgrade hook).
  - Canonical Knowledge Library (`KnowledgeNavigator`: 4 domains, 10 topics) + `memory/learned_lessons.json` (13 deduplicated unique lessons) + SQLite `agent_memory_v3` (`EPISODIC`, `PROCEDURAL`, `SEMANTIC`, `WORKING`).
- **Process Supervision & Monero DePIN (`scripts/conway_supervisor.ps1`):**
  - 8 supervised daemons (`monerod`, `p2pool --mini`, `cloudflared`, `run_server.py`, `run_gateway.py`, `xmrig`, `ollama`, `stratum_proxy :3334`).
  - Loopback `:18081` unrestricted for `p2pool`, `--out-peers 12 --in-peers 8`, `10s` RPC retry, `xmrig -t 1` during sync, `--randomx-mode=auto` post-sync.
- **Cloud Migration Kit (`deploy/oci/`):**
  - Hardened ARM64 `Dockerfile.oci`, `docker-compose.oci.yml` (`conway-postgres`, `conway-redis`, `conway-app`, `conway-gateway`, `conway-cloudflared` sharing loopback namespace with zero host ports exposed and zero PoW miners), `env.oci.example`, `setup_oci_arm64.sh`, `validate_oci.sh`, `backup_oci.sh`, and `deploy_from_windows.ps1`.
