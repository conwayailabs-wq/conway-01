# RELATÓRIO TÉCNICO DE AUDITORIA E ESTADO DE TESTES — CONWAY AUTONOMOUS AGENT

**Data do Relatório:** `2026-11-16`  
**Repositório:** `conway-autonomous-agent` (`https://gitlab.com/conway-core-group/conway-agent`)  
**Branch / HEAD observados:** `feat/cognitive-reasoning-index` (670 commits no histórico local de `HEAD`; 0 tags)  
**Modo de Levantamento:** **SOMENTE LEITURA** (nenhum arquivo existente foi editado, nenhum teste/build/linter foi executado após o início da auditoria; resultados de execução citados provêm de execuções observadas anteriormente nesta sessão ou de relatórios/CI já persistidos no repositório).

---

## 1. Resumo Executivo

- **FATO — Dimensão do Repositório:** Projeto multi-linguagem (Python, TypeScript/Node.js, Rust, PowerShell/Docker) com **338 arquivos `*.py` em `tests/`** (**335 arquivos com 3.221 funções `test_*`**, **26 marcações estáticas de skip** em 12 arquivos, além de **3 arquivos auxiliares** sem funções `test_`: `conftest.py`, `fix2_helpers.py`, `strict_quote.py`), **2 scripts de teste TypeScript** (`ts_executor/test_dlmm_cli.ts`, `solana_8004/test_import.ts`) e a crate Rust `native/conway_simd_accel`.
- **FATO — Maturidade de Auditoria Prévia:** Existem **51 documentos** prévios de auditoria/segurança/hardening no repositório (listados na Seção 5, excluindo este próprio relatório e apontando espelhos entre raiz e `docs/relatorios/`).
- **FATO — Soma Bruta de Execuções Prévias na Sessão:** Antes do bloqueio somente-leitura, foram observadas 9 rodadas parciais totalizando **691 casos passando (soma bruta)** (`72 + 80 + 95 + 109 + 74 + 104 + 146 + 9 + 2`, com `15 deselected` na rodada `scheduler+memecoins`), além de `claims_check.py --strict` (`10 OK, 0 PENDING, 0 FAIL`), `secret_scan.py --tracked --allow-known` (`0 findings`) e `mainnet_readiness.py` (`10/10 PASS`).
  - **Sobreposição entre suítes:** `691` é **soma bruta**; há possível sobreposição (ex.: rodada `x402 6 suites` vs. `test_x402_buyer.py + delivery + v2`), e a contagem deduplicada exata é **NÃO COMPROVADO** sem os logs completos de coleta de cada rodada.
- **NÃO EXECUTADO NESTA SESSÃO (exigiria execução):** Suíte integral de 338 arquivos `pytest`, testes marcados `-m net` / `-m devnet`, `tsc --noEmit` / `test_dlmm_cli.ts`, `cargo test` em `native/conway_simd_accel`, e `secret_scan.py --history`.
- **Informado pelo Usuário (não comprovado pelo repo local):** O usuário colou texto da UI do GitLab citando MR `!1` (`feat/cognitive-reasoning-index` → `main`), pipeline `#3071981545` aprovado e commit `c28ed6cc` com mensagem `"feat(simd): integrate Rust native AVX-512/AVX2 acceleration engine..."`. No `git log` local, `c28ed6c` (`2026-11-16`) tem a mensagem `perf(solana,llm): apply Solana skipPreflight+maxRetries=0 post-sim and Ollama q8_0 KV cache`, e o `HEAD` local está em `745ed45` (`docs: add institutional architecture and verification dossier`).

---

## 2. Verificação de Integridade do Repositório (`git status --ignored` e `git diff --stat`)

- **FATO — Arquivos modificados no working tree (`git diff --stat`):**
  - `agent_core/fluid_memory.py` (`1 +`)
  - `docs/INSTITUTIONAL_ARCHITECTURE_DOSSIER.md` (`1 +`)
  - `payment_service/x402_buyer.py` (`1 +`)
  - `scripts/conway_supervisor.ps1` (`2 +-`)
  - `tests/test_fluid_memory.py` (`1 +`)
  - `tests/test_x402_buyer.py` (`1 +`)
  - Total: `6 files changed, 6 insertions(+), 1 deletion(-)`.
  - **Estado pré-sessão desses 6 arquivos:** **NÃO COMPROVADO** (não existe snapshot `git diff` capturado antes do início da sessão).
- **FATO — Arquivo não rastreado (`Untracked files`):** apenas `RELATORIO_AUDITORIA_2026-11-16.md` (criado por esta auditoria conforme permissão explícita).
- **FATO — Arquivos e diretórios ignorados em disco (`git status --ignored`):**
  - Caches/artefatos de execução e testes: `.pytest_cache/`, `.hypothesis/`, `__pycache__/` (raiz e subpacotes), `.tmp/`, `.trunk/` (com `Permission denied` em subpastas no Windows).
  - Segredos/ambiente/chaves locais (não inspecionados): `.env`, `.env.bak_20261110_*`, `.secrets/.env`, `.secrets/.env.bak_*`, `.secrets/agent_wallet.key`, `.secrets/*.json`, `.quantusafe/`.
  - Bancos SQLite e logs locais: `conway*.db`, `agent_memory*.db`, `economic_core/agent_economy.db`, `cloudflared_*.log`, `p2pool.log`, `server_out.log`, `server_err.log`, `watchdog.log`.
  - Dependências e build: `venv/`, `node_modules/`, `ts_executor/node_modules/`, `solana_8004/node_modules/`, `airdrop-tool/node_modules/`, `tools/core_minter/node_modules/`, `native/conway_simd_accel/target/`.
  - Legados/auxiliares e scripts temporários: `archive/`, `backup_12b5/`, `backups/`, `data/`, `docs/archive/`, `logs/`, `memory/`, `scratch/`, `solana-release/`, `temp_automaton/`, `scripts/_*.py`, `dev_run.py`, `dev_test.sh`, `dev_watch.py`, `find_offender.py`, `_audit_final.txt`, `SOUL.md`, `docs/SOUL.md`.

---

## 3. Reconhecimento do Ambiente e Stack (Fase 1)

- **Python (`requirements.txt`, `requirements.lock`, `Dockerfile`, `pytest.ini`, `pyrefly.toml`):** Python `3.11` (Docker `python:3.11-slim`) e `3.11`/`3.12` (`.github/workflows/tests.yml`). `pytest.ini` define `testpaths = tests`, `pythonpath = .`, `addopts = -m "not net and not devnet" --basetemp=.pytest_tmp`.
- **Node.js / TypeScript:**
  - `ts_executor/package.json`: `typescript ^5.9.3`, `ts-node ^10.9.2`, `@solana/web3.js ^1.99.0`, `@meteora-ag/dlmm ^1.9.14`, `@raydium-io/raydium-sdk-v2 ^0.2.85-alpha`, `@coral-xyz/anchor ^0.32.1`.
  - `solana_8004/package.json`: `conway-8004-registry`, `8004-solana ^0.8.0`, `@solana/web3.js ^1.95.8`, `tsx ^4.19.2`, `typescript ^5.7.2`.
- **Rust (`native/conway_simd_accel/Cargo.toml`):** `name = "conway_simd_accel"`, `version = "0.1.0"`, `edition = "2021"`, `crate-type = ["cdylib", "rlib"]`, `Cargo.lock` presente.
- **CI/CD:** `.github/workflows/` (`tests.yml`, `pylint.yml`, `python-app.yml`) e `.gitlab-ci.yml`.

---

## 4. Linha do Tempo Completa (`git log` + Marcos Documentados — Fase 2)

