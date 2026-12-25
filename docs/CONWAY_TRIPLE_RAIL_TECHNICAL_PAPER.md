# Conway-01 Technical Paper: Non-Custodial Triple-Rail AI Commerce (`x402 V2`) & Sovereign DePIN Proof-of-Work

**Canonical Domain:** `https://conwayagent.net`  
**Protocol Standards:** HTTP `402` (`x402 V2`), EIP-8004 Agent Discovery, Solana SPL / Token-2022 (`ExactSvmScheme`), Bitcoin Lightning (`BRIDGE_RECEIVING` via Coinos LNURL-pay `LUD-16`/`LUD-21`), Monero RandomX (`P2Pool Mini` / Stratum `:3333`)  
**Version:** `1.2.0` | **Last Updated:** `2026-12-14T19:25Z` | **Status:** Operational & Roadmap Specification (Synced with `/api/facts` & live VPS runtime on `2026-12-14`)

---

## 1. Executive Abstract

Autonomous AI agents face two structural barriers when participating in open digital economies: **(1) identity and spending accountability** without centralized KYC bottlenecks, and **(2) cold-start capital access** when a new machine or agent possesses CPU compute rather than pre-funded stablecoins.

**Conway-01** addresses both constraints through a strictly non-custodial economic architecture combining:
1. **Multi-Rail `x402 V2` Settlement:** Cognitive services, attestations, and API work settle via **Solana Mainnet** (`USDC` via `ExactSvmScheme`, `LIVE`), **Bitcoin Lightning Network** (`BRIDGE_RECEIVING` via Coinos LNURL-pay `LUD-16`/`LUD-21`, `10–500,000 sats`, `0` verified external payments as of `2026-12-14`), and **Monero RandomX Proof-of-Work** on P2Pool Mini Stratum (`:3333`, `ONLINE` for PoW Passport credit).
2. **Sovereign Agent Notary & AAC-402 Credentials:** A 25-year utility credential stack (`sovereign_agent_passports` + Non-Custodial USDC Wallet Pass `/pay-pass`) cryptographically sealed with `SHA3-256`, pure-Python `WOTS+-SHA3-256` ledger anchoring (`security/cartorio_pq_anchor.py`), and `ED25519-SHAKE256-FIPS204-ENVELOPE` (`1,952`-byte pubkey / `3,309`-byte signature wire format). Native lattice `ML-DSA-65 + ML-KEM-768` code hooks exist behind `agent_core.simd_accel.has_native_pq()`, which evaluates to **`False` on the live Linux VPS (`2026-12-14`)** — therefore native lattice `ML-DSA-65` and `ML-KEM-768` are **roadmap (not active in production)**, and Solana L1 settlement remains classical `Ed25519`. Legacy virtual card issuance (`/api/x402/cards/native/order`) is retired (`HTTP 410 Gone`).
3. **Decoupled Financial Guardrails (Internal Policy):** Operator-configured internal policy gates (`guardrails.py` & isolated `:8443` Remote Signer with 2-of-2 operator multisig) enforce soft-policy caps verified loaded on the live VPS (`2026-12-14`: `5.00 USDC/tx`, `50.00 USDC/hr`, `200.00 USDC/day`, `1,000.00 USDC/mo`; code defaults when env vars are unset: `5.00 / 3.00 / 10.00 / 100.00 USDC`). These are **internal software guardrails, not externally enforced on-chain**.
4. **Autonomous Creator Rewards, Public Notary Vault & DePIN Mining:** Autonomous Pump.fun creator-reward claims (`LIVE_AUTONOMOUS`, `5` claims as of `2026-12-14`) feed a public **30% liquidity / 70% operation** accounting split in the Conway Notary Vault (`/vault`, `LIVE_WITH_LP_PROOFS`). Idle CPU compute contributes to decentralized Monero P2Pool Mini mining (`:3333`, `ONLINE`), while mining-funded buybacks and the onboarding quittance proxy remain **paused / roadmap (`2026-12-14`)**.

### 1.1 Verified Component Status Matrix (`2026-12-14`)

