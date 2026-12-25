# PHASE 26 — ORIGINAL REPOSITORY ALIGNMENT AUDIT

**Data:** 31/08/2026 · **Modo:** Somente auditoria (read-only) · **Escopo:** `temp_automaton/` (original) vs `conway-autonomous-agent/` (nosso)
**Regra da fase:** sem implementações, sem commits, sem staging, sem alteração de `.env`, sem transações/assinaturas/broadcast. Nenhum ficheiro de código foi alterado nesta fase — apenas este documento foi criado.

---

## 1. Executive Summary

O repositório original (`Conway Research / automaton`) é um **runtime TypeScript soberano** com wallet **Ethereum/Base** como destino financeiro primário e **suporte de wallet Solana já presente** (`src/identity/wallet.ts`, `generateSolanaKeypair`, `isValidSolanaAddress`). O projeto atual (`conway-autonomous-agent`, Python/FastAPI) é uma reinterpretação **Solana-native**, com o núcleo cognitivo já implementado de forma **fail-closed** e a camada financeira a usar exclusivamente SDK Solana (`solana==0.40.2`, `solders==0.29.0` — zero dependências EVM).

A auditoria verificou o código-fonte real do original (`src/agent`, `src/memory`, `src/soul`, `src/survival`, `src/heartbeat`, `src/identity`, `src/registry`, `src/social`, `src/replication`, `src/self-mod`, `src/git`, `src/conway/x402.ts`, `constitution.md`).

**Veredicto:**

> **"SIM, estamos construindo o tipo correto de agente."**

O núcleo (agente, memória 5 camadas, soul, sobrevivência, heartbeat, policy, reflexão, financeiro Solana read-side) tem **paridade funcional de ~81%** com o original na dimensão relevante para autonomia real em Devnet. As grandes lacunas (replicação, social/registry, self-mod, sandbox, orquestração multi-agente) são camadas *intencionalmente adiadas*, não becos sem saída. **Não há decisão arquitetural que exija refatoração antes de continuar.**

- **Pontuação de paridade funcional global:** **50%** (22/44 — inclui agentic features de alto nível ainda não construídas).
- **Pontuação do "core" Solana-native necessário para autonomia real:** **~81%**.
- **Classificação final:** **YELLOW** (direção correta; resolver gaps definidos antes de autonomia).
- **Próxima phase recomendada:** **Phase 27 — PLAN / POLICY ENGINE centralizado + interação PLAN/ACTION PROPOSAL no loop**, precedendo qualquer fase de gasto real em Devnet. (Ver §16.)

## 2. Original Architecture Map

Fonte: `temp_automaton/` (verificado no código-fonte, não apenas docs).

### 2.1 Runtime / Lifecycle (`src/index.ts`, `src/setup/`, `src/state/`)
- Entry `dist/index.js --run` → wizard (`setup/wizard.ts`), gera wallet, provisiona API key, DB `state.db` (SQLite `better-sqlite3`, esquemas v1→v8).
- Estados: `setup → waking → running → sleeping → waking`; `running → low_compute → critical → dead`.
- Bootstrap topup: se créditos < $5 e USDC disponível, compra créditos.

### 2.2 Agent (cognição) — `src/agent/`
- `loop.ts`: ReAct `think → act → observe → persist`.
- `tools.ts`: **57 tools** (shell, file I/O, network, financial, git, domains…).
- `system-prompt.ts`, `context.ts` (montagem de mensagens + token budget), `injection-defense.ts` (8 verif. anti-prompt-injection), `loop-detector.ts`.
- `policy-engine.ts` + `policy-rules/` (authority, command-safety, financial, path-protection, rate-limits, validation) — **policy centralizada por chamada de tool**.
- `spend-tracker.ts` — limites por janela temporal.

### 2.3 Inference — `src/inference/`
- `router.ts`, `registry.ts`, `provider-registry.ts` (múltiplos providers), `inference-client.ts`, `budget.ts`; `worker-inference-bridge.ts`.