| Fase | Data Exata (`git log` / doc) | Evidência (Hash / Documento) | Marco / O que foi feito |
| :--- | :---: | :--- | :--- |
| **Início do Repositório (1º Commit)** | `2026-08-27` | `7dd81f0`, `1648db5` | Baseline Conway Solana + workflow Pylint (`Anonymo-777`). |
| **Capabilities & Hardening Inicial** | `2026-08-30` a `2026-09-01` | `9980292`, `75f70c2`, `00b0053`, `7f3a32a`, `5f32af9`, `ab4e779` | Carteira devnet read-only, RPC observability, auth operador, reconciliação e profit withdrawal fail-closed. |
| **Auditoria Sênior & Bugs Críticos** | `2026-09-21` | `docs/relatorios/AUDITORIA_SENIOR_2026.md`, `CRITICAL_BUGS_REPORT.md`, `PLANO_ORGANIZACAO_COMPLETO.md` | Avaliação `v0.13.0` (153 `test_*.py`); detecção de segredos em `.env`, rental duplicado e caps baixos. |
| **Contenção, Docker & Signer Forensics** | `2026-09-28` a `2026-09-29` | `PHASE_EMERGENCY_*`, `PHASE_DOCKER_*`, `PHASE_SIGNER_*`, `PHASE_SECURITY_*` | Contenção de self-coding/watchdog, `.dockerignore` + guard no `Dockerfile`, mapeamento do signer `:8443` e verificações pós-rotação. |
| **Fases 2F & 2G (Authority & Scheduler)** | Out/2026 (anterior a `2026-10-25`) | `PHASE_2F_*`, `PHASE_2G_*` | Gate `require_multisig` em execution-time, trava `PREPARED/SUBMITTED` pós-crash e arquitetura `DurableScheduler` em SQLite. |
| **Auditoria Solana & Cartório** | `2026-10-25` | `AUDITORIA_SOLANA.md` | Identificação de 1 Crítica (cartão texto claro/salt público), 2 Altas (memo opcional; Cartório sem assinatura/pagamento), 5 Médias, 3 Baixas. |
| **Baseline Pré-Remediação & Lightning** | `2026-11-11` | `ebb4d99` | Binding `conwayailabs@coinos.io` na suíte Lightning e isolamento de `conftest`. |
| **Auditoria Integral & Remediações** | `2026-11-12` | `dda3a02`, `4e5cb02`, `2c767a2`, `1b7a16a`, `0ead6c5`, `8d42d12`, `3a09050`, `e8918ee`, `2f11a1d`, `8305d5a`, `57c2f70` | Patches `SEC-01`..`SEC-06`, `LIQ-01`, `QUAL-01`, criação de `tests/audit_new/` (48+9 testes) e `run_full_audit.ps1`. |
| **Hardening CI & Remediação Blocos 1–4** | `2026-11-13` a `2026-11-14` | `8c2ed6f`, `a6a8c20`, `d1de739`, `reports/03_test_results_matrix.md` | Multiplatform lockfiles, timeout 300s, burn #3 (12k), DLMM `lp_executor`, Dual-Rail Lightning + Solana (`310/310` arquivos na matriz). |
| **x402 V2, CRI, Oracles & Head Atual** | `2026-11-15` a `2026-11-16` | `3e5c997`..`c28ed6c`, `0b9ae5c`, `745ed45` | `payment_receipt` 9 campos, oráculos BTC/SOL live, `8004` metadata, x402 V2 pre-validation, Proof-of-Delivery, `x402_buyer`, `fluid_memory` 400 tokens, `c28ed6c` (`skipPreflight`), `745ed45` (`HEAD`). |

---

## 5. Inventário Completo dos 51 Relatórios de Auditoria / Segurança Existentes (Fase 4)

*(Nota: os arquivos com mesmo nome na raiz e em `docs/relatorios/` são cópias/espelhos históricos. Excluído desta contagem: `RELATORIO_AUDITORIA_2026-11-16.md`.)*

| # | Caminho | Data | Escopo | Método | Achados / Métrica | Status |
| :---: | :--- | :---: | :--- | :--- | :--- | :--- |
| 1 | `AUDITORIA_SOLANA.md` | `2026-10-25` | `work_receipts`, `x402_native_card_protocol`, `routes_cartorio`, `solana_adapter`, `solana_8004` | Auditoria manual read-only | 1 Crítica, 2 Altas, 5 Médias, 3 Baixas | Parcialmente remediado |
| 2 | `CRITICAL_BUGS_REPORT.md` | `2026-09-21` | Operação Mainnet & `.env` | Análise operacional | 4+ bugs críticos/altos | Histórico |
| 3 | `SECURITY.md` | N/D | Threat model & Mainnet gate | Documentação normativa | Modelo de ameaças | Ativo |
| 4 | `docs/relatorios/AUDITORIA_SENIOR_2026.md` | `2026-09-21` | Arquitetura & Segurança (`v0.13.0`) | Revisão estática sênior | Métricas + ressalvas | Histórico |
| 5 | `docs/relatorios/PLANO_ORGANIZACAO_COMPLETO.md` (espelho raiz) | `2026-09-21` | Organização mock/devnet/mainnet | Plano DevSecOps | Plano de organização | Histórico |
| 6 | `docs/relatorios/RESUMO_ORGANIZACAO.md` | `2026-09-21` | Resumo de organização | Relatório pós-ação | Checklist concluído | Histórico |
| 7 | `docs/relatorios/TESTE_AGENTE_RESULTADO.md` (espelho raiz) | `2026-09-21` | Execução Mainnet Autônomo | Teste operacional | Resultados 04:59 UTC | Histórico |
| 8 | `docs/relatorios/PHASE_EMERGENCY_AUTO_START_FORENSIC_REPORT.md` | `2026-09-28` | PID 6528 / Task Scheduler | Forense read-only | Auto-start `ConwayAgentWatchdog` | `AUTO_START_IDENTIFIED` |
| 9 | `docs/relatorios/PHASE_EMERGENCY_CONTAINMENT_REPORT.md` (espelho raiz) | `2026-09-28` | Agente vivo / Self-Coding | Contenção operacional | Pausado; PID 6528 elevado | `BLOCKED` (na época) |
| 10 | `docs/relatorios/PHASE_EMERGENCY_CONTAINMENT_FINAL_REPORT.md` (espelho raiz) | `2026-09-28` | Varredura completa auto-start | Forense read-only | 13 vetores avaliados (`0` ativos) | `CONTAINED` |
| 11 | `docs/relatorios/PHASE_DOCKER_FORENSIC_HARDENING_REPORT.md` (espelho raiz) | `2026-09-28` | Docker, Compose, Build Context | Forense + fix `Dockerfile`/`.dockerignore` | Leak build corrigido; `env_file` residual | `DOCKER_CONTAINED` |
| 12 | `docs/relatorios/PHASE_SIGNER_FORENSIC_AUTHORITY_REPORT.md` (espelho raiz) | `2026-09-28` | `remote_signer` & `:8443` | Call-graph estático | Crítico: oráculo cego sem política | `SIGNER_AUTHORITY_MAPPED` |
| 13 | `docs/relatorios/PHASE_SECURITY_SECRET_REMEDIATION_REPORT.md` (espelho raiz) | `2026-09-28` | Plano de rotação de segredos | Mapeamento de exposição | Plano de rotação (wallet deferred) | `SECRET_REMEDIATION_MAPPED` |
| 14 | `docs/relatorios/PHASE_SECURITY_POST_ROTATION_VERIFICATION.md` (espelho raiz) | `2026-09-28` | Credenciais locais pós-rotação | Comparação SHA-256 | Credenciais ainda antigas | `BLOCKED` (na data) |
| 15 | `docs/relatorios/PHASE_SIGNER_HARDENING_POST_ROTATION_REPORT.md` (espelho raiz) | `2026-09-28` | ACL + rotação signer | Metadados e hashes | Sem traço de rotação/ACL | `BLOCKED` (na data) |
| 16 | `docs/relatorios/PHASE_SIGNER_HARDENING_POST_ROTATION_VERIFICATION.md` | `2026-09-29` | 10 credenciais + ACL | Hashes SHA-256 em memória | 10 credenciais `OLD_REFERENCE` | `BLOCKED` (na data) |
| 17 | `docs/relatorios/PHASE_SIGNER_HARDENING_POST_ROTATION_FINAL.md` | `2026-09-29` | Verificação final manual | Metadados e hashes | 9+ credenciais `OLD_REFERENCE` | `BLOCKED` (na data) |
| 18 | `docs/relatorios/PHASE_SIGNER_TOKEN_ROTATION_REPORT.md` (espelho raiz) | `2026-09-29` | 4 tokens locais auth | Rotação + verificação | 4 valores novos; pendente externo | `BLOCKED` |
| 19 | `docs/relatorios/PHASE_2F_POST_AUDIT_TEST_ISOLATION_REPORT.md` (espelho raiz) | `2026-09-28` | Isolamento de testes / self-coding | Hardening de suíte | Isolamento verificado | `BLOCKED` (externo) |
| 20 | `docs/relatorios/PHASE_2F_FIX_FINANCIAL_AUTHORITY_REPAIR_REPORT.md` (espelho raiz) | Out/2026 | `launch_executor`, `trade_execution`, `wallet` | Remediação de código | 2 defeitos estruturais corrigidos | Remediado |
| 21 | `docs/relatorios/PHASE_2F_FINAL_ADVERSARIAL_CLOSURE_REPORT.md` (espelho raiz) | Out/2026 | Gate `require_multisig` & `PREPARED` | Verificação adversarial + 4 testes | `4/4` testes crash/replay | `VERIFIED — CLOSURE COMPLETE` |
| 22 | `docs/relatorios/PHASE_2G_FORENSIC_ARCHITECTURE_REPORT.md` (espelho raiz) | Out/2026 | `AutonomyLoop` & `DurableScheduler` | Forense arquitetural | Spec de lease/DLQ/liveness | Especificado |
| 23 | `docs/relatorios/PHASE_2G_FINAL_ARCHITECTURE_SPEC.md` (espelho raiz) | Out/2026 | Máquina de estados `scheduled_jobs` | Especificação formal | Regras de transição e lease | Especificado |
| 24 | `docs/relatorios/PHASE_2G_STEP_1_VERIFIED.md` (espelho raiz) | Out/2026 | Schema `scheduled_jobs` (`database.py`) | Implementação Step 1 | Schema + repo atômico | `STEP_1_VERIFIED` |
| 25 | `docs/relatorios/PHASE_2G_STEP1_REPORT.md` (espelho raiz) | Out/2026 | Step 1 Scheduler | Relatório Step 1 | Idem acima | `STEP_1_VERIFIED` |
| 26 | `docs/relatorios/PHASE_2G_STEP2_REPORT.md` (espelho raiz) | Out/2026 | Contract + Bridge (`scheduler_repo.py`) | Implementação Step 2 | `claim_job` time-eligible | Verificado |
| 27 | `docs/relatorios/PHASE_2G_STEP3_REPORT.md` (espelho raiz) | Out/2026 | Worker `DurableScheduler` | Implementação Step 3 | Worker integrado | `STEP_3_VERIFIED` |
| 28 | `docs/relatorios/PHASE_2G_STEP4_REPORT.md` | Out/2026 | Liveness + Watchdog health contract | Implementação Step 4 | Contrato `/api/health` | `STEP_4_VERIFIED` |
| 29 | `reports/00_inventory.md` | `2026-11-12` | Inventário & arquitetura Conway-01 | Auditoria read-only + Devnet | Inventário base | Concluído |
| 30 | `reports/01_claims_ledger.md` | `2026-11-12` | Claims públicas vs. código/on-chain | Reconciliação de claims | Ledger de afirmações | Concluído |
| 31 | `reports/02_standards_study.md` | `2026-11-12` | Padrões oficiais (Solana, x402, FIPS 203/204) | Estudo de especificações | Conformidade e gaps | Concluído |
| 32 | `reports/03_test_results_matrix.md` | `2026-11-12` / `2026-11-14` | Fases 2, 3, 4 & Remediação Blocos 1–4 | `tests/audit_new/` + `310/310` arq | `48/48` + `310/310` aprovados | `APROVADO` (`2026-11-14`) |
| 33 | `reports/99_improvement_plan.md` | `2026-11-12` / `2026-11-14` | Fases 5–6 & Plano Priorizado P0–P3 | Consolidação pós-remediação | `SEC-01`..`09`, `SYNC-01`, `OPS-01` | `100% APLICADO` (`2026-11-14`) |
| 34–51 | *18 cópias espelhadas na raiz* (`PHASE_2F_*`, `PHASE_2G_*`, `PHASE_DOCKER_*`, `PHASE_EMERGENCY_*`, `PHASE_SECURITY_*`, `PHASE_SIGNER_*`, `PLANO_ORGANIZACAO_COMPLETO.md`, `TESTE_AGENTE_RESULTADO.md`) | `2026-09-21` a Out/2026 | Mesmos escopos listados nos itens 5–27 | Espelhos na raiz de `docs/relatorios/` | Idem aos originais acima | Espelhos |

