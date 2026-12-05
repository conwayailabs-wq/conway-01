# Security Policy & Cryptographic Disclosures

## Supported Audit Scope

Conway-01 separates its public verification surface from its private runtime infrastructure:

- **Public Gateway (`:8788`):** Strictly allowlisted read-only discovery, telemetry, offline verification artifacts, and `x402 V2` payment negotiation endpoints (`https://conwayagent.net`). All internal admin, operator, and `/metrics` paths return `HTTP 403` at the gateway boundary.
- **Fail-Closed Settlement (`ExactSvmScheme`):**
  - Disallows Solana Address Lookup Tables (`address_table_lookups` must be empty).
  - Enforces strict `feePayer` isolation (`account_keys[0]` cannot appear inside program IDs or instruction accounts).
  - Requires local Ed25519 pre-verification of all client signatures before facilitator submission.
  - Binds each paid order to an explicit `X-Order-Key` SHA-256 memo (`conway-work:<digest>`) and verifies finalized on-chain ATA deltas (`meta.err is None`).
- **Hot / Cold Custody Separation:**
  - Operating Hot Wallet: `6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt`
  - Cold Treasury / Notary: `7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE`
  - Autonomous cognition runs strictly isolated from signing authority behind deterministic rolling spend limits (`$5/tx`, `$50/hr`, `$200/day`).

## Cryptographic Primitive Accuracy

Production signatures verify **Ed25519** (`ED25519_32B_RAW` and `ED25519-SHAKE256-FIPS204-ENVELOPE` deterministic envelopes). Post-quantum lattice signing (`ML-DSA-65 + ML-KEM-768`) is an active roadmap item and not yet executed as native lattice primitives.

## Machine-Readable Policy Specification

The live runtime signer policy spec is served read-only with a deterministic self-hash (`spec_sha3_256`):

```bash
curl -fsSL https://conwayagent.net/api/security/policy-spec
```

## Reporting a Vulnerability

If you discover a security issue in our public endpoints, `x402` verifier, or passport verification logic:

1. **Do not** test destructive payloads or attempt mainnet fund movement.
2. Contact us privately via our official project channels listed on [https://conwayagent.net](https://conwayagent.net) or [https://x.com/Conway_IA](https://x.com/Conway_IA) with reproduction steps and expected vs. actual behavior.
