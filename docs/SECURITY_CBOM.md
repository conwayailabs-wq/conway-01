# Cryptography Bill of Materials (CBOM) & Supply-Chain PQC Readiness

**Last Audited:** 2026-12-08  
**Scope:** `conway-autonomous-agent` (core backend + Rust native crate + `ts_executor`), `conway-01-public`, and `plugin-conway-x402`  
**Reference Guidance:** NSA / CISA Post-Quantum Cryptography Advisory & CNSA 2.0 vs. NIST FIPS 202 / 203 / 204

---

## 1. Cryptographic Primitive Inventory (CBOM)

| Layer / Component | Source Module | Algorithms & Standards | Security Level | Live Production Posture |
|---|---|---|---|---|
| **Native Rust PQ Engine** | `native/conway_simd_accel/Cargo.toml`, `agent_core/simd_accel.py` | `fips203 0.5.0` (**ML-KEM-768**, NIST FIPS 203), `fips204 0.5.0` (**ML-DSA-65**, NIST FIPS 204), `sha3 0.10.9`, `keccak 0.1.6`, `zeroize 1.9.2` | NIST Cat. 3 (PQC) | **ACTIVE** (`native_fips203_loaded=True`, `native_fips204_loaded=True`) |
| **App ↔ Remote Signer RPC** | `security/pq_transport.py`, `security/remote_signer.py` | `CONWAY-PQ-RPC-V1`: Ephemeral **X25519 + ML-KEM-768** → **AES-256-GCM** + **ML-DSA-65** identity pinning + anti-replay nonce cache | Hybrid Cat. 3 + Classical FS | **ENFORCED** (`MAINNET_SIGNER_PQ_TRANSPORT_REQUIRED=true`) |
| **Cartório Digital & Passports** | `security/cartorio_pq_anchor.py`, `security/pq_passport.py` | Dual-family seal: **SHA3-256** Merkle root (FIPS 202) signed by **ML-DSA-65** (FIPS 204, Lattice) **AND** **WOTS+-SHA3-256** (67 chains, Hash-based) + Ed25519 envelope | Dual-Family PQC (Lattice + Pure Hash) | **ACTIVE** (live on `/api/cartorio/ledger`) |
| **Database Column Encryption** | `security/db_crypto.py` | `CNWYAEAD2`: **AES-256-GCM** with row/col AAD + **X25519 + ML-KEM-768** hybrid DEK unwrapping | Hybrid Cat. 3 + AES-256 | **CONFIGURED** (`C:\conway-secrets\db_dek_hybrid.json` present with restricted ACL) |
| **Public Ingress Tunnel** | `scripts/conway_supervisor.ps1` (`cloudflared.exe`) | Cloudflare Edge TLS with hybrid PQ key exchange **`X25519MLKEM768`** (`protocol=http2`) | Hybrid Cat. 3 | **ACTIVE** (verified in live tunnel logs) |
| **Client Offline Verifier (JS)** | `plugin-conway-x402` (`@noble/post-quantum@^0.7.1`) | Offline **ML-DSA-65**, **WOTS+-SHA3-256**, **SHA3-256** Merkle verification, **Ed25519** | NIST Cat. 3 + Pure Hash | **ACTIVE** (`v1.2.0`, 9/9 tests passing) |
| **Operator Multisig Approvals** | `security/multisig.py`, `scripts/offline_multisig.py` | **Ed25519** (mandatory); optional **ML-DSA-65** hybrid co-signatures (`MT_REQUIRE_PQ_MULTISIG`) | Classical Ed25519 today; Hybrid PQ code-ready | **GAP: CLASSICAL ONLY IN PROD** (`MT_REQUIRE_PQ_MULTISIG=false`, `0` PQ operator keys registered) |
| **Off-Machine DB Backups** | `scripts/offmachine_backup_crypto.py`, `scripts/backup_offmachine_vps.ps1` | `CNWYBK02` (**X25519 + ML-KEM-768** + **AES-256-GCM**) | Hybrid Cat. 3 + AES-256 (`zero-private-key producer`) | **ACTIVE** (`CONWAY_OFFMACHINE_PQ_PUB_FILE=C:\conway-secrets\offmachine_backup_pq.pub.json`; private bundle moved to `F:\conway-cofre\`; `-DryRun` verified `47.3 MB` ciphertext) |
| **Outbound Python HTTPS Clients** | Python `3.14.3` + **OpenSSL `3.0.18`** (`httpx`, `requests`, `urllib`) | Classical TLS ECDHE (`X25519` / `P-256`) + AES-GCM | Classical TLS (HNDL exposed on external API traffic) | **GAP: OPENSSL 3.0.18** (Native TLS `X25519MLKEM768` requires OpenSSL 3.5+) |
| **Solana Mainnet L1 Custody/TX** | `solders==0.29.0`, `solana==0.40.2`, `ts_executor` (`@solana/web3.js@^1.99.0`) | **Ed25519** (Solana L1 protocol requirement) | Classical L1 boundary | **EXTERNAL PROTOCOL CONSTRAINT** (Cannot be changed at app layer) |

---

## 2. NIST Commercial vs. NSA CNSA 2.0 Posture

- **Commercial PQC Readiness:** **High** for internal state, remote signer transport, database DEKs, offline verification, and Cloudflare ingress (`ML-KEM-768`, `ML-DSA-65`, `SHA3-256`, `WOTS+`, `AES-256-GCM`).
- **Strict NSA CNSA 2.0 Delta:** CNSA 2.0 (National Security Systems) specifies NIST Category 5 parameters (**`ML-KEM-1024`**, **`ML-DSA-87`**, **`SHA-384`/`SHA-512`**, and stateful hash-based **`LMS`/`XMSS`** per NIST SP 800-208 for software/firmware signing). Conway-01 currently targets NIST Category 3 (`768`/`65`) plus dual-family `WOTS+-SHA3-256` hash hedging.

---

## 3. Supply-Chain Dependency & Vulnerability Audit (2026-12-08)

### Python (`venv` — audited via `pip-audit 2.10.1`)
- **Core crypto & Solana packages:** `cryptography 50.0.2`, `solana 0.40.2`, `solders 0.29.0`, `fastapi 0.162.7`, `httpx 0.28.1`, `requests 2.34.2` — **0 known CVEs**.
- **Packages with advisories (`18` entries across `4` non-crypto packages; full JSON in `reports/pip_audit_latest.json`):**
  - `oauthlib 3.3.1` → `PYSEC-2026-4114`, `CVE-2026-49272` (fix: `>= 4.0.1`)
  - `pip 25.3` → `PYSEC-2026-1796`, `PYSEC-2026-196`, `PYSEC-2026-2875`, `PYSEC-2026-2876`, `PYSEC-2026-3721` (fix: `>= 26.2.0`)
  - `pylint 4.0.8` (dev-only) → `CVE-2026-114608` (fix: `>= 4.0.9`)
  - `soupsieve 2.9.2` → `CVE-2026-126190..126193` (fix: `>= 3.0.2` / `4.0.0`, CSS selector ReDoS/recursion if parsing untrusted selectors)
- **Packaging Gap:** `requirements.txt` does not document the local Rust build prerequisite (`native/conway_simd_accel` via Cargo) needed to enable `fips203`/`fips204` in clean deployments.

### Node.js (`plugin-conway-x402` & `ts_executor`)
- **`plugin-conway-x402` (`pnpm audit`):** **0 vulnerabilities** (`8` total dependencies, `@noble/post-quantum@^0.7.1`).
- **`ts_executor` (`npm audit`, saved to `reports/ts_executor_npm_audit.json`):** **15 vulnerabilities** (`0 critical`, `8 high`, `7 moderate` across `254` dependencies):
  - `ws` (`high`, `fixAvailable: true`)
  - `bigint-buffer`, `@solana/buffer-layout-utils`, `@solana/spl-token*`, `@solana/web3.js`, `@raydium-io/raydium-sdk-v2`, `jayson`, `stream-json`, `uuid` (`high`/`moderate`, `fixAvailable` requires SemVer-major migration)
  - `toml <=5.0.0` via `@coral-xyz/anchor` & `@meteora-ag/dlmm` (`high`, no upstream patch in current Anchor dependency tree — avoid parsing untrusted TOML).

### Rust (`native/conway_simd_accel/Cargo.lock`)
- Minimal lockfile pinned with SHA-256 checksums (`fips203 0.5.0`, `fips204 0.5.0`, `sha3 0.10.9`, `keccak 0.1.6`, `zeroize 1.9.2`, pure Rust, no C/network dependencies).

---

## 4. Operator Remediation Checklist (Safe Activation)

> **Warning:** Do **not** enable `MT_REQUIRE_PQ_MULTISIG=true` before generating and safely backing up each operator's `ML-DSA-65` private key — otherwise multisig approvals will fail closed.

### A. Enable Hybrid PQ Operator Multisig (`Ed25519 + ML-DSA-65`)
1. On each operator's offline machine, generate a native FIPS 204 `ML-DSA-65` keypair via `security.pq_passport.generate_native_mldsa65_keypair()` and store the secret key hex offline alongside their Ed25519 key.
2. Map `<ed25519_b64>:<mldsa65_pk_hex>` into `MT_OPERATOR_PQ_PUBKEYS` in `.secrets/.env` and verify `MT_OPERATOR_PQ_PUBKEYS` + `MT_MULTISIG_REQUIRED` match the registered operators.
3. Flip `MT_REQUIRE_PQ_MULTISIG=true` and restart the server + remote signer.

### B. Enable Hybrid PQ Off-Machine Backups (`CNWYBK02`: `X25519 + ML-KEM-768`)
1. Generate the asymmetric backup bundle once (store `priv_out` **off-machine** for disaster recovery, keep `pub_out` on PC 1):
   ```powershell
   .\venv\Scripts\python.exe .\scripts\offmachine_backup_crypto.py pq-keygen `
     --pub-out C:\conway-secrets\offmachine_backup_pq.pub.json `
     --priv-out <OFFLINE_USB_OR_VAULT>\offmachine_backup_pq.priv.json
   ```
2. Set `CONWAY_OFFMACHINE_PQ_PUB_FILE=C:\conway-secrets\offmachine_backup_pq.pub.json` in environment / Scheduled Task `ConwayAgent_OffmachineBackup` (or pass `-PqPubFile`).
3. Test restore end-to-end with `decrypt-pq` before removing legacy `CNWYBK01` reliance.

### C. Supply-Chain Hygiene
1. Upgrade safe Python packages (`pip>=26.2`, `oauthlib>=4.0.1`, `soupsieve>=3.0.2`, `pylint>=4.0.9`) and test `ts_executor` `ws` update in isolation.
2. Track Python OpenSSL 3.5+ runtime adoption for outbound TLS `X25519MLKEM768` support.