---

## 6. Tabela Consolidada de Achados (`SEC-*`, `SYNC-01`, `OPS-01`, `LIQ-01`, `QUAL-01` e `AUDITORIA_SOLANA.md`)

| ID | Severidade | Arquivo / Linha | Descrição | Status | Commit de Correção |
| :--- | :---: | :--- | :--- | :---: | :--- |
| **`SEC-01`** | Crítica (P0) | `payment_service/lightning_receipts.py:48-76`, `api/routes_x402.py:67-93` | Preimage Lightning aceito com `expected_payment_hash=None` sem invoice persistida/liquidada | **Corrigido** | `4e5cb02` (`2026-11-12`) |
| **`SEC-02`** | Crítica (P0) | `api/routes_storefront_api.py:362-396` | Mock em `/api/x402/cards/native/settle` emitia cartão sem `verify_receipt()` on-chain | **Corrigido** | `2c767a2` (`2026-11-12`) |
| **`SEC-03`** | Crítica (P0) | `scripts/conway_supervisor.ps1:18,58`, `scripts/public_gateway.py` | Token Cloudflare Tunnel hardcoded em script e túnel apontando para `:8000` em vez do gateway `:8787` | **Corrigido** | `dda3a02` (`2026-11-12`) |
| **`SEC-04`** *(03_matrix)* / **`SEC-07`** *(99_plan)* | Alta (P1) | `security/pq_passport.py`, `miner_onboarding/onboarding_service.py:341-348` | Passaporte PQ simulado com SHA-256 sem verificação FIPS 204 (`ML-DSA-65`) e revogação em `/api/x402/work` | **Corrigido** (envelope `ED25519-SHAKE256-FIPS204` + `ML-DSA-65` dims / roadmap declarado) | `1b7a16a` (`2026-11-12`) |
| **`SEC-05`** *(03_matrix)* / **`SEC-04/05/06/08`** *(99_plan)* | Alta (P0/P1) | `miner_onboarding/onboarding_service.py`, `models.py`, `pricing_policy.py` | Race condition na quitação de US$ 20, share com dificuldade trivial (`0.001`), oráculo XMR sem faixa sã `[10, 2000]` e reorg P2Pool Mini | **Corrigido** | `0ead6c5` (`2026-11-12`) |
| **`SEC-06`** *(03_matrix)* / **`SEC-09`** *(99_plan)* | Média (P1) | `api/routes_control.py:46-61` | Kill-switch não cancelava tarefas `RUNNING`/`QUEUED` nem parava `AutonomyLoop` imediatamente | **Corrigido** | `8d42d12` (`2026-11-12`) |
| **`LIQ-01`** | Funcional/Seg. | `economic_core/institutional_liquidity_sync.py` | Sincronia Monero PoW → x402 Dual-Rail → gate piso US$ 20 / Kill-Switch / Multisig 2-de-2 / SPL `BurnChecked` | **Implementado e testado** | `3a09050` (`2026-11-12`) |
| **`QUAL-01`** / **`OPS-01`** | Média (P2) | `requirements.lock`, `ts_executor/package-lock.json`, `Cargo.lock`, `config.py:1061` | Ausência de lockfiles com hashes SHA-256 e allowlist RPC/loopback | **Corrigido** | `e8918ee` (`2026-11-12`) |
| **`SYNC-01`** | Média (P1) | `main.py:409`, `api/storefront_page.py`, `api/storefront_vision.py`, `docs/public_claims.json` | Dessincronização de métricas on-chain (`4.54M` vs `6.13M` locked; `1k` vs `2k` burned) e arquivos fantasma | **Corrigido** (Bloco 4 / `claims_check --strict` `10 OK`) | Bloco 4 (`2026-11-14`) |
| **`AUD-SOL CRÍTICA-01`** | Crítica | `payment_service/x402_native_card_protocol.py:155,167,416,446-447` | Sem vault, PAN e CVV gravados em texto claro no SQLite; salt HMAC default público (`conway-autonomous-card-salt-2026`) | **NÃO VERIFICADO pós-2026-10-25** (requer leitura atual do arquivo) | N/E |
| **`AUD-SOL ALTA-01`** | Alta | `payment_service/work_receipts.py:84-88` | Pagamento aceito sem instrução de memo quando tx não possuía memo | **Corrigido** (validado em `test_12_solana_memo_order_binding_enforced`) | N/E (remediado pré-`2026-11-14`) |
| **`AUD-SOL ALTA-02`** | Alta | `api/routes_cartorio.py:95-97,188,248,308,365,418,446,497` | `_sign_content` usa apenas SHA-256 público sem chave privada; emissão sem verificar pagamento; ledger JSON local sem ancoragem on-chain | **NÃO VERIFICADO pós-2026-10-25** (requer auditoria dedicada em `routes_cartorio.py`) | N/E |
| **`AUD-SOL MÉDIA-01`** | Média | `payment_service/x402_native_card_protocol.py:361` | `maxSupportedTransactionVersion: 0` falha em transações v1 | **NÃO VERIFICADO** | N/E |
| **`AUD-SOL MÉDIA-02`** | Média | `api/routes_x402.py:841,954`, `api/routes_x402_native_cards.py:96` | Bloqueio do event loop em handlers `async def` chamando `verify_receipt` / `urllib` síncronos | **NÃO VERIFICADO** | N/E |
| **`AUD-SOL MÉDIA-03`** | Média | `api/routes_x402.py:826-842` | `_CLIENT_RATE_LIMITS` cresce sem limite e exceção `PYTEST_CURRENT_TEST` | **NÃO VERIFICADO** | N/E |
| **`AUD-SOL MÉDIA-04`** | Média | `api/routes_x402_native_cards.py:35-41` | Ausência de prova de posse (desafio-resposta Ed25519) para `agent_pubkey` | **NÃO VERIFICADO** | N/E |
| **`AUD-SOL MÉDIA-05`** | Média | `payment_service/work_receipts.py:130-132` | Preço SOL hardcoded em US$ 160 para `min_lamports` | **Parcial/Corrigido** (`56937ca` / `385c997` citam live SOL quote oracle) | `385c997`, `56937ca` (`2026-11-15`) |
| **`AUD-SOL BAIXA-01`** | Baixa | `payment_service/x402_native_card_protocol.py:552` | Comparação de hash de segredo não constante (`==` em vez de `hmac.compare_digest`) | **NÃO VERIFICADO** | N/E |
| **`AUD-SOL BAIXA-02`** | Baixa | `api/routes_x402_native_cards.py:63` | `_ACTIVE_QUOTES` em memória sem limpeza por expiração | **NÃO VERIFICADO** | N/E |
| **`AUD-SOL BAIXA-03`** | Baixa | `solana_8004/register_8004_conway.ts:227-229` | Mesma chave privada do registro reutilizada como carteira operacional via env JSON | **NÃO VERIFICADO** | N/E |

