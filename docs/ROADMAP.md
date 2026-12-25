# Conway Solana Agent — Strategic Roadmap

> Own Solana-first project inspired by the concept of autonomous agents with Conway Automaton-style lifecycle.  
> The third-party Ethereum project is a conceptual reference only; this codebase evolves as an independent implementation, native to Solana and secure by default.

---

## 1. Product Vision

Create an autonomous AI agent with its own identity, isolated wallet, computational budget, strict financial controls, and a human supervision dashboard.

The current version stays in **mock/devnet-sim** until critical flows are stable, tested, and documented.

### Value Proposition

- Lower operational cost using Solana-first architecture.
- Autonomous execution with its own budget and energy.
- No financial transactions without human approval in test mode.
- Local audit trail of tasks, decisions, and transactions.
- Safe evolution from mock to real Solana Devnet.

---

## 2. Product Principles

1. **Solana-first, not an Ethereum fork**  
   Do not copy code, structure, or names from any third-party ETH project. Use only as conceptual inspiration.

2. **Security before autonomy**  
   The agent can never move funds without passing through guardrails, whitelist, limits, and human approval.

3. **Mock before real Devnet**  
   Real Solana Devnet integration only happens after the mock is reliable.

4. **Private key never exposed**  
   No private keys in the frontend, logs, API, or README.

5. **Auditability from MVP**  
   Every financial decision produces logs and verifiable history.

---

## 3. Recommended Agent Team

### 3.1 Product / CEO Agent

Responsible for vision, roadmap, priorities, and done criteria.

**Missions:**
- Keep the product Solana-native
- Approve scope changes
- Block premature real financial integrations
- Validate final demos

### 3.2 Solana Architecture Agent

Responsible for future real Devnet architecture.

**Missions:**
- Plan real Solana test keypair
- Plan SPL Token / USDC mock
- Plan Associated Token Account
- Define transition from mock to real Devnet
- Document required permissions

### 3.3 Agent Runtime Engineer

Responsible for the autonomous engine.

**Missions:**
- Receive tasks
- Decompose into steps
- Calculate costs
- Update Conway energy
- Decide next step
- Pause when approval is pending

### 3.4 Financial Safety Agent

Responsible for guardrails.

**Missions:**
- Per-transaction limit
- Per-hour limit
- Daily limit
- Strict whitelist
- Kill switch
- Simulation mode
- Mandatory human approval

### 3.5 Wallet / Treasury Agent

Responsible for wallet, balances, and transactions.

**Missions:**
- Safe mock wallet
- Balance query
- Transfer staging
- Execute only after approval
- Future real Solana Devnet wallet

### 3.6 Dashboard Agent

Responsible for the human panel.

**Missions:**
- Show balance, energy, tasks, and logs
- Show approval queue
- Highlight `MOCK SOLANA` mode
- Offer pause / resume / kill switch
- Make financial approval explicit

### 3.7 Audit / Compliance Agent

Responsible for traceability.

**Missions:**
- Audit logs
- Per-decision evidence
- Exportable hash-chain
- Receipt for every financial event

---

## 4. Phased Delivery Strategy

### Phase 1 — Mock Agent (current)
- [x] Agent runtime
- [x] Computational budget
- [x] Task lifecycle
- [x] Ledger mock (SQLite)
- [x] Transaction lifecycle (pending → approve/reject)
- [x] Human approval queue
- [x] Whitelist + limits + kill switch
- [x] Operator auth
- [x] Audit hash-chain
- [x] Local dashboard
- [x] REST API

### Phase 2 — Agent Economic Autonomy (Sprint A)
- [x] x402 payment rail (agent-to-agent micropayments)
- [x] Agent Card (ERC-8004-style identity)
- [x] Credit tier system
- [x] Trade ledger
- [x] Profit lockbox
- [x] Meme skills
- [x] Loop detector
- [x] Tiered funding request ladder

### Phase 3 — Solana Devnet Readiness
- [x] RPC probe read-only
- [x] Readiness checklist `/api/devnet/readiness`
- [x] Disposable keypair script `scripts/generate_devnet_keypair.py`
- [x] Mainnet blocked by default (`chain/broadcast.py`, `security/network.py`)
- [x] Audit trail for all Devnet Prep flows (`log_audit` em `/api/devnet/readiness` e `/api/rpc/health`)

### Phase 4 — Real Devnet Operations
- [x] Real keypair (`scripts/generate_devnet_keypair.py` + `security/kms.py`)
- [x] Read-only balance via JSON-RPC (`finance/observer.py`)
- [x] SPL Token account probe (`finance/observer.py` - getTokenAccountsByOwner)
- [x] Transaction staging (`wallet.py` - stage_usdc_transfer, stage_sol_transfer)
- [x] Approval + broadcast (`main.py` - approve_transaction, reject_transaction)
- [x] Full audit trail (`log_audit` em todos os fluxos: staging, aprovação, rejeição, execução)

### Phase 5 — Production Hardening
- [x] Multiple agents
- [x] Multiple wallets (`security/wallet_registry.py` + `/api/wallets`, keyless/public-only)
- [x] Auth (`security/auth.py` + `security/roles.py` RBAC: admin > operator > viewer via `VIEWER_TOKEN`)
- [x] Multi-user dashboard (role-aware endpoints via `require_role`)
- [x] Audit export (/api/audit/export + /api/audit/verify hash-chain)
- [x] Deployment (Dockerfile + docker-compose.yml + .dockerignore)

