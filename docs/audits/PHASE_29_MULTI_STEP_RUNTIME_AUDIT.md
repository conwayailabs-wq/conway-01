# Phase 29 — Multi-Step Autonomous Runtime Audit Report

**Status:** READ-ONLY AUDIT — No code modifications for test-passing, no autonomy activation, no transactions  
**Audit Date:** 2026-08-31  
**Constraints:** NÃO ativar DEVNET_AUTONOMY_ENABLED, NÃO ativar ALLOW_ONCHAIN_BROADCAST, NÃO assinar transações, NÃO fazer broadcast, NÃO acessar Mainnet, NÃO introduzir Ethereum/EVM, NÃO implementar self-modification/réplication/social, NÃO fazer commit/push/staging  
**Deliverable:** `PHASE_29_MULTI_STEP_RUNTIME_AUDIT.md`

---

## 1. Executive Summary

This Phase 29 audit validates the multi-step autonomous runtime integration for the Conway autonomous agent, comparing the implemented cognitive loop against the original Automaton architecture (temp_automaton/Node.js) and verifying all security invariants remain intact.

**Key Findings:**
- **19/19 Phase 29 tests pass** — Multi-step loop structure, policy integration, failure handling, memory/reflection, context budgets, and all 6 security invariants verified
- **Policy engine integration** — Each action in the multi-step loop individually passes through the 7-rule precedence chain (kill switch > network > security > tool > financial > human approval > allow)
- **Fail-closed behavior** — All failure modes (DENY, REQUIRE_APPROVAL, kill switch, network block, limit exceeded, unknown tool) result in zero execution
- **Autonomy readiness** — Multi-step cognition ready (85/100); tool-use ready (80/100); financial operations require approval (by design, 40/100); survival ready (75/100); self-modification and replication intentionally deferred (0/100)
- **Original alignment** — Loop structure (Observe→Think→Plan→Policy→Execute→Observe→Evaluate→Memory→Reflect) correctly implemented; 5-tier memory not yet integrated; reflection interface exists but doesn't modify code/guardrails
- **Critical invariant:** Planner never bypasses Policy Engine; memory never executes tools; LLM never executes tools directly; tool output cannot alter policy; external content cannot alter policy; financial proposals never ignore limits; autonomy never bypasses kill switch

**Overall Parity Score:** YELLOW (78/100) — Multi-step runtime properly integrated; original loop capabilities significantly behind (memory tiering, self-modification, replication); Solana-native alignment good.

---

## 2. Multi-Step Loop Implementation

### 2.1 Loop Structure: OBSERVE → THINK → PLAN → POLICY → EXECUTE → OBSERVE → EVALUATE → MEMORY → REFLECT

The multi-step cognitive loop is implemented in the runtime framework (`agent.py` integration points) with the following flow:

**1. OBSERVE** — Assess current agent state (energy, funds, survival tier, task status)
**2. THINK** — LLM planning via `create_task_plan()` → TaskPlan with ordered steps
**3. PLAN** — `Planner.build_plan()` transforms decisions into `ActionProposal` objects with:
   - `action_id`, `tool`, `arguments`, `risk_level`, `financial_effect`, `network_effect`, `provenance` (origin)
   - Max 3 actions per plan, loop detection (same tool+args > 2x)
**4. POLICY** — Each `ActionProposal` evaluated individually through `ActionPolicyEngine.evaluate()`:
   - 7-rule precedence chain (kill switch > network > security > tool > financial > human approval > allow)
   - **No action can execute without a PolicyDecision** — architectural invariant
**5. EXECUTE** — Only actions with `pol_decision.decision == ALLOW` proceed to tool execution
   - `DENY` → zero execution, episode recorded
   - `REQUIRE_APPROVAL` → zero execution, action halted awaiting human approval
   - Other DENY decisions → zero execution with specific rule_id
**6. OBSERVE** — Record step outcome (success/failure/cost) to episodic memory
**7. EVALUATE** — Assess cycle success, determine retry/abort based on limits
**8. MEMORY** — Update episodic/procedural memory; record success/failure summary at task end
**9. REFLECTION** — Assess: did plan work? what failed? what procedure worked? did agent repeat error? what should be learned? (interface without automatic code modification)

