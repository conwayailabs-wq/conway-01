# Solana Security & Transaction Authorization Boundaries

## 1. Solana Attack Surface Overview
Solana's high-throughput environment introduces unique architectural security requirements:
- **Account Ownership Verification**: Ensuring instructions target genuine program accounts rather than malicious spoofed programs.
- **Signer Verification**: Validating that required signatures belong to the intended authority (e.g., Hot Wallet vs Cold Treasury).
- **Compute Budget & Priority Fees**: Preventing out-of-gas failures and transaction drops during network congestion.

## 2. Segregation of Wallet Roles (3-Wallet Architecture)
Conway-01 strictly maintains separation of financial authority:
1. **Agent Operational Hot Wallet (`6xdrh...`)**:
   - Holds minimal operational gas (~0.05 - 0.1 SOL) and operational ATA tokens.
   - Used only for low-value automated tasks and x402 revenue reception.
   - Hard daily spend cap enforced by `security/signer_policy.py`.
2. **Cold Cartório Treasury (`Cxj4i5...`)**:
   - Holds accumulated reserves and protocol capital.
   - Private key NEVER enters any server memory or automated pipeline.
   - Only human operators with physical/air-gapped credentials can authorize treasury movements.
3. **Creator Payout Wallet**:
   - Dedicated address for verified periodic profit remittances.
   - Immutable in code policy; destination must strictly match configuration allowlist.

## 3. Remote Signer Isolation Architecture
- The main FastAPI server and cognitive loop **never load private keys into process memory**.
- All transaction signing is offloaded to a detached process (`remote_signer_server.py`) listening exclusively on an internal authenticated port (e.g., `:8443`).
- **Policy Enforcement Before Signing**:
  - Independent decoding: The signer independently parses the compiled transaction bytes using `describe_transaction()`.
  - Destination allowlist: Destinations must be whitelisted (e.g., System Program, SPL Token, Raydium pool).
  - Spend limit verification: Transactions exceeding the daily/hourly spending limits are hard-rejected.

