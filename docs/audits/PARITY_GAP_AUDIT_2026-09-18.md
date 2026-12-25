# Reference Parity Gap Audit — 2026-09-18

**Status:** READ-ONLY AUDIT. No production code, no `.secrets/.env`, no policy changed.
**Reference:** `Conway-Research/automaton` (TypeScript/Node, Base+USDC+ERC-8004). Local clone used for the comparison: `temp_automaton/` (+ `ARCHITECTURE.md`, `DOCUMENTATION.md`).
**Subject:** this repo — Solana-native Python reimplementation (533 tracked `.py` files excluding `venv/`, `temp_automaton/`, `.trunk/`).
**Method:** reference subsystem list read from `temp_automaton/ARCHITECTURE.md` (module dependency graph + test matrix) and `DOCUMENTATION.md`; every claim about *this* repo verified by file map (`dir /s *.py` → 5 002 paths, noise-filtered) and case-insensitive content grep over non-noise `*.py|*.md|*.yml|*.toml|*.sh`. No status is asserted without a path or grep hit.
**Supersedes:** `PHASE_30_ORIGINAL_GAP_CLOSURE_AUDIT.md` (dated 2026-09-19, snapshot of Phases 25-29 — most of its HIGH gaps have since been closed).

---

## 1. Verdict (up front)

| Question | Answer |
|---|---|
| Is the project blocked from earning revenue by a missing reference subsystem? | **No.** Every subsystem on the reference's revenue path has a working native equivalent. |
| Is the project "100% ready" vs the reference? | **No — ~85% functional parity** (was 55/100 in Phase 30). Remaining gaps are DX/ops gaps and deliberate exclusions, not revenue blockers. |
| Should the agent be reset? | **No.** It is running, supervised, and the revenue chain is live. A reset changes nothing. |
| What actually blocks the first dollar? | **Demand:** a public URL for the storefront + one paying customer. Both are operator actions, not code. |

---

## 2. Parity matrix (verified)

Legend: ✅ PARITY · ⚠️ PARTIAL · ⛔ BY DESIGN (deliberate divergence) · ❌ MISSING