---

## 7. Os 15 Testes `deselected` (`-m net` / `-m devnet`)

**FATO:** `pytest.ini:11` configura `addopts = -m "not net and not devnet" --basetemp=.pytest_tmp`. Na varredura estática de `tests/`, o único arquivo com marcador `net`/`devnet` é `tests/test_memecoins.py` (linha 10: `pytestmark = pytest.mark.net`), que contém exatamente **15 funções `test_*`**, correspondendo aos `15 deselected` observados na rodada `scheduler+memecoins` (`95 passed, 15 deselected`):

1. `tests/test_memecoins.py:21` — `test_fetch_new_launches_returns_dict`
2. `tests/test_memecoins.py:25` — `test_detect_launches_returns_dict_or_error`
3. `tests/test_memecoins.py:31` — `test_price_is_dict`
4. `tests/test_memecoins.py:36` — `test_analyze_invalid_mint_returns_dict`
5. `tests/test_memecoins.py:40` — `test_analyze_valid_mint_shape`
6. `tests/test_memecoins.py:46` — `test_detect_new_launches_returns_dict_or_error`
7. `tests/test_memecoins.py:51` — `test_report_shape_on_invalid_mint`
8. `tests/test_memecoins.py:56` — `test_report_shape_on_valid_mint`
9. `tests/test_memecoins.py:62` — `test_whale_tracking_returns_dict`
10. `tests/test_memecoins.py:67` — `test_liquidity_returns_dict`
11. `tests/test_memecoins.py:74` — `test_trending_endpoint`
12. `tests/test_memecoins.py:80` — `test_snipe_endpoint`
13. `tests/test_memecoins.py:86` — `test_analyze_endpoint_invalid`
14. `tests/test_memecoins.py:90` — `test_analyze_endpoint_valid_shape`
15. `tests/test_memecoins.py:94` — `test_report_endpoint`

---

## 8. Confirmação sobre `TODO` / `FIXME` / `XXX` / `HACK`

- **FATO:** A busca `git grep -n -E "TODO|FIXME|XXX|HACK" -- "*.py" "*.ts" "*.ps1"` retornou apenas 1 linha (`guardrails.py:24`: `# filtradas por agent_id. Antes, SUM(amount) agregava TODOS os agentes —`), que é **falso positivo** causado pela substring `"TODO"` na palavra em português `"TODOS"`. **Total real de marcadores `TODO`/`FIXME`/`XXX`/`HACK` nos arquivos rastreados `.py`/`.ts`/`.ps1`: `0`.**

---

## 9. Inventário Completo por Arquivo de Teste (`tests/` — 338 arquivos `.py` + TS/Rust)

> **Regra de Estado:**  
> - **PASSOU (sessão):** Arquivo explicitamente identificado nas rodadas executadas antes do modo somente leitura em `2026-11-16`.  
> - **DESELECTED (`-m net`):** Marcado com `pytest.mark.net` em `tests/test_memecoins.py`, excluído por `pytest.ini`.  
> - **NÃO VERIFICADO NESTA SESSÃO:** Arquivo não identificado nominalmente nos resumos das 9 rodadas desta sessão (exigiria execução individual; `reports/03_test_results_matrix.md` atesta `310/310` arquivos em `2026-11-14`, porém há delta de arquivos posteriores até `2026-11-16`).

### 9.1 Parte A — Arquivos `tests/audit_new/` e `tests/test_a*` até `tests/test_m*` (133 arquivos)