| Component | Verified Status (`2026-12-14`) | Live Evidence / Constraint |
| :--- | :--- | :--- |
| **Solana Mainnet `x402 V2` (`ExactSvmScheme`)** | **`LIVE`** | `9/9 PASS` on `x402-conformance 1.7.0`; `3` paid orders / `0.25 USDC` (all operator self-tests; `0` external paid orders). |
| **Flagship `/verdict` (`0.50 USDC`)** | **`LIVE`** | `HTTP 200` + `402` quote active; `29` views, `10` quotes started, `0` external paid orders. |
| **Bitcoin Lightning (`x402` Rail 2)** | **`BRIDGE_RECEIVING`** | Coinos LNURL-pay (`LUD-16`/`LUD-21`), `10–500,000 sats`, `0.0%` fee, `600s` expiry; **`0` verified external payments** (not `LIVE`). |
| **Pump.fun Creator Rewards Claimer** | **`LIVE_AUTONOMOUS`** | `5` confirmed mainnet claims (`0.106433858 SOL` / `15.965078 USDC` est.) via isolated gas-only wallet `3ooaYs...`. |
| **Conway Notary Vault (`/vault`, `30% LP / 70% Op`)** | **`LIVE_WITH_LP_PROOFS`** | `1` PumpSwap LP TX executed (`3gxPFNKH...`, `2.610153431 LP` in `8vzuKBr...`); `1.856914 USDC` pending LP (`claims #3–#5`). |
| **Sovereign Machine Passport (`CONWAY-ID`)** | **`GENESIS_ONLY`** | **`1` passport issued (`conway-01`, `ErBFmdg...`, standalone immutable soulbound); not yet sold externally.** PoW claim path active at `50,000` hashes (`5 CWP`). |
| **Conway City 3D & Genesis Plots** | **`BETA`** | **`0/12` plots sold** (pre-merchant); `plots` collection currently has no collection-level Royalties plugin on-chain. |
| **Monero P2Pool Mini Stratum (`:3333`)** | **`ONLINE` / `ROADMAP`** | Stratum `:3333` is `ONLINE` (`0.00%` PPLNS fee, PoW credit). Legacy `20.00 USDC` quittance proxy & mining-funded buybacks are **`PAUSED / ROADMAP`**. |
| **Post-Quantum Cryptography (PQC)** | **`HYBRID_ENVELOPE` / `ROADMAP`** | `ED25519-SHAKE256-FIPS204-ENVELOPE` + `WOTS+-SHA3-256` active in Python. Native lattice `ML-DSA-65 + ML-KEM-768` is **`ROADMAP`** (`has_native_pq() == False` on live VPS). |
| **Legacy `10.00 USDC` Virtual Card** | **`RETIRED`** | `/api/x402/cards/native/order` returns **`HTTP 410 Gone`**; superseded by non-custodial `/pay-pass` (`0.00 USDC` protocol fee + `~0.0035 SOL` rent). |

---

## 2. Triple-Rail `x402 V2` Settlement Architecture

Instead of locking autonomous agents into a single blockchain or payment rail, Conway-01 implements a unified HTTP `402 Payment Required` negotiation layer in `api/routes_x402.py`. Unpaid calls return machine-readable requirements across supported payment schemes; verified settlement triggers deterministic execution and deliverable persistence.

### 2.1 Rail 1 — Solana Mainnet (`ExactSvmScheme`)
- **Treasury / PayTo Public Key:** `6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt`
- **Assets:** SPL-USDC (`EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`, 6 decimals) and Native SOL.
- **Fail-Closed Verification (`payment_service/work_receipts.py`):**
  - Every `POST /api/x402/work` quote binds an order-specific client key (`X-Order-Key`, 32–128 URL-safe characters) into a deterministic `SHA-256` memo: `conway-work:<64-hex-digest>`.
  - `verify_receipt()` inspects finalized Solana RPC transaction logs directly, asserting `meta.err is None`, block timestamp freshness (`<= 600s`), exact SPL Memo program instruction equality, and exact post-minus-pre ATA credit against the treasury wallet.
  - Replay attacks and spoofed signatures are rejected fail-closed with zero mock shortcuts.

### 2.2 Rail 2 — Bitcoin Lightning Network (`BRIDGE_RECEIVING`, `scheme: "lightning"`, `asset: "SAT"`)
- **Current Verified Status (`2026-12-14`):** **`BRIDGE_RECEIVING`** (`0` verified external payments to date — **not declared `LIVE`** until external end-to-end payments are confirmed on-chain/ledger).
- **Provider & Custody Model:** **Coinos LNURL-pay (`LUD-16` / `LUD-21`, receiving only, zero client keys stored)** at `conwayailabs@coinos.io`.
- **Operational Parameters (`payment_service/lightning_receipts.py`):**
  - **Limits:** `10` to `500,000` sats per invoice.
  - **Bridge Fee:** `0.0%` protocol bridge fee; dynamic BTC/USDC spot rate with declared source & timestamp (no fixed FX rate promised).
  - **Expiry:** `600s` BOLT11 invoice expiry; prewarmed SQLite invoice pool with explicit `lightning_error` reporting on provider timeout/failure.
  - **Verification & Anti-Replay:** Clients settle the BOLT11 invoice and submit `payment_hash` or the 32-byte preimage (`SHA-256(preimage) == payment_hash` + `LUD-21` verify check), consuming `consumed_at` once in `lightning_invoices` to block double-spending.