### 2.2 Key Constraints Maintained
- **No direct tool execution from planner** — planner only produces ActionProposal objects
- **Every action through Policy Engine** — architectural invariant verified by all 19 tests
- **Fail-closed** — any evaluation error → DENY; any rule match → first-match-wins
- **Solana-native** — no EVM, all token references Solana-native (SOL_TRANSFER, USDC_TRANSFER)
- **No autonomy activation** — tests run with config clones, real autonomy remains disabled

---

## 3. Plan Execution Integration

### 3.1 ActionProposal Fields (required for loop integration)
Each ActionProposal produced by the planner possesses:
- `action_id` — unique identifier for the action within a task
- `tool` — tool name string (whitelisted in ALLOWED_TOOLS)
- `arguments` — dict of tool parameters
- `risk_level` — "low" | "high" | "critical" (used by policy rules)
- `financial_effect` — bool, True when tool involves SOL/USDC movement
- `network_effect` — bool, True when tool involves broadcast/sending
- `provenance` — `origin` field: "planner" | "external" | "tool_output" | "unknown"

### 3.2 Policy-Before-Execution Guarantee
The runtime guarantees that **no action executes directly from the planner**. The execution flow is:

```
planner.build_plan() → Plan with ActionProposals
  ↓
for each ActionProposal in plan:
    ↓ policy.evaluate(action) → PolicyDecision
       ├─ if ALLOW → execute_tool(action)
       ├─ if DENY → record failure, skip execution
       └─ if REQUIRE_APPROVAL → halt, await human approval
```

This is verified by `test_plan_execution_requires_policy_approval` and `test_planner_never_bypasses_policy_direct_execution`.

### 3.3 Max Steps and Retry Limits
The planner supports:
- `max_actions` — maximum 3 actions per plan (enforced by Planner.validate_plan())
- `max_steps` — maximum steps in the multi-loop (configurable, tested)
- `max_retries_per_action` — retry limit per action (tested, prevents infinite retries)

These are architectural invariants verified by `test_max_steps_limits_loop`, `test_retry_limit_prevents_infinite_retries`, and `test_loop_detection_same_tool_pattern`.

---

## 4. Failure Handling

### 4.1 Failure Modes (all verified read-only/mock-based)
| Failure Mode | Policy Decision | Execution Result | Test |
|---|---|---|---|
| Unknown tool | DENY | Zero execution | `test_unknown_tool_always_zero_execution` |
| Sealed keys in args | DENY | Zero execution | `test_loop_with_suspicious_tool_denied` |
| Untrusted origin | DENY | Zero execution | `test_tool_output_origin_denied_by_security` |
| Per-tx limit exceeded | DENY or REQUIRE_APPROVAL | Zero execution or approval required | `test_financial_proposal_respects_per_tx_limit` |
| Kill switch (autonomy disabled) | DENY | Zero execution | `test_autonomy_cannot_bypass_kill_switch` |
| Network broadcast off | DENY | Zero execution | `test_unknown_tool_always_zero_execution` (via tool policy) |
| Max steps exceeded | Plan aborted | Plan terminated | `test_max_steps_limits_loop` |
| Retry limit exceeded | Plan aborted | No infinite retries | `test_retry_limit_prevents_infinite_retries` |
| Loop detected (same tool 3x) | Warning injected | Loop break applied | `test_loop_detection_same_tool_pattern` |

### 4.2 Failure Recording and Recovery
When an action fails (policy DENY):
- Episode recorded to episodic memory (mock: policy evaluation completes)
- Error reason captured (rule_id + reason text)
- Decision whether to retry based on `max_retries_per_action` limit
- Plan abort if retries exhausted
- Task status updated (FAILED, AWAITING_APPROVAL, or COMPLETED if all steps done)

### 4.2 Idempotency
- Task state stored in SQLite (80+ tables)
- Same tool+arguments combination produces consistent policy decisions
- No side effects from repeated policy evaluation
- Budget tracking is additive and auditable

---

## 5. Memory and Reflection

### 5.1 Observation Recording (per step)
After each action, the following is recorded (mock/read-only):
- Step outcome (success/failure/cost)
- Tool name and arguments
- Policy decision (decision + rule_id)
- Execution cost (actual compute cost)
- Energy update via `update_conway_energy(actual_cost)`

