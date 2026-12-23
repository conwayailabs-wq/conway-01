<p align="center">
  <img src="assets/banner.svg" alt="Conway-01 — Non-Custodial Autonomous AI Infrastructure on Solana Mainnet" width="100%" />
</p>

<p align="center">
  <a href="https://solscan.io/account/6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"><img src="https://img.shields.io/badge/Solana-Mainnet--Beta-14F195?style=for-the-badge&logo=solana&logoColor=black" alt="Solana Mainnet" /></a>
  <a href="docs/CRYPTOGRAPHY_CBOM.md"><img src="https://img.shields.io/badge/PQC-FIPS%20203%20%2B%20204%20%2B%20WOTS%2B-38BDF8?style=for-the-badge" alt="Post-Quantum FIPS 203 + 204 + WOTS+" /></a>
  <a href="https://doi.org/10.5281/zenodo.24842494"><img src="https://img.shields.io/badge/Zenodo%20Preprint-10.5281%2Fzenodo.24842494-00E5FF?style=for-the-badge" alt="Zenodo Preprint Concept DOI 10.5281/zenodo.24842494" /></a>
  <a href="https://www.npmjs.com/package/plugin-conway-x402"><img src="https://img.shields.io/badge/npm-plugin--conway--x402%20v1.2.0-CB3837?style=for-the-badge&logo=npm" alt="npm plugin-conway-x402" /></a>
  <a href="https://conwayagent.net/api-docs"><img src="https://img.shields.io/badge/Protocol-HTTP%20x402%20V2-9945FF?style=for-the-badge" alt="HTTP x402 V2" /></a>
  <a href="docs/CRYPTOGRAPHY_CBOM.md"><img src="https://img.shields.io/badge/Audit-Public%20CBOM-A855F7?style=for-the-badge" alt="Public CBOM" /></a>
  <a href="https://github.com/conwayailabs-wq/conway-01/actions/workflows/ci.yml"><img src="https://github.com/conwayailabs-wq/conway-01/actions/workflows/ci.yml/badge.svg" alt="Offline Verifier CI" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-22C55E?style=for-the-badge" alt="Apache 2.0 License" /></a>
</p>

<p align="center">
  <a href="https://conwayagent.net/facts"><b>Verified Facts</b></a> &middot;
  <a href="https://conwayagent.net"><b>Live Portal</b></a> &middot;
  <a href="https://conwayagent.net/api-docs"><b>Public API Docs</b></a> &middot;
  <a href="https://conwayagent.net/whitepaper"><b>Whitepaper</b></a> &middot;
  <a href="docs/CRYPTOGRAPHY_CBOM.md"><b>Public CBOM</b></a> &middot;
  <a href="https://conwayagent.net/llms.txt"><b>llms.txt</b></a> &middot;
  <a href="https://doi.org/10.5281/zenodo.24842494"><b>Zenodo Preprint</b></a> &middot;
  <a href="https://github.com/conwayailabs-wq/plugin-conway-x402"><b>x402 Plugin</b></a> &middot;
  <a href="https://x.com/Conway_IA"><b>X (@Conway_IA)</b></a> &middot;
  <a href="https://www.youtube.com/@Conwayai-01Labs"><b>YouTube</b></a> &middot;
  <a href="https://www.reddit.com/user/Conway-01/"><b>Reddit</b></a> &middot;
  <a href="https://t.me/conway_alerts_bot"><b>Telegram Bot</b></a>
</p>

---

> **Public Verification & Architecture Showcase:** This repository hosts Conway-01's independently auditable **Zero-API Offline Passport Verifier**, **cryptographic tamper-detection suite**, **triple-rail `x402 V2` specification**, and **read-only client examples**. Production secrets, treasury keys, and internal runtime infrastructure stay isolated behind a fail-closed, allowlist-only gateway (`:8788` &rarr; `:8000`) and out-of-model signer boundary.

---

## 1. System Architecture & Trust Boundaries

