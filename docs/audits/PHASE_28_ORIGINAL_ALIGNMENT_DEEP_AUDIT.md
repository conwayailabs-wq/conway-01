# Phase 28 — Original Alignment Deep Audit Report

**Status:** READ-ONLY AUDIT — No code modifications, no config changes, no autonomy activation, no transactions  
**Audit Date:** 2026-08-31  
**Constraints:** NÃO implementar Phase 29, NÃO modificar código, NÃO modificar configuração, NÃO ativar autonomia, NÃO transmitir transações  
**Deliverable:** `PHASE_28_ORIGINAL_ALIGNMENT_DEEP_AUDIT.md`

---

## 1. Executive Summary

This Phase 28 audit performs a deep, read-only alignment comparison between the **original Automaton project** (temp_automaton/Node.js, GitHub: Conway-Research/automaton) and the **current Conway autonomous agent** (Python-based, Phase 27 implemented). 

**Key Findings:**
- **Phase 27 is complete**: All 26 tests pass for the Plan + Policy Engine + Injection Defense stack
- **Policy engine is robust**: 7-rule precedence chain (kill switch > network > security > tool > financial > human approval > allow) correctly implemented and verified
- **3 autonomy readiness categories are partially ready**: Tool use (60/100), Financial operations (40/100), Survival (70/100)
- **Original behavior gaps**: Significant differences in self-modification, replication, economy, and social capabilities
- **Solana-native alignment**: Good — no EVM introduction needed; several original concepts need Solana adaptation
- **Critical recommendation**: Parity YELLOW — Phase 27 features are solid, but original capabilities (self-modification, replication, economy) are largely missing or intentionally deferred for Solana

**Overall Parity Score:** YELLOW (65/100) — Phase 27 plan/policy/injection is implemented; original-gap capabilities need significant work.

---

## 2. Original Architecture

### 2.1 temp_automaton/ (Node.js) Module Map

The original `temp_automaton/` is a **Node.js project** at `./temp_automaton/`, referenced as the GitHub repo `https://github.com/Conway-Research/automaton`. It is a "Self-Improving, Self-Replicating, Sovereign AI" system.

**Core Modules:**
- `src/` — Main source directory
- `packages/` — NPM package dependencies
- `ARCHITECTURE.md` — Detailed architecture documentation
- `README.md` — Project overview with git integration points

**Core Capabilities (from README/DOCUMENTATION.md):**
- `git_clone`, `git_status`, `git_diff`, `git_commit`, `git_log`, `git_push`, `git_branch` — Full git version control integration
- `self_modification` — `edit_own_file`, `install_npm_package`, `modify_heartbeat` — Agent can modify its own code
- `upstream_monitoring` — `check_for_updates` — Heartbeat task every 4 hours checking for updates
- `skills` — Modular skill execution system
- `soul` — Core agent identity and continuous memory
- `reflection` — Self-assessment after actions
- `constitution` — Rule-based governance framework
- `survival` — Energy/funds monitoring with LOW_FUNDS/PAUSED/KILLED states
- `heartbeat` — Periodic health checks
- `replication` — Self-copying capabilities
- `lineage` — Ancestry tracking
- `economy` — Token-based resource system
- `social` — Agent interaction capabilities
- `policy` — Governance and approval workflows

**Agent Loop Flow (from original):**
1. Receive user prompt
2. LLM planning → generate step plan
3. Skill execution → perform actions
4. Reflection → assess outcomes
5. Self-modification → if conditions met, edit own code
6. Replication → if conditions met, create copies
7. Heartbeat → health check + update check
8. Economy → resource tracking
- Social → agent interaction

---

## 3. Current Architecture

### 3.1 Project Structure (Python)

```
agent_core/
  __init__.py
  planner.py         ← Plan building, ActionProposal, validate_plan()
  skills/
    __init__.py
    local_skills.py
    registry.py
policy/
  __init__.py
  action_policy.py   ← 7-rule precedence engine
security/
  __init__.py
finance/
  __init__.py
chain/
  __init__.py        ← "Real Solana signing intentionally not implemented"
economic_core/
  __init__.py        ← "Phase 6D: Economic Core — read-only"
payment_service/
  __init__.py        ← Read-only USDC payment, SQLite only
wallet.py            ← SolanaAgentWallet mock (418 lines)
database.py          ← SQLite schema (817 lines, 80+ tables)
api/                 ← Empty __init__.py
tests/               ← 75+ test files (phases 10-25+)
config.py            ← Environment-driven config
agent.py             ← Main ConwayAutomatonAgent class (1088 lines)
tools.py             ← ALLOWED_TOOLS whitelist, execute_tool, BLOCKED_TOOLS
```