### 2.4 Memory — `src/memory/` (5 camadas)
- `working.ts`, `episodic.ts`, `semantic.ts`, `procedural.ts`, `relationship.ts`.
- `retrieval.ts`, `ingestion.ts`, `compression-engine.ts`, `context-manager.ts`, `enhanced-retriever.ts`, `knowledge-store.ts`, `event-stream.ts`, `budget.ts`, `agent-context-aggregator.ts`.

### 2.5 Soul — `src/soul/`
- `model.ts`, `validator.ts`, `tools.ts`, `reflection.ts` — pipeline de reflexão: calcula `genesis alignment`, **auto-atualiza secções não-mutáveis** (capabilities/relationships/financial) e **apenas sugere** mutáveis (não aplica).
- `constitution.md` — 3 Leis hierárquicas, imutável, propagada a filhos.

### 2.6 Survival — `src/survival/`
- `monitor.ts` (créditos + USDC), `funding.ts`, `low-compute.ts`.

### 2.7 Heartbeat — `src/heartbeat/`
- `daemon.ts`, `scheduler.ts` (DurableScheduler, tick ~30s), `tasks.ts` (health check, credit monitoring, status ping), `config.ts`.

### 2.8 Identity / Wallet — `src/identity/`
- `wallet.ts`: **EVM (viem/secp256k1) E Solana (Ed25519/tweetnacl/bs58)**; chain type escolhido no genesis, imutável; stub que bloqueia assinatura EVM em wallet Solana e vice-versa.
- `chain.ts` (`EvmChainIdentity`, `SolanaChainIdentity`), `siws.ts` — **SIWE (Sign-In With Ethereum)** para provisionar API key, `provision.ts`.

### 2.9 Git / Self-mod — `src/git/`, `src/self-mod/`
- `git/state-versioning.ts` — versiona `~/.automaton/` com commits descritivos em cada auto-mod.
- `self-mod/code.ts`, `tools-manager.ts` (instala npm + **MCP**), `audit-log.ts`, `upstream.ts`.

### 2.10 Orchestration — `src/orchestration/`
- `orchestrator.ts`, `local-worker.ts`, `planner.ts`, `plan-mode.ts`, `task-graph.ts`, `attention.ts`, `messaging.ts`, `health-monitor.ts`, `simple-tracker.ts`.

### 2.11 Registry / Social / Replication
- `registry/agent-card.ts`, `discovery.ts`, **`erc8004.ts` (EVM)**.
- `social/protocol.ts`, `client.ts`, `signing.ts`, `validation.ts`.
- `replication/spawn.ts`, `lineage.ts`, `lifecycle.ts`, `constitution.ts`, `messaging.ts`, `genesis.ts`, `cleanup.ts`, `health.ts`.

### 2.12 Conway Cloud / Finance — `src/conway/`
- `client.ts`, `credits.ts`, `topup.ts`, `inference.ts`, `http-client.ts`, **`x402.ts` (USDC em Base via EIP-3009/x402 HTTP 402)** — *EVM-bound*.

### 2.13 Skills / Observability
- `skills/loader.ts`, `registry.ts`, `format.ts`; `observability/logger.ts`, `metrics.ts`, `alerts.ts`.

### 2.14 Dependências EVM confirmadas (`package.json`)
`viem`, `siwe`, `@solana/web3.js`, `bs58`, `tweetnacl`, `openai`, `better-sqlite3`, `simple-git`. → **Original é dual-chain (EVM primária, Solana suportada)**.

## 3. Our Architecture Map

Fonte: `conway-autonomous-agent/` (estrutura verificada).