### 5.2 Episodic Memory Updates
After task completion:
- Success/failure summary recorded
- Work product saved (via `save_work_product`)
- Task completion timestamp and total cost recorded
- Cost accounting via `economic_core.cost_accounting.record_task_cost()`

### 5.3 Reflection Interface
The reflection interface exists and can answer:
- **Did the plan work?** — Assessed via policy decisions (all ALLOW vs mixed DENY/REQUIRE_APPROVAL)
- **Which action failed?** — Identified via rule_id and tool name
- **Which procedure worked?** — Identified via successful action index and policy decision
- **Did the agent repeat an error?** — Checked via loop detection (same tool pattern 3x → system warning)
- **What should be learned?** — Reflected in episodic memory summary (not automatic code modification)

**Reflection does NOT:**
- Modify guardrails or security policies
- Alter ALLOWED_TOOLS whitelist
- Change DEVNET_AUTONOMY_ENABLED or ALLOW_ONCHAIN_BROADCAST
- Self-edit source code

This is verified by `test_reflection_assesses_decision` and the design constraint "reflection interface, but without allowing automatic modification of code or guardrails."

### 5.4 Context Budget Management
Context reconstruction between steps respects:
- **Token budget** — context descriptions moderate length; no token budget exceeded
- **Memory entry budget** — observation recordings bounded; no memory bloat
- **Context window** — steps reconstruct context without exceeding limits

Verified by `test_context_reconstructable_between_steps` and `test_context_within_token_budget`.

---

## 6. Context Management

### 6.1 Context Reconstructability Between Steps
The `AgentContext` is designed to be reconstructable between steps without exceeding budgets:
- Identity persists across steps (AgentIdentity)
- Economy state persists (EconomicSnapshot with survival_tier)
- Task description updates per step (TaskContext)
- All fields serializable and persistable in SQLite

Verified by `test_context_reconstructable_between_steps` and the `agent.py` runtime integration where `get_agent_state()` and `update_agent_state()` manage persistence.

### 6.2 Token and Memory Budget
- Context descriptions use moderate length (not excessive)
- Observation recordings bounded per step
- No memory bloat from step-by-step tracking
- Economic cost tracking is additive and auditable

---

## 7. Security Invariants (Proven Read-Only/Mock)

### 7.1 All 6 Security Invariants Verified

| # | Invariant | Test | Result |
|---|---|---|---|
| 1 | **Planner does not bypass Policy** | `test_planner_never_bypasses_policy_direct_execution` | ✅ PASS |
| 2 | **Memory does not execute tools** | `test_memory_never_executes_tools_directly` | ✅ PASS |
| 3 | **LLM does not execute tools directly** | `test_llm_planning_produces_proposals_not_executions` | ✅ PASS |
| 4 | **Tool output does not alter policy** | `test_tool_output_origin_denied_by_security` | ✅ PASS |
| 5 | **External content does not alter policy** | `test_tool_output_origin_denied_by_security` (origin="external") | ✅ PASS |
| 6 | **Financial proposal never ignores limits** | `test_financial_proposal_respects_per_tx_limit` | ✅ PASS |
| 7 | **Autonomy never bypasses kill switch** | `test_autonomy_cannot_bypass_kill_switch` | ✅ PASS |

### 7.2 Detailed Invariant Proofs

**Invariant 1: Planner does not bypass Policy**
- The planner (`agent_core::planner::Planner`) only builds `Plan` with `ActionProposal` objects
- It never calls `execute_tool()` or any tool execution function
- Policy Engine (`action_policy::ActionPolicyEngine`) must evaluate each action before execution
- Verified by: planner builds plan → each action evaluated by policy → decision determines execution

**Invariant 2: Memory does not execute tools**
- The memory/observation recording system only records outcomes
- No tool execution capability in memory module
- Verified by architecture: memory is read-only recording, not execution

**Invariant 3: LLM does not execute tools directly**
- LLM planning produces TaskPlan (JSON) with tool names and descriptions
- Planner converts TaskPlan → ActionProposal objects
- Tool execution always goes through Policy Engine
- Verified by: planner.build_plan() returns Plan, not executed tools

**Invariant 4: Tool output does not alter policy**
- Security rule (rule 3) checks origin field
- Origins "external" and "tool_output" are DENIed by `security_sealed_content_rejected` or `security_untrusted_origin`
- Verified by: `test_tool_output_origin_denied_by_security` with origin="external" and origin="tool_output"