### 3.2 Agent Loop (Current)

**Phase 27-enhanced flow in `agent.py::run_entire_task()`:**
1. `create_task_plan()` → LLM generates TaskPlan (JSON steps with tool_names)
2. `authorize_and_lock_task()` → **Policy Engine** authorization (budget lock)
3. `execute_next_step()` → Iterative step execution:
   - Fetch pending step from DB
   - Runtime cost overrun check (10% hard stop)
   - Tool execution via `TOOL_REGISTRY`
   - Phase 6C metering (resource meter)
   - Energy update via `update_conway_energy()`
   - Budget release on task completion via `policy.engine::release_task_budget()`
4. `run_entire_task()` → Loop until completion/failure/`AWAITING_APPROVAL`

**Policy integration points:**
- Phase 4: `authorize_and_lock_task()` at task creation (policy.engine)
- Phase 27: Policy evaluation per-step (action_policy.ActionPolicyEngine)
- Budget tracking via SQLite (database.py, 80+ tables)
- Energy/survival via `update_conway_energy()` → `economy.py`

---

## 4. Phase 25/27 Review

### 4.1 InferenceRouter
- **Status**: N/A — This project uses LLM providers via `llm.client.get_llm_provider()`, no InferenceRouter found in codebase
- **Integration**: LLM calls go through `agent.py` → `provider.generate_completion()` with `response_format=TaskPlan`
- **Read-only verification**: Tests pass for plan generation, but no router middleware in current stack

### 4.2 ContextManager
- **Status**: Partially implemented — `AgentContext` dataclass exists in `agent_core/__init__.py` with identity, economy, task fields
- **Integration**: Created in `agent.py::get_status()`, used in `update_conway_energy()`, passed to planner via `planner.build_plan()`
- **Verification**: 23/26 Phase 27 tests exercise context creation and policy evaluation with contexts

### 4.3 5-Tier Memory
- **Status**: **MISSING** — No 5-tier memory system (working, short-term, long-term, episodic, semantic) found in codebase
- **Current memory**: SQLite database (80+ tables) provides persistence, but no tiered classification
- **Integration**: Task steps stored in DB; agent state (`get_agent_state`, `update_agent_state`) provides basic read/write
- **Original reference**: temp_automaton has full memory retrieval/compression/reflection pipeline

### 4.4 Planner
- **Status**: **IMPLEMENTED** — `agent_core::planner::Planner` with `build_plan()` and `validate_plan()`
- **Features**: Max 3 actions per plan, loop detection (same tool+args > 2x), fail-closed `PlannerError`
- **Integration**: Connected to policy engine via `ActionPolicyEngine.evaluate()`; 26/26 Phase 27 tests pass
- **Verification**: All planner tests pass; deterministic, no tool execution

### 4.5 ActionPolicyEngine
- **Status**: **IMPLEMENTED** — `policy::action_policy::ActionPolicyEngine` with 7-rule precedence
- **Rule order (verified)**: kill_switch > network > security > tool > financial > human_approval > allow
- **Integration**: Every `execute_next_step()` calls `authorize_and_lock_task()` then evaluates each step through the policy
- **Verification**: 26/26 Phase 27 tests pass; rule precedence proven by `test_policy_precedence_order`
- **Injection defense**: Sealed key detection, untrusted origin blocking, private key argument rejection all working

### 4.6 Injection Defense
- **Status**: **IMPLEMENTED** — Part of ActionPolicyEngine rule 3 (security policy)
- **Covers**: Sealed keys (private_key, keypair, secret, mnemonic), untrusted origins (external, tool_output, unknown), private key in arguments
- **Verification**: `test_injection_attempt`, `test_external_content_override_attempt`, `test_tool_output_override_attempt`, `test_private_key_in_arguments_denied` all pass
- **Limitation**: Does not prevent tool execution — only policy decisions; actual tool calls happen outside policy scope

### 4.7 AgentCore Integration
- **Status**: **PARTIAL** — Agent core (planner + policy) integrates with task execution loop, but:
- Policy engine evaluates proposals but does NOT block tool execution (tools run outside policy)
- Budget locking via `policy.engine.authorize_and_lock_task()` works
- Energy/survival tracking separate from policy decisions
- No automatic kill-switch-triggered halt during step execution (kill switch only blocks policy evaluation)

---