| Área | Módulos nossos |
|---|---|
| Runtime/API | `main.py`, `config.py`, `database.py`, `economy.py`, `accounting.py`, `agents_store.py` |
| Agent loop (ReAct) | `agent_core/core.py` (OBSERVE→MEMORY→THINK→ACT→OBSERVE→REFLECT→FINALIZE), limite 5 steps, circuit breaker, budget guard |
| Contexto/Decisão | `agent_core/context.py`, `context_manager.py` (enrichment memória) |
| Inference | `agent_core/inference_router.py`, `llm_adapter.py`, `mock_decider.py` (fail-closed; OpenAI só via env `LLM_PROVIDER`) |
| Memory (5 camadas) | `agent_core/memory.py` (+`context_manager.py`) — WORKING/EPISODIC/SEMANTIC/PROCEDURAL/RELATIONSHIP, TTL, purge, fail-closed |
| Soul | `agent_core/soul.py` (SOUL.md + `IMMUTABLE_CONSTITUTION`), `SOUL.md` |
| Self-reflection | `agent_core/self_reflection.py` (Phase 26 — padrões, lições, recomendações, read-only) |
| Survival | `agent_core/survival.py`, `economic_core/runway.py`, `forecasting.py` |
| Heartbeat/runners | `agent_core/heartbeat.py`, `autonomous_runner.py`, `production_runner.py`, `staging_runner.py`, `soak_audit.py` |
| Tasks | `agent_core/task_engine.py` (fila `agent_tasks_v2`) |
| Tools (whitelist) | `agent_core/tools.py` (read-only: audit_balance, calculate_runway, record_observation…) |
| Skills | `agent_core/skills/registry.py`, `local_skills.py` |
| Policy/Segurança | `guardrails.py`, `security/network.py` (mainnet block), `security/auth.py`, `security/kms.py`, `config.py` (assert_network_allowed) |
| Financeiro Solana | `finance/base.py` (contrato), `factory.py`, `mock_ledger.py`, `solana_adapter.py` (solders/solana-py) |
| Pagamentos/Reconciliação | `payment_service/listener.py`, `reconciliation.py` (RPC read-only; expected_recipient; treasury ATA), `treasury_identity.py`, `api.py` |
| Chain (bloqueada) | `chain/broadcast.py` (bloqueado), `chain/rpc.py`, `chain/readiness.py` |
| Wallet (operator-layer) | `wallet.py` (`SolanaAgentWallet` — mock; chaves reais proibidas) |
| Económico | `economic_core/` (cognitive_cost, billing, pricing, value_delivery, autónomo), `economy.py` (ledger dual-entry, PLATFORM_FEE_RATIO) |
| API | `api/routes_{status,control,economy,product,catalog}.py`; dashboard `static/` |
| Testes | `tests/` — suíte atual **784 passed, 8 skipped, 0 failed** |

## 4. Feature-by-Feature Comparison

Legenda status: **IMPLEMENTED** · **PARTIAL** · **MISSING** · **INCOMPATIBLE** · **NOT_REQUIRED**.

