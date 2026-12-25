# SECURITY.md — Conway Solana Agent

## Current State

The project operates on Solana Devnet with a dedicated keypair. All real-key
signing requires human approval via the dashboard — with one explicit
carve-out: when `DEVNET_AUTONOMOUS_EXECUTION=true`, allowlisted transaction
types under the autonomous caps (see `AUTONOMOUS_EXECUTION_BATCH_*` /
`DEVNET_AUTONOMY_LIMITS_*`) are executed without a human click, and every such
execution is hash-chain audited with a `WARN` audit entry. Mainnet is
explicitly blocked at boot.

### Phase R2B — Colony Governance Threat Model

When `COLONY_GOVERNANCE_ENABLED=true` AND `DEVNET_AUTONOMOUS_EXECUTION=true`
(both required — double-gate, fail-closed):
- The parent *evaluates* whether to open a branch via `can_parent_afford_child`.
- A logical child row is created (cost: zero, no money moves — same-DB).
- Parent→child funding is **staged** as `FUND_CHILD → PENDING_APPROVAL`.
- **Money moves ONLY on human approval** via the dashboard. The staged tx is
  audited with `CHILD_FUNDING_STAGED (WARN)`.
- The colony **never** auto-prunes: child destruction is a human decision.
- Quarantine defense-in-depth: `AUTONOMOUS_QUARANTINE_USDC=0.10` leaves any
  autonomous tx above 0.10 USDC in PENDING_APPROVAL regardless of other flags.

Defense in depth:
- `OWNER_PROFIT_WITHDRAWAL` is **never** eligible for autonomous execution.
- `CREATOR_PAYOUT_WALLET` and `SECURITY_KEYPAIR_PATH` are resolved to absolute
  paths at startup (no CWD-relative path traversal).
- `load_dotenv()` reads **only** from `.secrets/.env`, never from CWD — a stray
  `.env` in another directory cannot inject credentials into the process.

## Non-Negotiable Rules

1. Never use the founder's main wallet.
2. Never place a real private key in source code.
3. Never expose private keys in the frontend, API, or logs.
4. Every transfer passes through a whitelist and spending limits.
5. Every transfer requires human approval, EXCEPT small devnet transactions (≤
   the autonomous caps) when `DEVNET_AUTONOMOUS_EXECUTION=true` — those are
   executed by the Phase 36 auto-executor and remain fully hash-chain audited.
   Creator payouts (`OWNER_PROFIT_WITHDRAWAL`) and child funding (`FUND_CHILD`)
   are ALWAYS human-approved (never autonomous).
6. Approval revalidates all guardrails before execution.
7. Kill Switch blocks all financial execution.
8. Financial logs feed into the audit hash-chain.
9. Secrets are loaded exclusively from `.secrets/.env` (gitignored, outside
   working-tree root). Rotate NVIDIA NIM keys every 90 days.

## Safe Financial Flow

```text
Task
  → planning
  → guardrail validation
  → staging PENDING_APPROVAL
  → explicit human confirmation
  → guardrail revalidation
  → mock/devnet execution
  → auditable log
```

## Dashboard Confirmations

- Approving a transaction requires double confirmation and typing `APPROVE`.
- Kill Switch requires double confirmation and typing `KILL`.
- Secure demo creates a pending transaction but does not auto-approve it.

## Critical Endpoints

Mutations require the `X-Operator-Token` header when `REQUIRE_OPERATOR_AUTH=true`.

- `POST /api/approve-tx`
- `POST /api/reject-tx`
- `POST /api/kill`
- `POST /api/reset`
- `POST /api/demo/run`

`/api/reset` and `/api/demo/run` also require `X-Reset-Token` equal to `DEV_RESET_TOKEN`.

Mainnet is blocked at boot. `ALLOW_ONCHAIN_BROADCAST=true` is refused for Mainnet; Devnet broadcast is allowed only when explicitly enabled.

## Audit

Verify integrity:

```text
GET /api/audit/verify
```

Expected response:

```json
{"ok": true}
```

## Before Real Devnet

Follow `SOLANA_DEVNET_PLAN.md`. Do not activate real signing without a complete checklist, passing tests, and explicit operator confirmation.