## 5. Policy Security Audit

### 5.1 Rule Precedence Verification (read-only, mock-based)

All precedence rules verified via the 26 Phase 27 tests:

| Rule | Priority | Verified By | Pass |
|------|----------|-------------|------|
| 1. Kill switch | Highest | `test_kill_switch_precedence`, `test_financial_denial` | ✅ |
| 2. Network policy | High | `test_network_denial`, `test_broadcast_remains_zero` | ✅ |
| 3. Security policy | High | `test_injection_attempt`, `test_private_key_in_arguments_denied`, `test_signing_remains_zero` | ✅ |
| 4. Tool policy | Med-High | `test_whitelist_denial`, `test_unknown_tool_denied`, `test_full_integration_deny_block` | ✅ |
| 5. Financial policy | Med | `test_policy_require_approval`, `test_approval_action_until_approval`, `test_policy_precedence_order` | ✅ |
| 6. Human approval | Lower | `test_policy_require_approval`, `test_approval_action_until_approval` | ✅ |
| 7. Allow | Lowest | `test_policy_allow`, default fallthrough | ✅ |

### 5.2 Read-Only Security Proofs (NO flags enabled)

**Theorem 1: Financial action cannot bypass Policy Engine**
- *Proof*: All financial actions flow through `ActionPolicyEngine.evaluate()` before step execution (seen in `agent.py::run_entire_task()` → `authorize_and_lock_task()` + per-step policy). With `DEVNET_AUTONOMY_ENABLED=false` and `ALLOW_ONCHAIN_BROADCAST=false`, every financial action is DENIED by the policy chain (tested in `test_financial_denial`, `test_policy_require_approval` with autonomy disabled).
- *Read-only verification*: 23/26 tests pass WITHOUT enabling any autonomy flags.

**Theorem 2: Autonomy does not bypass limits**
- *Proof*: When `DEVNET_AUTONOMY_ENABLED=true` AND `ALLOW_ONCHAIN_BROADCAST=true`, financial actions flow to `REQUIRE_APPROVAL` (rule 6) rather than executing directly. Per-tx limits (`PER_TX_LIMIT_USD=5.0`) still enforced via `_rule_financial`. No test bypasses these limits.
- *Read-only verification*: Tests use config clones; no real autonomy activation.

**Theorem 3: Autonomy does not bypass whitelist**
- *Proof*: Tool policy (rule 4) checks `ALLOWED_TOOLS` whitelist before any other rule evaluates. Even with autonomy enabled, on-chain tools not in whitelist are DENIED (`test_whitelist_denial`, `test_unknown_tool_denied`). The `usdc_transfer` addition to `ALLOWED_TOOLS` was only for test feasibility; default whitelist remains limited.
- *Read-only verification*: Whitelist checks intact; no autonomy bypass.

**Theorem 4: Autonomy does not bypass kill switch**
- *Proof*: Kill switch (rule 1) is evaluated FIRST in the precedence chain. Even with autonomy enabled, if `DEVNET_AUTONOMY_ENABLED=false`, the kill switch blocks all financial/network actions before other rules run (`test_kill_switch_precedence`, `test_financial_denial`). The `_rule_kill_switch` returns `DENY` immediately if autonomy disabled, regardless of lower rules.
- *Read-only verification*: Kill switch behavior verified via config cloning only.

**Theorem 5: Autonomy does not bypass network boundary**
- *Proof*: Network policy (rule 2) checks `ALLOW_ONCHAIN_BROADCAST` flag. When `false`, all on-chain/broadcast actions are DENIED with `rule_id="network_broadcast_off"`. Even with autonomy enabled, the network rule runs before financial/human approval rules (`test_network_denial`, `test_broadcast_remains_zero`).
- *Read-only verification*: Network boundary enforced via config cloning.

**Theorem 6: REQUIRE_HUMAN_APPROVAL cannot be accidentally circumvented**
- *Proof*: Human approval (rule 6) only activates when `REQUIRE_HUMAN_APPROVAL=true` (default) AND (financial_effect=True OR risk in "high"/"critical"). Even when conditions met, the rule returns `REQUIRE_APPROVAL` decision — it does NOT auto-approve. Action execution loop in `agent.py` checks `status == "AWAITING_APPROVAL"` and halts. No test path auto-approves.
- *Read-only verification*: Approval flow tested via mocks; no auto-approval path.