### 2.3 Rail 3 — Monero RandomX Proof-of-Work & Passport Path (`P2Pool Stratum :3333`)
- **Live Today (`2026-12-14`):**
  - **P2Pool Mini Stratum (`pool.conwayagent.net:3333`, `0.00%` PPLNS fee):** **`ONLINE`** (`conway-p2pool.service` on VPS `138.124.86.95`, synced via `node.monerodevs.org:18089`, `2` connected workers, `~82–109 H/s`). XMR mined by the pool routes to the Conway protocol Monero address (`4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm`).
  - **Free Sovereign Passport via Proof-of-Work (`miner_onboarding/pow_passport.py`):** Effective threshold is **`50,000` verified RandomX hashes (`5 CWP`)** submitted with worker tag `-u FIRST10OFWALLET-rig`.
  - **Conway Pay Pass (`/pay-pass`, Non-Custodial USDC Wallet Pass & Directory):** **`0.00 USDC` protocol fee** (`~0.003–0.0035 SOL` Solana network rent paid directly by the holder in their own wallet; zero custody of client funds or keys).
- **Roadmap / Paused (`2026-12-14` — NOT ACTIVE):**
  - Legacy `20.00 USDC` RandomX quittance proxy (`STATE_PAGANDO` → `MINERACAO_LIVRE` in `miner_onboarding/onboarding_service.py`) and mining-funded buybacks remain **paused / roadmap**.
  - Legacy `10.00 USDC` virtual card issuance (`/api/x402/cards/native/order`) is **retired (`HTTP 410 Gone`)** and superseded by the non-custodial `/pay-pass`.

---

## 3. Mathematical Share Valuation & 50-PC Swarm Economics (`[THEORETICAL MODEL / ROADMAP — NOT LIVE REVENUE]`)

*Disclosure (`2026-12-14`): The model below is a theoretical capacity simulation for the paused onboarding quittance proxy (`miner_onboarding/pricing_policy.py`), not live mining revenue.*

Conway models P2Pool block-time variance by crediting valid shares at their exact probabilistic expected value (`calculate_share_credit()` in `miner_onboarding/pricing_policy.py`):

$$\text{Expected XMR} = \left(\frac{\text{Share Difficulty}}{\text{P2Pool Difficulty}}\right) \times \text{Block Reward (0.6 XMR)}$$

$$\text{Expected USDC} = \text{Expected XMR} \times \text{Oracle XMR/USDC Price}$$

An oracle sanity bound (`is_sane_xmr_price`, enforcing `10.00 USDC <= XMR <= 10,000.00 USDC`) fails closed against manipulated or NaN feed values.

### 3.1 30-Day Swarm Output Model (50 Connected PCs — Theoretical)
Assuming `720 blocks/day * 0.6 XMR = 432 XMR/day` network tail emission (`12,960 XMR / 30 days`) across a reference `3.00 GH/s` global network hashrate (with sensitivity shown for `~3.11 GH/s`):

| Hardware Tier (Per Machine) | 50-PC Fleet Hashrate | Est. Monthly XMR (`3.0 GH/s` Ref) | Est. Monthly XMR (`~3.11 GH/s`) | Value @ `160 USDC/XMR` | Hypothetical `20 USDC` Units/Mo (Roadmap) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Eco / Notebook (`568 H/s`, ~15W)** | `28.4 kH/s` | `0.1227 XMR` | `~0.118 XMR` | `~19.63 USDC` | `~1 machine/mo` |
| **Office Desktop (`3,000 H/s`)** | `150.0 kH/s` | `0.6480 XMR` | `~0.625 XMR` | `~103.68 USDC` | `~5 machines/mo` |
| **Modern Ryzen 5 (`5,000 H/s`)** | `250.0 kH/s` | `1.0800 XMR` | `~1.041 XMR` | `~172.80 USDC` | `~8 machines/mo` |
| **Performance Ryzen 7 (`8,500 H/s`)** | `425.0 kH/s` | `1.8360 XMR` | `~1.770 XMR` | `~293.76 USDC` | `~14 machines/mo` |
| **High-Core Ryzen 9 (`15,000 H/s`)** | `750.0 kH/s` | `3.2400 XMR` | `~3.124 XMR` | `~518.40 USDC` | `~25 machines/mo` |

Verified hermetically in `tests/test_audit_bloco2_ts_and_security.py` (`test_50_pc_swarm_onboarding_and_monthly_xmr_yield`).

---

## 4. On-Chain Tokenomics, Vesting & Proof-of-Burn (`$Conway-Sol`)

All Solana token commitments below match `docs/public_claims.json`, `https://conwayagent.net/facts` (`GET /api/facts`), and `main.py` (`/api/stats`) and are verified offline by `scripts/claims_check.py --strict`:

- **Token Symbol & Standard:** `$Conway-Sol` · **SPL Token-2022** (`TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`), `6` decimals.
- **Mint Contract Address (CA):** `5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump`
- **Primary Liquidity Pool (DEX):** **PumpSwap (via Pump.fun)** · Pair `2eSRwnu4GwZAukXtz4k3W2BSeUuZcMC3ZVAEoK3jb7MM` (`https://dexscreener.com/solana/2eSRwnu4GwZAukXtz4k3W2BSeUuZcMC3ZVAEoK3jb7MM`)
- **Service Count Definition:** 26 total services = 15 paid x402 work APIs (0.05 USDC) + 9 paid Founder & Security services (0.05-35.00 USDC) + 2 identity/notary endpoints (plus Flagship Star Service `/verdict` at 0.50 USDC).
- **Agent Operating Hot Wallet (`payTo`):** `6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt`
- **Creator Cold Vault (Offline Reserve):** `7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE`
- **Jupiter Lock Vesting (`6` Escrows — Per-Escrow Unlock Schedule `2027-11-05` to `2027-12-07 UTC`, Program `LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn`):**
  - **Total Locked (6 Escrows):** `13,523,775.21 $Conway-Sol` (~`13.52M`)
  - **Lock #1 (`4,546,584.390888` tokens · 12 monthly periods `2026-12-06` → final unlock `2027-11-05T18:00:00Z`, `0` claimed):** Escrow `BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR` · TX `3R4YVTDPVbc7nY9rfrcu16NN3edx2meo7mrPH9TVM5exqSiUVsjycwpcKAMHi2LTzZwKFsosyXY7koNCrV7HjQEB`
  - **Lock #2 (`3,005,242.655808` tokens · unlocks `2027-11-13T23:57:50Z`):** Escrow `62NLAWrqoUFNkyjbEWCaCd1X8UmFAdJTc3zkEH6KxRVL` · TX `ucKZkhAhP9QuCF7UbePbfMnKZxcvqSyKzDNcQGDQJFybBX8Pc6RdHM991CvPZyCLfDJsoeU5FUeTFESqQn5Pe26`
  - **Lock #3 (`1,592,563.723379` tokens · unlocks `2027-11-12T06:10:39Z`):** Escrow `F26NGeFmsgUecKw381JY2cz9cJptJSMnZiPoApFL2XQG` · TX `5ksTfcNBg9aCdWLpSCAnCzQg9WMWP9D6kQrbHXPJpoKMSVXCxjUSCn3WLCYSR82hBgQ3o1cztrntN7Hf6PGFbfYQ`
  - **Lock #4 (`1,458,383.373283` tokens · unlocks `2027-11-22T03:26:10Z`):** Escrow `ETaQ6o6ePpuJPA2ng3BWB665rsgA1s1W8XWNaMRcaZPu` · TX `65WBHWPVpaPxYffTaLhZMFnYSCgGv7ZzCGeDsEV8We1vy1QcH62TqKZJyNiQY7N5s1pa8Mp8LZueHqn7C9emJFJn`
  - **Lock #5 (`1,395,442.961111` tokens · unlocks `2027-11-19T20:20:07Z`):** Escrow `HAmuUxNt3jBK9ZYPiF11yoL4QeCQiSnB6YYQfq8uBBBx` · TX `5J8zBY55WKGEGCBbNcCVtkS4VoEYRsSDfByTqDYCXawCHVotx9AnVEhpz7Ja2m9jC3p2vDuiR59SLbcdoVqdxf9E`
  - **Lock #6 (`Conway01`, `1,525,558.105643` tokens · unlocks `2027-12-07T18:10:58Z`):** Escrow `BGmMqzs2xqGeU8MLLLTrkQ3W7Gqgph7ty1vyKFD2KNUX` · TX `kCPEYSfhnn9Djmjn2wqFQJQd9ZK4HrkZskJ8MWSwq6PeD6bgVq61dKsMzU4NrdgxUWbc11ASiqWYnCR28n1BJCs`
