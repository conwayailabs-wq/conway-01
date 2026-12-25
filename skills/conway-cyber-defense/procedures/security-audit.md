# Procedure: Safe Non-Destructive Security Audit

## Objective
Perform a thorough, non-destructive static security analysis of the Conway-01 codebase and configuration without impacting running background processes (Ollama, Monero mining, server).

## Step-by-Step Execution Playbook

### Step 1: Pre-Flight Integrity & Resource Check
1. Confirm host hardware posture: AMD Ryzen 5, Radeon Graphics, 16 GB RAM.
2. Confirm active processes are running safely:
   - `ollama.exe` on `:11434`
   - `monerod.exe` / `xmrig.exe`
   - `run_server.py` on `:8000`
   - `run_gateway.py` on `:8788`
3. Verify zero GPU stress and low CPU priority for scan commands.

### Step 2: Static Code Review (SAST)
1. **FastAPI & Routes**:
   - Inspect all router declarations in `api/` for `require_operator` dependencies on mutating endpoints.
   - Verify input validation schemas in `models.py`.
2. **x402 Payment Flow**:
   - Verify signature recording and idempotency keys in `api/routes_x402.py` and `payment_service/`.
   - Verify mint validation against official constants.
3. **Solana & Signer Integration**:
   - Verify `describe_transaction()` in `security/remote_signer.py`.
   - Confirm zero private key literals or Keypair loading in main server code.
4. **Database & SQL**:
   - Scan for string concatenation or formatting inside `cursor.execute()`.
   - Ensure parameterized queries throughout `database.py` and `agent_core/`.
5. **Prompt Injection Heuristics**:
   - Verify regex patterns in `security/injection_defense.py`.
   - Check marker detection in `agent_core/injection_defense.py`.

### Step 3: Secret Leak Scan
1. Run local regex checks against tracked files for private key formats (Base58 88-char keys, PEM blocks, hex seed words).
2. Verify `.secrets/` and `.env` remain untracked in `git status`.

### Step 4: Audit Synthesis & Reporting
1. Catalog findings with file path, line numbers, CWE classification, and CVSS severity score.
2. Formulate defensive, non-breaking remediation recommendations.