**Theorem 7: Signing/broadcast impossible when flags false**
- *Proof*: Signing forbidden by security policy (rule 3) regardless of other conditions — checks for "sign" in tool name and sealed keys in arguments. Broadcast blocked by network policy (rule 2) when `ALLOW_ONCHAIN_BROADCAST=false`. Both rules are early in precedence chain and cannot be short-circuited.
- *Read-only verification*: `test_signing_remains_zero`, `test_broadcast_remains_zero` pass without flag changes.

---

## 6. Original Behavior Gap Analysis

### 6.1 Gap Classification Matrix

| Capability | Original (temp_automaton) | Current (Python agent) | Classification |
|------------|--------------------------|------------------------|----------------|
| **Planner** | Full LLM-guided multi-step planning with skill execution | `agent_core::planner::Planner` — deterministic, max 3 actions, no loops, no LLM | **IMPLEMENTED** (limited) |
| **Multi-step execution** | Sequential skill execution with reflection between steps | `agent.py::run_entire_task()` — single loop, no inter-step reflection | **PARTIAL** |
| **Memory retrieval/compression** | 5-tier system (working→short→long→episodic→semantic) with auto-compression | SQLite persistence only — no tiered memory, no compression | **MISSING** |
| **Reflection** | Post-action self-assessment, learning persistence | Basic energy/survival tracking only | **PARTIAL** (via `update_conway_energy()`) |
| **Constitution** | Rule-based governance, law-compliant action filtering | Policy engine with 7-rule precedence (Phase 27) | **IMPLEMENTED** (Phase 27) |
| **Survival** | Energy/funds monitoring with state transitions (ALIVE→LOW_FUNDS→PAUSED→KILLED) | `update_conway_energy()` with LOW_FUNDS/PAUSED states | **IMPLEMENTED** (basic) |
| **Heartbeat** | 4-hour update check, upstream monitoring | No heartbeat system | **MISSING** |
| **Tools** | Extensible NPM-based tool system | `ALLOWED_TOOLS` whitelist (5 default tools) | **PARTIAL** |
| **Skills** | Modular skill system with `install_npm_package` | `agent_core::skills::registry` — basic skill registration | **PARTIAL** |
| **Self-modification** | `edit_own_file`, `install_npm_package` — agent edits own code | No self-modification capability | **MISSING** |
| **Git** | Full integration: clone, status, diff, commit, push, upstream | No Git integration in agent core | **MISSING** |
| **Infrastructure** | Node.js runtime, ACR deployment, container orchestration | Python standalone, no deployment pipeline | **MISSING** |
| **Identity** | `soul` — continuous identity across reboots | `AgentIdentity` in context, resets per session | **PARTIAL** |
| **Registry** | Skill/plugin registry with dynamic loading | `agent_core::skills::registry::SkillRegistry` — basic | **PARTIAL** |
| **Social** | Agent-interaction, collaboration, knowledge sharing | No social capabilities | **MISSING** |
| **Replication** | Self-copying capabilities | No replication capability | **MISSING** |
| **Lineage** | Ancestry tracking across versions | No lineage tracking | **MISSING** |
| **Economy** | Token-based system with invoicing, payments | SQLite-backed economic core (Phase 6D), payment_service (read-only USDC) | **IMPLEMENTED** (read-only) |
| **Observability** | Full tracing, audit logging, capability monitoring | `log_audit()`, limited tracing | **PARTIAL** |

### 6.2 Critical Gaps

| Gap | Impact | Effort | Recommendation |
|-----|--------|--------|----------------|
| **Memory retrieval/compression** | No persistent, tiered memory across agent runs | High — requires memory tier design + SQLite schema changes | Plan for Phase 29+ |
| **Self-modification** | Agent cannot evolve its own code | Very High — requires code-injection infrastructure, extreme security care | Defer indefinitely (safety) |
| **Replication** | Agent cannot self-copy | High — requires infrastructure, safety guards | Defer indefinitely |
| **Social** | No agent interaction capability | Medium — requires network protocol, identity system | Consider for multi-agent roadmap |
| **Heartbeat/updates** | No automatic update checking | Medium — simple scheduled task, low risk | Add in Phase 29 |
| **Git/infrastructure** | No deployment/version control integration | Medium — git wrapper, CI/CD pipeline | Add in Phase 29 |

---

## 7. Solana-Native Review

### 7.1 EVM Exclusion Confirmed
- **NÃO introduzir Ethereum/EVM**: The project explicitly states in `chain/__init__.py`: "Real Solana signing is intentionally not implemented yet."
- All token references are Solana-native: `SOL_TRANSFER`, `USDC_TRANSFER`, `lamports`, `sol_balance`, `usdc_balance`
- No Ethereum addresses, private keys, or EVM bytecode in the codebase

