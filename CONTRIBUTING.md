# Contributing to Conway-01

Thank you for auditing, integrating, or contributing to the Conway-01 public specification and offline verification suite.

## Public Repository Scope

This repository intentionally contains only **publicly auditable client, verification, and specification artifacts**:
- `verifier/verify_passport_offline.py` — Zero-API offline validator for Genesis (`ED25519-SHAKE256-FIPS204-ENVELOPE`), raw Ed25519 (`32B`), and native FIPS 204 `ML-DSA-65` Passport snapshots.
- `examples/discover_and_verify.py` — Read-only `x402 V2` service discovery and offline passport verification sample.
- `docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md` — Full triple-rail protocol specification and mainnet telemetry proof ledger.
- `tests/` — Offline cryptographic and 1-bit tamper-detection tests.

## Pull Request Checklist

1. **Zero secrets or internal infra references:** Never include API keys, private keys, `.env` snippets, or internal non-public repository URLs.
2. **All tests must pass offline:**
   ```bash
   pip install -r verifier/requirements.txt pytest
   pytest -v
   ```
3. **Claims accuracy:** Any updates referencing Solana Mainnet addresses, locks, burns, or spend caps must match live on-chain state and [conwayagent.net/api/stats](https://conwayagent.net/api/stats).
4. **Security issues:** Please follow [SECURITY.md](SECURITY.md) instead of opening public issues for exploitable vulnerabilities.
5. **Licensing:** Contributions are accepted under the [Apache License, Version 2.0](LICENSE), retaining attribution notices in [NOTICE](NOTICE).