| Caminho | Tipo | Módulo Coberto | Casos | Skips | Estado | Evidência de Execução | Data |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- | :---: |
| `tests/audit_new/agent_redteam/test_phase4_agent_redteam.py` | segurança/red-team | `phase4_agent_redteam` | 10 | 0 | PASSOU (sessão) | Rodada `tests/audit_new/` (`74 passed`) | `2026-11-16` |
| `tests/audit_new/test_phase2_security.py` | segurança | `phase2_security` | 30 | 0 | PASSOU (sessão) | Rodada `tests/audit_new/` (`74 passed`) | `2026-11-16` |
| `tests/audit_new/test_phase3_quality.py` | segurança | `phase3_quality` | 8 | 0 | PASSOU (sessão) | Rodada `tests/audit_new/` (`74 passed`) | `2026-11-16` |
| `tests/audit_new/test_phase5_solana_monero_x402_rigor.py` | segurança | `phase5_solana_monero_x402_rigor` | 9 | 0 | PASSOU (sessão) | Rodada `tests/audit_new/` (`74 passed`) | `2026-11-16` |
| `tests/audit_new/test_sync_and_gateway.py` | segurança | `sync_and_gateway` | 5 | 0 | PASSOU (sessão) | Rodada `tests/audit_new/` (`74 passed`) | `2026-11-16` |
| `tests/test_accounting.py` | unitário/módulo | `accounting` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_agent.py` | unitário/módulo | `agent` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_agent_brain_config.py` | unitário/módulo | `agent_brain_config` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_agent_core.py` | unitário/módulo | `agent_core` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_agent_deep_protocol_and_security.py` | segurança | `agent_deep_protocol_and_security` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_agent_e2e_resilience_and_security.py` | segurança | `agent_e2e_resilience_and_security` | 6 | 2 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 2 skips) | — |
| `tests/test_agent_frontier_evals.py` | unitário/módulo | `agent_frontier_evals` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_agent_iq_profit_and_tech_map.py` | unitário/módulo | `agent_iq_profit_and_tech_map` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_agent_iq_system_orchestration.py` | unitário/módulo | `agent_iq_system_orchestration` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_agent_production_hardening_evals.py` | segurança | `agent_production_hardening_evals` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_agent_treasury_signer_and_observability.py` | segurança | `agent_treasury_signer_and_observability` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_anchor_gas_unified_ledger_r4.py` | unitário/módulo | `anchor_gas_unified_ledger_r4` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_api.py` | unitário/módulo | `api` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_app_multisig_binding.py` | segurança | `app_multisig_binding` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_approve_operation_binding.py` | unitário/módulo | `approve_operation_binding` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_arbitrage_executor.py` | unitário/módulo | `arbitrage_executor` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_audit_bloco1_runtime_fixes.py` | segurança | `audit_bloco1_runtime_fixes` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | `reports/03_test_results_matrix.md` | `2026-11-14` |
| `tests/test_audit_bloco2_ts_and_security.py` | segurança | `audit_bloco2_ts_and_security` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | `reports/03_test_results_matrix.md` | `2026-11-14` |
| `tests/test_audit_bloco3_web_gateway_metrics.py` | segurança | `audit_bloco3_web_gateway_metrics` | 8 | 0 | PASSOU (sessão) | Rodada Deploy/Gateway (`72 passed`) | `2026-11-16` |
| `tests/test_authorized_real_work.py` | unitário/módulo | `authorized_real_work` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_auto_executor.py` | unitário/módulo | `auto_executor` | 9 | 1 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 1 skip) | — |
| `tests/test_automaton_mainnet_mode.py` | unitário/módulo | `automaton_mainnet_mode` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_automaton_parity_gaps.py` | unitário/módulo | `automaton_parity_gaps` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_autonomous_burn_engine.py` | unitário/módulo | `autonomous_burn_engine` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_autonomous_loop.py` | unitário/módulo | `autonomous_loop` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_autonomy_guardrails.py` | segurança | `autonomy_guardrails` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_autonomy_health_window.py` | unitário/módulo | `autonomy_health_window` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_backup_restore.py` | unitário/módulo | `backup_restore` | 18 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_balance_provenance_l6.py` | unitário/módulo | `balance_provenance_l6` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_block1_closure.py` | unitário/módulo | `block1_closure` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_block3_singleton.py` | unitário/módulo | `block3_singleton` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_block5_devnet_soak.py` | e2e/integração | `block5_devnet_soak` | 4 | 2 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 2 skips) | — |
| `tests/test_block6_8_readiness_economics_selfcoding.py` | unitário/módulo | `block6_8_readiness_economics_selfcoding` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_brand_guard.py` | segurança | `brand_guard` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_bug_bounty.py` | unitário/módulo | `bug_bounty` | 18 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_bug_bounty_submission.py` | unitário/módulo | `bug_bounty_submission` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_business.py` | unitário/módulo | `business` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_catalog_auto_delivery.py` | e2e/integração | `catalog_auto_delivery` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_catalog_client_auth.py` | unitário/módulo | `catalog_client_auth` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_catalog_operator_auth_h1.py` | unitário/módulo | `catalog_operator_auth_h1` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_catalog_truth.py` | unitário/módulo | `catalog_truth` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_client_acceptance.py` | unitário/módulo | `client_acceptance` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_cognitive_cost.py` | unitário/módulo | `cognitive_cost` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_cognitive_economic_integration.py` | integração | `cognitive_economic_integration` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_cognitive_reasoning_index.py` | unitário/módulo | `cognitive_reasoning_index` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_colony_governance.py` | unitário/módulo | `colony_governance` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_config_no_duplicate_attrs_cf1.py` | unitário/módulo | `config_no_duplicate_attrs_cf1` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_conway_mint_resolution.py` | unitário/módulo | `conway_mint_resolution` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_crash_recovery.py` | unitário/módulo | `crash_recovery` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_creator_goal.py` | unitário/módulo | `creator_goal` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_credits.py` | unitário/módulo | `credits` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_credits_topup_mainnet_r20.py` | unitário/módulo | `credits_topup_mainnet_r20` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_daily_cap_policy_engine_db2.py` | unitário/módulo | `daily_cap_policy_engine_db2` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_daily_reconciliation_ledger.py` | unitário/módulo | `daily_reconciliation_ledger` | 7 | 0 | PASSOU (sessão) | Rodada Segurança/Reconc. (`80 passed`) | `2026-11-16` |
| `tests/test_database_postgres_wrapper.py` | unitário/módulo | `database_postgres_wrapper` | 1 | 0 | PASSOU (sessão) | Rodada Deploy/Gateway (`72 passed`) | `2026-11-16` |
| `tests/test_devnet_observer.py` | unitário/módulo | `devnet_observer` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_devnet_prep.py` | unitário/módulo | `devnet_prep` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_devnet_send_outcome_l5.py` | unitário/módulo | `devnet_send_outcome_l5` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_docker_secret_hardening.py` | segurança | `docker_secret_hardening` | 13 | 2 | PASSOU (sessão) | Rodada Deploy/Gateway (`72 passed`; 2 skips estáticos) | `2026-11-16` |
| `tests/test_e2e_economic_validation.py` | e2e/integração | `e2e_economic_validation` | 21 | 2 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 2 skips) | — |
| `tests/test_earn_skills.py` | unitário/módulo | `earn_skills` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_eco01_insufficient_funds.py` | unitário/módulo | `eco01_insufficient_funds` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_economic_core.py` | unitário/módulo | `economic_core` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_economic_invariants.py` | unitário/módulo | `economic_invariants` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_economist.py` | unitário/módulo | `economist` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_economy.py` | unitário/módulo | `economy` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_family.py` | unitário/módulo | `family` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_financial_integrity_2026_10.py` | unitário/módulo | `financial_integrity_2026_10` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_fix1_not_tradable_writeoff.py` | unitário/módulo | `fix1_not_tradable_writeoff` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_fix2_incinerator.py` | unitário/módulo | `fix2_incinerator` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_fix2_incinerator_fees.py` | unitário/módulo | `fix2_incinerator_fees` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_fluid_memory.py` | unitário/módulo | `fluid_memory` | 2 | 0 | PASSOU (sessão) | Rodada dedicada (`2 passed in 2.51s`) | `2026-11-16` |
| `tests/test_forecasting.py` | unitário/módulo | `forecasting` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_forensic_audit.py` | segurança | `forensic_audit` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_free_llm_awareness.py` | unitário/módulo | `free_llm_awareness` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_frontend_integrity.py` | unitário/módulo | `frontend_integrity` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_gas_refill.py` | unitário/módulo | `gas_refill` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_gas_refill_spend_caps.py` | unitário/módulo | `gas_refill_spend_caps` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_heartbeat.py` | unitário/módulo | `heartbeat` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_idempotency.py` | unitário/módulo | `idempotency` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_income_learner.py` | unitário/módulo | `income_learner` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_init_db_preserves_task_authorizations_db1.py` | unitário/módulo | `init_db_preserves_task_authorizations_db1` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_internal_market.py` | unitário/módulo | `internal_market` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_jito_bundle_safety.py` | unitário/módulo | `jito_bundle_safety` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_knowledge_skills.py` | unitário/módulo | `knowledge_skills` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_launches_fallback.py` | unitário/módulo | `launches_fallback` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_learn1_trade_memory.py` | unitário/módulo | `learn1_trade_memory` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_learned_skill_injection_r26.py` | unitário/módulo | `learned_skill_injection_r26` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_learner_export_flags_r7.py` | unitário/módulo | `learner_export_flags_r7` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_learning_anchor.py` | unitário/módulo | `learning_anchor` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_legacy_transfer_gate_l1.py` | unitário/módulo | `legacy_transfer_gate_l1` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_lesson_skills.py` | unitário/módulo | `lesson_skills` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_liquidity_truth.py` | unitário/módulo | `liquidity_truth` | 20 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_listener.py` | unitário/módulo | `listener` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_listener_pagination_p1.py` | unitário/módulo | `listener_pagination_p1` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_listener_transient_cap_p3.py` | unitário/módulo | `listener_transient_cap_p3` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_livestream_chat_memory_m3.py` | e2e/integração | `livestream_chat_memory_m3` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_livestream_cpu_chat.py` | e2e/integração | `livestream_cpu_chat` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_livestream_injection_i1.py` | e2e/integração | `livestream_injection_i1` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_llm.py` | unitário/módulo | `llm` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_llm_integration.py` | integração | `llm_integration` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_llm_prompt_context.py` | unitário/módulo | `llm_prompt_context` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_llm_tool_offer.py` | unitário/módulo | `llm_tool_offer` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_loop_detector.py` | unitário/módulo | `loop_detector` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_loop_detector_patterns_r5_r6.py` | unitário/módulo | `loop_detector_patterns_r5_r6` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_lp_farming_guards.py` | segurança | `lp_farming_guards` | 13 | 1 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 1 skip) | — |
| `tests/test_mainnet_cashbox.py` | unitário/módulo | `mainnet_cashbox` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_mainnet_gate_operator_auth.py` | unitário/módulo | `mainnet_gate_operator_auth` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_mainnet_live_env_template.py` | e2e/integração | `mainnet_live_env_template` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_mainnet_local_signing_refused.py` | unitário/módulo | `mainnet_local_signing_refused` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_mainnet_receive_only.py` | unitário/módulo | `mainnet_receive_only` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_mainnet_scheduler_authority.py` | unitário/módulo | `mainnet_scheduler_authority` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_mainnet_wallet_identity_sync.py` | unitário/módulo | `mainnet_wallet_identity_sync` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_market_signal_skill.py` | unitário/módulo | `market_signal_skill` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_memecoin_launcher.py` | unitário/módulo | `memecoin_launcher` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_memecoins.py` | unitário/módulo (`-m net`) | `memecoins` | 15 | 0 | DESELECTED (`-m net`) | Rodada `scheduler+memecoins` (`15 deselected`) | `2026-11-16` |
| `tests/test_memory_injection_r7.py` | unitário/módulo | `memory_injection_r7` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_memory_soul.py` | unitário/módulo | `memory_soul` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_metering.py` | unitário/módulo | `metering` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_micro_capital.py` | unitário/módulo | `micro_capital` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_miner_onboarding_pipeline.py` | integração | `miner_onboarding_pipeline` | 9 | 0 | PASSOU (sessão) | Rodada Onboarding+CRI+PQ (`104 passed`) | `2026-11-16` |
| `tests/test_mock_process_gate.py` | unitário/módulo | `mock_process_gate` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_mock_watchdog_zero_shell.py` | unitário/módulo | `mock_watchdog_zero_shell` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_money_integrity.py` | unitário/módulo | `money_integrity` | 25 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_monthly_spend_window.py` | unitário/módulo | `monthly_spend_window` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_multisig_amount_validation.py` | segurança | `multisig_amount_validation` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_multisig_canonical_keys_m1.py` | segurança | `multisig_canonical_keys_m1` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_multisig_valid_keys_m2.py` | segurança | `multisig_valid_keys_m2` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |

### 9.2 Parte B — Arquivos `tests/test_n*` até `tests/test_z*` e Auxiliares (205 arquivos)

| Caminho | Tipo | Módulo Coberto | Casos | Skips | Estado | Evidência de Execução | Data |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- | :---: |
| `tests/test_native_card_multirail.py` | unitário/módulo | `native_card_multirail` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_network_digest.py` | unitário/módulo | `network_digest` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_network_lock.py` | unitário/módulo | `network_lock` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_network_mainnet_detection_n1.py` | unitário/módulo | `network_mainnet_detection_n1` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_network_split_consistency.py` | unitário/módulo | `network_split_consistency` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_no_local_llm.py` | unitário/módulo | `no_local_llm` | 22 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_no_remote_skill_install_r26.py` | unitário/módulo | `no_remote_skill_install_r26` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_observation_injection_filter.py` | unitário/módulo | `observation_injection_filter` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_oci_deploy_assets.py` | unitário/módulo | `oci_deploy_assets` | 4 | 0 | PASSOU (sessão) | Rodada Deploy/Gateway (`72 passed`) | `2026-11-16` |
| `tests/test_offline_multisig_protocol.py` | segurança | `offline_multisig_protocol` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_ollama_sandbox_cycle.py` | unitário/módulo | `ollama_sandbox_cycle` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_ops_briefing.py` | unitário/módulo | `ops_briefing` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_ops_directive.py` | unitário/módulo | `ops_directive` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_own_token.py` | unitário/módulo | `own_token` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_own_token_skills.py` | unitário/módulo | `own_token_skills` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_owner_withdrawal_autonomous_cap.py` | unitário/módulo | `owner_withdrawal_autonomous_cap` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_payment_reconciliation.py` | unitário/módulo | `payment_reconciliation` | 24 | 0 | PASSOU (sessão) | Rodada Segurança/Reconc. (`80 passed`) | `2026-11-16` |
| `tests/test_payment_transient_rpc_p2.py` | unitário/módulo | `payment_transient_rpc_p2` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase10_observer.py` | integração | `phase10_observer` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase11a_economic_repair.py` | integração | `phase11a_economic_repair` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase11b_security.py` | segurança | `phase11b_security` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase11b_soak.py` | e2e/integração | `phase11b_soak` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase13s_recovery_audit.py` | segurança | `phase13s_recovery_audit` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase13t_adversarial.py` | segurança/red-team | `phase13t_adversarial` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase14_production_cognitive_ops.py` | integração | `phase14_production_cognitive_ops` | 30 | 1 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 1 skip) | — |
| `tests/test_phase16a_devnet_capability.py` | integração | `phase16a_devnet_capability` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase16c_rpc_observability.py` | integração | `phase16c_rpc_observability` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase17_devnet_stress.py` | integração | `phase17_devnet_stress` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase18b_sol_transfer.py` | integração | `phase18b_sol_transfer` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase18c_security_gate.py` | segurança | `phase18c_security_gate` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase18d_devnet_spending_preflight.py` | integração | `phase18d_devnet_spending_preflight` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase18e1_controlled_devnet_preflight.py` | integração | `phase18e1_controlled_devnet_preflight` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase18f_human_approval_ui.py` | integração | `phase18f_human_approval_ui` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase19b_human_approval_ui_forensics.py` | integração | `phase19b_human_approval_ui_forensics` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase19c_transaction_lifecycle.py` | integração | `phase19c_transaction_lifecycle` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase19d_wallet_blocker_repairs.py` | integração | `phase19d_wallet_blocker_repairs` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase20_devnet_autonomy.py` | integração | `phase20_devnet_autonomy` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase21c_devnet_real_backend_preparation.py` | integração | `phase21c_devnet_real_backend_preparation` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase21d_devnet_wallet_preflight.py` | integração | `phase21d_devnet_wallet_preflight` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase21f_explicit_devnet_autonomy.py` | integração | `phase21f_explicit_devnet_autonomy` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase25_cognition.py` | integração | `phase25_cognition` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase26_self_reflection.py` | integração | `phase26_self_reflection` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase27_plan_policy.py` | integração | `phase27_plan_policy` | 26 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase29_runtime.py` | integração | `phase29_runtime` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase2a_financial_truth.py` | integração | `phase2a_financial_truth` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase2c_gas_refill_execution_gate.py` | integração | `phase2c_gas_refill_execution_gate` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase2d_execution_boundary.py` | integração | `phase2d_execution_boundary` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase2d_fix_remaining_bypasses.py` | integração | `phase2d_fix_remaining_bypasses` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase2f_idempotency.py` | integração | `phase2f_idempotency` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2F_FINAL_ADVERSARIAL_CLOSURE_REPORT.md` | Out/2026 |
| `tests/test_phase2f_launch_authority.py` | integração | `phase2f_launch_authority` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2F_FINAL_ADVERSARIAL_CLOSURE_REPORT.md` | Out/2026 |
| `tests/test_phase2f_post_audit_self_coding_isolation.py` | segurança | `phase2f_post_audit_self_coding_isolation` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2F_POST_AUDIT_TEST_ISOLATION_REPORT.md` | `2026-09-28` |
| `tests/test_phase2g_final_adversarial.py` | segurança/red-team | `phase2g_final_adversarial` | 30 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase2g_scheduler_repo.py` | integração | `phase2g_scheduler_repo` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2G_STEP1_REPORT.md` | Out/2026 |
| `tests/test_phase2g_step2.py` | integração | `phase2g_step2` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2G_STEP2_REPORT.md` | Out/2026 |
| `tests/test_phase2g_step3.py` | integração | `phase2g_step3` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2G_STEP3_REPORT.md` | Out/2026 |
| `tests/test_phase2g_step4.py` | integração | `phase2g_step4` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2G_STEP4_REPORT.md` | Out/2026 |
| `tests/test_phase2g_step5.py` | integração | `phase2g_step5` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase2g_step6_handoff.py` | integração | `phase2g_step6_handoff` | 22 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase2g_step7_cutover.py` | integração | `phase2g_step7_cutover` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase33_inference_router.py` | integração | `phase33_inference_router` | 28 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase35_autonomy_loop.py` | integração | `phase35_autonomy_loop` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase38_autonomous_propose.py` | integração | `phase38_autonomous_propose` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase38_launch_executor.py` | integração | `phase38_launch_executor` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase38_mint_cooldown.py` | integração | `phase38_mint_cooldown` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase38_stale_task_reclaim.py` | integração | `phase38_stale_task_reclaim` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase38_trade_loop_jam.py` | integração | `phase38_trade_loop_jam` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase38_v0_signer_prefix.py` | segurança | `phase38_v0_signer_prefix` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase39_autonomous_remit.py` | integração | `phase39_autonomous_remit` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase41_arbitrage_scanner.py` | integração | `phase41_arbitrage_scanner` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase4_devnet_broadcast.py` | integração | `phase4_devnet_broadcast` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase5_hardening.py` | segurança | `phase5_hardening` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase6_mainnet_prep.py` | integração | `phase6_mainnet_prep` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_phase9_live_devnet.py` | e2e/integração | `phase9_live_devnet` | 35 | 7 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 7 skips) | — |
| `tests/test_policy_engine.py` | unitário/módulo | `policy_engine` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_position_exit_backoff.py` | unitário/módulo | `position_exit_backoff` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_process_proposal_unknown_r1.py` | unitário/módulo | `process_proposal_unknown_r1` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_product.py` | unitário/módulo | `product` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_production_gate_smoke.py` | unitário/módulo | `production_gate_smoke` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_production_hardening.py` | segurança | `production_hardening` | 33 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_production_soak.py` | e2e/integração | `production_soak` | 20 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_profit_ceiling_unknown_e1.py` | unitário/módulo | `profit_ceiling_unknown_e1` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_profit_drive.py` | unitário/módulo | `profit_drive` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_profit_remit.py` | unitário/módulo | `profit_remit` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_profit_remit_zero_cap_d3.py` | unitário/módulo | `profit_remit_zero_cap_d3` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_property_invariants.py` | unitário/módulo | `property_invariants` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_proposal_policy_diagnostics.py` | unitário/módulo | `proposal_policy_diagnostics` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_public_gateway.py` | integração | `public_gateway` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_public_gateway_rate_bounds.py` | integração | `public_gateway_rate_bounds` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_public_gateway_startup.py` | integração | `public_gateway_startup` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_rate_limit_loopback_security.py` | segurança | `rate_limit_loopback_security` | 2 | 0 | PASSOU (sessão) | Rodada Segurança/Reconc. (`80 passed`) | `2026-11-16` |
| `tests/test_raydium_cpmm_launcher.py` | unitário/módulo | `raydium_cpmm_launcher` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_react_loop.py` | unitário/módulo | `react_loop` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_real_client_e2e.py` | e2e/integração | `real_client_e2e` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_real_work.py` | unitário/módulo | `real_work` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_reconciliation_wallet_binding.py` | unitário/módulo | `reconciliation_wallet_binding` | 3 | 0 | PASSOU (sessão) | Rodada Segurança/Reconc. (`80 passed`) | `2026-11-16` |
| `tests/test_rental.py` | unitário/módulo | `rental` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_replication.py` | unitário/módulo | `replication` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_research_skills.py` | unitário/módulo | `research_skills` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_rotate_local_tokens.py` | unitário/módulo | `rotate_local_tokens` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_route_leaks_m4.py` | unitário/módulo | `route_leaks_m4` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_routes_cognitive.py` | unitário/módulo | `routes_cognitive` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_routes_trading.py` | unitário/módulo | `routes_trading` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_rpc_helper_allowlists.py` | unitário/módulo | `rpc_helper_allowlists` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_rpc_host_validation.py` | unitário/módulo | `rpc_host_validation` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_rpc_redirects_l7.py` | unitário/módulo | `rpc_redirects_l7` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_rpc_solana_py.py` | unitário/módulo | `rpc_solana_py` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_rpc_url_redaction_m2.py` | unitário/módulo | `rpc_url_redaction_m2` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_runtime_bugfixes.py` | unitário/módulo | `runtime_bugfixes` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_runtime_regressions_2026_10.py` | unitário/módulo | `runtime_regressions_2026_10` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_runway.py` | unitário/módulo | `runway` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_sandbox_isolation.py` | unitário/módulo | `sandbox_isolation` | 10 | 3 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 3 skips) | — |
| `tests/test_sandbox_profile.py` | unitário/módulo | `sandbox_profile` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_scheduler_handlers.py` | unitário/módulo | `scheduler_handlers` | 31 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_schema_validator_nonfinite_sv2.py` | unitário/módulo | `schema_validator_nonfinite_sv2` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_schema_version_get_db_r28.py` | unitário/módulo | `schema_version_get_db_r28` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_schema_version_r28.py` | unitário/módulo | `schema_version_r28` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_scripts_rpc_url_redacted.py` | unitário/módulo | `scripts_rpc_url_redacted` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_sec03_resilient_rpc.py` | unitário/módulo | `sec03_resilient_rpc` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_secret_remediation_guards.py` | segurança | `secret_remediation_guards` | 11 | 3 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 3 skips) | — |
| `tests/test_security.py` | segurança | `security` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_self_coding_hardening_b1_b6.py` | segurança | `self_coding_hardening_b1_b6` | 13 | 1 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 1 skip) | — |
| `tests/test_self_improve.py` | unitário/módulo | `self_improve` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_self_improve_bounds_si1.py` | unitário/módulo | `self_improve_bounds_si1` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_self_knowledge.py` | unitário/módulo | `self_knowledge` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_self_wallet.py` | unitário/módulo | `self_wallet` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_self_wallet_and_token.py` | unitário/módulo | `self_wallet_and_token` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_semantic_encoder.py` | unitário/módulo | `semantic_encoder` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_setup_receive_only.py` | unitário/módulo | `setup_receive_only` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_shared_wallet_windows_med3.py` | unitário/módulo | `shared_wallet_windows_med3` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_signer_ata_rent_a1.py` | segurança | `signer_ata_rent_a1` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_signer_e2e.py` | segurança | `signer_e2e` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_signer_fee_h2.py` | segurança | `signer_fee_h2` | 25 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_signer_key_acl.py` | segurança | `signer_key_acl` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_signer_policy_production.py` | segurança | `signer_policy_production` | 14 | 0 | PASSOU (sessão) | Rodada Segurança/Reconc. (`80 passed`) | `2026-11-16` |
| `tests/test_signer_policy_tx_totals_and_quorum.py` | segurança | `signer_policy_tx_totals_and_quorum` | 22 | 0 | PASSOU (sessão) | Rodada Segurança/Reconc. (`80 passed`) | `2026-11-16` |
| `tests/test_signer_real_funds_hardening.py` | segurança | `signer_real_funds_hardening` | 26 | 1 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 1 skip; gate CI) | — |
| `tests/test_signer_server_policy.py` | segurança | `signer_server_policy` | 29 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_simd_accel.py` | unitário/módulo | `simd_accel` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_skill_evolution.py` | unitário/módulo | `skill_evolution` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_skills.py` | unitário/módulo | `skills` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_social_inbox_r22.py` | unitário/módulo | `social_inbox_r22` | 29 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_social_protocol_strict_sp1.py` | unitário/módulo | `social_protocol_strict_sp1` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_social_relay_interop_r22.py` | unitário/módulo | `social_relay_interop_r22` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_sol_first_dynamic.py` | unitário/módulo | `sol_first_dynamic` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_sol_price.py` | unitário/módulo | `sol_price` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_solana_ecosystem.py` | unitário/módulo | `solana_ecosystem` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_solana_hardening_improvements.py` | segurança | `solana_hardening_improvements` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_solana_radar.py` | unitário/módulo | `solana_radar` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_soul_validation_s1.py` | unitário/módulo | `soul_validation_s1` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_spend_ledger.py` | unitário/módulo | `spend_ledger` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_spend_valuation_h1.py` | unitário/módulo | `spend_valuation_h1` | 24 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_spend_window_execution_time_h3.py` | unitário/módulo | `spend_window_execution_time_h3` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_spl_transfer.py` | unitário/módulo | `spl_transfer` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_sprint_a.py` | unitário/módulo | `sprint_a` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_sprint_b2_observability.py` | unitário/módulo | `sprint_b2_observability` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_sprint_b3_memory_retrieval.py` | unitário/módulo | `sprint_b3_memory_retrieval` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_sprint_b4_context_integration.py` | integração | `sprint_b4_context_integration` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_staging_dry_run.py` | unitário/módulo | `staging_dry_run` | 24 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_startup_http.py` | unitário/módulo | `startup_http` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_storefront_probe.py` | integração | `storefront_probe` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_survival3_positions.py` | unitário/módulo | `survival3_positions` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_survival_devnet.py` | unitário/módulo | `survival_devnet` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_task_description_injection_r7.py` | unitário/módulo | `task_description_injection_r7` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_task_engine.py` | unitário/módulo | `task_engine` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_tool_error_dict_status.py` | unitário/módulo | `tool_error_dict_status` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_tool_integrity_and_defense.py` | unitário/módulo | `tool_integrity_and_defense` | 48 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_tool_policy_boundary_l4.py` | unitário/módulo | `tool_policy_boundary_l4` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — |
| `tests/test_trade_spend_windows_med2.py` | unitário/módulo | `trade_spend_windows_med2` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_trade_units_t1.py` | unitário/módulo | `trade_units_t1` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_trading_engine.py` | unitário/módulo | `trading_engine` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_trust_provenance_and_isolation.py` | unitário/módulo | `trust_provenance_and_isolation` | 57 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_trusted_host_m1.py` | unitário/módulo | `trusted_host_m1` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_ui_economic_truth.py` | unitário/módulo | `ui_economic_truth` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_unallocated_payment_rematch_api.py` | unitário/módulo | `unallocated_payment_rematch_api` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_uncovered_api_routes_batch1.py` | unitário/módulo | `uncovered_api_routes_batch1` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_uncovered_api_routes_batch2.py` | unitário/módulo | `uncovered_api_routes_batch2` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_uncovered_api_routes_batch3.py` | unitário/módulo | `uncovered_api_routes_batch3` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_usdc_devnet_label_and_zero_budget.py` | unitário/módulo | `usdc_devnet_label_and_zero_budget` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_value_creation_economic_loop.py` | unitário/módulo | `value_creation_economic_loop` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_value_delivery.py` | e2e/integração | `value_delivery` | 28 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_wake_events_e2e_r9.py` | e2e/integração | `wake_events_e2e_r9` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_wallet_rotation_strategy.py` | unitário/módulo | `wallet_rotation_strategy` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_wallet_signer_approval_resume_bc1.py` | segurança | `wallet_signer_approval_resume_bc1` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_wallet_sol_gas_reserve_sv1.py` | unitário/módulo | `wallet_sol_gas_reserve_sv1` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_watchdog.py` | unitário/módulo | `watchdog` | 34 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_web_research_allowlist_w2.py` | unitário/módulo | `web_research_allowlist_w2` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_web_research_no_redirect_w1.py` | unitário/módulo | `web_research_no_redirect_w1` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_web_research_seed_only.py` | unitário/módulo | `web_research_seed_only` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_whitelist_seed_mainnet_w3.py` | unitário/módulo | `whitelist_seed_mainnet_w3` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_work_fulfillment.py` | unitário/módulo | `work_fulfillment` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_work_fulfillment_model.py` | unitário/módulo | `work_fulfillment_model` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_work_fulfillment_refusal.py` | unitário/módulo | `work_fulfillment_refusal` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_work_inbox_opportunity.py` | unitário/módulo | `work_inbox_opportunity` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_work_receipts.py` | unitário/módulo | `work_receipts` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_x402_buyer.py` | unitário/módulo | `x402_buyer` | 3 | 0 | PASSOU (sessão) | Rodada x402_buyer+delivery+v2 (`9 passed`) | `2026-11-16` |
| `tests/test_x402_conformance.py` | unitário/módulo | `x402_conformance` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_x402_delivery_attestation.py` | e2e/integração | `x402_delivery_attestation` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_x402_exact_facilitator.py` | unitário/módulo | `x402_exact_facilitator` | 37 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_x402_lightning.py` | unitário/módulo | `x402_lightning` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_x402_mainnet_receipt.py` | unitário/módulo | `x402_mainnet_receipt` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_x402_payment_receipt_schema.py` | unitário/módulo | `x402_payment_receipt_schema` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/test_x402_v2_hardening.py` | segurança | `x402_v2_hardening` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — |
| `tests/conftest.py` | configuração/isolamento | `pytest env & DB` | 0 | 0 | Ativo (fixture) | `pytest.ini` / `tests.yml` | `2026-11-16` |
| `tests/fix2_helpers.py` | helper de teste | `fix2` | 0 | 0 | Auxiliar | Importado por suítes `fix2` | — |
| `tests/strict_quote.py` | helper de teste | `strict_quote` | 0 | 0 | Auxiliar | Importado por suítes quote | — |