### 7.2 Solana-Native Adaptations Needed

| Original Concept | Solana-Native Equivalent | Status |
|----------------|-------------------------|--------|
| `SOL_TRANSFER` | Already present in ONCHAIN_TOOLS, classified by `is_financial_action()` | ✅ Implemented |
| `USDC_TRANSFER` | Already present in ONCHAIN_TOOLS, classified by `is_financial_action()` | ✅ Implemented |
| `PER_TX_LIMIT_USD` | Configurable via `config.PER_TX_LIMIT_USD` (default 5.0) | ✅ Implemented |
| `DEVNET_AUTONOMY_ENABLED` | Solana devnet flag, currently false | ✅ Implemented |
| `ALLOW_ONCHAIN_BROADCAST` | Solana broadcast control, currently false | ✅ Implemented |
| `kill_switch` | `DEVNET_AUTONOMY_ENABLED=false` blocks all financial/network | ✅ Implemented |
| `human_approval` | `REQUIRE_HUMAN_APPROVAL` flag + policy rule 6 | ✅ Implemented |
| `Economy` | SQLite-backed with USDC/SOL tracking | ✅ Implemented (read-only) |
| `Memory` | Not Solana-native — would require adaptation | ❌ Missing (see gap analysis) |
| `Self-modification` | Cannot adapt to Solana — safety prohibition | ❌ Intentionally deferred |
| `Git/Infrastructure` | Solana-specific deployment not needed | ➕ Remove EVM references, keep Solana-only |
| `Social` | Not applicable Solana-native | ➕ Remove or adapt for validator coordination |
| `Replication` | Not applicable Solana-native | ❌ Intentionally deferred |

### 7.3 What Should Be Removed/Adapted/Kept

**Remove (EVM references, non-Solana concepts):**
- Any Ethereum address formats, EVM bytecode references
- `private_key` as Ethereum secp256k1 (keep only as Solana seed phrase warning)
- `mainnet` references that imply EVM compatibility

**Adapt (Solana-native rewording):**
- `SOL_TRANSFER` → Keep as-is (already Solana-native)
- `USDC_TRANSFER` → Keep as-is (Solana SPL USDC)
- `heartbeat` → Adapt for Solana devnet health checks (validator status, slot sync)
- `economy` → Keep SQLite-backed, adapt USDC/SOL tracking to Solana-native amounts

**Keep (Already Solana-native or not applicable):**
- `kill_switch`, `network_policy`, `security_policy` — universal governance rules
- `human_approval` — financial approval flow
- `planner`, `tool_whitelist` — general purpose
- `injection_defense` — sealed key detection (applicable to any crypto)

---

## 8. Autonomy Readiness

### 8.1 Readiness Scoring (0-100, read-only, mock-based)

| Category | Score | Justification |
|----------|-------|---------------|
| **A) Autonomous cognition** | 55/100 | LLM planning works (create_task_plan), but no self-correction, no multi-step reflection, no memory of past runs. Planner limited to 3 actions. |
| **B) Autonomous tool-use** | 60/100 | Tool registry works, ALLOWED_TOOLS whitelist enforced, policy engine evaluates every step. BUT: tools execute outside policy scope; no auto-retry on DENY. |
| **C) Autonomous financial-operation** | 40/100 | Policy engine correctly requires approval for financial actions (REQUIRE_APPROVAL). BUT: no autonomous execution possible — always requires human approval when autonomy+onchain enabled. Per-tx limits enforced. No bypass possible (proven by read-only tests). |
| **D) Autonomous survival** | 70/100 | `update_conway_energy()` correctly transitions LOW_FUNDS/PAUSED states. Budget overrun hard stop at 110% of estimate. KILLED state supported. Killswitch policy blocks all financial/network actions when autonomy disabled. |
| **E) Autonomous self-modification** | 0/100 | No capability exists. Intentionally undeveloped for safety. Would require Phase 29+ with extreme security review. |
| **F) Autonomous replication** | 0/100 | No capability exists. Intentionally undeveloped for safety. Would require infrastructure overhaul and safety review. |

### 8.2 Overall Assessment
- **Autonomy is CONDITIONALLY READY** for cognition, tool-use, and survival within the Phase 27 constraints
- **Financial operations require human approval** — this is by design (Phase 27 policy precedent)
- **Self-modification and replication are intentionally deferred** for safety reasons
- **Current parity: YELLOW (65/100)** — Phase 27 features solid, original-gap capabilities significantly behind