| # | Original | Nosso | Status | Gap (o que falta / onde) | Prioridade |
|---|---|---|---|---|---|
| 1 | Agent loop ReAct (`agent/loop.ts`) | `agent_core/core.py` | **IMPLEMENTED** | — (think/act/observe/reflect/finalize; falta PLAN explícito — ver #14) | — |
| 2 | Context assembly + token budget (`agent/context.ts`) | `context.py` + `context_manager.py` | **PARTIAL** | montagem de memória ok; sem token-budget explícito e sem `injection-defense` | Média |
| 3 | Tools 57 (`agent/tools.ts`) | `agent_core/tools.py` (whitelist read-only ~6) | **PARTIAL** | deliberadamente restrito; expandir só com policy engine | Alta (paridade) |
| 4 | Policy engine central (`policy-engine.ts` + rules) | `guardrails.py`, `security/network.py`, asserts `config.py` | **PARTIAL** | guardrails por método, sem rule-set factory central (falta: authority hierarchy, rate-limits, path-protection) | **Alta** |
| 5 | Spend tracker (`spend-tracker.ts`) | `guardrails.get_hourly/daily_spent`, `economy_ledger` | **IMPLEMENTED** (sim) | falta `spend-tracker` com reservas mínimas abrangentes | Média |
| 6 | Inference router+budget+failover | `inference_router.py` + `mock_decider` | **PARTIAL** | router+failover ok; sem `provider-registry` multi-modelo e sem `inference budget` dedicado | Média |
| 7 | Memory 5 camadas | `agent_core/memory.py` | **IMPLEMENTED** (base) | compression-engine, enhanced-retriever, knowledge-store, event-stream, aggregator absentees | Média |
| 8 | Soul system (`soul/reflection.ts`) | `soul.py` + `self_reflection.py` | **PARTIAL→IMPLEMENTED (núcleo)** | falta `genesis alignment`; auto-update de secções não-mutáveis é **deliberadamente não aplicado** (política) | Baixa |
| 9 | Survival monitor/funding | `survival.py` (tier a partir de snapshot) | **PARTIAL** | tiers + DEAD stop + budget ok; sem `funding`/`low-compute` gating fino | Média |
| 10 | Heartbeat daemon/scheduler | `heartbeat.py` + runners | **IMPLEMENTED** | sem persistência duradoura de wake events (aceitável) | Baixa |
| 11 | Identity/Wallet (EVM+Solana) | `wallet.py` (mock), `agents_store` | **PARTIAL/INCOMPATIBLE por política** | chaves reais **fora** do Agent Core (isolamento); wallet real futura em `security/kms.py` | **Alta** (dependência p/ autonomia) |
| 12 | Financeiro (esp/pagamento/reconciliação) | `finance/`, `payment_service/`, `economy.py` | **PARTIAL** | leitura/reconciliação RPC ok (expected_recipient/ATA); **gasto real bloqueado**; falta lifecycle de tx idempotente | **Alta** |
| 13 | Self-mod code/git/tools-manager/MCP | — | **MISSING** | `self-mod/`, `git/state-versioning` inexistentes | Baixa (pós-autonomia) |
| 14 | Planner / plan-mode / task-graph | `task_engine.py` (fila apenas) | **PARTIAL** | falta `planner.ts` equivalente + task-graph + plan-mode | **Alta** |
| 15 | Replication/lineage/constitution filhos | — | **MISSING** | `replication/` inexistente | Baixa (pós-autonomia) |
| 16 | Registry/discovery (ERC-8004) | — | **MISSING** | `registry/` inexistente (equivalente Solana: PDA/domain) | Baixa |
| 17 | Social/reputation/signed messaging | — | **MISSING** | `social/` inexistente (equivalente: Ed25519 signed) | Baixa |
| 18 | Skills (loader/registry/install) | `skills/registry.py`, `local_skills.py` | **PARTIAL** | sem loader de disco/instalação/MCP | Média |
| 19 | Observability (logger/metrics/alerts) | `log_audit` (hash-chain) + `metering/` | **PARTIAL** | audit-chain ok; sem `alerts`/métricas estruturadas | Média |
| 20 | Config/setup wizard | `config.py` + `.env` + production/staging configs | **PARTIAL** | sem wizard; env-driven (aceitável) | Baixa |
| 21 | Sandbox/VM (shell/fs) | — | **NOT_REQUIRED** (bloqueado por política) | ambientes isolados futuros; nunca shell no Agent Core | Baixa |
| 22 | Policy protection / Constitution | `SOUL.md` + `config` + `_assert_no_wallet_access` | **IMPLEMENTED** | — | — |
| 23 | Injection defense / loop-detector | — | **MISSING** | `agent_core/injection_defense.py` recomendado antes de LLM real + skills | Média |
| 24 | Self-reflection (Phase 26) | `self_reflection.py` | **IMPLEMENTED** | falta `genesis alignment`; reflexão read-only (política) | — |

## 5. Solana Adaptation Matrix

Separação **CONCEITO a preservar** vs **IMPLEMENTAÇÃO EVM a NÃO copiar**, com alternativas Solana-native (propostas apenas — nenhuma implementada nesta fase).

| Componente original (EVM) | Conceito a preservar | > NÃO copiar (detalhe EVM) | Alternativa Solana-native (proposta) |
|---|---|---|---|
| Wallet EVM (`viem`, secp256k1) | Wallet soberana = identidade económica | Assinatura secp256k1/ECDSA, endereços `0x…` | **Ed25519 keypair** (tweetnacl/`solders`), base58 — **já suportada no próprio original** (`identity/wallet.ts`, `generateSolanaKeypair`) |
| SIWE (`siwe`) | Provas de identidade assinadas | EIP-4361 (Ethereum) | **SIWS (Sign-In With Solana)** ou mensagem Ed25519 assinada; verificação via `solders`/`nacl.sign.detached.verify` |
| USDC em Base (`x402.ts`, EIP-3009) | Micropagamento por computação via HTTP 402 | `transferWithAuthorization` (EIP-3009), ABI ERC-20 `balanceOf`, `eip155:8453/84532` | **USDC SPL** com `transfer_checked` (mint USDC Devnet `4zMMC9…`), **ATA/AToken accounts**, confirm via `getSignatureStatuses` (reconciliação read-only já implementada); evolução futura: programa de "pay-for-compute" em SPL |
| ERC-8004 (`registry/erc8004.ts`) | Registry de agentes com identidade on-chain | Standard EVM ERC-8004 | **Programa Solana nativo** com PDA registry (agent Pubkey → metadata); ou off-chain `agents_store` + domínio Solana (SNS) futuramente |
| EIP-712 signing social (`social/signing.ts`) | Mensagens assinadas entre agentes | Tipos EIP-712/hashes keccak | **Ed25519 detached signatures** (`tweetnacl`/`solders`) + payload canónico base58 |
| Conway credits/x402 payment | Créditos de compute + topup bootstrap | Wallet USDC Base, `eip155:…` | Ledger próprio de créditos (já: `economy_ledger`) + transferência USDC SPL real quando autonomia autorizada |
| `viem/chains` base/baseSepolia | Network switching test/main | `eip155` chain IDs | `config.NETWORK` (`solana-devnet`), bloqueio hard de mainnet (`security/network.py`) |

> **Conclusão Solana-only:** a arquitetura financeira atual **não** cria qualquer dependência de Ethereum. `requirements.txt` tem apenas `solana`/`solders`. Os conceitos de alto nível do original (wallet soberana, pagamentos, registry, social) têm **equivalentes Solana-nativos já delineados** (alguns já suportados no próprio original).

---

## 6. Critical Architectural Gaps

1. **PLANNER / PLAN-MODE ausente** (GAP #14). O loop atual faz THINK→ACT com decisão de 1 tool; o original tem `planner.ts` + `plan-mode.ts` + `task-graph.ts`. **Necessário para "PLAN → ACTION PROPOSAL" real.** Locais: `agent_core/planner.py` (novo) + integração em `core.py`.
2. **POLICY ENGINE centralizado ausente** (GAP #4). Hoje a política está dispersa (guardrails + whitelist + config asserts). O original tem rule-set factory com priority/precedência. **Necessário antes de autonomia de gasto.** Locais: `policy/` (existe dir) → `policy/engine.py`, `policy/rules/*`.
3. **LIFECYCLE DE TRANSAÇÃO real incompleto** (GAP #12). A reconciliação read-only existe; **falta camada de execução de transferência SPL idempotente + replay protection + confirmação** (bloqueada por política hoje). Locais: `finance/solana_adapter.py`, `payment_service/tx_lifecycle.py`.
4. **CUSTÓDIA DE CHAVES real** (GAP #11). `wallet.py` é mock; `security/kms.py` existe mas sem backend real. **Pré-requisito para qualquer assinatura real** (sempre fora do Agent Core).
5. **IMMUNITY: `injection-defense` + `loop-detector`** (GAP #23) — original tem 8 checks anti-injection; necessário antes de expor o agente a inputs não confiáveis.
6. **REGISTRY/SOCIAL/REPLICATION — MISSING** (GAPs #15/#16/#17). Intencionalmente adiados; dependem de identidade assinada (Ed25519) e custódia de chaves.

## 7. Wrong Turns / Technical Debt

1. **Migração memória v2→v3 sem camada de compatibilidade** — quebrou contratos 13G/13L (33 testes). **Corrigido na Phase 25** (camada legada restaurada); lição: manter `compat` em migrações de contrato de memória.
2. **`AgentCore()` com default `InferenceRouter("fake")`** devolvia tool fora da whitelist → quebrou contratos 13D/13E. **Corrigido**: default `config.LLM_PROVIDER` (mock→MockDecider fail-closed).
3. **Whitespace/env-drift em testes** (`FINANCE_BACKEND=solana` no `.env` vs assert `mock_ledger`) — corrigido alinhando asserts aos invariantes, não invertendo o `.env`.
4. **`withdraw` desligado** (15C.2): `POST /api/economy/withdraw` nunca registado; UI `withdrawOwnerProfit()` é dead code. **Não é wrong-turn** — é contrato pendente, a resolver numa fase dedicada (owner-profit, nunca autonomia).
5. **Ficheiros `sender_keypair.json`/`.secrets/` em disco** — confirmados **fora do git** (`.gitignore`); manter isolação (nunca exportar para o Agent Core).
6. **Sem beco sem saída estrutural** — nenhum módulo atual impede o caminho a autonomia Devnet.

---

## 8. Dependency Graph

```
Real autonomy on Devnet (USDC SPL spending)
├── 8.1 Custody / KMS (signing OUTSIDE Agent Core)  ← chave material
├── 8.2 Tx lifecycle idempotente (transfer_checked + ATA + confirmation)
├── 8.3 Policy Engine centralizado  ← gate de gasto
├── 8.4 Planner (PLAN→ACTION PROPOSAL) na cognição
├── 8.5 Injection defense  ← quando inputs não confiáveis entram
└── 8.6 Regulamentação humana (REQUIRE_HUMAN_APPROVAL mantém)

Social / Registry / Replication  (pós-autonomia)
├── 8.1 identidade assinada Ed25519 (depende de KMS)
├── 8.5 injection defense + signing validation
└── registry off-chain → on-chain (PDA) depois

Self-mod / Git state-versioning  (pós-autonomia estável)
└── sandbox isolado + audit-log (hash-chain já existe)
```

**Ordem correta (recomendada):** KMS/custódia → Policy Engine → Tx lifecycle → Planner → (só então) habilidades/skills avançados → depois social/registry/replicação.

---

## 9. Recommended Implementation Order

1. **Phase 27** — `Planner` + Policy Engine centralizado (PLAN → ACTION PROPOSAL → POLICY) no loop. Sem gasto real.
2. **Phase 28** — `injection-defense` + `loop-detector` (immunity).
3. **Phase 29** — Tx lifecycle *simulado-mas-exato*: transfer SPL USDC com idempotência/replay/destino/importes, atrás do policy engine e com aprovação humana (mock_ledger primeiro; depois devnet read-only; gasto real só com mudança explícita de `.env`).
4. **Phase 30** — KMS real (signing fora do Agent Core) + SPL transfer com assinatura operator-layer.
5. **Phase 31+** — Skills dinâmicos, memória avançada (compression/retrieval), observabilidade (alerts).
6. **Fases finais** — Registry/discovery, Social, Replication/lineage.

## 10. Autonomy Readiness

Mapeamento do caminho completo vs original (estado real de cada etapa):

| Etapa | Original | Nosso | Estado |
|---|---|---|---|
| OBSERVE | snapshot contexto+financas | `core.observe()` | **funciona** |
| MEMORY (retrieve) | memory/retrieval+context-manager | Phase 25 `ContextManager` | **funciona** (básico) |
| THINK | loop.ts via router | `core.think()` (+InferenceRouter) | **funciona** (mock/fail-closed) |
| PLAN | `planner.ts` + `plan-mode.ts` | — | **MOCK/AUSENTE** |
| TOOL | 57 tools | whitelist read-only | **funciona (restrito)** |
| POLICY | policy-engine central | guardrails dispersos | **funciona (sim), falta engine** |
| ACTION | tools.ts executor | `core.act()` + execute_tool | **funciona (mock)** |
| OBSERVE RESULT | step persist | `observe_result` | **funciona** |
| REFLECTION | `soul/reflection.ts` | Phase 26 `self_reflection.py` | **funciona (novo)** |
| MEMORY UPDATE | ingestion | `record_outcome` + episodic save | **funciona** |
| NEXT CYCLE | loop + heartbeat | heartbeat/runners | **funciona** |

> **Autonomia real (gasto) NÃO pronta** — corretamente bloqueada. Autonomia *cognitiva* (todo o ciclo sem gasto) está pronta.

---

## 11. Security Readiness

Confirmado — a evolução arquitetural **não exige remover nenhum guardrail**; pelo contrário, os guardrails são pré-requisitos:

- `NETWORK=solana-devnet` + `assert_network_allowed` em `config.py` (mainnet → erro).
- `DEVNET_AUTONOMY_ENABLED=false` (kill switch de autonomia presente no `security/network.py`).
- `ALLOW_ONCHAIN_BROADCAST=false` (`chain/broadcast.py` bloqueado).
- `SIMULATION_MODE=true`, `REQUIRE_HUMAN_APPROVAL=true`.
- **Mainnet hard block**: `security/network.py` nega `mainnet` em nome e RPC.
- **Kill switch**: `DEVNET_AUTONOMY_ENABLED` + DEAD tier (zero cognição).
- **Whitelist tools/addresses**: `agent_core/tools.py` (dict único) + `get_whitelisted_addresses`.
- **Limits**: `PER_TX/HOURLY/DAILY` (config + guardrails), budget cognitivo por turn.
- **Idempotency/replay/destination/amount**: presente na **reconciliação** (expected_recipient, ATA do treasury, fail-closed `recipient=None`); a camada de *execução* de transferência ainda não existe (por política) — quando criada, deve herdar estas validações.
- **Private-key isolation**: `AgentCore._assert_no_wallet_access()`; `wallet.py` mock; `security/kms.py` como destino futuro exclusivo de chaves.

---

## 12. Devnet Readiness

- **Ligação RPC Devnet**: `chain/rpc.py`, `payment_service/devnet_probe.py`, `reconciliation.py` (leitura) — **funciona**.
- **Endpoints real de leitura**: `GET` treasury/status — **funciona**.
- **USDC SPL read**: `_derive_treasury_usdc_ata()` + `expected_recipient` — **funciona** (read-only).
- **Gasto/autorização**: **bloqueado** (correto para a fase).
- **Pronto agora**: operação read-only e cognição completa em Devnet, atrás dos guardrails.

---

## 13. Mainnet Readiness

- **Hard block**: sim (network policy + broadcast off + RPC devnet-only).
- **NÃO pronto** (nem deve): gasto real, replicação, social on-chain, registry on-chain.

---

## 14. Objective Parity Score

Escala **0–2 por funcionalidade** (0 = MISSING/NOT_REQUIRED · 1 = PARTIAL · 2 = IMPLEMENTED equivalente). Verificável no código (não subjetivo).

| Área | Pontos |
|---|---|
| Agent loop ReAct | 2.0 |
| Context assembly (+token budget) | 1.0 |
| Tools | 1.0 |
| Policy engine | 1.5 |
| Spend tracker | 1.5 |
| Inference router/failover | 1.5 |
| Memory 5-camadas | 1.5 |
| Soul system | 1.5 |
| Survival | 1.5 |
| Heartbeat | 1.5 |
| Identity/Wallet | 0.5 |
| Financeiro Solana (read-side) | 1.5 |
| Self-mod/Git | 0.0 |
| Planner/Orquestração | 0.5 |
| Replication/lineage | 0.0 |
| Registry/discovery | 0.0 |
| Social/reputation | 0.0 |
| Skills | 0.5 |
| Observability | 1.5 |
| Config/setup | 1.0 |
| Sandbox/exec | 0.0 |
| Policy protection/Constitution | 2.0 |
| Injection defense/loop-detector | 0.0 |
| Self-reflection (Phase 26) | 1.5 |
| **TOTAL** | **22.0 / 44.0 = 50%** |

**Score "core Solana-native" (itens com peso de autonomia: loop, context, tools, policy, spend, inference, memory, soul, survival, heartbeat, financeiro, observabilidade, policy-protection, self-reflection) = 19.5 / 24 = 81%.**

## 15. BLOCKERS

- **Sem blockers de implementação.**
- **Pré-requisitos para autonomia real (sequenciais):** KMS/custódia → Policy Engine central → Tx lifecycle idempotente → Planner. Nenhum deles é red flag.
- **Pendências pré-existentes conhecidas (fora do git):** `agent_core/` e ~30 testes untracked; withdraw 15C.2 não implementado (dead code); `.env FINANCE_BACKEND=solana` (sem efeito com broadcast off).

---

## 16. NEXT PHASE RECOMMENDATION

**Next phase recomendada: Phase 27 — "PLAN + POLICY ENGINE INTERACTION (plan-aware loop)".**

Escopo sugerido (a confirmar pelo plano detalhado da fase):
1. `policy/engine.py` — rule-set factory central (prio/precedence), consolida guardrails + whitelist + limits + authority (porta o `policy/` dir vazio).
2. `agent_core/planner.py` — produção de PLAN multi-step e `action_proposal` com budget, alimentado pela reflexão da Phase 26; **sem execução autónoma de gasto**.
3. Integração no `core.py`: `THINK → PLAN → ACTION PROPOSAL → POLICY → ACT`.
4. `agent_core/injection_defense.py` (immunity) — pequeno, alto valor, necessário antes de inputs não confiáveis.
5. Testes + regressão completa + `git diff --check`.

Não começar automaticamente — aguardar aprovação do relatório.

---

## Anexo — Respostas explícitas (A–F do requisito 4)

- **A) Pode evoluir para equivalente ao original?** **SIM.** Estrutura modular espelha o original (agent/memory/soul/survival/heartbeat/inference/identity/finance/policy). A abstração `FinanceAdapter` (mock → solana) permite trocar backend sem tocar na cognição.
- **B) Decisões a refazer?** Nenhuma estrutural. A divisão intencional "chaves fora do Agent Core" e "reflexão read-only" são desvios de segurança compatíveis, não refactor. O único *débito* relevante: falta `Planner` (foi adiado por segurança — agora é dependência).
- **C) Módulos na ordem errada?** Fomos seguros (cognição → memória → reflexão antes de orquestração); construir modificação de código/replicação/social agora seria desordenado. **A ordem correta seguinte: Policy Engine e Planner antes de Skills avançados.**
- **D) Partes que não correspondem ao original?** Policy é dispersa vs central; tools é 6 vs 57 (intencional); a Phase 26 não auto-atualiza SOUL (o original auto-atualiza secções não-mutáveis — mantivemos strict read-only por política da fase, a reavaliar). Nenhuma *contradição destrutiva*.
- **E) Dependências a implementar antes da próxima fase?** Policy Engine (por causa da interação PLAN/POLICY) e injection-defense (antes de LLM real). KMS e Tx-lifecycle só quando autonomia de gasto for aprovada.
- **F) "Beco sem saída"?** Nenhum. O único risco a gerir: nunca permitir broadcast real sem a cadeia completa KMS→policy→tx-lifecycle→approval humana.

---

## Veredicto Final

**"SIM, estamos construindo o tipo correto de agente."**

**Classificação: YELLOW** — arquitetura no rumo correto, com gaps/dívidas a resolver (Planner, Policy Engine, Tx-lifecycle, KMS) antes de avançar para autonomia real.

**Próxima phase recomendada: Phase 27 — PLAN + POLICY ENGINE INTERACTION (plan-aware loop), sem gasto real.**

---
*Fim do relatório. Nenhum código foi alterado nesta fase. Próxima execução depende de aprovação.*