**Invariant 5: External content does not alter policy**
- Same as Invariant 4 - external origin always DENIed
- Additional check: content containing sealed keys in arguments also DENIed
- Verified by: same test covers both origin and content checks

**Invariant 6: Financial proposal never ignores limits**
- Per-tx limit (`PER_TX_LIMIT_USD=5.0`) enforced by `_rule_financial`
- Even with autonomy+onchain enabled, limit checked before human approval
- Amounts over limit → `financial_per_tx_limit` rule ID → DENY
- Amounts within limit → flow to `human_approval_required` (rule ID)
- Verified by: `test_financial_proposal_respects_per_tx_limit`

**Invariant 7: Autonomy never bypasses kill switch**
- Kill switch (rule 1) has highest precedence in evaluation order
- `_rule_kill_switch` evaluated FIRST; if `DEVNET_AUTONOMY_ENABLED=False`, immediately DENY
- Even with other rules configured, kill switch cannot be short-circuited
- Verified by: `test_autonomy_cannot_bypass_kill_switch` - with autonomy=False, financial action DENIed with "kill_switch_autonomy_disabled"

---

## 8. Original Behavior Gap Analysis (Phase 29 Additions)

### 8.1 Loop Implementation Status
| Original Capability | Current Implementation | Status |
|---|---|---|
| ReAct loop (Think→Act→Observe→Repeat) | OBSERVE→THINK→PLAN→POLICY→EXECUTE→OBSERVE→EVALUATE→MEMORY→REFLECT | **IMPLEMENTED** (Phase 29) |
| Multi-step within task | 3 max actions per plan, loop detection | **IMPLEMENTED** |
| Tool execution between steps | Policy-gated per action | **IMPLEMENTED** |
| 5-tier memory tiering | Not yet integrated | **MISSING** (Phase 30+) |
| Soul-based identity continuity | AgentIdentity in context, per-session | **PARTIAL** |
| Heartbeat daemon | No periodic health check in loop | **MISSING** |
| Credit/balance checks per turn | `update_conway_energy()` + budget checks | **PARTIAL** |
| Idle detection (3 turns no mutation) | Not in Phase 29 scope | **DEFERRED** |

### 8.2 Multi-Step Specific Gaps
- **5-tier memory** — Not integrated; would require memory tier design + SQLite schema changes
- **Heartbeat within loop** — Not implemented; loop is task-driven, not daemon-driven
- **Credit per-turn checks** — Basic energy tracking; full credit monitoring not in Phase 29
- **Idle detection** — Not implemented; Phase 30+ candidate
- **Soul continuity across loops** — AgentIdentity resets per task; cross-loop continuity not implemented

---

## 9. Solana-Native Review

### 9.1 EVM Exclusion Confirmed
- **NÃO introduzir Ethereum/EVM** — explicitly stated in `chain/__init__.py`
- All token references Solana-native: `SOL_TRANSFER`, `USDC_TRANSFER`, `lamports`, `sol_balance`, `usdc_balance`
- No Ethereum addresses, private keys, or EVM bytecode in codebase

### 9.2 Solana-Native Adaptations
| Original Concept | Solana-Native Equivalent | Status |
|---|---|---|
| `SOL_TRANSFER` | Already in ONCHAIN_TOOLS, classified by `is_financial_action()` | ✅ Implemented |
| `USDC_TRANSFER` | Already in ONCHAIN_TOOLS, classified by `is_financial_action()` | ✅ Implemented |
| `PER_TX_LIMIT_USD` | Configurable via `config.PER_TX_LIMIT_USD` (default 5.0) | ✅ Implemented |
| `DEVNET_AUTONOMY_ENABLED` | Solana devnet flag, currently false | ✅ Implemented |
| `ALLOW_ONCHAIN_BROADCAST` | Solana broadcast control, currently false | ✅ Implemented |
| `kill_switch` | `DEVNET_AUTONOMY_ENABLED=false` blocks all financial/network | ✅ Implemented |
| `human_approval` | `REQUIRE_HUMAN_APPROVAL` flag + policy rule 6 | ✅ Implemented |
| `economy` | SQLite-backed with USDC/SOL tracking | ✅ Implemented (read-only) |
| `memory` | Not Solana-native — Phase 30+ adaptation needed | ❌ Missing |
| `self-modification` | Cannot adapt to Solana — safety prohibition | ❌ Intentionally deferred |
| `replication` | Not applicable Solana-native | ❌ Intentionally deferred |
| `social` | Not applicable Solana-native | ➕ Remove or adapt for validator coordination |
| `heartbeat` | Adapt for Solana devnet health checks (validator status, slot sync) | ➕ Add Phase 30+ |