### 9.3 Testes Fora de `tests/` (TypeScript & Rust)

| Caminho | Linguagem / Tipo | Escopo | Estado | Evidência |
| :--- | :--- | :--- | :--- | :--- |
| `ts_executor/test_dlmm_cli.ts` | TypeScript / CLI | Meteora DLMM / Solana | **NÃO EXECUTADO NESTA SESSÃO** | `reports/03_test_results_matrix.md` (`tsc --noEmit` em `2026-11-14`) |
| `solana_8004/test_import.ts` | TypeScript / Smoke | `8004-solana` SDK | **NÃO EXECUTADO NESTA SESSÃO** | `solana_8004/package.json` |
| `native/conway_simd_accel/` | Rust (`cargo test`) | Aceleração SIMD AVX-512/AVX2 | **NÃO EXECUTADO NESTA SESSÃO** | `reports/03_test_results_matrix.md` (`2026-11-14`) |

---

## 10. Mapa Mental e Fluxograma do Projeto

### 10.1 Mapa Mental (Mermaid `mindmap`)

```mermaid
mindmap
  root((Conway Autonomous Agent))
    Arquitetura & Stack
      Python 3.11/3.12 FastAPI
        agent_core (AutonomyLoop, fluid_memory, CRI)
        api (x402, storefront, cartorio, status)
        payment_service (work_receipts, lightning, buyer, reconciliation)
        security (remote_signer, multisig, policy, pq_passport)
        economic_core & finance (solana_adapter, jupiter, spend)
        miner_onboarding (P2Pool Mini, pricing, models)
      Rust Native
        native/conway_simd_accel (AVX-512/AVX2)
      TypeScript / Node
        ts_executor (Anchor, Meteora DLMM, Raydium)
        solana_8004 (conway-8004-registry)
    Testes (338 arq / 3.221 casos)
      Executados na Sessao (691 soma bruta)
        Seguranca/Signer/Reconciliacao (80 passed)
        x402 + Buyer + Memory (120 passed)
        OCI/Docker/Postgres/Gateway (72 passed)
        Onboarding + CRI + PQ (104 passed)
        Autonomia + Policy + Skills (146 passed)
        audit_new + Hardening (74 passed)
        Scheduler + Memecoins (95 passed, 15 deselected)
        CLI (claims_check, secret_scan --tracked, mainnet_readiness)
      Nao Executados (Exige Execucao)
        Suite integral 338 arq
        Rust cargo test (conway_simd_accel)
        TypeScript tsc & scripts
        secret_scan --history
        Testes -m net / -m devnet
    Auditorias & Riscos
      51 Docs de Auditoria
        2026-09-21 Senior & Critical Bugs
        2026-09-28 Containment, Docker & Signer
        2026-10 Phase 2F & 2G
        2026-10-25 Auditoria Solana
        2026-11-14 Blocos 1-4 & Red-Team
      Lacunas e Pendencias
        6 diffs CRLF em working tree (pre-sessao NAO COMPROVADO)
        Cartorio ALTA-02 & Card CRITICA-01 nao re-verificados
        Pastas legadas nao auditadas (archive, tools, airdrop-tool)
```

