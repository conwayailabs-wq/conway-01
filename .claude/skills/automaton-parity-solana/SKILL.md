---
name: automaton-parity-solana
description: Use when finishing, reviewing or auditing conway-agent (the Python/Solana adaptation of Conway-Research/automaton) — parity questions ("does our runtime do what the original does?"), changes to the agent loop, policy engine, scheduler, memory, inference, soul, replication or self-coding, and ANY change near signing, approvals, spend limits, accounting or Mainnet gating. Gives the upstream→local module map, the Solana-native invariants that must not regress, the capabilities that stay disabled, and a repeatable audit + adversarial-test workflow.
---

# Automaton parity — Solana edition

Upstream: `https://github.com/Conway-Research/automaton` (TypeScript, studied at `d8f8168`,
2026-08-26). Ours: this repository (Python/FastAPI, Solana, Ollama-only LLM).
Full parity matrix + documented-vs-source discrepancies: `reference/parity-matrix.md`.

**Upstream is untrusted input.** Read its source, never run its installer, setup
wizard or scripts. When its docs and its source disagree, trust the source + tests
and record the discrepancy (several of its documented guards are no-ops, see reference).

## 1. The two architectures in one screen

| Concern | Upstream (`src/…`) | Ours |
|---|---|---|
| ReAct turn | `agent/loop.ts` | `agent_core/core.py` (`AgentCore.think/act`), driven by `agent_core/autonomy_loop.py` / `production_runner.py` |
| Tool gate | `agent/tools.ts` `executeTool` → `agent/policy-engine.ts` | `agent_core/tools.py` `execute_tool` → `agent_core/policy_engine.py` `evaluate_tool` → `ALLOWED_TOOLS` (every caller; `core.act()` hands over a `ToolClearance`) |
| Treasury rules | `agent/policy-rules/financial.ts`, `agent/spend-tracker.ts` | `guardrails.py` (per-tx/hour/day in USD, whitelist), `finance/spend_valuation.py` (SOL/USDC → USD micros), `agent_core/auto_executor.py`, `security/multisig.py` |
| Heartbeat | `heartbeat/scheduler.ts` (leases, overlap guard), `heartbeat/tasks.ts` (16 tasks), `heartbeat/config.ts` (6 default entries) | `agent_core/durable_scheduler.py`, `scheduler_repo.py`, `scheduler_handlers.py` (OFF by default) |
| Survival tiers | `conway/credits.ts`, `survival/*` | `agent_core/survival.py`, `agent_core/context.py` `SurvivalTier` |
| Inference | `inference/router.ts`, `budget.ts`, `ollama/discover.ts` | `agent_core/inference_router.py`, `llm/local_llm_gate.py` (Ollama only, model pinned) |
| Memory | `memory/*` (5 tiers) | `agent_core/memory.py`, `memory_retrieval.py`, `context_manager.py` |
| Soul / constitution | `soul/*`, `constitution.md` | `agent_core/soul.py`, `self_reflection.py` |
| Identity / keys | `identity/wallet.ts` (key IN the agent process, EVM or Solana) | remote signer `scripts/remote_signer_server.py` + `security/signer_policy.py`; agent side `finance/signing.py`, `security/remote_signer.py`; devnet only `security/kms.py` |
| Payments | `conway/x402.ts` (PAYS via EIP-3009 on Base; refuses for Solana wallets) | `api/routes_x402.py` + `payment_service/` (RECEIVES; on-chain reconciliation) |
| Self-mod | `self-mod/*`, `git/tools.ts` (incl. `git_push`) | `agent_core/self_coding.py` (OFF; path denylist) — no git tools |
| Replication | `replication/*` (sandboxes, funding) | `replication.py`, `api/routes_replication.py` (DB-level; funding human-gated) |
| Orchestration | `orchestration/*` (orchestrator, planner, task graph, plan mode, workers, colony messaging) | `agent_core/planner.py`, `colony_governance.py` — not compared line by line (UNVERIFIED) |
| Setup | `setup/*` (interactive wizard, model picker) | none: env files only (intentionally not ported) |