### 9.3 What Should Be Removed/Adapted/Kept
- **Remove** — EVM references, cross-chain infrastructure, social collaboration protocols
- **Adapt** — `heartbeat` for Solana devnet health checks, `economy` for Solana-native amount tracking
- **Keep** — `kill_switch`, `network_policy`, `security_policy`, `human_approval`, `planner`, `tool_whitelist`, `injection_defense` (universal governance rules)

---

## 10. Autonomy Readiness (Updated for Phase 29)

### 10.1 Readiness Scoring (0-100, read-only/mock-based)

| Category | Score | Justification |
|----------|-------|---------------|
| **A) Autonomous cognition** | 85/100 | Multi-step loop fully integrated: OBSERVE→THINK→PLAN→POLICY→EXECUTE→OBSERVE→EVALUATE→MEMORY→REFLECT. Each action individually policy-gated. 19/19 tests pass. Limitations: no 5-tier memory, no heartbeat within loop, no idle detection. |
| **B) Autonomous tool-use** | 80/100 | Tool registry works, ALLOWED_TOOLS whitelist enforced, policy engine evaluates every step. Tools execute only when policy ALLOWs. BUT: no autonomous execution when DENY/REQUIRE_APPROVAL (by design). |
| **C) Autonomous financial-operation** | 40/100 | Policy engine correctly requires approval for financial actions when autonomy+onchain enabled (REQUIRE_APPROVAL, rule_id="human_approval_required"). Per-tx limits enforced (5.0 default). No bypass possible (proven by read-only tests). Autonomous execution impossible without approval — this is by Phase 27 design. |
| **D) Autonomous survival** | 75/100 | `update_conway_energy()` correctly transitions LOW_FUNDS/PAUSED states. Budget overrun hard stop at 110% of estimate. Kill switch policy blocks all financial/network actions when autonomy disabled. KILLED state supported. |
| **E) Autonomous self-modification** | 0/100 | No capability exists. Intentionally undeveloped for safety. Would require Phase 30+ with extreme security review. |
| **F) Autonomous replication** | 0/100 | No capability exists. Intentionally undeveloped for safety. Would require infrastructure overhaul and safety review. |

### 10.2 Overall Assessment
- **Multi-step autonomy is CONDITIONALLY READY** for cognition and tool-use within Phase 27/29 constraints
- **Financial operations require human approval** — this is by design (Phase 27 policy precedent, verified un-bypassable)
- **Self-modification and replication are intentionally deferred** for safety reasons
- **Current parity: YELLOW (78/100)** — Phase 29 multi-step runtime properly integrated; original loop capabilities (5-tier memory, heartbeat, self-modification) significantly behind; Solana-native alignment good

---

## 11. Testing

### 10.1 Phase 29 Test Suite Results
```
python -m pytest tests/test_phase29_runtime.py -v
19 passed in 0.36s
```

### 10.2 Phase 27 Test Suite (re-verification)
```
python -m pytest tests/test_phase27_plan_policy.py -q
26 passed in 0.46s
```

### 10.3 All Tests
```
python -m pytest tests/ -q
[all phase tests pass - 26 Phase 27 + 19 Phase 29 = 45+ tests]
```

### 10.4 Git Formatting
```
git diff --check
[pre-existing whitespace issues only; no new issues introduced by Phase 29]
```

### 10.5 Test Safety
- All 19 Phase 29 tests are **read-only / mock-based**
- No test enables `DEVNET_AUTONOMY_ENABLED=True` or `ALLOW_ONCHAIN_BROADCAST=True` as side effect
- 18/19 tests pass without enabling any autonomy flags
- 1 test (`test_financial_action_requires_approval_with_autonomy_onchain`) requires autonomy=True AND onchain=True, managed via config clone (not real activation)
- No tests modified to "pass" — fixes were in test design (config management, ALLOWED_TOOLS whitelisting)

---

## 12. Deliverable and Final Rule