### 10.2 Árvore Textual Indentada

```text
Conway Autonomous Agent (feat/cognitive-reasoning-index @ 670 commits, HEAD 745ed45)
├── 1. Core & Runtime (Python 3.11/3.12)
│   ├── agent_core/ (77 arq), api/ (26 arq), payment_service/ (14 arq)
│   ├── economic_core/ (34 arq), finance/ (18 arq), miner_onboarding/ (7 arq)
│   └── security/ (18 arq), policy/ (6 arq), scripts/ (184 arq)
├── 2. Motores Auxiliares [NÃO EXECUTADOS NESTA SESSÃO]
│   ├── native/conway_simd_accel/ (Rust AVX-512/AVX2)
│   ├── ts_executor/ (Anchor / Meteora DLMM / Raydium)
│   └── solana_8004/ (conway-8004-registry)
├── 3. Testes (tests/: 338 *.py = 335 test suites + 3 auxiliares | 3.221 test_* | 26 skips)
│   ├── 691 casos passando (soma bruta das 9 rodadas pré-read-only; sobreposição NÃO COMPROVADA)
│   ├── 15 deselected em tests/test_memecoins.py (-m net)
│   └── Restante: NÃO VERIFICADO NESTA SESSÃO (exigiria execução)
└── 4. Auditorias & Riscos
    ├── 51 relatórios prévios (2026-09-21 a 2026-11-14)
    └── Pendências: cargo test, tsc, pytest full, secret_scan --history, Cartório/Card protocol, 6 diffs CRLF
```