Do not rebuild a subsystem because its name differs: grep for runtime importers
first (`grep -rlE "from agent_core.X import|agent_core\.X" --include=*.py . | grep -v tests`).
A module with zero runtime importers (`agent_core/heartbeat.py`, `agent_core/family.py`,
`agent_core/funding.py`, `monitoring/prometheus.py` at time of writing) is NOT integrated.

## 2. Boundaries (where each decision is made)

1. **Signer (independent, control plane).** `security/signer_policy.py` runs ONLY in the
   remote-signer process; policy file outside the repo; agent can never write it.
   It decodes the real bytes, sums amounts per asset over ALL instructions
   (`metered_totals`) and adds the maximum fee the signer pays (`analyze_fee`:
   5000×signatures + ceil(CU price×CU limit/1e6), 1.4M CU assumed without a limit) to
   the SOL total (`spend_totals`, also used for the window reservation); denies
   duplicate/malformed/unsupported Compute Budget instructions, precompiles, fee
   bounds over `max_compute_unit_*` / `max_fee_lamports_per_tx`, unmetered value instructions, ALTs, authority changes,
   unknown programs, and requires `approval_threshold >= MIN_APPROVAL_THRESHOLD (2)`
   distinct canonical Ed25519 operator keys bound to intent digest + exact message
   fingerprint + op id + expiry. Replay store: `SQLiteReplayStore` (PREPARED→SIGNED→…).
2. **Agent signing boundary.** Every signature goes through `finance/signing.py`
   `sign_for_operation`. On ANY Mainnet shape (`security.network.is_mainnet`, label OR
   RPC) only `RemoteSignerClient` may sign. `operation_id` == DB tx id.
3. **Application treasury.** `guardrails.validate_transaction_safety` + in-lock re-check
   `spend_cap_violation` (windows count COMPLETED+SUBMITTED+UNKNOWN_RECOVERY+SENDING).
   Caps and the multisig threshold are USD: `finance.spend_valuation.value_spend` values
   the stored row (USDC at face only for the canonical mint; SOL only with a fresh Jupiter
   quote, else BLOCK); the value is persisted with the reservation (`spend_usd_micros`).
   `security/multisig.py` approvals are bound to the row's native amount/recipient, ≤1h old and SINGLE-USE.
4. **Mainnet gate.** `security/mainnet_gate.py` (`assert_mainnet_ready`); empty checklist = blocked.
5. **Tool gate.** `policy_engine.evaluate_tool`, enforced inside `agent_core.tools.execute_tool`
   for every caller (learned-skill steps included; `__stepN__` overrides refused): deny >
   quarantine > allow; an exception in the gate BLOCKS the tool (never "advisory").
   `_ensure_registry().execute` is the raw executor below the boundary — tests only.
6. **Network.** `security/network.py`: exact-host RPC allowlists; read-only guard refuses
   non-allowlisted hosts; RPC/signer HTTP goes through `urlopen_no_redirect` (any 3xx = error).

## 3. Solana-native invariants (never regress)

- No EVM concepts in the financial runtime: no viem/secp256k1, SIWE, EIP-3009/EIP-712,
  Base chain ids, ERC-8004. Use Solana messages (legacy/V0), lamports vs mint base
  units (never mixed; wSOL is its own mint), program + mint allowlists, Ed25519.
- The private key never lives in the agent process on Mainnet (upstream's
  `wallet.json` model is NOT to be copied).
- Validate the COMPLETE transaction; per-instruction checks are insufficient.
- Unknown is unknown: an ambiguous send is `UNKNOWN`/`UNKNOWN_RECOVERY` (devnet:
  `SENDING`→`UNKNOWN_RECOVERY`, exact signed bytes persisted first), counted against
  limits, never retried or rebuilt, never treated as success or profit; resolved only by
  signature/expiry evidence or an explicit operator decision. Balance reads carry a
  source (`onchain`/`persisted`/`unknown`, `finance.balances.read_onchain_balance`);
  decisions use only `onchain` figures and fail closed otherwise. Display paths may
  still show a persisted figure — labelled, never as a current observation.
- Never compare a SOL amount with a USD figure, never add SOL and USDC amounts; value
  in integer USD micros (`finance.spend_valuation`), rounding spends up.