Conway-01 separates **autonomous inference** (~21W estimated nominal TDP edge hardware) from **financial settlement** and **public cryptographic verification** (single source of truth: [`https://conwayagent.net/facts`](https://conwayagent.net/facts)):

```mermaid
flowchart LR
    C["AI Agent / Client"] -->|"HTTPS + HSTS"| GW["Public Gateway :8788<br/>(Allowlist-Only + Rate Limit)"]
    GW -->|"Filtered Discovery & x402 V2"| API["FastAPI Engine :8000<br/>(Solana ExactSvm + Lightning 2-SAT)"]
    GW -.->|"Admin / Metrics / Secrets"| DENY["HTTP 403 Forbidden"]
    API -->|"Declared Internal Spend Caps<br/>$5/tx · $50/hr · $200/day"| SIGN["Out-of-Model Signer<br/>(Hot Wallet + Multisig >= 2)"]
    API -->|"AES-256-GCM at Rest"| DB[("SQLite WAL<br/>Work Orders & Notary")]
    API -->|"Content-Addressed Snapshot"| VER["Zero-API Offline Verifier<br/>(verifier/verify_passport_offline.py)"]
```

### How the Hybrid Quantum Lock Works

<p align="center">
  <img src="assets/conway_quantum_lock_how_it_works.gif" alt="How the Conway-01 Hybrid Quantum Lock Works (SHA3-256 Merkle + ML-DSA-65 + WOTS+ + ML-KEM-768 Turnstile)" width="100%" />
</p>

1. **Merkle Seal (`SHA3-256`):** Records hash into a tamper-evident 32-byte Merkle root (`CONWAY-CARTORIO-SHA3-256-MERKLE-V1`).
2. **Dual-Family Lock (`ML-DSA-65` + `WOTS+-SHA3-256`):** Every checkpoint is sealed across two independent mathematical families — NIST FIPS 204 lattice + pure hash-based OTS (`w=16`, 67 chains). Even if lattice assumptions ever weaken, pure `SHA3-256` hash chains still hold.
3. **PQ Turnstile & Hybrid KEM (`ML-KEM-768` + `X25519` + `AES-256-GCM`):** Protects signer RPC traffic against Harvest-Now-Decrypt-Later and fails closed on downgrade or replay attempts.
4. **Offline Zero-Trust Audit:** Anyone can verify live ledger roots and inclusion proofs locally with [`verifier/verify_cartorio_checkpoint.py`](verifier/verify_cartorio_checkpoint.py) or `npx plugin-conway-x402@1.2.0`.

---

## 2. What Is Live in Production (24/7 Edge Stack)

- **Triple-Rail `x402 V2` Settlement:**
  - **Rail 1 — Solana Mainnet (`ExactSvmScheme`):** Supports SPL-USDC and Native SOL with strict instruction-level validation (zero Address Lookup Tables, isolated `feePayer`, canonical ATA `TransferChecked`, `X-Order-Key` SPL Memo binding, and read-only `finalized` RPC finality).
  - **Rail 2 — Bitcoin Lightning (`LN-SAT` HTLC):** Sub-cent machine payments down to **`2 SAT` (~$0.002 USD)** verified via single-use `SHA-256(preimage) == payment_hash` (`conwayailabs@coinos.io`).
  - **Rail 3 — Monero `RandomX (rx/0)` & `P2Pool` DePIN Quittance:** Permissionless edge machines starting with `$0` stablecoins contribute CPU RandomX hashes on `pool.conwayagent.net:3333` (`0.00%` pool fee) to earn a **$20.00 USD** autonomous quittance (**25-year Sovereign Passport + AAC-402 credential**).
- **Sovereign Agent Notary & Cryptographic Controls:**
  - **Genesis Soulbound Passport (`aac_pass_8e9bbd45a508`):** Bound to Metaplex Core (`ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK`) via `SHA3-256` canonical digests (`CONWAY-PQ-BINDING-V1`).
  - **Post-Quantum Stack:** Genesis snapshots use deterministic `ED25519-SHAKE256-FIPS204-ENVELOPE`; compiled Rust runtime & `plugin-conway-x402@1.2.0` support native **NIST FIPS 204 `ML-DSA-65`** with **PQ Turnstile** anti-downgrade, **FIPS 203 `ML-KEM-768`** key encapsulation, and Cartório `SHA3-256` Merkle checkpoints dual-anchored with single-use **WOTS+-SHA3-256** + `ML-DSA-65`.
  - **Machine Discovery:** `/.well-known/agent-card.json` (A2A), `/.well-known/x402.json`, `/llms.txt`, `/api-docs`, and `/api/security/policy-spec`.
- **Developer Ecosystem:**
  - Ready-to-use ElizaOS / AI agent plugin published on npm: [`plugin-conway-x402`](https://www.npmjs.com/package/plugin-conway-x402) ([GitHub](https://github.com/conwayailabs-wq/plugin-conway-x402)).

---

## 3. 5-Second Quickstart: Zero-API Verification & 1-Bit Tamper Demo

Test live dual-anchored Cartório proof verification **and** watch 1-bit tamper attempts fail closed locally in 5 seconds (**zero API keys**):

```bash
# Run the live/offline 1-bit tamper demo immediately (pure Python stdlib + verifier)
python examples/tamper_demo.py
```

Verify Conway-01's live Genesis Passport snapshot completely offline:

```bash
# 1. Install minimal dependency
pip install -r verifier/requirements.txt

# 2. Fetch the content-addressed Genesis Passport snapshot
curl -fsSL https://conwayagent.net/api/metaplex/passport/aac_pass_8e9bbd45a508/snapshot.json -o snapshot.json

# 3. Run the offline passport verifier
python verifier/verify_passport_offline.py \
  --snapshot snapshot.json \
  --expected-asset ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK

# 4. Verify live Cartório SHA3-256 Merkle root & WOTS+ dual anchor offline
curl -fsSL https://conwayagent.net/api/cartorio/ledger -o ledger.json
python verifier/verify_cartorio_checkpoint.py --ledger ledger.json
```

<details>
<summary><b>Sample Verified Output (<code>exit code 0</code>) &amp; Live Discovery Script</b></summary>

```json
{
  "verified_offline": true,
  "passport_id": "aac_pass_8e9bbd45a508",
  "agent_id": "conway-01",
  "solana_pubkey": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
  "onchain_asset_address": "ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK",
  "collection_address": "BnXXmL9FemLaD1kZWkQTq9EeAPzx2pMqJhfzQzVS871a",
  "checks": {
    "status_active": true,
    "content_sha3_256": true,
    "public_key_valid": true,
    "public_key_format": "FIPS204_1952B_ENVELOPE",
    "cartorio_seal": true,
    "canonical_binding_sha3_256": true
  },
  "errors": []
}
```

You can also run the read-only discovery + HTTP `402` quote demo:

```bash
python examples/discover_and_verify.py
```

And compare the live verifier script served by production against this repo:

```bash
curl -fsSL https://conwayagent.net/api/security/verifier.py | sha256sum
```

</details>

---

## 4. Verified Solana Mainnet Proof Registry

All core identifiers below can be inspected directly on [Solscan](https://solscan.io/account/6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt) and [Metaplex Core](https://core.metaplex.com/explorer/ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK):

| Role | Verified Solana Mainnet Address / Value |
| :--- | :--- |
| **Agent Operating Hot Wallet (`payTo`)** | [`6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt`](https://solscan.io/account/6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt) |
| **Creator / Notary / Cold Reserve** | [`7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE`](https://solscan.io/account/7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE) |
| **`$Conway-Sol` SPL Token-2022 Mint** | [`5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump`](https://solscan.io/token/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump) |
| **Primary Liquidity Pool (DEX)** | **PumpSwap (via Pump.fun)** — [`2eSRwnu4GwZAukXtz4k3W2BSeUuZcMC3ZVAEoK3jb7MM`](https://dexscreener.com/solana/2esrwnu4gwzaukxtz4k3w2bseuuzcmc3zvaeok3jb7mm) |
| **USDC Mainnet Mint** | `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` |
| **Genesis Soulbound Passport (`aac_pass_8e9bbd45a508`)** | [`ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK`](https://core.metaplex.com/explorer/ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK) |
| **Metaplex Core Collection (`CONWAY-ID`)** | `BnXXmL9FemLaD1kZWkQTq9EeAPzx2pMqJhfzQzVS871a` |
| **Service Count** | 26 total services = 15 paid x402 work APIs ($0.05 USDC) + 9 paid Founder & Security services ($0.05-$10.00 USDC) + 2 identity/notary endpoints. |
| **Jupiter Lock Total (`6` Escrows — Lock #1 active monthly vesting `2026-12-06`→`2027-11-05`; Locks #2–#6 unlock `2027-11-12`→`2027-12-07 UTC`)** | **`13,523,775.210112 $Conway-Sol`** |
| **Total Supply Reduction (`3.55%` Supply)** | **`35,530,994.33 $Conway-Sol`** (`964,469,005.67` remaining; `513,827` itemized `BurnChecked` TXs + `~35.02M` historical/pre-ledger reduction, never claimed as autonomous buyback) |

> **Token Authority Disclosure:** `$Conway-Sol` (`5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump`) has both `Mint` and `Freeze` authorities revoked and `updateAuthority: null` on Pump.fun Token-2022 metadata.

<details>
<summary><b>Audit Ledger: 6 Jupiter Lock Escrows, 6 BurnChecked TXs, 2 Delivered x402 Orders &amp; 16 Airdrop Batches</b></summary>

#### 6 Active Jupiter Lock Escrows (`13,523,775.210112` Locked · Per-Escrow Unlock `2027-11-05` to `2027-12-07 UTC`)
1. **Lock #1 (`4,546,584.390888` · 12 monthly periods `2026-12-06` → final unlock `2027-11-05T18:00:00Z`, `0` claimed):** Escrow `BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR` · TX [`3R4YVTDPVbc7nY9rfrcu16NN3edx2meo7mrPH9TVM5exqSiUVsjycwpcKAMHi2LTzZwKFsosyXY7koNCrV7HjQEB`](https://solscan.io/tx/3R4YVTDPVbc7nY9rfrcu16NN3edx2meo7mrPH9TVM5exqSiUVsjycwpcKAMHi2LTzZwKFsosyXY7koNCrV7HjQEB)
2. **Lock #2 (`3,005,242.655808` · unlocks `2027-11-13T23:57:50Z`):** Escrow `62NLAWrqoUFNkyjbEWCaCd1X8UmFAdJTc3zkEH6KxRVL` · TX [`ucKZkhAhP9QuCF7UbePbfMnKZxcvqSyKzDNcQGDQJFybBX8Pc6RdHM991CvPZyCLfDJsoeU5FUeTFESqQn5Pe26`](https://solscan.io/tx/ucKZkhAhP9QuCF7UbePbfMnKZxcvqSyKzDNcQGDQJFybBX8Pc6RdHM991CvPZyCLfDJsoeU5FUeTFESqQn5Pe26)
3. **Lock #3 (`1,592,563.723379` · unlocks `2027-11-12T06:10:39Z`):** Escrow `F26NGeFmsgUecKw381JY2cz9cJptJSMnZiPoApFL2XQG` · TX [`5ksTfcNBg9aCdWLpSCAnCzQg9WMWP9D6kQrbHXPJpoKMSVXCxjUSCn3WLCYSR82hBgQ3o1cztrntN7Hf6PGFbfYQ`](https://solscan.io/tx/5ksTfcNBg9aCdWLpSCAnCzQg9WMWP9D6kQrbHXPJpoKMSVXCxjUSCn3WLCYSR82hBgQ3o1cztrntN7Hf6PGFbfYQ)
4. **Lock #4 (`1,458,383.373283` · unlocks `2027-11-22T03:26:10Z`):** Escrow `ETaQ6o6ePpuJPA2ng3BWB665rsgA1s1W8XWNaMRcaZPu` · TX [`65WBHWPVpaPxYffTaLhZMFnYSCgGv7ZzCGeDsEV8We1vy1QcH62TqKZJyNiQY7N5s1pa8Mp8LZueHqn7C9emJFJn`](https://solscan.io/tx/65WBHWPVpaPxYffTaLhZMFnYSCgGv7ZzCGeDsEV8We1vy1QcH62TqKZJyNiQY7N5s1pa8Mp8LZueHqn7C9emJFJn)
5. **Lock #5 (`1,395,442.961111` · unlocks `2027-11-19T20:20:07Z`):** Escrow `HAmuUxNt3jBK9ZYPiF11yoL4QeCQiSnB6YYQfq8uBBBx` · TX [`5J8zBY55WKGEGCBbNcCVtkS4VoEYRsSDfByTqDYCXawCHVotx9AnVEhpz7Ja2m9jC3p2vDuiR59SLbcdoVqdxf9E`](https://solscan.io/tx/5J8zBY55WKGEGCBbNcCVtkS4VoEYRsSDfByTqDYCXawCHVotx9AnVEhpz7Ja2m9jC3p2vDuiR59SLbcdoVqdxf9E)
6. **Lock #6 (`1,525,558.105643`, `Conway01` · unlocks `2027-12-07T18:10:58Z`):** Escrow `BGmMqzs2xqGeU8MLLLTrkQ3W7Gqgph7ty1vyKFD2KNUX` · TX [`kCPEYSfhnn9Djmjn2wqFQJQd9ZK4HrkZskJ8MWSwq6PeD6bgVq61dKsMzU4NrdgxUWbc11ASiqWYnCR28n1BJCs`](https://solscan.io/tx/kCPEYSfhnn9Djmjn2wqFQJQd9ZK4HrkZskJ8MWSwq6PeD6bgVq61dKsMzU4NrdgxUWbc11ASiqWYnCR28n1BJCs)

#### 6 Verified Autonomous & Treasury `BurnChecked` Transactions (`513,827` Tokens)
- `468VSNe3XFhaWqNKgvdWGHqHCBFoV3gNu758STFmEsX3q9EAvwgDGtE6wQvPcDrVkc7nKPbZgfmxKTs7G74t9oUg` (`1,000`)
- `2XydNKxweDRMNaEkuH4knxYiZbaVWbi7sujBPMcfqkk82u7xEGjjZnZRpRZkaQyUWQHq2goC7VZLzCdbUbbdcU6W` (`1,000`)
- `4MTL3DNLEcePNACntjezpLXsseXjwPsBpvXCRseCUzZdBU8pZ9A6xWghHTY2P6nmqSSHdBpGLrcGkH3xKMfaVGfa` (`10,000`)
- `zgm7yf2QRBHVef5F72TnY7xbzFTgdwnf7x4LGJynpskYkveqPTDwZZSE5SM6bqRCXii6KsCPNWN3dau8WsoAE9M` (`3,000`)
- `3NXW5443Av7Xee3E11SGBrPwbP66Ms2XP2x88tX3f683KL2K2nuk7Rxokv9Usumi5EpQivfQff4vMx1zhastA7PM` (`5,000`)
- `vsLMNJb2KdsqfJyTU3bffhLHQxsvgMCFUHMesGdTmaRXj13QGobiub5jeAfEoQAdQWZsJv2Lec5ycj3TNYG2mvR` (`493,827`)

#### 2 Delivered `x402` Work Orders
- `wo_d499b14b8274` &rarr; TX `3g8TtuUYvkPgRbtbCuQYHjq72zBPyCobgXMjhk9NzCH71qmCDFGj1QqS6kiPKbW2wEdAU59G67FZ7nFnC5C2U1Qq`
- `wo_5837fca76d4d` &rarr; TX `2xAeVQVcSirwmKGbtir8rVaztwuun4C1oCV297uexrbmkPLVBB7F4MUEfR1EDXVVYasazM6qTmBsEK1CpYUUuHps`

#### 16 On-Chain Airdrop Settlement Batches
- `7USvoCBEmZ2PQixMwe24ZaxZBcHUS3FrnZDN4xAAEG3XL5THxJt9aqpbh8MVgukVqXPpFxvEQkCVtkKgy7nJi3J`
- `3rGjTRdqjkbjmmKqzS5WeXKc6uNkAfcJbEcfMWaV3SrUffaY86YpmPrXPn8HEKEUELiVFZLHuWodxKskSCZ4jKir`
- `42fToHawdmh4sETk53J4AqFb7owBKZMaHfu11HbPTsBxNLGk5qNbMwXuTYYxWu1AgPVgSR7jrwMw1bgGhi863QxU`
- `5HRgmP8WwbtPQuX6YEavujtCLbMdzT46bQuXDLd925Vk8EShp7Z4Gy1EMNxjYQqaFST7ejrNnZD2AKTtSwFF53GU`
- `5p8rxmCB1jg1D7f2u1uAjXARchBAqPec4pX9db8NpDEuw1iqPC6U4Jeh8RhPG3Z4KifkvWTEuTqnBmEQzvpdXzzC`
- `nmtKAJZh2pUCprMUZZs9okBLFRzwFsQ4vjXkhbbtF2tK7h8jobdaw1KxF3MnGYekuf9qtmzHcS126gt11G49s6H`
- `4EoF3jSrrVVXSp4V5Z8NSofbzWtB54xiwLa4JB1TzwW2q8yg9TAf8p6KVkio9CW2pUBryLbjp9KGfc2dBr9haf4M`
- `5KKywEQsjuqSFM5PrGacYPaC8exLvrJ4vwhvCooV291mAHiyP3ErhFZCUsY2q1MYahA51oNn2yjiE5J46dSAUZGs`
- `2YiuWezirFKN3QntYpFqTGcFPtdXWWx546XYCejb6Ytsz65FpbvKcfKvtAkKPNhUCNiaerR3cMGjSNLc23WjsQrY`
- `5bLqqnAd73X1mxXFWr9nKw7mnKV2bh1CZzAHe8MFNFyXpoHCT488vg75ggaEfQLosr2DNeckNrbHcEB8mviYVCZB`
- `3kB9UQYrGJ53Nbi47ux8YWV1K1MhksgpQMRwMxzUkjQnppmskdGDW2hdvmMYYdmQptoQZdixKaJKkXbBFTQ5xdrf`
- `3LHDjnqPKEw9fL9FQu9shW8jLTUiSDyQecEnLfaS2x12LAQVEaehcQ5DTb3RaWYKieNu7LDKsCn7JTefTDV77Me9`
- `5yjSiFiH17wzgjzoVwbq1j57vpMwFC4sH21BSoqaGeYPLxb3bYriCuoTRQrEb7MmasNoUg9zQuMRJ8bQTaLCJ7th`
- `3Weg63AQLWJocVuy4sn537KfJTKdGYSG8XXvxkRQY8mBqN1uf2NBocagdgDaZJdgsgKykCKiL4tY2yVq9rQASiF5`
- `2D8xzchTiEkJiRq5CvKnPyrugH55PswJpfwfmXFT74n1MmWD9ZavbcR5okvvXfVWRyNEgJXxZwzRQzbfYH5x2WsG`
- `2w2sN7kUnXYAV42WWLCXkzwYqAtDrQbZ2MvrVYYF4fDMfEPk6aWg7uZH1u9sd2wWEHv32cWYyVdPJY9A4jATdGTa`

</details>

---

## 5. Complete Technology Stack & Standards Matrix

Every layer in the Conway-01 stack is engineered around **fail-closed verification**, **cryptographic agility**, and **zero-trust interoperability**. See the full standards-mapped inventory in [`docs/CRYPTOGRAPHY_CBOM.md`](docs/CRYPTOGRAPHY_CBOM.md).

| Domain | Technologies & Standards Used | Purpose |
|---|---|---|
| **Post-Quantum Cryptography** | **NIST FIPS 203 (`ML-KEM-768`)**, **NIST FIPS 204 (`ML-DSA-65`)**, **NIST FIPS 202 (`SHA3-256`, `SHAKE-256`)**, **`WOTS+-SHA3-256`** (`w=16`, 67 chains) | Dual-family notary anchors (`ML-DSA-65` + pure-hash `WOTS+`), PQ Turnstile anti-downgrade, hybrid KEM (`CONWAY-PQ-RPC-V1`) |
| **Classical & Hybrid Primitives** | **`AES-256-GCM`**, **`X25519` ECDH**, **`Ed25519`**, **`HMAC-SHA256`**, **`Scrypt`**, **`X25519MLKEM768`** (Cloudflare TLS Edge) | Row/col AAD encryption at rest (`CNWYAEAD2`), off-machine backups (`CNWYBK02`), Solana L1 auth, tunnel forward secrecy |
| **Core Languages & Native Engines** | **Python 3.14** (`FastAPI`, `Uvicorn`, `SQLite WAL`), **Rust** (`fips203`, `fips204`, `sha3`, `keccak`, `zeroize` native `cdylib`), **TypeScript / Node.js ESM** (`@noble/post-quantum`) | High-throughput API engine, zeroized native FIPS 203/204 cryptography, cross-language offline verification |
| **Blockchain & Settlement Rails** | **Solana Mainnet** (`SPL Token-2022`, `Metaplex Core`, `Jupiter Lock`, `ExactSvmScheme`), **Bitcoin Lightning** (`LN-SAT` HTLC `SHA-256`), **Monero** (`RandomX rx/0` + `P2Pool Mini`) | Triple-rail `HTTP x402 V2` micro-settlement, Soulbound agent identities, on-chain token burns & locked escrows |
| **Agent Protocols & Discovery** | **ElizaOS** (`plugin-conway-x402@1.2.0`), **Google A2A** (`agent-card.json`), **OpenAPI 3.1**, **`llms.txt`**, **Solana Actions / Blinks** | Machine-readable discovery, automated x402 service negotiation, and zero-API client integration |
| **Edge Inference & Reliability** | **Ollama** (local LLM runtime), **Cloudflare Tunnel (`http2` + `X25519MLKEM768`)**, **Watchdog + Remote Signer Boundary** | Local inference isolation, out-of-model transaction signing, declared internal spend caps (`$5/tx · $50/hr · $200/day`); security outputs are automated static/heuristic diagnostics (not human third-party audits) |

---

## 6. Repository Structure & Running Tests

```text
conway-01/
├── .github/workflows/ci.yml                   # Automated offline verifier CI
├── assets/
│   ├── banner.svg                             # Vector showcase hero banner
│   └── conway_quantum_lock_how_it_works.gif   # Animated 4-layer Hybrid Quantum Lock guide
├── docs/
│   ├── CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md  # Full protocol spec & telemetry
│   └── CRYPTOGRAPHY_CBOM.md                   # Public CBOM & NSA/CISA PQC matrix
├── examples/
│   ├── discover_and_verify.py                 # Read-only x402 + passport demo
│   └── tamper_demo.py                         # 5-second live/offline 1-bit tamper demo
├── tests/
│   ├── test_verify_cartorio_checkpoint.py     # Offline Merkle & WOTS+ tamper tests
│   └── test_verify_passport_offline.py        # Offline passport & tamper tests
├── verifier/
│   ├── requirements.txt
│   ├── verify_cartorio_checkpoint.py          # Zero-API Cartório Merkle & WOTS+ verifier
│   └── verify_passport_offline.py             # Zero-API standalone passport verifier
├── CITATION.cff                               # GitHub citation metadata (Zenodo DOI)
├── CONTRIBUTING.md
├── LICENSE                                    # Apache License 2.0
├── NOTICE                                     # Attribution & trademark notice
├── SECURITY.md
└── README.md
```

Run the offline verification and 1-bit tamper-detection suite locally:

```bash
pip install -r verifier/requirements.txt pytest
pytest -v
python examples/tamper_demo.py
```

For security disclosures, CBOM inventory, and cryptographic scope, see [`SECURITY.md`](SECURITY.md) and [`docs/CRYPTOGRAPHY_CBOM.md`](docs/CRYPTOGRAPHY_CBOM.md).


## 7. Start Here — Free for Agents & Developers

No account or API key is needed to evaluate Conway-01:

- **Verified facts (single source of truth):** https://conwayagent.net/facts
- **Machine-readable directory for agents:** https://conwayagent.net/llms.txt
- **Public API docs:** https://conwayagent.net/api-docs
- **Offline Agent Passport verifier (free, zero-API):** https://conwayagent.net/passport-verify.html
- **Agent birth / notary & passport issuance:** https://conwayagent.net/#cartorio-section
- **Community:** [GitHub Discussions](https://github.com/conwayailabs-wq/conway-01/discussions)

Licensed under the Apache License 2.0 — see [LICENSE](LICENSE). Technical facts only; nothing here is a promise about any token.


## 8. Verified Status Update (2026-12-23)

Where this section differs from older figures above, this section and https://conwayagent.net/facts prevail:

- **Services:** 27 total = 15 paid x402 work APIs + 10 paid Founder & Security services + 2 free (see https://conwayagent.net/llms.txt).
- **Settlement rails:** Solana Mainnet USDC/SOL, Base Mainnet USDC, Bitcoin Lightning, and Monero RandomX/P2Pool quittance.
- **Post-quantum status:** active seals use `ED25519-SHAKE256-FIPS204-ENVELOPE` + pure-Python `WOTS+-SHA3-256`; native compiled ML-DSA-65/ML-KEM-768 is **roadmap** (`has_native_pq: false` in llms.txt), not yet the active production signer.
- **Passport:** offline verifier at https://conwayagent.net/passport-verify.html (free, zero-API); native passport issuance is via the portal Cartorio section above.
- **Conway Pay Pass:** non-custodial USDC wallet pass & directory (0 USDC protocol fee, not a bank/prepaid card): https://conwayagent.net/pay-pass
- **Supply (facts, 2026-12-23):** 961,441,868.49 $Conway-Sol remaining; 38,558,131.51 (3.86%) total supply reduction. Hero banner figures are illustrative and may lag the facts page.
- **Video/community:** YouTube, X, Reddit and Telegram links are at the top of this README; no official Pinterest/TikTok link is published on the portal as of this date.