### Phase 38 — Economic Autonomy: Gas Refill (USDC → SOL)
- [x] `economic_core/gas_refill.py` — decision ladder fail-closed (flag OFF por padrão)
- [x] `economy.apply_gas_refill` — conversão contábil com invariantes + audit trail
- [x] Trigger: SOL on-chain real < `GAS_MIN_RESERVE_SOL` (previne "agent dies rich")
- [x] Sizing até `GAS_REFILL_TARGET_SOL`, capped por `GAS_REFILL_MAX_COST_USDC` e fundos operacionais
- [x] Cooldown `GAS_REFILL_COOLDOWN_SECONDS` via `autonomy_kv`
- [x] Real money: recusa swap (`real_swap_not_wired`) a menos que `GAS_REFILL_ALLOW_REAL_SWAP=true` (Jupiter ainda não integrado — fail-closed)
- [x] Wiring no `autonomy_loop` (antes do income, loop nunca quebra)
- [x] 15 testes herméticos (`tests/test_gas_refill.py`)

### Phase 39 — Economic Autonomy: Autonomous Creator Remittance
- [x] `config.PROFIT_REMIT_AUTONOMOUS` (fail-closed, padrão OFF) — trava 1
- [x] `guardrails.classify_autonomous_tx` admite `OWNER_PROFIT_WITHDRAWAL` se flag ON + mainnet gate passado
- [x] `auto_executor` allowlist + per-remittance cap (`PROFIT_REMIT_AUTONOMY_CAP_USD`) — trava 2
- [x] `profit_remit` docstring atualizado: fail-closed default, opt-in via flags + multisig/mainnet gate
- [x] 16 testes (`tests/test_autonomy_guardrails.py` + `tests/test_phase39_autonomous_remit.py`)
---

## 5. Mock MVP Done Criteria

The mock MVP is only considered done when:

- [x] `pytest` passes with no failures
- [x] Dashboard opens on documented port
- [x] Agent creates tasks with steps
- [x] Transfer creates `PENDING_APPROVAL`
- [x] Requested amount equals executed amount
- [x] Human approval executes the transaction
- [x] Rejection blocks the transaction
- [x] Whitelist blocks unauthorized recipients
- [x] Per-hour / daily / per-transaction limits work
- [x] Pause blocks execution
- [x] Kill switch blocks execution
- [x] Private key does not appear in API, logs, or frontend
- [x] README explains installation, tests, and startup

---

## 6. Recommended Next Sprint

### Current Sprint: `Earn + Adapt v0.12 (Sprint A)`

Delivered:
- **x402 API + Agent Card** (ERC-8004-style): client POSTs -> HTTP 402 (price + payTo devnet) -> pays USDC -> resubmits with `X-Payment: <sig>` -> on-chain fail-closed verification -> work order `PAID_PENDING` -> delivery -> invoice -> listener reconciles -> revenue.
- **Tiered funding ladder** (`economic_core/funding.py`): `LOW_COMPUTE` -> polite, `CRITICAL` -> urgent, `DEAD` -> desperate, with per-tier cooldown (24h / 6h / 2h) and optional webhook.
- **Loop detector** (`agent_core/loop_detector.py`): blocks the 3rd identical consecutive attempt (action+args) in the ACT phase — forces strategy change.
- **Safe learned skills** (`agent_core/skills/earn_skills.py`): JSON recipes that compose only already-registered skills (no arbitrary code).
- **Production survival proof**: agent operated with `BUDGET_EXHAUSTED` via free Ollama (US$ 0.00).
- Regression: 975 passed / 8 skipped / 0 failed; pylint clean.

### Previous Sprint: `SaaS Packaging v0.11`

Delivered:
- `MONETIZATION.md` with ICP, pricing, and billable MVP
- API `/api/product/plans` and `/api/product/positioning`
- Dashboard with plans and prohibited paths
- Explicit policy: no Mainnet, no promised ROI

### Sprint: `Devnet Prep v0.10`

Delivered (no broadcast):
- Read-only Devnet RPC probe
- Readiness checklist `/api/devnet/readiness`
- Disposable keypair script
- Dashboard with Devnet Prep phase status
- Mainnet and broadcast remain blocked

### Sprint: `Operator Lock v0.9`

Delivered:
- Mainnet blocked at boot
- On-chain broadcast refused
- OPERATOR_TOKEN on all mutations
- DEV_RESET_TOKEN required on reset
- Atomic approve (no double-debit)
- Locked amount (`locked_amount`) against SQLite tamper

### Previous Sprint: `Audit UX v0.8`

Delivered in mock (no real Devnet):
- Hash-chain export (`GET /api/audit/export`)
- Visible whitelist on dashboard
- Rejection with typed confirmation `REJECT`
- CORS without `*` + credentials
- Task buttons blocked when agent is paused/killed

### After that

Phase 3 (real Solana Devnet) only with the `SOLANA_DEVNET_PLAN.md` checklist and explicit operator confirmation.

---

## 7. Safety Rule for Future Real Devnet

Before any real financial integration, the system must display and document:

```text
You are leaving mock mode.
This action may sign transactions on Solana Devnet.
No real/mainnet value will be used.
Human approval will remain mandatory.
```

No real primary wallet private key should be used. Only a dedicated test wallet.
