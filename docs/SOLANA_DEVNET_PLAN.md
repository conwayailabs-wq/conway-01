# Real Solana Devnet Transition Plan

> This document is technical preparation. The current version remains in `mock-devnet-sim` and does not execute real transactions.

## Objective

Evolve the Conway Solana Agent from a mock wallet to a real Solana Devnet wallet, maintaining mandatory human approval and all financial guardrails.

## Security rules before enabling real Devnet

1. Never use the operator's main wallet.
2. Create a Devnet-only keypair.
3. Keep `REQUIRE_HUMAN_APPROVAL=true`.
4. Maintain a strict whitelist.
5. Block mainnet by default.
6. Display a clear visual warning when leaving mock mode.
7. Document every permission before signing any transaction.

## Probable libraries

```text
solders
solana-py
spl-token / compatible SPL Token instructions
```

## Technical steps

### 1. Devnet-only keypair

- Generate a Solana test keypair.
- Store the secret only in `.env`.
- Never expose the secret in frontend, API, or logs.

### 2. Devnet RPC

- Use `https://api.devnet.solana.com`.
- Create a specific healthcheck for the RPC.

### 3. Devnet SOL for fees

- Implement Devnet airdrop only in development environment.
- Log airdrops in the audit trail.

### 4. SPL Token / mock USDC

- Define a test token mint.
- Create Associated Token Account when needed.
- Read SPL balance for real.

### 5. Real Devnet transfer

Mandatory flow:

```text
transfer intent
→ guardrail validation
→ staging PENDING_APPROVAL
→ human approval
→ guardrail revalidation
→ local signing
→ Devnet send
→ confirmation
→ hash-chain log
```

### 6. Mandatory tests before activation

- real SOL balance;
- real SPL balance;
- invalid address blocked;
- non-whitelisted recipient blocked;
- per-transaction limit;
- per-hour limit;
- daily limit;
- mandatory human approval;
- kill switch;
- hash-chain integrity after transaction.

## Go/No-Go Criteria

Do not advance to real Devnet if any item below fails:

- full `pytest` passes;
- `/api/audit/verify` returns `ok=true`;
- dashboard shows correct mode;
- no key appears in logs/API;
- transaction signs only after human approval.
