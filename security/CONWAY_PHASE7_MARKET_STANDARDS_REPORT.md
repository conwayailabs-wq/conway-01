# CONWAY-01 / CONWAYAI — PHASE 7 MARKET STANDARDS & ECOSYSTEM BENCHMARK REPORT

**Date:** 2026-11-18  
**Branch:** `security/conway-cyber-defense-skill` (isolated from `main` / production)  
**Scope:** Adoption of verified GitHub & GitLab ecosystem standards (`SChernykh/p2pool`, `x402-foundation/x402`, `ERC-8004` / `8004-solana`, Google `A2A`) + extended cross-protocol verification.  
**Operational Constraints Verified:**
- Zero interruption to Ollama (`:11434`), Conway-01 FastAPI (`:8000`), Monero (`monerod.exe` / `xmrig.exe`), or Gateway (`:8788`).
- No merge to `main`, no deploy, no mutation of `data/conway_agent.db`, and no changes to wallets or credentials.

---

## 1. GitHub & GitLab Ecosystem Benchmark Findings

| Ecosystem Standard / Repo | Verified Finding on GitHub / GitLab | Gap Found in Conway-01 | Resolution Implemented |
| :--- | :--- | :--- | :--- |
| **`SChernykh/p2pool` (Monero P2Pool)** | `--data-api <dir>` requires `--local-api` to emit `/local/*` JSON files; standard `/local/` export for local stratum stats is `local/stratum` (`shares_found`, `shares_failed`, `current_effort`), whereas `local/p2pool` is legacy/custom. | [scripts/conway_supervisor.ps1](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/scripts/conway_supervisor.ps1) passed `--data-api` **without** `--local-api` and did not export `P2POOL_DATA_API_DIR` when setting `CONWAY_REQUIRE_PPLNS_PROOF=true`. Meanwhile [miner_onboarding/onboarding_service.py](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/miner_onboarding/onboarding_service.py) only checked `local/p2pool` with `shares`/`pplns_weight`. | Added `--local-api` and `$env:P2POOL_DATA_API_DIR` to `conway_supervisor.ps1`, plus fallback reading of `local/stratum` (`shares_found`, `current_effort`) in `verify_pplns_window_inclusion()`. |
| **Windows Supervisor Reliability** | Windows NT reuses numeric PIDs across boots/processes. | `conway_supervisor.ps1` singleton check only ran `Get-Process -Id $existingPid` without verifying process image name, risking silent supervisor skip on PID collision. Log text also showed `-t 2` on `-t 1` fallback path. | Guarded singleton check with `ProcessName -match "pwsh\|powershell"` and corrected `-t 1` log text. |
| **`x402-foundation/x402`, `ERC-8004` (`8004-solana`), & A2A Manifests** | Machine-discovery crawlers and A2A/ERC-8004 agent registries inspect `capabilities`, `defaultInputModes`, `defaultOutputModes`, and `supportedTrust` in `/.well-known/agent-card.json` / `/.well-known/x402.json`. | [api/routes_x402.py](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/routes_x402.py) `build_agent_card()` already aligned on V2 headers (`PAYMENT-REQUIRED`, `PAYMENT-SIGNATURE`, `PAYMENT-RESPONSE`), `bazaar` extension, and `ExactSvm`, but omitted standard A2A/ERC-8004 discovery keys. | Added `defaultInputModes`, `defaultOutputModes`, `capabilities` (`x402`, `erc8004`, `stateTransitionHistory`), and `supportedTrust` (`x402-exact-svm`, `x402-solana-transfer`, `x402-lightning-htlc`, `fips204-mldsa65-envelope`) while keeping 100% of existing keys unchanged. |
| **GitLab Agentic Security Standards** | Strict separation between signer boundaries, non-bypassable tool allowlists, and fail-closed telemetry. | Already enforced via Phases 1–6 (Remote Signer + `urlopen_no_redirect` + `conway-cyber-defense` skill). | Verified via clean Bandit run (`0` Medium/High) and cross-protocol suite. |

---

## 2. Modified and Created Files

1. [miner_onboarding/onboarding_service.py](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/miner_onboarding/onboarding_service.py) (`+9 / -4`)
2. [scripts/conway_supervisor.ps1](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/scripts/conway_supervisor.ps1) (`+6 / -4`)
3. [api/routes_x402.py](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/routes_x402.py) (`+15 / -0`)
4. [tests/test_phase7_market_standards.py](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/tests/test_phase7_market_standards.py) (`new file, 76 lines`)

---

## 3. Execution Evidence

1. **Extended x402, P2Pool & Market Standards Regression Suite (`BypassSandbox: true`):**
   ```text
   python -m pytest tests/test_phase7_market_standards.py tests/test_x402_conformance.py tests/test_x402_v2_hardening.py tests/test_x402_payment_receipt_schema.py tests/test_x402_delivery_attestation.py tests/test_miner_onboarding_pipeline.py tests/test_phase6_senior_architecture.py -q --timeout=120
   -> 40 passed in 27.98s (Exit Code: 0)
   ```
2. **Bandit Static Security Scan (`miner_onboarding/onboarding_service.py`, `api/routes_x402.py`):**
   - `No issues identified` (`Medium: 0, High: 0`, Exit Code: `0`).
3. **Public Claims Integrity (`scripts/claims_check.py`):**
   - `10 OK, 0 PENDING, 0 FAIL`.

---

## 4. Rollback Instructions

All changes reside in isolated branch `security/conway-cyber-defense-skill`:
- **Revert only Phase 7 commit:**
  ```powershell
  git revert HEAD --no-edit
  ```
- **Reset to Phase 6 commit (`122fca2`):**
  ```powershell
  git reset --hard 122fca2
  ```
