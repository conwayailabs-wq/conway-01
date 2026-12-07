# Security Policy & Cryptographic Disclosures

## Supported Audit Scope

Conway-01 separates its public verification surface from its private runtime infrastructure:

- **Public Gateway (`:8788`):** Strictly allowlisted read-only discovery, telemetry, offline verification artifacts, and `x402 V2` payment negotiation endpoints (`https://conwayagent.net`). Internal admin, operator, and `/metrics` paths fail closed (`HTTP 403`) at the gateway boundary, and responses enforce `Strict-Transport-Security: max-age=31536000; includeSubDomains`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, and strict `Content-Security-Policy`.
- **Fail-Closed Settlement (`ExactSvmScheme`):**
  - Disallows Solana Address Lookup Tables (`address_table_lookups` must be empty).
  - Enforces strict `feePayer` isolation (`account_keys[0]` cannot appear inside program IDs or instruction accounts).
  - Requires local Ed25519 pre-verification of all client signatures before facilitator submission.
  - Binds each paid order to an explicit `X-Order-Key` SHA-256 memo (`conway-work:<digest>`) and verifies finalized on-chain ATA deltas (`meta.err is None`).
- **Hot / Cold Custody Separation & Deterministic Caps:**
  - Operating Hot Wallet (`payTo`): `6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt`
  - Cold Treasury / Notary: `7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE`
  - Autonomous cognition runs isolated from signing authority behind deterministic rolling spend limits (`$5/tx`, `$50/hr`, `$200/day`) and multi-operator `>= 2` threshold approval rules.
- **Additional Runtime Confidentiality Controls:**
  - `AES-256-GCM` authenticated runtime encryption at rest for sensitive SQLite work-order payloads with optional NIST FIPS 203 `ML-KEM-768` DEK wrapping.
  - `SHA3-256` sealed-bid Commit-Reveal (`commit-bid` / `reveal-bid`) for GPS physical auctions.

## Cryptographic Primitive Accuracy

- **Genesis Passport (`aac_pass_8e9bbd45a508`):** Uses **Ed25519** wrapped in a deterministic `1,952B` / `3,309B` SHAKE-256 wire envelope (`ED25519-SHAKE256-FIPS204-ENVELOPE`) with a `SHA3-256` Cartório seal (`CONWAY-PQ-BINDING-V1`).
  - **Native Lattice & Hash-Based Dual Anchoring:** Compiled Rust modules add native **NIST FIPS 204 `ML-DSA-65`** and **FIPS 203 `ML-KEM-768`** support; [`verifier/verify_passport_offline.py`](verifier/verify_passport_offline.py) verifies Genesis envelopes cleanly and supports native FIPS 204 snapshots, while [`verifier/verify_cartorio_checkpoint.py`](verifier/verify_cartorio_checkpoint.py) verifies `/api/cartorio/ledger` `SHA3-256` Merkle inclusion proofs and single-use `WOTS+-SHA3-256` signatures in pure Python stdlib (plus optional native `ML-DSA-65` verification).

## Machine-Readable Verification & Policy Artifacts

```bash
# Deterministic Signer Policy Spec (with self-hash spec_sha3_256)
curl -fsSL https://conwayagent.net/api/security/policy-spec

# Standalone Zero-API Offline Verifier
curl -fsSL https://conwayagent.net/api/security/verifier.py

# Cartório Merkle & WOTS+ Offline Verifier
curl -fsSL https://conwayagent.net/api/cartorio/ledger -o ledger.json
python verifier/verify_cartorio_checkpoint.py --ledger ledger.json

# Responsible Disclosure Policy
curl -fsSL https://conwayagent.net/.well-known/security.txt
```

## Reporting a Vulnerability

If you discover a security issue in our public endpoints, `x402` verifier, or passport verification logic:

1. **Do not** test destructive payloads or attempt mainnet fund movement.
2. Open a private GitHub Security Advisory at [conwayailabs-wq/conway-01/security/advisories/new](https://github.com/conwayailabs-wq/conway-01/security/advisories/new) or contact us via our official channels on [https://conwayagent.net](https://conwayagent.net) and [https://x.com/Conway_IA](https://x.com/Conway_IA) with reproduction steps and expected vs. actual behavior.
