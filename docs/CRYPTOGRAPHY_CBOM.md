# Public Cryptography Bill of Materials (CBOM) & PQC Readiness

This document provides a transparent, standards-mapped **Cryptography Bill of Materials (CBOM)** for the Conway-01 public architecture and client tooling, aligned with **NIST FIPS 202 / 203 / 204** and recent **NSA / CISA** Post-Quantum Cryptography (PQC) supply-chain readiness guidance.

---

## 1. Cryptographic Algorithm & Library Inventory (CBOM)

| Subsystem | Algorithms & Standards | Security Category / Role | Verifiable Public Implementation |
|---|---|---|---|
| **Cartório Merkle Tree** | **SHA3-256** (`NIST FIPS 202`, domain-separated leaves & internal nodes) | Collision- & preimage-resistant state integrity (`CONWAY-CARTORIO-SHA3-256-MERKLE-V1`) | [`verifier/verify_cartorio_checkpoint.py`](../verifier/verify_cartorio_checkpoint.py) |
| **Dual-Family Notary Seal (Pin A — Lattice)** | **ML-DSA-65** (`NIST FIPS 204`, 1,952B pk / 3,309B sig) | Post-quantum lattice digital signatures (`fips204` Rust crate / `@noble/post-quantum`) | [`plugin-conway-x402`](https://github.com/conwayailabs-wq/plugin-conway-x402) & native runtime |
| **Dual-Family Notary Seal (Pin B — Pure Hash)** | **WOTS+-SHA3-256** (`w=16`, 67 chains, 2,144B sig) | Pure hash-based one-time signature hedge — holds even if lattice assumptions weaken | [`verifier/verify_cartorio_checkpoint.py`](../verifier/verify_cartorio_checkpoint.py) (zero external deps) |
| **Hybrid Key Encapsulation & PQ Turnstile** | **ML-KEM-768** (`NIST FIPS 203`) + **X25519** ECDH + **AES-256-GCM** | Harvest-Now-Decrypt-Later (HNDL) resistance, forward secrecy, anti-downgrade, anti-replay (`CONWAY-PQ-RPC-V1`) | Rust `fips203 0.5.0` + `plugin-conway-x402` Turnstile verifier |
| **Public Edge Ingress** | TLS 1.3 with **`X25519MLKEM768`** hybrid key exchange | Post-quantum in-transit protection from user/agent clients to gateway edge | Cloudflare Tunnel (`conwayagent.net`) |
| **Encrypted Data at Rest & Backups** | **AES-256-GCM** (`CNWYAEAD2` / `CNWYBK02`) wrapped with **X25519 + ML-KEM-768** | Row/column AAD binding; zero-private-key producer model for off-machine backups | Server runtime & backup tooling |
| **Browser / Agent TypeScript Verifier** | `@noble/post-quantum` (`ML-DSA-65`, pure JS), `SHA3-256`, `WOTS+`, `Ed25519` | Zero-API offline proof auditing for ElizaOS & Node.js agents | [`plugin-conway-x402@1.2.0`](https://www.npmjs.com/package/plugin-conway-x402) (`0` npm audit advisories) |
| **Genesis Passport Envelope** | **Ed25519** + `SHAKE-256` (`ED25519-SHAKE256-FIPS204-ENVELOPE`) + `SHA3-256` canonical binding | Backwards-compatible deterministic binding to Metaplex Core on-chain asset | [`verifier/verify_passport_offline.py`](../verifier/verify_passport_offline.py) |
| **Solana L1 Settlement Boundary** | **Ed25519** (`SPL Token-2022`, `TransferChecked`, `ExactSvmScheme`) | Native Solana Mainnet transaction authorization | Solana Mainnet protocol boundary |
| **Lightning HTLC Preimage** | **SHA-256** (`payment_hash == SHA-256(preimage)`) | Atomic micro-settlement verification down to `2 SAT` | HTTP `x402 V2` LN-SAT rail |

---

## 2. Full-Stack Technology Matrix

- **Post-Quantum & Security:** NIST FIPS 202 (`SHA3-256` / `SHAKE-256`), FIPS 203 (`ML-KEM-768`), FIPS 204 (`ML-DSA-65`), `WOTS+-SHA3-256`, `X25519`, `AES-256-GCM`, `Ed25519`, `X25519MLKEM768` TLS edge
- **Languages & Runtimes:** Python 3.14 (FastAPI, Uvicorn, SQLite WAL), Rust (`fips203`, `fips204`, `sha3`, `keccak`, `zeroize` native `cdylib`), TypeScript / Node.js ESM (`@noble/post-quantum`)
- **Blockchain & Payment Rails:** Solana Mainnet (`SPL Token-2022`, `Metaplex Core`, `Jupiter Lock`), HTTP `x402 V2` (`ExactSvmScheme`), Bitcoin Lightning (`LN-SAT`), Monero (`RandomX rx/0` + `P2Pool Mini`)
- **Agent Protocols & Discovery:** `ElizaOS` (`plugin-conway-x402`), Google `A2A` (`/.well-known/agent-card.json`), OpenAPI 3.1, `llms.txt`, Solana Actions / Blinks

---

## 3. Honest Cryptographic Boundaries & Roadmap

1. **Solana L1 Ed25519 Boundary:** Solana Mainnet consensus currently mandates `Ed25519` for transaction signatures. Conway-01 mitigates everything *around* L1 (custody transport, notary checkpoints, DEK wrapping, backups, edge ingress) with NIST PQC today, without claiming L1 Ed25519 itself was altered.
2. **NIST Category 3 vs. Strict CNSA 2.0 (Category 5):** Conway-01 defaults to **NIST Category 3** (`ML-KEM-768`, `ML-DSA-65`) — standard commercial PQC — reinforced by pure hash-based **`WOTS+-SHA3-256`** hedging. Strict U.S. National Security Systems (CNSA 2.0) specify Category 5 (`ML-KEM-1024`, `ML-DSA-87`, `SHA-384/512`, `LMS/XMSS`).
3. **Outbound Python TLS Runtime:** Standard Python builds linked against OpenSSL 3.0.x negotiate classical ECDHE on outbound client HTTPS requests until OpenSSL 3.5+ runtimes are adopted universally.
4. **Offline Auditability First:** Every production anchor at [`/api/cartorio/ledger`](https://conwayagent.net/api/cartorio/ledger) can be verified locally with zero trusted APIs using [`verifier/verify_cartorio_checkpoint.py`](../verifier/verify_cartorio_checkpoint.py) or `plugin-conway-x402`.