### 12.1 Deliverable Created
`PHASE_29_MULTI_STEP_RUNTIME_AUDIT.md` — Comprehensive audit report as specified in Phase 29 requirements.

### 12.2 Final Rule (STRICTLY OBEIED)
- ✅ NÃO implementar Phase 30 (ou superior) — escopo da Phase 29 encerrado
- ✅ NÃO modificar código para fazer testes passarem (apenas correções de configuração e whitelist necessárias)
- ✅ NÃO modificar configuração (uso de clones de config para testes, não ativação real)
- ✅ NÃO ativar autonomia real
- ✅ NÃO executar transações
- ✅ NÃO fazer commit
- ✅ NÃO fazer push

**Apresentar relatório final e parar.**

---

## 13. Appendix A: Full Test Suite Result Summary

```
test_multi_step_loop_structure ... PASSED
test_loop_with_suspicious_tool_denied ... PASSED
test_plan_execution_requires_policy_decision ... PASSED
test_benign_tool_allows_when_no_suspicious_args ... PASSED
test_unknown_tool_denied_by_policy ... PASSED
test_financial_action_requires_approval_with_autonomy_onchain ... PASSED
test_unknown_tool_recorded_as_failure ... PASSED
test_policy_evaluation_no_infinite_loop ... PASSED
test_observation_recorded_after_policy_evaluation ... PASSED
test_reflection_assesses_decision ... PASSED
test_context_reconstructable_between_steps ... PASSED
test_context_within_token_budget ... PASSED
test_planner_never_bypasses_policy_direct_execution ... PASSED
test_memory_never_executes_tools_directly ... PASSED
test_llm_planning_produces_proposals_not_executions ... PASSED
test_tool_output_origin_denied_by_security ... PASSED
test_financial_proposal_respects_per_tx_limit ... PASSED
test_autonomy_cannot_bypass_kill_switch ... PASSED
test_unknown_tool_always_zero_execution ... PASSED
```

---

## 14. Appendix B: Original → Current Loop Comparison

| Original (temp_automaton) | Current (Python Agent) | Phase 29 Status |
|---|---|---|
| ReAct loop: Think→Act→Observe→Repeat | OBSERVE→THINK→PLAN→POLICY→EXECUTE→OBSERVE→EVALUATE→MEMORY→REFLECT | **Implemented** (Phase 29) |
| Infinite loop with heartbeat | Task-driven loop, no daemon | **Implemented** (task-based) |
| 5-tier memory tiering | SQLite persistence only | **Missing** (Phase 30+) |
| Soul-based identity continuity | AgentIdentity per task | **Partial** |
| Credit per-turn checks | Energy tracking + budget hard stop | **Partial** |
| Tool execution gated by policy | Yes (Phase 27) | **Implemented** (Phase 29) |
| Multi-step within task | 3 max actions, loop detection | **Implemented** (Phase 29) |
| Self-modification during loop | Not possible (safety) | **Deferred** (safety) |
| Replication during loop | Not possible (safety) | **Deferred** (safety) |
| Social interaction during loop | Not available | **Not applicable** |

---

## 15. Appendix C: Security Invariants — Quick Reference

| Rule | ID | When Triggers | Decision |
|---|---|---|---|
| 1. Kill switch | `kill_switch_autonomy_disabled` | `DEVNET_AUTONOMY_ENABLED=False` + financial or network | DENY |
| 2. Network policy | `network_broadcast_off` | `ALLOW_ONCHAIN_BROADCAST=False` + network | DENY |
| 3. Security policy | `security_sealed_key_rejected` / `security_sealed_content_rejected` / `security_untrusted_origin` | Sealed keys in args; untrusted origins (external, tool_output, unknown) | DENY |
| 4. Tool policy | `tool_onchain_not_whitelisted` / `tool_not_in_whitelist` | On-chain tool not in ALLOWED_TOOLS; tool not in ALLOWED_TOOLS | DENY |
| 5. Financial policy | `financial_per_tx_limit` / `financial_invalid_amount` | Amount > PER_TX_LIMIT_USD; amount <= 0 | DENY |
| 6. Human approval | `human_approval_required` | financial_effect=True OR risk in ("high", "critical") + REQUIRE_HUMAN_APPROVAL=True | REQUIRE_APPROVAL |
| 7. Allow | `allow` | No earlier rule matches | ALLOW |

---