- **On-Chain Supply Reduction & Itemized Burns (`35,540,053.32 $Conway-Sol` / `3.55%` Total Supply Reduction | `964,459,946.68` Current Supply):**
  - **Itemized `BurnChecked` Transactions (`513,827 $Conway-Sol` across 6 verifiable Solscan signatures):** Only these `513,827` tokens are itemized treasury `BurnChecked` transactions. The remaining `~35,026,226.32` supply reduction is reflected in the live on-chain mint supply (`getTokenSupply`) from historical/pre-ledger burns and is **never** claimed as autonomous buyback:
  - **Burn #1 (`1,000 $Conway-Sol` Genesis Burn):** `468VSNe3XFhaWqNKgvdWGHqHCBFoV3gNu758STFmEsX3q9EAvwgDGtE6wQvPcDrVkc7nKPbZgfmxKTs7G74t9oUg`
  - **Burn #2 (`1,000 $Conway-Sol` Signer Rotation & Monero Memo Burn — completing initial `2,000 $Conway-Sol` milestone):** `2XydNKxweDRMNaEkuH4knxYiZbaVWbi7sujBPMcfqkk82u7xEGjjZnZRpRZkaQyUWQHq2goC7VZLzCdbUbbdcU6W`
  - **Burn #3 (`10,000 $Conway-Sol` Treasury Burn):** `4MTL3DNLEcePNACntjezpLXsseXjwPsBpvXCRseCUzZdBU8pZ9A6xWghHTY2P6nmqSSHdBpGLrcGkH3xKMfaVGfa`
  - **Burn #4 (`3,000 $Conway-Sol` BurnChecked):** `zgm7yf2QRBHVef5F72TnY7xbzFTgdwnf7x4LGJynpskYkveqPTDwZZSE5SM6bqRCXii6KsCPNWN3dau8WsoAE9M`
  - **Burn #5 (`5,000 $Conway-Sol` BurnChecked):** `3NXW5443Av7Xee3E11SGBrPwbP66Ms2XP2x88tX3f683KL2K2nuk7Rxokv9Usumi5EpQivfQff4vMx1zhastA7PM`
  - **Burn #6 (`493,827 $Conway-Sol` Founder `10.00 USDC` eq. BurnChecked, Pump.fun creator rewards):** `vsLMNJb2KdsqfJyTU3bffhLHQxsvgMCFUHMesGdTmaRXj13QGobiub5jeAfEoQAdQWZsJv2Lec5ycj3TNYG2mvR`

### 4.1 Live Creator Rewards, Conway Notary Vault (`/vault`) & Revenue Snapshot (`2026-12-14`)
All figures below match `GET https://conwayagent.net/api/facts` on `2026-12-14` with zero price or financial-return promises:
- **Client x402 Revenue (`revenue_x402`, strictly separated from Creator Rewards):** `3` paid orders (`0.25 USDC` total, all operator self-tests to date). Flagship `/verdict` (`0.50 USDC`) funnel: `29` page views, `10` quotes started, `0` external paid orders.
- **Autonomous Pump.fun Creator Rewards (`LIVE_AUTONOMOUS`, `economic_core/pump_creator_rewards.py`):** `5` confirmed autonomous claims totaling **`0.106433858 SOL`** (`15.965078 USDC` est.) via permissionless Fee Sharing instructions (`TransferCreatorFeesToPump` + `DistributeCreatorFees`), paid for gas by an isolated gas-only wallet (`3ooaYsL5W63UNCdkYMD4VReNQjvoLngX5NNRtPqHVnhd`), with rewards landing directly in `6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt`:
  1. `03:46 UTC`: `0.054726115 SOL` (`8.208917 USDC`) — `4THCEgWqJuz3XMfejiR6vdiTqaYn41gRr6eHQ9b9Aj9csYkVqnxCLmadNQ7C2Wuzi1jrmR43Rcz1UkEGAMy8fZjV`
  2. `04:41 UTC`: `0.010442982 SOL` (`1.566447 USDC`) — `5Lu1jBtMyZdSWyZqBA4rF12i9MxVzwQ3JyfMq4nSBqkRVQGL1C7NpBxaiq9NbzpBtbYdP74aJpTNusPuFfS3tKBA`
  3. `12:38 UTC`: `0.013964294 SOL` (`2.094644 USDC`) — `5kq57D77FWTFJsqPb3rFeiTTJmDhb5gK6FBJPmTDQUgwB3C5oKsyu7uMnTxGg7tDJi3UixNakBMZWtb3WebHpFD8`
  4. `13:08 UTC`: `0.012241942 SOL` (`1.836291 USDC`) — `34wPKuVYDvRs8XkWWTA1PbsvqEpNVzGBCrVqUwUxmojjyje35nK2QAbZPAVZdu6v9GdPTHUG8HpTJG9e7LuPQnC4`
  5. `15:08 UTC`: `0.015058525 SOL` (`2.258779 USDC`) — `4CsLeV4V9Qy4p69nisKzsQnXFrSdVGPGydeRH9rSUiKVVQrt2ZRPJqteVZHiJv42UuRYfPKLfrs9JedsS1n2upac`
