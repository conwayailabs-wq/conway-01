# x402 Payment Protocol Security & USDC Settlement

## 1. What is the x402 Protocol?
The HTTP 402 ("Payment Required") protocol defines a standardized flow for machine-to-machine micropayments:
1. Client sends an unauthenticated request to a paid endpoint (`POST /api/x402/work`).
2. Server responds with HTTP `402 Payment Required`, including pricing requirements, accepted tokens (USDC on Solana), destination address, and settlement instructions.
3. Client broadcasts the transaction on-chain or submits a signed payment authorization.
4. Client re-requests the endpoint including cryptographic proof in the `PAYMENT-SIGNATURE` / `Authorization` header.
5. Server validates the payment on-chain, binds the proof to the order ID, and delivers the work.

## 2. Key Attack Vectors & Conway-01 Defenses

### A. Double-Spending & Replay Attacks
- **Risk**: An attacker reuses the same transaction signature across multiple work requests.
- **Defense**:
  - Every valid payment signature is recorded in the `transactions` table with a `UNIQUE` constraint on `signature`.
  - Transaction receipts are bound to the client's `order_key` via SHA-256 hash.
  - Re-submission of an existing signature is immediately rejected as `PAYMENT_ALREADY_CLAIMED`.

### B. Price & Amount Underpayment (Slippage Exploit)
- **Risk**: Attacker transfers $0.0001 USDC and claims a $10.00 analysis task.
- **Defense**:
  - The server inspects the inner transfer instruction of the parsed transaction, extracting the exact amount transferred to the agent's ATA.
  - If `actual_amount < required_tariff_cents`, the transaction is marked invalid and work generation is halted.

### C. Fake Mint / Malicious Token Substitution
- **Risk**: Attacker creates a counterfeit token named "USDC" and transfers it to the agent.
- **Defense**:
  - Mint validation is strict and immutable: only the official Solana USDC mint (`EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` on Mainnet, or verified Devnet mint) is accepted.
  - Any transfer involving any other SPL token address is rejected.