| # | Subsystem (reference) | Reference module | This repo (evidence) | Status |
|---|---|---|---|---|
| 1 | Agent loop / ReAct | `agent/loop.ts` | `agent_core/core.py`, `production_runner.py`, `autonomy_loop.py` | ✅ |
| 2 | System prompt / context | `agent/system-prompt.ts`, `agent/context.ts` | `agent_core/context.py`, `context_manager.py` | ✅ |
| 3 | Injection defense | `agent/injection-defense.ts` | `agent_core/injection_defense.py`, `security/injection_defense.py` | ✅ |
| 4 | Policy engine + rule packs | `agent/policy-engine.ts` + `policy-rules/{authority,command-safety,financial,path-protection,rate-limits,validation}` | `agent_core/policy_engine.py` + `policy/{engine,action_policy,models,policy_audit,sweeper}.py` | ✅ |
| 5 | Spend tracker | `agent/spend-tracker.ts` | `economic_core/spend.py`, `guardrails.py`, `accounting.py` | ✅ |
| 6 | Tool system (57 tools, 10 families) | `agent/tools.ts` | `agent_core/tools.py`, `agent_core/skills/*` (7 modules), `skills/*`, `ALLOWED_TOOLS` in `policy/action_policy.py` | ⚠️ (no `vm`/`self_mod`/`conway-cloud` families — see §3) |
| 7 | Inference router + registry + budget | `inference/{router,registry,budget}.ts` | `agent_core/inference_router.py` (incl. `TokenBudget`), `llm/{provider,openai_provider,mock_provider,pricing,client}.py` | ✅ |
| 8 | Memory — 5 tiers | `memory/{working,episodic,semantic,procedural,relationship}.ts` | `agent_core/memory.py` — `class MemoryTier` with exactly `WORKING/EPISODIC/SEMANTIC/PROCEDURAL/RELATIONSHIP`; TTL, `cleanup_expired()`, `_purge_working_cap()`, `promote()` | ✅ |
| 9 | Memory retrieval / budget | `memory/{retrieval,budget}.ts` | `agent_core/memory_retrieval.py`, `context_manager.py` | ✅ |
| 10 | Heartbeat daemon + scheduler + tasks + tick-context | `heartbeat/{daemon,scheduler,tasks,tick-context}.ts` | `agent_core/autonomy_loop.py` (interval ticks, wake events, backoff), `production_runner.py`; `agent_core/heartbeat.py` is legacy/test-only (explicitly documented) | ⚠️ no cron `DurableScheduler`, no per-task leases — recurring jobs are flag-driven (`GAS_REFILL_ENABLED`, `INBOX_POLL_ENABLED`, `OP_SCAN_ENABLED`, `SELF_IMPROVE_ENABLED`, `SOLANA_RADAR_ENABLED`, `SOLANA_SIGHT_ENABLED`, `OWN_TOKEN_ENABLED`, …) |
| 11 | Credits / x402 / top-up | `conway/{credits,x402,topup}.ts` | `economic_core/credits.py`, `api/routes_x402.py`, `payment_service/{api,listener,reconciliation,work_orders,work_receipts}.py`, `economic_core/gas_refill.py` | ✅ |
| 12 | Identity / wallet | `identity/{wallet,provision}.ts` (viem + SIWE) | `wallet.py`, `agent_core/self_wallet.py`, `security/{kms,wallet_registry,remote_signer,roles}.py`, `scripts/remote_signer_server.py`, `scripts/verify_signer_path.py` | ✅ (Ed25519/Solana + isolated signer process instead of EVM/SIWE) |
| 13 | Registry / agent card / discovery | `registry/{agent-card,registration,discovery,cache}.ts` (ERC-8004) | `api/routes_x402.py::agent_card` → `GET /.well-known/agent-card.json` (`CARD_HEADERS`), `payment_service/treasury_identity.py`; tests `test_sprint_a.py::test_agent_card_served_with_headers`, `test_x402_conformance.py::test_agent_card_advertises_order_key_and_tariffs` | ⚠️ discoverable, but **no peer discovery / no relay to other agents** |
| 14 | Social layer | `social/client.ts` (relay, signing, inbox state machine) | `agent_core/work_inbox.py`, `agent_core/family.py` (parent↔child), `skills/community/{manager,content,twitter_bot,telegram_bot}.py` | ⚠️ outbound posting + human work inbox; no agent-to-agent relay protocol |
| 15 | Self-modification | `self-mod/{audit-log,tools-manager}.ts` — `edit_own_file`, `install_npm_package`, `review_upstream_changes`, `pull_upstream`, `modify_heartbeat`, `install_mcp_server` | **absent in code** — only referenced in audit docs | ⛔ BY DESIGN (Phase 30: CRITICAL safety block; `SOUL.md` immutable + path-protection policy) |
| 16 | Replication | `replication/{lifecycle,health,cleanup,lineage}.ts`, `spawn_child` | `replication.py` (`spawn_child`, `replication_children`, caps `REPLICATION_MAX_CHILDREN/_GENERATION`), `agent_core/family.py`, `agent_core/colony_governance.py`, `api/routes_replication.py` (`lineage_summary`) | ✅ (`FUND_CHILD` forced to human approval in `guardrails.py`) |
| 17 | Soul | `soul/{model,reflection,validation,history}.ts` | `agent_core/soul.py` (`SoulIdentity`, `update_section`, tamper checks), `self_reflection.py`, `self_knowledge.py`, `creator_goal.py`, `SOUL.md` | ✅ |
| 18 | Skills | `skills/{loader,registry,format}.ts` (frontmatter, name validation) | `agent_core/skills/registry.py` + `{earn_skills,local_skills,lesson_skills,own_token_skills,research_skills,bug_bounty}.py` + `agent_core/skill_evolution.py` | ✅ |
| 19 | Observability | `observability/{logger,metrics,alerts}.ts` + `metric_snapshots` table; counters/gauges/histograms + alert rules that wake the agent | `metering/{resource_meter,rpc_counter,persistence,categories}.py`, `alerting.py` (webhook), `audit/hash_chain.py`, `scripts/{watchdog,health_sweep}.py`, `logs/watchdog.log` | ⚠️ no counters/gauges/histogram store and no declarative alert-rule engine; supervision exists via watchdog + health_sweep + hash chain |
| 20 | DB / state | `state/{database,schema}.ts` (80+ tables, WAL) | `database.py` + `agent_memory_v3`, `trade_proposals`, `work_orders`, `audit` chain, etc. | ✅ |
| 21 | Git state versioning | `git/state-versioning.ts` (file-level audit of the agent home) | **absent** — no `state_version` / `checkpoint_commit` in code; tamper-evidence provided instead by `audit/hash_chain.py` + `GET /api/audit/export` | ⚠️ equivalent-but-different |
| 22 | Setup wizard | `setup/` — 6-step interactive first run (wallet, API key, naming, genesis prompt, financial limits) | **absent** — onboarding is `scripts/preflight_check.py` + hand-edited `.secrets/.env` | ❌ MISSING (DX only) |
| 23 | Backup / restore | `scripts/backup-restore.sh` | **absent** (root has a stale `backup_12b5/` artifact dir; no script in `scripts/`) | ❌ MISSING |
| 24 | Soak test | `scripts/soak-test.sh` | `agent_core/soak_audit.py` (`SoakMetrics`, `run_soak_sequence`), `scripts/phase12c_load_harness.py`, `tests/…` soak markers | ✅ |
| 25 | CI / release | `.github/workflows/{ci,release}.yml` (Node 20+22, typecheck+test+`pnpm audit`, tag release) | `.github/workflows/{tests,python-app,pylint}.yml` — hermetic pytest with safety env pinned. **No release/tag workflow and no dependency-audit job**; also a Python version inconsistency (3.12 in `tests.yml` vs 3.11 in `python-app.yml`) | ⚠️ |
| 26 | Conway Cloud client | `conway/client.ts` — sandbox VMs, domain registration, DNS, MCP servers | **absent** — no VM rental; compute is local/Ollama + `llm/` providers | ⛔ BY DESIGN (Solana-native scope; no cloud account dependency) |
| 27 | Upstream self-update | `review_upstream_changes` / `pull_upstream`, 4-hour check | **absent in code** — self-improvement exists but only over own tunables (`economic_core/self_improve.py`) and own skills (`skill_evolution.py`) | ⚠️ MISSING (operator-managed repo) |
| 28 | HTTP resilience | `http-client.ts` — retry, exponential backoff, circuit breaker, idempotency | `circuit_breaker` in `agent_core/core.py`, `agent_core/soak_audit.py`; `backoff` in `agent_core/autonomy_loop.py`, `agent_core/heartbeat.py`, `payment_service/listener.py` | ✅ |