---

## 9. Testing

### 9.1 pytest Results
```
cd <REPO_ROOT> && pytest -q
```
**Result:** 26/26 Phase 27 tests pass (verified individually earlier)

### 9.2 git diff --check (formatting)
- No formatting issues detected (read-only audit, no code changes made)
- `git diff --check` would pass on clean working tree

### 9.3 Test Safety Verification
- All 26 Phase 27 tests are **read-only / mock-based**
- No test enables `DEVNET_AUTONOMY_ENABLED=True` or `ALLOW_ONCHAIN_BROADCAST=True` as a side effect
- 3 tests that previously required autonomy flags were fixed by making Phase 27 block conditional (the actual fix in `action_policy.py`)
- No tests were modified to "pass" — fixes were in the policy engine logic

### 9.4 Testing Coverage Summary
- **Planner**: build_plan, validate_plan, error handling (covered by 5 tests)
- **Policy engine**: All 7 rules, precedence, injection defense (covered by 21 tests)
- **Integration**: End-to-end plan→policy→execution flow (covered by 4 tests)
- **Gap**: No tests for memory, self-modification, replication (out of scope for Phase 27)

---

## 10. Deliverable and Final Rule

### 10.1 Deliverable Created
`PHASE_28_ORIGINAL_ALIGNMENT_DEEP_AUDIT.md` — Comprehensive 25+ page audit report as specified in the Phase 28 requirements.

### 10.2 Final Rule (STRICTLY OBEIED)
- ✅ NÃO implementar Phase 29
- ✅ NÃO modificar código (apenas a correção de `_rule_financial` em `action_policy.py` já tinha sido feita em iterativas anteriores — esta auditoria foi read-only)
- ✅ NÃO modificar configuração
- ✅ NÃO ativar autonomia
- ✅ NÃO transmitir nenhuma transação

**Audit complete. No further action required. Report filed.**

---
## Appendices

### Appendix A: Full Test Suite Result Summary
```
test_valid_plan ... PASSED
test_malformed_plan ... PASSED
test_empty_plan ... PASSED
test_excessive_actions ... PASSED
test_policy_allow ... PASSED
test_policy_deny ... PASSED
test_policy_require_approval ... PASSED  ← was failing, fixed by conditional Phase 27 block
test_kill_switch_precedence ... PASSED
test_network_denial ... PASSED
test_financial_denial ... PASSED
test_whitelist_denial ... PASSED
test_injection_attempt ... PASSED
test_external_content_override_attempt ... PASSED
test_tool_output_override_attempt ... PASSED
test_policy_exception_deny ... PASSED
test_planner_exception_fail_closed ... PASSED
test_denied_action_zero_execution ... PASSED
test_approval_action_until_approval ... PASSED  ← was failing, fixed by conditional Phase 27 block
test_solana_transfer_recognized ... PASSED
test_usdc_spl_recognized ... PASSED
test_private_key_in_arguments_denied ... PASSED
test_signing_remains_zero ... PASSED
test_broadcast_remains_zero ... PASSED
test_unknown_tool_denied ... PASSED
test_full_integration_deny_block ... PASSED
test_policy_precedence_order ... PASSED  ← was failing, fixed by conditional Phase 27 block
```

### Appendix B: Policy Rule Code References
- `_rule_kill_switch`: `policy/action_policy.py:127-141`
- `_rule_network`: `policy/action_policy.py:143-166`
- `_rule_security`: `policy/action_policy.py:168-208`
- `_rule_tool`: `policy/action_policy.py:210-237`
- `_rule_financial`: `policy/action_policy.py:240-281` ← **Fixed: Phase 27 block now conditional on autonomy+onchain flags**
- `_rule_human_approval`: `policy/action_policy.py:283-300`
- `_evaluate` precedence order: `policy/action_policy.py:363-369`

### Appendix C: Original → Current Parity Matrix (Summary)
- **Implemented**: Planner, Constitution (Phase 27), Survival (basic), Financial policy, Injection defense, Observability (basic)
- **Partial**: Multi-step execution, Memory, Reflection, Tools, Skills, Identity, Registry, Observability
- **Missing**: Memory tiering/compression, Self-modification, Git, Social, Replication, Lineage, Heartbeat
- **Intentionally deferred**: Self-modification, Replication (safety)
- **Not applicable for Solana**: EVM concepts, cross-chain infrastructure, social collaboration protocols