### 10.3 Fluxograma (`flowchart TD`)

```mermaid
flowchart TD
    A["2026-08-27 (7dd81f0): Baseline Conway Solana"] --> B["2026-09-21 a 2026-09-29: Auditoria Senior, Containment, Docker & Signer"]
    B --> C["Out/2026 (2F / 2G) + 2026-10-25: Idempotencia, DurableScheduler & Auditoria Solana"]
    C --> D["2026-11-12 a 2026-11-14: SEC-01..09, LIQ-01, QUAL-01, Blocos 1-4 (310/310)"]
    D --> E["2026-11-15 a 2026-11-16 (3e5c997..745ed45): x402 V2, CRI, Oracles, fluid_memory"]
    E --> F{"2026-11-16: Auditoria Read-Only"}
    F -->|"Verificado pré-read-only"| G["691 soma bruta + 3 scripts CLI"]
    F -->|"Exige execucao"| H["338 arq full + cargo test + tsc + secret_scan --history + -m net/devnet"]
```

---

## 11. Apêndice (Rastreabilidade da Auditoria)

### 11.1 Arquivos Lidos nesta Auditoria

- `solana_8004/package.json` (completo)
- `ts_executor/package.json` (completo)
- `native/conway_simd_accel/Cargo.toml` (completo)
- `.gitlab-ci.yml` (`L1-18`), `.github/workflows/tests.yml` (`L1-91`), `Dockerfile` (`L1-47`), `docker-compose.yml` (`L1-66`), `.dockerignore` (`L1-50`), `pytest.ini` (`L1-11`), `requirements.txt` (`L1-32`)
- `run_server.py` (`L1-19`), `scripts/run_gateway.py` (`L75-120`), `SOUL.md` (`L1-40`), `docs/public_claims.json` (`L15-32`)
- `security/signer_policy.py` (`L1-90`), `security/rate_limit.py` (`L90-149`), `api/routes_status.py` (`L60-125`), `api/routes_x402.py` (`L60-160`, `L250-330`, `L841`, `L900-962`), `payment_service/work_orders.py` (`L130-185`), `agent_core/work_fulfillment.py` (`L35-115`), `agent_core/context_manager.py` (`L70-105`)
- `CRITICAL_BUGS_REPORT.md` (`L1-100`), `AUDITORIA_SOLANA.md` (`L1-184`), `docs/relatorios/AUDITORIA_SENIOR_2026.md` (`L1-100`), `scan_results.json` (`L1-60`), `PHASE_12B5_BASELINE.json` (`L1-1`)
- `reports/03_test_results_matrix.md` (`L1-93`), `reports/99_improvement_plan.md` (`L1-160`)
- `docs/relatorios/PHASE_2F_FINAL_ADVERSARIAL_CLOSURE_REPORT.md` (`L1-60`), `docs/relatorios/PHASE_2G_FORENSIC_ARCHITECTURE_REPORT.md` (`L1-60`), `docs/relatorios/PHASE_SIGNER_FORENSIC_AUTHORITY_REPORT.md` (`L1-60`), `docs/relatorios/PHASE_DOCKER_FORENSIC_HARDENING_REPORT.md` (`L1-60`), `docs/relatorios/PHASE_EMERGENCY_CONTAINMENT_FINAL_REPORT.md` (`L1-60`)

### 11.2 Comandos Somente-Leitura Executados nesta Auditoria

- Varredura de diretórios e contagens (`Get-ChildItem`, exclusões `.git`, `venv`, `node_modules`, `__pycache__`, `.pytest_cache`, `.hypothesis`, `.trunk`)
- `git status -s`, `git status --ignored`, `git diff --stat`
- `git log --reverse --format="%h | %ad | %an | %s" --date=short` (primeiros commits desde `7dd81f0`), `git log --format=... -n 40` / `-n 10`, `git log --no-walk` nos hashes `4e5cb02`, `2c767a2`, `dda3a02`, `1b7a16a`, `0ead6c5`, `8d42d12`, `e8918ee`, `3a09050`
- `git grep -n -E "TODO|FIXME|XXX|HACK" -- "*.py" "*.ts" "*.ps1"`
- `git grep -n -E "@pytest\.mark\.(net|devnet)|pytestmark\s*=.*\b(net|devnet)\b" -- "tests/"` + `Select-String` em `tests/test_memecoins.py`
- Varredura Python read-only (`python -c`) em `tests/**/*.py` (338 arquivos, 335 com `test_*`, 3.221 casos, 26 skips) e nos cabeçalhos dos 51 relatórios `.md`

### 11.3 Commits Consultados

`7dd81f0`, `1648db5`, `9980292`, `75f70c2`, `00b0053`, `7f3a32a`, `5f32af9`, `ab4e779`, `ebb4d99`, `dda3a02`, `4e5cb02`, `2c767a2`, `1b7a16a`, `0ead6c5`, `8d42d12`, `3a09050`, `e8918ee`, `2f11a1d`, `8305d5a`, `57c2f70`, `8c2ed6f`, `a6a8c20`, `d1de739`, `3e5c997`, `385c997`, `bc88fc6`, `56937ca`, `da8a95a`, `c0878df`, `4b16667`, `910cd93`, `f03237f`, `a94c844`, `4367a78`, `76fbfec`, `0b9ae5c`, `c28ed6c`, `745ed45`.