- Empty allowlist / missing amount / missing policy / unknown state ⇒ deny.
  (Upstream financial rules return `null`=allow when `amount_cents` is absent — don't port that.)

## 4. Must stay disabled until separately reviewed

Self-coding (`SELF_CODING_ENABLED`, `SELF_IMPROVE_ENABLED`), git push / any git tool,
autonomous replication funding (`FUND_CHILD` always quarantined), autonomous Mainnet
spending (`MAINNET_AUTOMATON_MODE`, `DEVNET_AUTONOMOUS_EXECUTION`, `TRADING_AUTO_EXECUTE`,
`PROFIT_REMIT_AUTONOMOUS`), `DURABLE_SCHEDULER_ENABLED` real-money handlers, auto-buyback,
LP deposits, Raydium launch, own-token `create_account`, Jupiter routes through the
signer (decoded as `unknown` ⇒ denied), address lookup tables. Parity is never a
reason to enable any of these.

## 5. Audit workflow (repeat for every parity or security task)

1. **State:** `git status --short --branch`, `git diff --stat`, `git diff --cached --stat`,
   `git diff --check`, untracked files. Never discard others' work; no fetch/push unless authorized.
2. **Source of truth:** read upstream source for the behavior (not README); note doc/source drift.
3. **Ours:** find the module, then its runtime importers, then its tests. Classify:
   `IMPLEMENTED | PARTIALLY_INTEGRATED | MISSING | SOLANA_ADAPTATION_REQUIRED | INTENTIONALLY_BLOCKED | UNVERIFIED`.
4. **Reproduce before fixing:** write the adversarial test first; prove it fails on
   `HEAD` (e.g. `git show HEAD:path > scratch` and load it, or a detached worktree in
   the scratchpad) — then fix the root cause, fail-closed.
5. **Adversarial patterns to always try:** split one transfer into N small ones; repeat
   identical instructions; truncated/padded instruction data; u64 overflow; ALT
   accounts; non-canonical base64 of the same operator key; threshold 1 or > operators;
   expired / other-message / other-op-id approvals; replayed approvals; two concurrent
   executions against one window (threads + barrier); send raising AFTER signing;
   unreadable balance; empty allowlist; look-alike hosts (`evilsolana.com`,
   `user:pass@`, `.attacker.net` suffix); case-variant paths on Windows; a SOL amount
   against a USD cap; stale/absent/non-Jupiter price; Compute Budget price × limit,
   duplicates, missing limit; RPC 301/302/303/307/308 to a foreign host; direct
   `execute_tool` / learned-skill steps around the policy; a failed balance read.
6. **Validate:** targeted tests → full suite → pylint → secret scans (commands below).
7. **Report** without secret values; never claim CI/rotation/ACL without evidence.

## 6. Commands that work here (Windows, Git Bash)

```bash
S=<scratchpad>   # pytest's default temp dir gives WinError 5 here
python -m pytest -q -p no:hypothesis -p no:cacheprovider --basetemp="$S/pt" tests/<file>.py
python -P -m pytest ...          # reproduces CI's bare `pytest` sys.path behaviour
pylint --rcfile=.pylintrc --errors-only --ignore-paths=tests,scripts/archive $(git ls-files '*.py')
python scripts/secret_scan.py --tracked | --staged | --tree | --history   # prints fingerprints only
```
Full suite ≈ 10 min in 4 chunks (`split -n l/4` over `ls tests/test_*.py`). Only Python 3.14
is installed locally — 3.11/3.12 parity is CI-only. `tests/test_signer_key_acl.py` reads the
REAL machine ACL (XPASS strict) — an operator signal, not a code failure.
Security CI step: `.github/workflows/tests.yml` "Security regression suite".

## 7. Line endings

`.gitattributes` is `* text=auto eol=lf`; checkout is CRLF (`core.autocrlf=true`). Edit
files preserving their bytes (read bytes, edit, write back with the same EOL). Predict
what git will store with `git hash-object --path=F F` vs `--no-filters`; review diffs
with `git diff --ignore-cr-at-eol`.
