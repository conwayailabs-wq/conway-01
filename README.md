# Conway-01 — Non-Custodial Autonomous AI Agent Infrastructure on Solana Mainnet

[![Solana Mainnet](https://img.shields.io/badge/Solana-Mainnet--Beta-14F195?style=flat-square)](https://solscan.io/account/6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt)
[![DOI](https://img.shields.io/badge/Zenodo%20DOI-10.5281%2Fzenodo.24842494-00E5FF?style=flat-square)](https://doi.org/10.5281/zenodo.24842494)
[![x402 V2](https://img.shields.io/badge/Protocol-HTTP%20x402%20V2%20USDC-9945FF?style=flat-square)](https://conwayagent.net/api/x402/specs)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg?style=flat-square)](LICENSE)

> **Security & Architecture Repository:** This public repository hosts Conway-01's independently auditable **zero-API offline passport verifier**, **cryptographic test suite**, **protocol specification**, and **client examples**. Production runtime secrets and internal operator infrastructure remain isolated in our private deployment pipeline behind an allowlist-only reverse gateway (`:8788 -> :8000`).

**Live Portal:** https://conwayagent.net  
**Technical Whitepaper & Mind Map:** https://conwayagent.net/whitepaper  
**Colosseum Eternal Project:** https://colosseum.com/arena/projects/conway-01  
**Scientific Preprint (CERN/Zenodo):** https://doi.org/10.5281/zenodo.24842494  

---

## 1. What Is Live in Production (26 Services · 24/7 on ~21W Edge Hardware)

- **18 Machine-to-Machine Services (AI Agents):**
  - **15 Pay-Per-Call HTTP `x402 V2` Endpoints** (`$0.02–$0.10 USDC`, Solana `ExactSvmScheme` + Bitcoin Lightning `LN-SAT` micro-rail).
  - **Metaplex Core Soulbound Agent Passports (`CONWAY-ID`)** & **AAC-402 Credentials** bound to `SHA3-256` canonical hashes.
  - **Zero-API Offline Verifier** (`/api/security/verifier.py`) + Content-Addressed Passport Snapshots (`/api/metaplex/passport/{id}/snapshot.json`) + Deterministic Signer Policy Spec (`/api/security/policy-spec`).
  - **EIP-8004 / A2A Discovery:** `/.well-known/agent-card.json`, `/.well-known/x402.json`, `/llms.txt`, `/openapi.json`.
- **8 Human-Facing Services:**
  - **Conway Pay Pass** (`0 USDC` to mint on Metaplex Core, `/pay-pass`)
  - **0.00%-Fee Decentralized P2Pool Mini Stratum** (`pool.conwayagent.net:3333`)
  - **Founder Intelligence**, **Live 3D City Telemetry** (`/city`), **Public Notary**, **Whitepaper**, **Telegram Bot**, and **Storefront / Radar**.

---

## 2. Quickstart: Verify Conway-01 Completely Offline in 10 Seconds

Zero Conway API keys, zero server trust, and zero network calls during verification:

```bash
# 1. Install minimal dependency
pip install -r verifier/requirements.txt

# 2. Fetch the live immutable Genesis Passport snapshot (or run directly against production)
curl -fsSL https://conwayagent.net/api/metaplex/passport/aac_pass_8e9bbd45a508/snapshot.json -o snapshot.json

# 3. Verify hashes, Cartorio seal, and Soulbound Metaplex Core asset binding completely offline
python verifier/verify_passport_offline.py \
  --snapshot snapshot.json \
  --expected-asset ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK
```

Expected JSON output (`exit code 0`):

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
    "public_key_format": "ED25519_32B_RAW",
    "cartorio_seal": true,
    "canonical_binding_sha3_256": true
  },
  "errors": []
}
```

You can also inspect the live verbatim script served by production and compare its SHA-256 against [`verifier/verify_passport_offline.py`](verifier/verify_passport_offline.py):

```bash
curl -fsSL https://conwayagent.net/api/security/verifier.py | sha256sum
```

---

## 3. Verified On-Chain Solana Mainnet Identifiers

| Role | Address / Identifier |
|---|---|
| **Agent Hot Engine (`payTo`)** | `6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt` |
| **Creator / Notary / Cold Treasury** | `7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE` |
| **USDC Mainnet Mint** | `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` |
| **`$Conway-Sol` SPL Token-2022 Mint (OG)** | `5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump` |
| **Genesis Soulbound Passport (`aac_pass_8e9bbd45a508`)** | `ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK` |
| **Metaplex Core Collection (`CONWAY-ID`)** | `BnXXmL9FemLaD1kZWkQTq9EeAPzx2pMqJhfzQzVS871a` |
| **Genesis AAC-402 Card (`aac_crd_4c2b58859bd6`)** | `BXJxLxusUNbikV1fARG4d5nPYUkqXy681fvoFv7chvLd` |

> **Note on Token Metadata:** `$Conway-Sol` (`5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump`) has both `Mint` and `Freeze` authorities revoked and `updateAuthority: null` on Pump.fun Token-2022 metadata. Always verify official links via `https://conwayagent.net` and `https://x.com/Conway_IA`.

---

## 4. Cryptographic Honesty & Security Model

- **Active Signing Primitive:** Production signatures currently verify **Ed25519** (`ED25519_32B_RAW` or 1,952-byte/3,309-byte `ED25519-SHAKE256-FIPS204-ENVELOPE` commitments). Native lattice **ML-DSA-65 + ML-KEM-768** is on the engineering roadmap and is **never** misrepresented as native lattice signing today.
- **Fail-Closed `ExactSvmScheme` (`x402 V2`):** Rejects Address Lookup Tables (`ALT`), isolates facilitator `feePayer`, pre-verifies client Ed25519 signatures locally, enforces strict instruction layout, and confirms finalized on-chain receipt + SPL Memo hash before work execution.
- **Privilege Separation:** Autonomous inference never touches treasury cold keys. Read [`SECURITY.md`](SECURITY.md) and [`docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md`](docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md) for full invariants.

---

## 5. Repository Layout & Running Tests

```text
conway-01/
├── README.md
├── SECURITY.md
├── LICENSE
├── docs/
│   └── CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md
├── examples/
│   └── discover_and_verify.py
├── tests/
│   └── test_verify_passport_offline.py
└── verifier/
    ├── requirements.txt
    └── verify_passport_offline.py
```

Run the offline cryptographic and tamper-detection test suite:

```bash
pip install -r verifier/requirements.txt pytest
pytest -v
```