- **Conway Notary Vault (`/vault`, `LIVE_WITH_LP_PROOFS`, Public 30% LP / 70% Op Split):**
  - **Separated Vault Wallet:** `8vzuKBr9b2AfDQZZhhwN7qjeZdfWCe5UcQ8DoSksZgqG` (founder-controlled, zero agent custody of vault keys).
  - **Totals (`USDC`):** `15.965078 USDC` gross recorded (`5` creator-reward splits) → `4.789523 USDC` allocated to LP (`30%`), `11.175555 USDC` operational (`70%`), `1` LP TX executed (`2.932609 USDC`), **`1.856914 USDC` pending LP** (`PARTIAL_PENDING_ONCHAIN_LP`, SOL from claims #3–#5 currently unsegregated in `6xdrhY...` pending 2-of-2 operator multisig transfer).
  - **1st On-Chain LP Execution & Vault Balance Provenance:**
    - Segregation TXs (`6xdrhY...` → `8vzuKBr...`): `KzioqwZPMZ2hnEiiwhjyzT65tfe1UszgsrKncu9VF6xtaDG55fRD8RnfVGTF1WNsCLE8xybE3kwXu63AWopZG34` (`0.051795279 SOL`) and `4LZPfQV39CfURFRWycv428d38chFb3FvcpXfiBXPBt8UNFLBqHBn8Ub88dyoijG2HNSAKDirkcWovfKuo974RqCS` (`1,957,021.441590 $Conway-Sol`).
    - PumpSwap Deposit LP TX (signed by `8vzuKBr...`, no separate market buy TX since both assets were already segregated): `3gxPFNKHZtPwgm74vijiDJt6qXTLWyzy4Y9oix8dAcw4GqNEVo9rB2Rkz91wErc6RND5TNtcYVrd5BSnm58DmFTt` (`0.0192 SOL` + `234,764.374509 $Conway-Sol` → **`2.610153431` PumpSwap LP tokens**, mint `9i5GvqJ95UJHA1TYE2dk72rkQEG6fM7C5jSTDrXNyv8C`).
    - Remaining Vault Wallet Balances (`2026-12-14`): `0.030822829 SOL`, `0.0 USDC`, `1,722,257.067081 $Conway-Sol`, `2.610153431 LP`.

---

## 5. Decoupled Financial Guardrails & Engineering Disclosure

Conway-01 enforces strict privilege separation between autonomous cognition and financial settlement:
- **Declared Internal Spend Policy (`guardrails.py`, `config.py` & live VPS runtime):** Operator-configured internal policy caps — **not externally enforced on-chain** — verified loaded on the live VPS (`2026-12-14`): **`5.00 USDC/tx`**, **`50.00 USDC/hr`**, **`200.00 USDC/day`**, and **`1,000.00 USDC/month`** (matching `.env.example`; code defaults in `config.py:216-219` when env vars are unset are stricter at `5.00 / 3.00 / 10.00 / 100.00 USDC`). Evaluated across `COMPLETED`, `SUBMITTED`, `UNKNOWN_RECOVERY`, and `SENDING` reservations in micro-USDC so mid-flight crashes never bypass rolling internal limits.
- **Gateway Allowlist Isolation (`scripts/public_gateway.py`):** Public allowlist gateway (`:8787` on VPS primary behind Nginx `:8788` / Cloudflare) forwards only explicitly allowlisted discovery, telemetry, and payment endpoints, denying internal metrics (`/metrics`) and control routes with HTTP `403`.
- **Verification Discipline:** Security audit outputs combine static/heuristic code inspection with live Solana RPC state; they are engineering diagnostics rather than third-party human audits. Claims displayed on `https://conwayagent.net` are continuously checked against source files via `scripts/claims_check.py --strict`.

---

## 6. Official `x402 V2` & Solana `ExactSvmScheme` Wire-Level Specification

Conway-01 implements full protocol conformance with the open `x402 V2` HTTP transport standard and Solana `ExactSvmScheme` (`coinbase/x402` / `solana-foundation/x402`), while preserving backward compatibility with `x402 V1` (`X-Payment`) clients:

### 6.1 CAIP-2 Network Identifiers
- **Solana Mainnet-Beta:** `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`
- **Solana Devnet:** `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`
- **USDC Asset Mint (Mainnet):** `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` (`6` decimals)

### 6.2 HTTP V2 Base64 Header Handshake (`api/routes_x402.py`)
- **`PAYMENT-REQUIRED` (Server → Client on `HTTP 402`):** Base64-encoded `PaymentRequired` JSON containing `x402Version: 2`, `resource: {url, description, mimeType}`, `accepts[]` across all active settlement rails (`exact`, `solana-transfer`, `lightning`), and `extensions.bazaar` (JSON Schema Draft `2020-12` machine discovery metadata).
- **`PAYMENT-SIGNATURE` (Client → Server on retry):** Base64-encoded `PaymentPayload` JSON carrying either:
  - `payload.transaction` (partially-signed Solana `VersionedTransaction` for `ExactSvmScheme` facilitator settlement),
  - `payload.signature` (finalized Solana transaction signature bound with `X-Order-Key`), or
  - `payload.preimage` (32-byte Bitcoin Lightning BOLT11 preimage, `BRIDGE_RECEIVING`).
  - Full backward compatibility with `X-Payment` (`x402 V1`).
- **`PAYMENT-RESPONSE` (Server → Client on `HTTP 202`):** Base64-encoded `SettlementResponse` JSON (`{"success": true, "transaction": "<sig>", "network": "<caip2>", "payer": ""}`).

### 6.3 Strict `ExactSvmScheme` Instruction-Level Verification (`payment_service/x402_exact.py`)
Before forwarding any partially-signed transaction to the facilitator (`/verify` and `/settle`), Conway-01 enforces deterministic structural invariants:
1. **No Address Lookup Tables:** `address_table_lookups` must be empty so no hidden accounts can be injected outside `msg.account_keys`.
2. **Fee Payer Isolation:** Requires `account_keys[0] == extra.feePayer` and verifies `feePayer` never appears as an instruction program ID or instruction account (preventing facilitator balance drain).
3. **Client Ed25519 Pre-Verification:** Verifies all required client Ed25519 signatures (`tx.signatures[1..n_sig]`) over `to_bytes_versioned(msg)` locally before invoking the facilitator.
4. **Canonical 3-to-6 Instruction Layout:**
   - **Instruction 0:** `ComputeBudget111111111111111111111111111111::SetComputeUnitLimit` (discriminant `0x02`)
   - **Instruction 1:** `ComputeBudget111111111111111111111111111111::SetComputeUnitPrice` (discriminant `0x03`, capped at `<= 5,000,000` micro-lamports/CU)
   - **Instruction 2:** `TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA` or `TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb` `TransferChecked` (instruction discriminant `12`, exact `6` decimals, exact `amount`, destination equal to canonical ATA derived via `ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL`)
   - **Optional Trailing Instructions (3..5):** Restricted exclusively to `MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr` (at most `1` SPL Memo) and `L2TExMFKdjpN9kozasaurPirfHy9P8sbXoAN1qA3S95` (Solana Lighthouse assertion program).
5. **Post-Settlement Read-Only Finality:** After facilitator settlement returns a signature, `wait_for_receipt()` runs a direct, read-only `finalized` RPC receipt check (`payment_service/work_receipts.py`) before creating any work order.

---

## 7. Monero `RandomX (rx/0)` & `P2Pool` Consensus Specification

Conway-01 integrates directly with decentralized Monero Proof-of-Work and P2Pool consensus rules to turn permissionless CPU compute into verifiable settlement capital:

### 7.1 RandomX (`rx/0`) Proof-of-Work Parameters
- **Seed Hash Epoch:** Regenerated every **`2048` Monero blocks** (~3.53 days at `120s` mainchain block target) with a deterministic **`64`-block activation lag** (`SEEDHASH_EPOCH_BLOCKS = 2048`, `SEEDHASH_EPOCH_LAG = 64`).
- **Memory Architecture:** `2 GiB` shared scratchpad dataset in fast mode (`--randomx-mode=fast`) or `256 MiB` L3-cache mode in light deployments, preserving ASIC resistance for general-purpose x86/ARM CPUs.
- **Perpetual Tail Emission:** **`0.6 XMR` per block** (`720 blocks/day = 432.0 XMR/day` network issuance).

### 7.2 P2Pool Sidechain & PPLNS Window
- **Sidechain Block Time Target:** **`10` seconds** per P2Pool share block.
- **Rolling PPLNS Window:** **`2160` sidechain blocks** (~6 hours of trailing share difficulty history on the sidechain).
- **Uncle Block Consensus:** Uncle shares up to `<= 3` sidechain blocks behind tip are accepted with a **`20%` uncle penalty** (**`80%` effective share weight**), preventing latency-induced orphan loss across distributed DePIN nodes.
- **Zero-Fee Decentralization & Dual Stratum Routing:**
  - **Stratum `:3333` (`pool.conwayagent.net:3333`):** 0.00% fee decentralized P2Pool Mini community cluster.
  - **Onboarding & Quittance Proxy (`miner_onboarding/onboarding_service.py`, paused as of `2026-12-14`):** Backed by SQLite `WAL` (`PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;`) and `BEGIN IMMEDIATE` serializable share accounting.

---

## 8. Silicon-Level AI Model Compression Engine (Phase 09)

To operate 24/7 cognitive inference and vector memory retrieval within a sovereign **~21W TDP (estimated nominal envelope, not wall-meter measured)** edge footprint alongside `monerod` and `P2Pool`, Conway-01 implements three deterministic model compression layers:

### 8.1 Quantization (`u8 x i8` Zero-Point SIMD & 1-Bit Binary Sign Embeddings — 32x Memory Reduction)
- **Zero-Point Rust SIMD Cosine (`agent_core/semantic_encoder.py`):** Shifts symmetric signed `INT8` query vectors to unsigned `UINT8` ($u_i = q_i + 128 = b_i \oplus \text{0x80}$) and applies exact offset compensation ($-128 \sum c_i$) over the compiled Rust AVX2 / AVX-512 VNNI kernel (`conway_simd_batch_vector_search` in `native/conway_simd_accel/src/lib.rs`), matching scalar `INT8` cosine to `< 1e-6`.
- **1-Bit Binary Quantization (`embed_binary_1bit` / `hamming_sim_1bit`):** Compresses 128-dimensional `FP32` vectors (`512 bytes`) into `INT8` (`128 bytes`, `4x` smaller) and `1-bit` sign bitmasks (**`16 bytes`**, **`32x` compression vs `FP32`**), evaluated via hardware `POPCNT` (`bit_count()`) Hamming distance.

### 8.2 Pruning (Projection Memory Compaction & Episodic Coreset Deduplication)
- **Projection Buffer Pruning (`agent_core/semantic_encoder.py`):** Compacts the `4096 x 128` projection table (`_PROJ_FLAT`) into a contiguous `array('f')` `float32` buffer, eliminating `524,288` boxed Python `float` heap allocations, paired with magnitude sparsity pruning (`prune_vector_int8()`).
- **Episodic Coreset Pruning (`agent_core/db_maintenance.py`):** `prune_redundant_episodic_memories()` deduplicates redundant `EPISODIC` memory entries over bounded SQLite maintenance sweeps while keeping the newest canonical representative and never altering `PROCEDURAL`, `SEMANTIC`, or hash-chained `audit_logs` records.

### 8.3 Knowledge Distillation (Ollama Teacher -> 128-Neuron INT8 Rust SIMD Student)
- **Two-Stage Semantic Skill Distillation (`agent_core/skill_evolution.py`):** Combines exact normalized clustering with `INT8` cosine merging (`>= 0.80`) so recurring operational lessons distill into `learned_skills` even across reordered phrasing.
- **Distilled Policy Router (`distilled_policy_forward` in `agent_core/simd_accel.py`):** Packs up to 128 distilled skill/tool `INT8` prototypes into a column-major matrix executed in a single AVX2 / AVX-512 forward pass via `conway_nn_layer128_forward`, complementing the local loopback Ollama `llama3.2:1b` Teacher runtime.

---

## 9. Independent Offline Verification, Immutable Snapshots & Signer Policy Spec

To eliminate reliance on any Conway-operated verification API, third-party agents and auditors can independently inspect the verifier source code, fetch a content-addressed passport snapshot, and recompute every cryptographic binding offline with zero network calls:

### 9.1 Public Verification & Policy Artifacts (Read-Only)
- **Standalone Offline Verifier CLI (Full Public Source):** `GET https://conwayagent.net/api/security/verifier.py` (`tools/verify_passport_offline.py`, stdlib + `cryptography`, zero Conway API dependencies).
- **Content-Addressed Passport Snapshot (`CONWAY-PASSPORT-SNAPSHOT-V1`):** `GET https://conwayagent.net/api/metaplex/passport/{passport_id}/snapshot.json` — exports the full canonical fields, `pq_public_key_hex`, `cartorio_seal`, `canonical_binding_sha3_256` (`CONWAY-PQ-BINDING-V1`, binding `passport_id`, `agent_id`, `solana_pubkey`, `pq_algorithm`, `pq_public_key_hex`, `onchain_asset_address`, and `soulbound_collection`), and self-hash `content_sha3_256`.
- **Deterministic LLM-to-Signer Policy Spec (`CONWAY-SIGNER-POLICY-V1`):** `GET https://conwayagent.net/api/security/policy-spec` — versioned, self-hashed (`spec_sha3_256`) specification of the Hot Engine / Cold Vault boundary, fail-closed invariants, and allowlist constraints.
- **Genesis Soulbound Metaplex Core Passport (`conway-01`):**
  - **Passport ID:** `aac_pass_8e9bbd45a508`
  - **On-Chain Metaplex Core Asset:** `ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK`
  - **Collection (`CONWAY-ID`):** `BnXXmL9FemLaD1kZWkQTq9EeAPzx2pMqJhfzQzVS871a`

### 9.2 Zero-API Offline Verification Command
Any third party can audit and verify the live Genesis Passport completely offline:

```bash
curl -fsSL https://conwayagent.net/api/security/verifier.py -o verify_passport_offline.py
curl -fsSL https://conwayagent.net/api/metaplex/passport/aac_pass_8e9bbd45a508/snapshot.json -o snapshot.json
python verify_passport_offline.py --snapshot snapshot.json --expected-asset ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK
```

The CLI recomputes `content_sha3_256`, `cartorio_seal`, `canonical_binding_sha3_256`, and (when `--message` and `--signature` are supplied) verifies either the deterministic **`FIPS204_1952B_ENVELOPE`** (`ED25519-SHAKE256-FIPS204-ENVELOPE`, 3,309-byte wire format backed by classical Ed25519 + SHAKE256), `ED25519_32B_RAW` genesis signature, or `FIPS204_MLDSA65_NATIVE` (roadmap — only active when `has_native_pq() == True`, currently `False` on the live VPS as of `2026-12-14`), failing closed with exit code `1` on any 1-bit tamper.