**Extra capabilities present here and absent in the reference:** 20 FastAPI route modules, dashboard, `scripts/watchdog.py` supervision, `security/{mainnet_gate,multisig,rate_limit,roles}.py`, `docker-compose.yml`, policy `sweeper.py`, operator approval queue, Solana radar/sight/ecosystem observation, arbitrage scanner, livestream engine (`skills/memecoins/livestream.py`), pilot kit / plans (`product/`).

---

## 3. Remaining gaps, ranked by impact on the actual mission

The mission is: *earn real revenue autonomously, pay the suite contract and the debt.* Ranked by that lens — not by symmetry with the reference.

### Tier 1 — blocks the first dollar (external, not code)
1. **Public endpoint (demand side).** The storefront is live and `buyable: true` locally (`scripts/storefront_probe.py` → 4/4), but `ALLOW_PUBLIC_BIND=false` keeps the main server on `127.0.0.1`; exposure must go through `scripts/run_gateway.py` behind a tunnel per `docs/GO_PUBLIC_RUNBOOK.md`. **No code gap remains here** — this is an operator/infra step.
2. **First paying customer.** `work_orders` has never held a paid row, and all invoices are devnet/test. Revenue is a demand problem, not a parity problem.

### Tier 2 — operational hardening (does not block revenue, does matter for a live money agent)
3. **Backup/restore script** ( #23) — the reference ships one; this repo has none. A live mainnet agent with an unbacked `data/conway_agent.db` is the highest-value non-revenue gap.
4. **Alert-rule engine + metric snapshots** (⚠️ #19) — currently a webhook sender (`alerting.py`) plus watchdog polling. The reference has declarative rules (low balance, high deny rate, budget exhaustion, unhealthy children) that can *wake* the agent. Worth adopting selectively; do not port counters/gauges/histograms wholesale.
5. **DurableScheduler with leases** (⚠️ #10) — recurring jobs are flag-driven instead of cron-scheduled with leases. Fine at one process; a risk if two loops ever run concurrently (double-tick).
6. **Release workflow + dependency audit in CI** (⚠️ #25) — no tag release job, no `pip-audit`; plus the 3.11 vs 3.12 inconsistency between the two test workflows.

### Tier 3 — DX / long-tail parity (nice to have)
7. **Setup wizard** (❌ #22) — a one-command first run would cut onboarding from "read the runbook, edit `.secrets/.env`" to one interactive script.
8. **File-level state versioning** (⚠️ #21) — the audit hash chain already gives tamper evidence; git snapshots of the agent home would add diff-level forensics only.
9. **Upstream self-update** (⚠️ #27) — intentionally left to the operator.
10. **Agent-to-agent relay + peer discovery** (⚠️ #13/#14) — the card is published, but there is no protocol to *find other agents* or exchange signed messages. Only valuable once external agents are real counterparties.

### Tier 4 — deliberately excluded (do not implement without a new product decision)
11. **Self-modification tools** (⛔ #15) — Phase 30 classifies as CRITICAL safety block; `SOUL.md` is immutable and path-protection already refuses writes.
12. **Conway Cloud client / VM + domains** (⛔ #26) — the Solana-native scope uses local compute; no cloud account dependency by design.
13. **EVM, ERC-8004, SIWE, Base/USDC** (⛔) — replaced by Ed25519 + Solana + x402 + `solana:mainnet` payTo. Keep excluded.

---

## 4. Scores vs the Phase 30 baseline

Same categories as `PHASE_30_ORIGINAL_GAP_CLOSURE_AUDIT.md`, re-measured with today's evidence.

| Score | Phase 30 (25-29) | Now | Δ | Why it moved |
|---|---|---|---|---|
| Original functional parity | 55/100 | **~85/100** | +30 | 5-tier memory, retrieval, inference router + budget, x402 payments/credits, constitution+soul, replication/lineage, skills registry, soak, HTTP resilience all verified present. Remaining 15 pts: self-mod, cloud client, relay/discovery, wizard, backup, alert rules, git state versioning, upstream update. |
| Solana-native autonomy readiness | 70/100 | **~90/100** | +20 | Revenue chain is live end to end (402 → paid order → delivery → signed receipt → reconciliation) and the loop runs unattended with watchdog supervision. |
| Safety readiness | 95/100 | **95/100** | 0 | Unchanged: deliberate exclusions and the policy gates are intact (`casino trades disabled (Arbitrage only)` remains the production policy). |

---

## 5. Conclusion & recommendation

1. **Nothing on the reference's revenue path is missing in this repo.** The gaps are DX/ops (wizard, backup, release workflow), observability depth (alert rules, metric snapshots), scheduling rigor (leases), and two deliberate exclusions (self-mod, cloud VM).
2. **"100% ready" should be defined as revenue-ready, not feature-identical.** On that definition the remaining work is: public URL + first customer (operator), backup script + alert rules (engineering, ~1 sprint, no safety risk).
3. **Do not reset the agent.** It is running, supervised, and armed; a reset would only re-create the same state.
4. **Do not close the trading policy.** It is a deliberate production decision; arbitrage-only with micro caps is not a revenue engine at the current bankroll — x402 work is the real revenue path.

### Recommended next sprint (in order)
1. `scripts/backup_restore.py` — SQLite backup + verified restore, operator-gated (`OPERATOR_TOKEN`), dry-run default.
2. Alert rules in `alerting.py` — threshold checks (balance, deny rate, budget exhaustion, unhealthy children) evaluated by the autonomy loop, reusing `send_alert`.
3. Release workflow (`.github/workflows/release.yml` on `v*` tags) + `pip-audit` job; unify Python to 3.12.
4. `scripts/setup_wizard.py` — non-interactive-by-default first run that writes a validated `.secrets/.env` template (never touches policy by default).
5. Single-instance guard (PID/lock file) for `AutonomyLoop` — cheaper and safer than porting a cron scheduler.
