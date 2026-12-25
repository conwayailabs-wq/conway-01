# RELATÓRIO TÉCNICO DE AUDITORIA E ESTADO DE TESTES — CONWAY AUTONOMOUS AGENT (v3)

**Data do Relatório:** `2026-11-16`  
**Repositório:** `conway-autonomous-agent` (`https://gitlab.com/conway-core-group/conway-agent`)  
**Branch / HEAD locais observados:** `feat/cognitive-reasoning-index` (`670` commits em `HEAD`; `0` tags; último commit local: `745ed45` em `2026-11-16 04:24:36 +0000`)  
**Modo de Levantamento:** **SOMENTE LEITURA** (esta auditoria **NÃO executou** nenhum teste, build, linter ou script; nenhum arquivo existente foi editado).

> **Esclarecimento Crítico ("Sessão Anterior" × "Esta Auditoria"):**  
> Toda referência a execuções de `pytest` ou scripts (`claims_check.py`, `secret_scan.py`, `mainnet_readiness.py`) neste documento refere-se exclusivamente à **sessão de desenvolvimento anterior** registrada em `transcript.jsonl` (`2026-11-16 00:05Z–04:18Z`), **antes** do último commit `745ed45` (`04:24:36Z`) e **antes** desta auditoria somente-leitura. Além disso, o working tree atual contém `6` arquivos modificados; não é possível comprovar se o working tree já estava sujo durante aquelas rodadas (**NÃO COMPROVADO**).

---

## 1. Resumo Executivo

- **FATO — Dimensão do Repositório:** Projeto Python (`3.11`/`3.12`), TypeScript/Node.js e Rust com **338 arquivos `*.py` em `tests/`** (**335 suítes com 3.221 funções `def test_*` estáticas**, **26 marcações estáticas de skip** em 12 arquivos, e **3 arquivos auxiliares**: `conftest.py`, `fix2_helpers.py`, `strict_quote.py`), além de `ts_executor/test_dlmm_cli.ts`, `solana_8004/test_import.ts` e a crate Rust `native/conway_simd_accel`.
- **FATO — Execuções na Sessão de Desenvolvimento Anterior (`transcript.jsonl`):**
  - Foram executadas 18 rodadas parciais entre `00:08Z` e `04:17Z` de `2026-11-16` (Seção 6), além de `claims_check.py --strict` (`10 OK, 0 PENDING, 0 FAIL`), `secret_scan.py --tracked --allow-known` (`0 findings`) e `mainnet_readiness.py` (`10/10 PASS`).
  - As 9 rodadas consolidadas somam **691 casos `passed` (soma bruta com sobreposição comprovada)** + `15 deselected`. **Nenhuma delas garante o `HEAD` atual (`745ed45`)**, pois ocorreram antes de commits posteriores (`c28ed6c` às `04:18:42Z`, `745ed45` às `04:24:36Z`) ou envolvem os 6 arquivos com diff no working tree.
- **NÃO EXECUTADO NESTA AUDITORIA (exigiria execução):** Suíte integral dos 338 arquivos `pytest`, testes `-m net` / `-m devnet`, `cargo test`, `npx tsc --noEmit` / scripts TS, e `secret_scan.py --history`.
- **Informado pelo Usuário (não comprovado pelo repo local):** MR `!1` do GitLab e pipeline `#3071981545`. No `git log` local, `c28ed6c` é `perf(solana,llm): apply Solana skipPreflight+maxRetries=0 post-sim and Ollama q8_0 KV cache`, e o commit real do SIMD Rust é `c1409e1` (`2026-10-28`).

---

## 2. Integridade do Working Tree (`git status --ignored`, `git diff -w` e `--ignore-cr-at-eol`)

- **FATO — `git diff -w --stat` e `git diff --ignore-cr-at-eol --stat`:** Ambos retornam exatamente o mesmo resultado do `git diff --stat`:
  ```text
  agent_core/fluid_memory.py                 | 1 +
  docs/INSTITUTIONAL_ARCHITECTURE_DOSSIER.md | 1 +
  payment_service/x402_buyer.py              | 1 +
  scripts/conway_supervisor.ps1              | 2 +-
  tests/test_fluid_memory.py                 | 1 +
  tests/test_x402_buyer.py                   | 1 +
  6 files changed, 6 insertions(+), 1 deletion(-)
  ```
  **Conclusão Factual:** As alterações **NÃO são apenas CRLF** (persistem `6 insertions(+), 1 deletion(-)` mesmo com `-w` e `--ignore-cr-at-eol`). Se já existiam antes desta sessão é **NÃO COMPROVADO**.
- **FATO — Arquivos não rastreados de auditoria:** `RELATORIO_AUDITORIA_2026-11-16.md`, `RELATORIO_AUDITORIA_2026-11-16_v2.md`, `RELATORIO_AUDITORIA_2026-11-16_v3.md`.
- **FATO — Ignorados em disco (`git status --ignored`):** `.pytest_cache/`, `.hypothesis/`, `__pycache__/`, `.tmp/`, `.trunk/`, `.env*`, `.secrets/` (12 arq, conteúdo não lido), `.quantusafe/`, `conway*.db`, `agent_memory*.db`, `*.log`, `venv/`, `node_modules/`, `native/conway_simd_accel/target/`, `archive/`, `backup_12b5/`, `backups/`, `data/`, `docs/archive/`, `logs/`, `memory/`, `scratch/`, `solana-release/`, `temp_automaton/`, `scripts/_*.py`, `SOUL.md`.

---

## 3. Reconhecimento Técnico e Stack (Fase 1)

- **Python (`requirements.txt`, `requirements.lock`, `Dockerfile`, `pytest.ini`):** Python `3.11` (`python:3.11-slim` no `Dockerfile`; matriz `3.11`/`3.12` em `.github/workflows/tests.yml`). `pytest.ini` define `testpaths = tests`, `pythonpath = .`, `addopts = -m "not net and not devnet" --basetemp=.pytest_tmp`.
- **TypeScript (`ts_executor/package.json`, `solana_8004/package.json`):** `typescript ^5.9.3`/`^5.7.2`, `@solana/web3.js ^1.99.0`/`^1.95.8`, `@meteora-ag/dlmm ^1.9.14`, `@raydium-io/raydium-sdk-v2 ^0.2.85-alpha`, `@coral-xyz/anchor ^0.32.1`, `8004-solana ^0.8.0`.
- **Rust (`native/conway_simd_accel/Cargo.toml`):** `conway_simd_accel v0.1.0` (`edition = "2021"`, `cdylib` + `rlib`, `Cargo.lock` presente).
- **CI/CD:** `.github/workflows/` (`tests.yml`, `pylint.yml`, `python-app.yml`) e `.gitlab-ci.yml`.

---

## 4. Linha do Tempo Exata (`git log` — Fase 2)

| Fase | Data Exata (`git log` / doc) | Evidência (Hash / Arquivo) | Marco |
| :--- | :---: | :--- | :--- |
| **1. Primeiro Commit** | `2026-08-27` | `7dd81f0`, `1648db5` | Baseline Conway Solana + Pylint workflow (`Anonymo-777`). |
| **2. Capabilities & Auth** | `2026-08-30` a `2026-09-01` | `9980292`, `75f70c2`, `00b0053`, `7f3a32a`, `5f32af9`, `ab4e779` | Devnet read-only, RPC observability, operator auth, reconciliação, profit withdrawal fail-closed. |
| **3. Auditoria Sênior & Bugs** | `2026-09-21` | `AUDITORIA_SENIOR_2026.md`, `CRITICAL_BUGS_REPORT.md` | Avaliação `v0.13.0` (153 `test_*.py`), segredos em `.env`, rental duplicado, caps. |
| **4. Contenção, Docker & Signer** | `2026-09-28` a `2026-09-29` | `PHASE_EMERGENCY_*`, `PHASE_DOCKER_*`, `PHASE_SIGNER_*` | Contenção de self-coding, fix Docker build context, mapeamento signer `:8443`. |
| **5. Fases 2F & 2G** | `2026-09-28` (doc) / `2026-10-11` (`1cb9cd1`) | `1cb9cd1` (`docs/relatorios/PHASE_2F*`, `PHASE_2G*`) | `PHASE_2F_POST_AUDIT` datado internamente de `2026-09-28`; docs de `2F-FIX`, `2F-FINAL` e `2G` foram commitados juntos em `1cb9cd1` (`2026-10-11`). |
| **6. Auditoria Solana** | `2026-10-25` | `AUDITORIA_SOLANA.md` | 1 Crítica, 2 Altas, 5 Médias, 3 Baixas (off-chain Python + TS). |
| **7. Integração SIMD Rust** | `2026-10-28` | `c1409e1`, `a554430`, `58f0067` | `feat(simd): integrate Rust native AVX-512/AVX2 acceleration engine...` |
| **8. Remediação Blocos 1–4** | `2026-11-11` a `2026-11-14` | `ebb4d99`, `dda3a02`..`e8918ee`, `2f11a1d`, `8305d5a`, `d1de739` | `SEC-01`..`SEC-06`, `LIQ-01`, `QUAL-01`, `tests/audit_new/`, Dual-Rail (`310/310` em `2026-11-14`). |
| **9. Head Atual (`feat/cognitive-reasoning-index`)** | `2026-11-15` a `2026-11-16` | `3e5c997`..`c28ed6c` (`04:18Z`), `745ed45` (`04:24Z`) | x402 V2, Proof-of-Delivery, `x402_buyer`, `fluid_memory`, `skipPreflight+maxRetries=0` (`c28ed6c`), dossier (`745ed45`). |

---

## 5. Risco Próprio: `c28ed6c` (`skipPreflight=True` + `maxRetries=0`) e Envio Solana

- **FATO — `c28ed6c` (`2026-11-16 04:18:42 +0000`):**
  - `scripts/conway_supervisor.ps1:217-218`: `OLLAMA_KV_CACHE_TYPE="q8_0"` e `OLLAMA_FLASH_ATTENTION="1"`.
  - `scripts/execute_onchain_burn.py:125-130`: `sendTransaction` alterado para `skipPreflight: True, maxRetries: 0` após `simulateTransaction`.
- **FATO — Laço de confirmação/reenvio em `scripts/execute_onchain_burn.py:139-165`:** Existe um laço próprio após o `sendTransaction`: 12 tentativas (`time.sleep(2.5)`), consultando `getSignatureStatuses`, checando `getBlockHeight > last_valid_height` nas tentativas `(3, 6, 9)` e reenviando `sendTransaction` com `skipPreflight: True` caso ainda não confirmado.
- **FATO — Cobertura de testes:**
  - `tests/test_autonomous_burn_engine.py` e `tests/test_solana_hardening_improvements.py` **não verificam** `skipPreflight` nem `maxRetries` (`0` ocorrências no `git grep`).
  - `skills/memecoins/launch_executor.py:364,408` também usa `max_retries=0` (`skip_preflight=False` no 1º envio; `True` no reenvio), coberto em `tests/test_phase38_launch_executor.py:447`.
- **Risco:** Como `c28ed6c` foi o penúltimo commit (`04:18:42Z`) e não há teste unitário validando os novos parâmetros em `execute_onchain_burn.py`, a regressão desse comportamento não está coberta por asserções dedicadas.

---

## 6. Todas as Rodadas da Sessão Anterior (`transcript.jsonl` — `2026-11-16`)

*Nota: todas executadas na sessão de desenvolvimento anterior; nenhuma re-executada nesta auditoria.*

| Hora (UTC) | Rodada | Arquivos Exatos | Funções Estáticas | Resultado Observado |
| :---: | :--- | :--- | :---: | :--- |
| `00:08:57` | Deploy/Gateway/Docker/PG (4) | `test_oci_deploy_assets.py` (`4`), `test_audit_bloco3_web_gateway_metrics.py` (`8`), `test_docker_secret_hardening.py` (`13`), `test_database_postgres_wrapper.py` (`1`) | `26` | `72 passed in 35.65s` *(expansão via `@pytest.mark.parametrize("rel", SECRET_PATHS/RUNTIME_PATHS)` em `test_docker_secret_hardening.py:156,171`)* |
| `00:18:22` | Solana Hardening + OCI (2) | `test_solana_hardening_improvements.py` (`2`), `test_oci_deploy_assets.py` (`4`) | `6` | `6 passed in 23.60s` |
| `00:38:11` | Segurança/Signer/Reconc. (6) | `test_signer_policy_production.py` (`14`), `test_signer_policy_tx_totals_and_quorum.py` (`22`), `test_rate_limit_loopback_security.py` (`2`), `test_daily_reconciliation_ledger.py` (`7`), `test_payment_reconciliation.py` (`24`), `test_reconciliation_wallet_binding.py` (`3`) | `72` | `80 passed in 57.82s` |
| `00:40:19` | Scheduler + Memecoins (9) | `test_mainnet_scheduler_authority.py`, `test_phase2g_scheduler_repo.py`, `test_scheduler_handlers.py`, `test_memecoins.py`, `test_memecoin_launcher.py`, `test_launches_fallback.py`, `test_phase2f_launch_authority.py`, `test_phase38_launch_executor.py`, `test_raydium_cpmm_launcher.py` | `97` (`15` `-m net`) | `95 passed, 15 deselected in 87.08s` |
| `00:43:27` | x402 (6 suítes) | `test_x402_v2_hardening.py` (`3`), `test_x402_conformance.py` (`11`), `test_x402_exact_facilitator.py` (`37`), `test_x402_lightning.py` (`5`), `test_x402_mainnet_receipt.py` (`7`), `test_x402_payment_receipt_schema.py` (`6`) | **`69`** | `109 passed in 44.37s` *(parametrização em `x402_exact_facilitator` / `conformance`)* |
| `00:47:02` | `tests/audit_new/` (5) | Todos os 5 arquivos em `tests/audit_new/` | `62` | `62 passed in 35.34s` |
| `01:20:05` | Runtime/V2/OCI/Scheduler (4) | `test_runtime_bugfixes.py`, `test_x402_v2_hardening.py`, `test_oci_deploy_assets.py`, `test_mainnet_scheduler_authority.py` | `19` | `19 passed in 10.01s` |
| `01:42:01` | x402 Delivery/V2/Conf. (3) | `test_x402_delivery_attestation.py`, `test_x402_v2_hardening.py`, `test_x402_conformance.py` | `17` | `17 passed in 12.64s` |
| `02:53:58` | Rigor/Sec/Gateway (3) | `audit_new/test_phase5_solana_monero_x402_rigor.py`, `audit_new/test_phase2_security.py`, `test_audit_bloco3_web_gateway_metrics.py` | `47` | `47 passed in 58.23s` |
| `02:56:35` | Onboarding + CRI + PQ (8) | `test_miner_onboarding_pipeline.py`, `test_scripts_rpc_url_redacted.py`, `test_task_description_injection_r7.py`, `test_cognitive_cost.py`, `test_cognitive_economic_integration.py`, `test_cognitive_reasoning_index.py`, `test_phase14_production_cognitive_ops.py`, `test_routes_cognitive.py` | `84` | `104 passed in 315.65s` |
| `03:03:05` | Rate-limit + Runtime (2) | `test_rate_limit_loopback_security.py`, `test_runtime_bugfixes.py` | `5` | `5 passed in 12.70s` |
| `03:10:26` | `audit_new/` + hardening (9) | `tests/audit_new/` (5), `test_runtime_bugfixes.py`, `test_x402_delivery_attestation.py`, `test_solana_hardening_improvements.py`, `test_oci_deploy_assets.py` | `74` | `74 passed` + `claims_check --strict` (`10 OK`) + `secret_scan --tracked --allow-known` (`0`) |
| `03:14:15` | Autonomia/IQ/Policy/Skills (11) | `test_agent_iq_system_orchestration.py`, `test_agent_iq_profit_and_tech_map.py`, `test_autonomous_loop.py`, `test_autonomy_guardrails.py`, `test_policy_engine.py`, `test_autonomous_burn_engine.py`, `test_phase38_autonomous_propose.py`, `test_phase39_autonomous_remit.py`, `test_knowledge_skills.py`, `test_lesson_skills.py`, `test_learned_skill_injection_r26.py` | `110` | `146 passed` |
| `03:22:38` | Rigor + Bloco3 (2) | `audit_new/test_phase5_solana_monero_x402_rigor.py`, `test_audit_bloco3_web_gateway_metrics.py` | `17` | Executado antes de `48f070a` (exit `0`) |
| `03:41:26` | x402 Buyer/Delivery/V2 (3) | `test_x402_buyer.py`, `test_x402_delivery_attestation.py`, `test_x402_v2_hardening.py` | `9` | `9 passed in 6.93s` |
| `03:45:08` | Skills + Delivery (3) | `test_lesson_skills.py`, `test_knowledge_skills.py`, `test_x402_delivery_attestation.py` | `21` | `23 passed in 29.02s` |
| `03:48:19` | Scheduler + Runtime (3) | `test_mainnet_scheduler_authority.py`, `test_phase2g_scheduler_repo.py`, `test_runtime_bugfixes.py` | `20` | Executado antes de `4367a78` (exit `0`) |
| `03:56:23` | Memória Fluida (1) | `test_fluid_memory.py` | `2` | `2 passed in 2.51s` |
| `04:08:32` | Fulfillment/Delivery/Rigor (3) | `test_work_fulfillment.py`, `test_x402_delivery_attestation.py`, `audit_new/test_phase5_solana_monero_x402_rigor.py` | `19` | `19 passed in 19.89s` |
| `04:17:36` | Solana Hardening + Rigor (2) | `test_solana_hardening_improvements.py`, `audit_new/test_phase5_solana_monero_x402_rigor.py` | `11` | `11 passed in 10.30s` |

---

## 7. Os 15 Testes `deselected` (`-m net` / `-m devnet`)

**FATO:** `pytest.ini:11` define `-m "not net and not devnet"`. O único arquivo com marcador `net`/`devnet` encontrado em `tests/` é `tests/test_memecoins.py:10` (`pytestmark = pytest.mark.net`), contendo exatamente estas **15 funções**:
`test_fetch_new_launches_returns_dict` (`L21`), `test_detect_launches_returns_dict_or_error` (`L25`), `test_price_is_dict` (`L31`), `test_analyze_invalid_mint_returns_dict` (`L36`), `test_analyze_valid_mint_shape` (`L40`), `test_detect_new_launches_returns_dict_or_error` (`L46`), `test_report_shape_on_invalid_mint` (`L51`), `test_report_shape_on_valid_mint` (`L56`), `test_whale_tracking_returns_dict` (`L62`), `test_liquidity_returns_dict` (`L67`), `test_trending_endpoint` (`L74`), `test_snipe_endpoint` (`L80`), `test_analyze_endpoint_invalid` (`L86`), `test_analyze_endpoint_valid_shape` (`L90`), `test_report_endpoint` (`L94`).

---

## 8. Confirmação de `TODO` / `FIXME` / `XXX` / `HACK`

**FATO:** `git grep -n -E "TODO|FIXME|XXX|HACK" -- "*.py" "*.ts" "*.ps1"` retornou apenas `guardrails.py:24` (`# filtradas por agent_id. Antes, SUM(amount) agregava TODOS os agentes —`), **falso positivo** por `"TODOS"` conter `"TODO"`. Total real: **`0`**.

---

## 9. Inventário Completo dos 51 Relatórios de Auditoria / Segurança

- **Contagem exata (`18*2 + 4 + 6 + 5 = 51`):**
  - **18 pares espelhados (raiz + `docs/relatorios/`, total 36 arquivos):** `PHASE_2F_FINAL_ADVERSARIAL_CLOSURE_REPORT.md`, `PHASE_2F_FIX_FINANCIAL_AUTHORITY_REPAIR_REPORT.md`, `PHASE_2F_POST_AUDIT_TEST_ISOLATION_REPORT.md`, `PHASE_2G_FINAL_ARCHITECTURE_SPEC.md`, `PHASE_2G_FORENSIC_ARCHITECTURE_REPORT.md`, `PHASE_2G_STEP1_REPORT.md`, `PHASE_2G_STEP2_REPORT.md`, `PHASE_2G_STEP3_REPORT.md`, `PHASE_2G_STEP_1_VERIFIED.md`, `PHASE_EMERGENCY_CONTAINMENT_FINAL_REPORT.md`, `PHASE_EMERGENCY_CONTAINMENT_REPORT.md`, `PHASE_SECURITY_POST_ROTATION_VERIFICATION.md`, `PHASE_SIGNER_FORENSIC_AUTHORITY_REPORT.md`, `PHASE_SIGNER_HARDENING_POST_ROTATION_REPORT.md`, `PHASE_SIGNER_TOKEN_ROTATION_REPORT.md`, `PLANO_ORGANIZACAO_COMPLETO.md`, `RESUMO_ORGANIZACAO.md`, `TESTE_AGENTE_RESULTADO.md`.
  - **4 exclusivos da raiz (excluindo `RELATORIO_AUDITORIA_2026-11-16*.md`):** `AUDITORIA_SOLANA.md`, `CRITICAL_BUGS_REPORT.md`, `PHASE_SECURITY_SECRET_REMEDIATION_REPORT.md`, `SECURITY.md`.
  - **6 exclusivos de `docs/relatorios/`:** `AUDITORIA_SENIOR_2026.md`, `PHASE_2G_STEP4_REPORT.md`, `PHASE_DOCKER_FORENSIC_HARDENING_REPORT.md`, `PHASE_EMERGENCY_AUTO_START_FORENSIC_REPORT.md`, `PHASE_SIGNER_HARDENING_POST_ROTATION_FINAL.md`, `PHASE_SIGNER_HARDENING_POST_ROTATION_VERIFICATION.md`.
  - **5 em `reports/`:** `00_inventory.md`, `01_claims_ledger.md`, `02_standards_study.md`, `03_test_results_matrix.md`, `99_improvement_plan.md`.

---

## 10. Tabela Consolidada de Achados e Status Atual

### 10.1 Achados `SEC-*`, `SYNC-01`, `OPS-01`, `LIQ-01`, `QUAL-01`

| ID | Severidade | Arquivo / Linha | Descrição | Status | Commit |
| :--- | :---: | :--- | :--- | :---: | :--- |
| **`SEC-01`** | Crítica (P0) | `payment_service/lightning_receipts.py:48-76`, `api/routes_x402.py:67-93` | Preimage Lightning aceito com `expected_payment_hash=None` | **CORRIGIDO** | `4e5cb02` (`2026-11-12`) |
| **`SEC-02`** | Crítica (P0) | `api/routes_storefront_api.py:535-660` | Mock em `/api/x402/cards/native/settle` sem `verify_receipt()` | **CORRIGIDO** | `2c767a2` (`2026-11-12`) |
| **`SEC-03`** | Crítica (P0) | `scripts/conway_supervisor.ps1`, `scripts/public_gateway.py` | Token Cloudflare hardcoded e bypass do gateway `:8787`. **Ressalva:** token antigo pode persistir no histórico Git; rotação externa é **não verificável** localmente; `secret_scan.py --history` **NÃO foi executado**. | **CORRIGIDO NO CÓDIGO** *(histórico/rotação não verificados)* | `dda3a02` (`2026-11-12`) |
| **`SEC-04`/`07`** | Alta (P1) | `security/pq_passport.py`, `miner_onboarding/onboarding_service.py` | Passaporte PQ SHA-256 sem FIPS 204 e revogação | **CORRIGIDO** | `1b7a16a` (`2026-11-12`) |
| **`SEC-05`** | Alta (P0/P1) | `miner_onboarding/onboarding_service.py`, `models.py`, `pricing_policy.py` | Race US$ 20, share trivial, oráculo XMR, reorg P2Pool | **CORRIGIDO** | `0ead6c5` (`2026-11-12`) |
| **`SEC-06`/`09`** | Média (P1) | `api/routes_control.py:46-61` | Kill-switch não cancelava `RUNNING`/`QUEUED` nem loop | **CORRIGIDO** | `8d42d12` (`2026-11-12`) |
| **`LIQ-01`** | Funcional/Seg. | `economic_core/institutional_liquidity_sync.py` | Monero PoW → x402 → Multisig 2-de-2 / `BurnChecked` | **CORRIGIDO / IMPL.** | `3a09050` (`2026-11-12`) |
| **`QUAL-01`/`OPS-01`** | Média (P2) | `requirements.lock`, `ts_executor/package-lock.json`, `Cargo.lock` | Lockfiles com hashes SHA-256 e allowlist loopback/RPC | **CORRIGIDO** | `e8918ee` (`2026-11-12`) |
| **`SYNC-01`** | Média (P1) | `main.py`, `api/storefront_page.py`, `docs/public_claims.json` | Dessincronização de métricas on-chain | **CORRIGIDO** | Bloco 4 (`2026-11-14`) |

### 10.2 Achados de `AUDITORIA_SOLANA.md` (`2026-10-25`) — Verificados no Código Atual

| ID | Severidade | Arquivo Original → Atual | Evidência Factual no Código Atual | Status |
| :--- | :---: | :--- | :--- | :--- |
| **`CRÍTICA-01`** | Crítica | `payment_service/x402_native_card_protocol.py` *(nunca existiu no histórico Git alcançável — `git log --diff-filter=D` vazio)* → `api/routes_storefront_api.py:535-660` & `miner_onboarding/onboarding_service.py:433-475` | `CONWAY_SECURITY_SALT`, `conway-autonomous-card-salt-2026`, `stored_pan` e `stored_cvv` **não existem** no código atual (`git grep`). Em `routes_storefront_api.py:535-652`, `/settle` exige verificação on-chain (`tests/test_native_card_multirail.py` valida `/order` e `/settle` nos 3 trilhos com `409` replay e `402` falha). **Porém**, `miner_onboarding/onboarding_service.py:433-475` ainda gera `full_pan = f"402019{miner_digest[24:34]}"` e grava `cvv="777"` em `x402_native_agent_cards` (dados sintéticos de cartão virtual). | **PARCIAL** *(módulo antigo ausente; persistência sintética de `full_pan`/`"777"` em `onboarding_service.py`)* |
| **`ALTA-01`** | Alta | `payment_service/work_receipts.py:137-141` | Memo obrigatório sempre exigido (`memo_mismatch` se ausente). | **CORRIGIDO** |
| **`ALTA-02`** | Alta | `api/routes_cartorio.py` *(nunca existiu no histórico Git alcançável)* → `api/routes_storefront_api.py:125-257` | Rotas gratuitas de emissão inexistentes. `routes_storefront_api.py:221-257` expõe `/api/cartorio/ledger` sobre `raw_entries` **estático/fixo** (`NOTARY-BLOCK-001..003`, hash SHA3-256 calculado em runtime) e `/lookup/{query}` read-only em `sovereign_agent_passports`. | **PARCIAL / REMOVIDO** *(emissão ausente; ledger público usa 3 registros fixos)* |
| **`MÉDIA-01`** | Média | `payment_service/x402_native_card_protocol.py:361` → `work_receipts.py:179` | Arquivo original inexistente; verificação delegada a `payment_service/reconciliation.py:_rpc_get_transaction` (parâmetro interno não lido). | **ARQUIVO ORIGINAL INEXISTENTE** |
| **`MÉDIA-02`** | Média | `api/routes_x402.py:826` & `api/routes_storefront_api.py:536,603` | `settle_native_card` (`async def`) e `request_work` chamam `verify_receipt()` síncrono diretamente. | **PENDENTE** |
| **`MÉDIA-03`** | Média | `api/routes_x402.py` | `_CLIENT_RATE_LIMITS` / `PYTEST_CURRENT_TEST` ausentes em `L665-965` (rate limit em `security/rate_limit.py`). | **PARCIAL / MOVIDO** |
| **`MÉDIA-04`** | Média | `api/routes_x402_native_cards.py` → `api/routes_storefront_api.py:558` | `settle_native_card` aceita `agent_id` sem desafio-resposta Ed25519. | **PENDENTE** |
| **`MÉDIA-05`** | Média | `payment_service/work_receipts.py:167` & `api/routes_storefront_api.py:409-442` | `work_receipts.py:167` calcula micro-USDC; caminho **SOL/lamports** em `_verify_sol_card_receipt` (`routes_storefront_api.py:417`) usa oráculo dinâmico `quote_sol_lamports(int(round(total_usd * 1_000_000)))` (não mais US$ 160 hardcoded). | **CORRIGIDO** (`385c997`, `56937ca`) |
| **`BAIXA-01/02`** | Baixa | `x402_native_card_protocol.py:552`, `routes_x402_native_cards.py:63` | Arquivos originais inexistentes no repositório. | **REMOVIDO** |
| **`BAIXA-03`** | Baixa | `solana_8004/register_8004_conway.ts:227-228` | `const opKeypair = Keypair.fromSecretKey(signer.secretKey);` permanece idêntico. | **PENDENTE** |

---

## 11. Inventário Completo por Arquivo (`tests/` — 338 arquivos `.py` + TS/Rust)

> **Notas:** `Tipo (INFERÊNCIA)` é deduzido do caminho/nome. `Funções test_* (estático)` conta `def test_` no arquivo (runtime `passed` pode ser maior por `@pytest.mark.parametrize`/Hypothesis). **Todas** as rodadas da sessão anterior estão marcadas quanto à validade frente ao `HEAD` (`745ed45`).

### 11.1 Parte A — `tests/audit_new/` e `tests/test_a*` até `tests/test_m*` (133 arquivos)

| Caminho | Tipo (INFERÊNCIA) | Módulo Coberto | Funções `test_*` (estático) | Skips | Estado | Evidência de Execução | Data | Rodou antes/depois do último commit relevante |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- | :---: | :--- |
| `tests/audit_new/agent_redteam/test_phase4_agent_redteam.py` | segurança/red-team | `phase4_agent_redteam` | 10 | 0 | PASSOU (sessão anterior) | `00:48` (`62 passed`), `03:10` (`74 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/audit_new/test_phase2_security.py` | segurança | `phase2_security` | 30 | 0 | PASSOU (sessão anterior) | `00:48` (`62`), `02:55` (`47`), `03:10` (`74`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/audit_new/test_phase3_quality.py` | segurança | `phase3_quality` | 8 | 0 | PASSOU (sessão anterior) | `00:48` (`62 passed`), `03:10` (`74 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/audit_new/test_phase5_solana_monero_x402_rigor.py` | segurança | `phase5_solana_monero_x402_rigor` | 9 | 0 | PASSOU (sessão anterior) | `00:48`, `03:10`, `04:08` (`19`), `04:17` (`11`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 04:17; antes de c28ed6c 04:18 e HEAD 04:24) |
| `tests/audit_new/test_sync_and_gateway.py` | segurança | `sync_and_gateway` | 5 | 0 | PASSOU (sessão anterior) | `00:48` (`62 passed`), `03:10` (`74 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_accounting.py` | unitário/módulo | `accounting` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent.py` | unitário/módulo | `agent` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_brain_config.py` | unitário/módulo | `agent_brain_config` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_core.py` | unitário/módulo | `agent_core` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_deep_protocol_and_security.py` | segurança | `agent_deep_protocol_and_security` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_e2e_resilience_and_security.py` | segurança | `agent_e2e_resilience_and_security` | 6 | 2 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 2 skips) | — | NÃO EXECUTADO |
| `tests/test_agent_frontier_evals.py` | unitário/módulo | `agent_frontier_evals` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_iq_profit_and_tech_map.py` | unitário/módulo | `agent_iq_profit_and_tech_map` | 6 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_agent_iq_system_orchestration.py` | unitário/módulo | `agent_iq_system_orchestration` | 14 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_agent_production_hardening_evals.py` | segurança | `agent_production_hardening_evals` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_treasury_signer_and_observability.py` | segurança | `agent_treasury_signer_and_observability` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_anchor_gas_unified_ledger_r4.py` | unitário/módulo | `anchor_gas_unified_ledger_r4` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_api.py` | unitário/módulo | `api` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_app_multisig_binding.py` | segurança | `app_multisig_binding` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_approve_operation_binding.py` | unitário/módulo | `approve_operation_binding` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_arbitrage_executor.py` | unitário/módulo | `arbitrage_executor` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_audit_bloco1_runtime_fixes.py` | segurança | `audit_bloco1_runtime_fixes` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | `reports/03_test_results_matrix.md` | `2026-11-14` | NÃO EXECUTADO |
| `tests/test_audit_bloco2_ts_and_security.py` | segurança | `audit_bloco2_ts_and_security` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | `reports/03_test_results_matrix.md` | `2026-11-14` | NÃO EXECUTADO |
| `tests/test_audit_bloco3_web_gateway_metrics.py` | segurança | `audit_bloco3_web_gateway_metrics` | 8 | 0 | PASSOU (sessão anterior) | `00:08` (`72`), `02:55` (`47`), `03:22` | `2026-11-16` | NÃO GARANTE HEAD (rodou 03:22; commits até 04:24) |
| `tests/test_authorized_real_work.py` | unitário/módulo | `authorized_real_work` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_auto_executor.py` | unitário/módulo | `auto_executor` | 9 | 1 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 1 skip) | — | NÃO EXECUTADO |
| `tests/test_automaton_mainnet_mode.py` | unitário/módulo | `automaton_mainnet_mode` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_automaton_parity_gaps.py` | unitário/módulo | `automaton_parity_gaps` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_autonomous_burn_engine.py` | unitário/módulo | `autonomous_burn_engine` | 4 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_autonomous_loop.py` | unitário/módulo | `autonomous_loop` | 21 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_autonomy_guardrails.py` | segurança | `autonomy_guardrails` | 14 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_autonomy_health_window.py` | unitário/módulo | `autonomy_health_window` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_backup_restore.py` | unitário/módulo | `backup_restore` | 18 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_balance_provenance_l6.py` | unitário/módulo | `balance_provenance_l6` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_block1_closure.py` | unitário/módulo | `block1_closure` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_block3_singleton.py` | unitário/módulo | `block3_singleton` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_block5_devnet_soak.py` | e2e/integração | `block5_devnet_soak` | 4 | 2 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 2 skips) | — | NÃO EXECUTADO |
| `tests/test_block6_8_readiness_economics_selfcoding.py` | unitário/módulo | `block6_8_readiness_economics_selfcoding` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_brand_guard.py` | segurança | `brand_guard` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_bug_bounty.py` | unitário/módulo | `bug_bounty` | 18 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_bug_bounty_submission.py` | unitário/módulo | `bug_bounty_submission` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_business.py` | unitário/módulo | `business` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_catalog_auto_delivery.py` | e2e/integração | `catalog_auto_delivery` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_catalog_client_auth.py` | unitário/módulo | `catalog_client_auth` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_catalog_operator_auth_h1.py` | unitário/módulo | `catalog_operator_auth_h1` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_catalog_truth.py` | unitário/módulo | `catalog_truth` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_client_acceptance.py` | unitário/módulo | `client_acceptance` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_cognitive_cost.py` | unitário/módulo | `cognitive_cost` | 17 | 0 | PASSOU (sessão anterior) | `02:56` glob `*cognitive*.py` (`104 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_cognitive_economic_integration.py` | integração | `cognitive_economic_integration` | 7 | 0 | PASSOU (sessão anterior) | `02:56` glob `*cognitive*.py` (`104 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_cognitive_reasoning_index.py` | unitário/módulo | `cognitive_reasoning_index` | 8 | 0 | PASSOU (sessão anterior) | `02:56` glob `*cognitive*.py` (`104 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_colony_governance.py` | unitário/módulo | `colony_governance` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_config_no_duplicate_attrs_cf1.py` | unitário/módulo | `config_no_duplicate_attrs_cf1` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_conway_mint_resolution.py` | unitário/módulo | `conway_mint_resolution` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_crash_recovery.py` | unitário/módulo | `crash_recovery` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_creator_goal.py` | unitário/módulo | `creator_goal` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_credits.py` | unitário/módulo | `credits` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_credits_topup_mainnet_r20.py` | unitário/módulo | `credits_topup_mainnet_r20` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_daily_cap_policy_engine_db2.py` | unitário/módulo | `daily_cap_policy_engine_db2` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_daily_reconciliation_ledger.py` | unitário/módulo | `daily_reconciliation_ledger` | 7 | 0 | PASSOU (sessão anterior) | `00:38` Segurança/Reconc. (`80 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:38) |
| `tests/test_database_postgres_wrapper.py` | unitário/módulo | `database_postgres_wrapper` | 1 | 0 | PASSOU (sessão anterior) | `00:08` Deploy/Gateway (`72 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:08; antes de 21 commits em 2026-11-16) |
| `tests/test_devnet_observer.py` | unitário/módulo | `devnet_observer` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_devnet_prep.py` | unitário/módulo | `devnet_prep` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_devnet_send_outcome_l5.py` | unitário/módulo | `devnet_send_outcome_l5` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_docker_secret_hardening.py` | segurança | `docker_secret_hardening` | 13 | 2 | PASSOU (sessão anterior) | `00:08` Deploy/Gateway (`72 passed`; 2 skips) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:08; antes de 21 commits em 2026-11-16) |
| `tests/test_e2e_economic_validation.py` | e2e/integração | `e2e_economic_validation` | 21 | 2 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 2 skips) | — | NÃO EXECUTADO |
| `tests/test_earn_skills.py` | unitário/módulo | `earn_skills` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_eco01_insufficient_funds.py` | unitário/módulo | `eco01_insufficient_funds` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_economic_core.py` | unitário/módulo | `economic_core` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_economic_invariants.py` | unitário/módulo | `economic_invariants` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_economist.py` | unitário/módulo | `economist` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_economy.py` | unitário/módulo | `economy` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_family.py` | unitário/módulo | `family` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_financial_integrity_2026_10.py` | unitário/módulo | `financial_integrity_2026_10` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_fix1_not_tradable_writeoff.py` | unitário/módulo | `fix1_not_tradable_writeoff` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_fix2_incinerator.py` | unitário/módulo | `fix2_incinerator` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_fix2_incinerator_fees.py` | unitário/módulo | `fix2_incinerator_fees` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_fluid_memory.py` | unitário/módulo | `fluid_memory` | 2 | 0 | PASSOU (sessão anterior) | `03:56` Memória Fluida (`2 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 03:56; working tree sujo em fluid_memory.py e test_fluid_memory.py) |
| `tests/test_forecasting.py` | unitário/módulo | `forecasting` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_forensic_audit.py` | segurança | `forensic_audit` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_free_llm_awareness.py` | unitário/módulo | `free_llm_awareness` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_frontend_integrity.py` | unitário/módulo | `frontend_integrity` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_gas_refill.py` | unitário/módulo | `gas_refill` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_gas_refill_spend_caps.py` | unitário/módulo | `gas_refill_spend_caps` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_heartbeat.py` | unitário/módulo | `heartbeat` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_idempotency.py` | unitário/módulo | `idempotency` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_income_learner.py` | unitário/módulo | `income_learner` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_init_db_preserves_task_authorizations_db1.py` | unitário/módulo | `init_db_preserves_task_authorizations_db1` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_internal_market.py` | unitário/módulo | `internal_market` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_jito_bundle_safety.py` | unitário/módulo | `jito_bundle_safety` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_knowledge_skills.py` | unitário/módulo | `knowledge_skills` | 10 | 0 | PASSOU (sessão anterior) | `03:14` (`146`), `03:45` (`23 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_launches_fallback.py` | unitário/módulo | `launches_fallback` | 8 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:40) |
| `tests/test_learn1_trade_memory.py` | unitário/módulo | `learn1_trade_memory` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_learned_skill_injection_r26.py` | unitário/módulo | `learned_skill_injection_r26` | 7 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_learner_export_flags_r7.py` | unitário/módulo | `learner_export_flags_r7` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_learning_anchor.py` | unitário/módulo | `learning_anchor` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_legacy_transfer_gate_l1.py` | unitário/módulo | `legacy_transfer_gate_l1` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_lesson_skills.py` | unitário/módulo | `lesson_skills` | 8 | 0 | PASSOU (sessão anterior) | `03:14` (`146`), `03:45` (`23 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_liquidity_truth.py` | unitário/módulo | `liquidity_truth` | 20 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_listener.py` | unitário/módulo | `listener` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_listener_pagination_p1.py` | unitário/módulo | `listener_pagination_p1` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_listener_transient_cap_p3.py` | unitário/módulo | `listener_transient_cap_p3` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_livestream_chat_memory_m3.py` | e2e/integração | `livestream_chat_memory_m3` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_livestream_cpu_chat.py` | e2e/integração | `livestream_cpu_chat` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_livestream_injection_i1.py` | e2e/integração | `livestream_injection_i1` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_llm.py` | unitário/módulo | `llm` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_llm_integration.py` | integração | `llm_integration` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_llm_prompt_context.py` | unitário/módulo | `llm_prompt_context` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_llm_tool_offer.py` | unitário/módulo | `llm_tool_offer` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_loop_detector.py` | unitário/módulo | `loop_detector` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_loop_detector_patterns_r5_r6.py` | unitário/módulo | `loop_detector_patterns_r5_r6` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_lp_farming_guards.py` | segurança | `lp_farming_guards` | 13 | 1 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 1 skip) | — | NÃO EXECUTADO |
| `tests/test_mainnet_cashbox.py` | unitário/módulo | `mainnet_cashbox` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_mainnet_gate_operator_auth.py` | unitário/módulo | `mainnet_gate_operator_auth` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_mainnet_live_env_template.py` | e2e/integração | `mainnet_live_env_template` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_mainnet_local_signing_refused.py` | unitário/módulo | `mainnet_local_signing_refused` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_mainnet_receive_only.py` | unitário/módulo | `mainnet_receive_only` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_mainnet_scheduler_authority.py` | unitário/módulo | `mainnet_scheduler_authority` | 9 | 0 | PASSOU (sessão anterior) | `00:40` (`95`), `01:20` (`19`), `03:48` | `2026-11-16` | NÃO GARANTE HEAD (rodou 03:48; main.py commitado 03:49) |
| `tests/test_mainnet_wallet_identity_sync.py` | unitário/módulo | `mainnet_wallet_identity_sync` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_market_signal_skill.py` | unitário/módulo | `market_signal_skill` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_memecoin_launcher.py` | unitário/módulo | `memecoin_launcher` | 7 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:40) |
| `tests/test_memecoins.py` | unitário/módulo (`-m net`) | `memecoins` | 15 | 0 | DESELECTED (`-m net`) | `00:40` Scheduler+Memecoins (`15 deselected`) | `2026-11-16` | DESELECTED (-m net às 00:40) |
| `tests/test_memory_injection_r7.py` | unitário/módulo | `memory_injection_r7` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_memory_soul.py` | unitário/módulo | `memory_soul` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_metering.py` | unitário/módulo | `metering` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_micro_capital.py` | unitário/módulo | `micro_capital` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_miner_onboarding_pipeline.py` | integração | `miner_onboarding_pipeline` | 9 | 0 | PASSOU (sessão anterior) | `02:56` Onboarding+CRI+PQ (`104 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_mock_process_gate.py` | unitário/módulo | `mock_process_gate` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_mock_watchdog_zero_shell.py` | unitário/módulo | `mock_watchdog_zero_shell` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_money_integrity.py` | unitário/módulo | `money_integrity` | 25 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_monthly_spend_window.py` | unitário/módulo | `monthly_spend_window` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_multisig_amount_validation.py` | segurança | `multisig_amount_validation` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_multisig_canonical_keys_m1.py` | segurança | `multisig_canonical_keys_m1` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_multisig_valid_keys_m2.py` | segurança | `multisig_valid_keys_m2` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |

### 11.2 Parte B — `tests/test_n*` até `tests/test_z*` e Auxiliares (205 arquivos)

| Caminho | Tipo (INFERÊNCIA) | Módulo Coberto | Funções `test_*` (estático) | Skips | Estado | Evidência de Execução | Data | Rodou antes/depois do último commit relevante |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- | :---: | :--- |
| `tests/test_native_card_multirail.py` | unitário/módulo | `native_card_multirail` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_network_digest.py` | unitário/módulo | `network_digest` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_network_lock.py` | unitário/módulo | `network_lock` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_network_mainnet_detection_n1.py` | unitário/módulo | `network_mainnet_detection_n1` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_network_split_consistency.py` | unitário/módulo | `network_split_consistency` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_no_local_llm.py` | unitário/módulo | `no_local_llm` | 22 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_no_remote_skill_install_r26.py` | unitário/módulo | `no_remote_skill_install_r26` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_observation_injection_filter.py` | unitário/módulo | `observation_injection_filter` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_oci_deploy_assets.py` | unitário/módulo | `oci_deploy_assets` | 4 | 0 | PASSOU (sessão anterior) | `00:08` (`72`), `01:20` (`19`), `03:10` (`74`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 03:10; working tree sujo + commits até 04:24) |
| `tests/test_offline_multisig_protocol.py` | segurança | `offline_multisig_protocol` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_ollama_sandbox_cycle.py` | unitário/módulo | `ollama_sandbox_cycle` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_ops_briefing.py` | unitário/módulo | `ops_briefing` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_ops_directive.py` | unitário/módulo | `ops_directive` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_own_token.py` | unitário/módulo | `own_token` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_own_token_skills.py` | unitário/módulo | `own_token_skills` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_owner_withdrawal_autonomous_cap.py` | unitário/módulo | `owner_withdrawal_autonomous_cap` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_payment_reconciliation.py` | unitário/módulo | `payment_reconciliation` | 24 | 0 | PASSOU (sessão anterior) | `00:38` Segurança/Reconc. (`80 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:38) |
| `tests/test_payment_transient_rpc_p2.py` | unitário/módulo | `payment_transient_rpc_p2` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase10_observer.py` | integração | `phase10_observer` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase11a_economic_repair.py` | integração | `phase11a_economic_repair` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase11b_security.py` | segurança | `phase11b_security` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase11b_soak.py` | e2e/integração | `phase11b_soak` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase13s_recovery_audit.py` | segurança | `phase13s_recovery_audit` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase13t_adversarial.py` | segurança/red-team | `phase13t_adversarial` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase14_production_cognitive_ops.py` | integração | `phase14_production_cognitive_ops` | 30 | 1 | PASSOU (sessão anterior) | `02:56` glob `*cognitive*.py` (`104 passed`; 1 skip estático) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_phase16a_devnet_capability.py` | integração | `phase16a_devnet_capability` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase16c_rpc_observability.py` | integração | `phase16c_rpc_observability` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase17_devnet_stress.py` | integração | `phase17_devnet_stress` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase18b_sol_transfer.py` | integração | `phase18b_sol_transfer` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase18c_security_gate.py` | segurança | `phase18c_security_gate` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase18d_devnet_spending_preflight.py` | integração | `phase18d_devnet_spending_preflight` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase18e1_controlled_devnet_preflight.py` | integração | `phase18e1_controlled_devnet_preflight` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase18f_human_approval_ui.py` | integração | `phase18f_human_approval_ui` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase19b_human_approval_ui_forensics.py` | integração | `phase19b_human_approval_ui_forensics` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase19c_transaction_lifecycle.py` | integração | `phase19c_transaction_lifecycle` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase19d_wallet_blocker_repairs.py` | integração | `phase19d_wallet_blocker_repairs` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase20_devnet_autonomy.py` | integração | `phase20_devnet_autonomy` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase21c_devnet_real_backend_preparation.py` | integração | `phase21c_devnet_real_backend_preparation` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase21d_devnet_wallet_preflight.py` | integração | `phase21d_devnet_wallet_preflight` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase21f_explicit_devnet_autonomy.py` | integração | `phase21f_explicit_devnet_autonomy` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase25_cognition.py` | integração | `phase25_cognition` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase26_self_reflection.py` | integração | `phase26_self_reflection` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase27_plan_policy.py` | integração | `phase27_plan_policy` | 26 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase29_runtime.py` | integração | `phase29_runtime` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase2a_financial_truth.py` | integração | `phase2a_financial_truth` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase2c_gas_refill_execution_gate.py` | integração | `phase2c_gas_refill_execution_gate` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase2d_execution_boundary.py` | integração | `phase2d_execution_boundary` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase2d_fix_remaining_bypasses.py` | integração | `phase2d_fix_remaining_bypasses` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase2f_idempotency.py` | integração | `phase2f_idempotency` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2F_FINAL_ADVERSARIAL_CLOSURE_REPORT.md` | Out/2026 | NÃO EXECUTADO |
| `tests/test_phase2f_launch_authority.py` | integração | `phase2f_launch_authority` | 1 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:40) |
| `tests/test_phase2f_post_audit_self_coding_isolation.py` | segurança | `phase2f_post_audit_self_coding_isolation` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2F_POST_AUDIT_TEST_ISOLATION_REPORT.md` | `2026-09-28` | NÃO EXECUTADO |
| `tests/test_phase2g_final_adversarial.py` | segurança/red-team | `phase2g_final_adversarial` | 30 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase2g_scheduler_repo.py` | integração | `phase2g_scheduler_repo` | 8 | 0 | PASSOU (sessão anterior) | `00:40` (`95`), `03:48` | `2026-11-16` | NÃO GARANTE HEAD (rodou 03:48; antes de 4367a78 às 03:49) |
| `tests/test_phase2g_step2.py` | integração | `phase2g_step2` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2G_STEP2_REPORT.md` | Out/2026 | NÃO EXECUTADO |
| `tests/test_phase2g_step3.py` | integração | `phase2g_step3` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2G_STEP3_REPORT.md` | Out/2026 | NÃO EXECUTADO |
| `tests/test_phase2g_step4.py` | integração | `phase2g_step4` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2G_STEP4_REPORT.md` | Out/2026 | NÃO EXECUTADO |
| `tests/test_phase2g_step5.py` | integração | `phase2g_step5` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase2g_step6_handoff.py` | integração | `phase2g_step6_handoff` | 22 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase2g_step7_cutover.py` | integração | `phase2g_step7_cutover` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase33_inference_router.py` | integração | `phase33_inference_router` | 28 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase35_autonomy_loop.py` | integração | `phase35_autonomy_loop` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase38_autonomous_propose.py` | integração | `phase38_autonomous_propose` | 7 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_phase38_launch_executor.py` | integração | `phase38_launch_executor` | 17 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:40) |
| `tests/test_phase38_mint_cooldown.py` | integração | `phase38_mint_cooldown` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase38_stale_task_reclaim.py` | integração | `phase38_stale_task_reclaim` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase38_trade_loop_jam.py` | integração | `phase38_trade_loop_jam` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase38_v0_signer_prefix.py` | segurança | `phase38_v0_signer_prefix` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase39_autonomous_remit.py` | integração | `phase39_autonomous_remit` | 6 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_phase41_arbitrage_scanner.py` | integração | `phase41_arbitrage_scanner` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase4_devnet_broadcast.py` | integração | `phase4_devnet_broadcast` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase5_hardening.py` | segurança | `phase5_hardening` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase6_mainnet_prep.py` | integração | `phase6_mainnet_prep` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase9_live_devnet.py` | e2e/integração | `phase9_live_devnet` | 35 | 7 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 7 skips) | — | NÃO EXECUTADO |
| `tests/test_policy_engine.py` | unitário/módulo | `policy_engine` | 27 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_position_exit_backoff.py` | unitário/módulo | `position_exit_backoff` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_process_proposal_unknown_r1.py` | unitário/módulo | `process_proposal_unknown_r1` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_product.py` | unitário/módulo | `product` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_production_gate_smoke.py` | unitário/módulo | `production_gate_smoke` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_production_hardening.py` | segurança | `production_hardening` | 33 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_production_soak.py` | e2e/integração | `production_soak` | 20 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_profit_ceiling_unknown_e1.py` | unitário/módulo | `profit_ceiling_unknown_e1` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_profit_drive.py` | unitário/módulo | `profit_drive` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_profit_remit.py` | unitário/módulo | `profit_remit` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_profit_remit_zero_cap_d3.py` | unitário/módulo | `profit_remit_zero_cap_d3` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_property_invariants.py` | unitário/módulo | `property_invariants` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_proposal_policy_diagnostics.py` | unitário/módulo | `proposal_policy_diagnostics` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_public_gateway.py` | integração | `public_gateway` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_public_gateway_rate_bounds.py` | integração | `public_gateway_rate_bounds` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_public_gateway_startup.py` | integração | `public_gateway_startup` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_rate_limit_loopback_security.py` | segurança | `rate_limit_loopback_security` | 2 | 0 | PASSOU (sessão anterior) | `00:38` (`80`), `03:03` (`5 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 03:03; rate_limit.py commitado 03:03; HEAD 04:24) |
| `tests/test_raydium_cpmm_launcher.py` | unitário/módulo | `raydium_cpmm_launcher` | 5 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:40) |
| `tests/test_react_loop.py` | unitário/módulo | `react_loop` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_real_client_e2e.py` | e2e/integração | `real_client_e2e` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_real_work.py` | unitário/módulo | `real_work` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_reconciliation_wallet_binding.py` | unitário/módulo | `reconciliation_wallet_binding` | 3 | 0 | PASSOU (sessão anterior) | `00:38` Segurança/Reconc. (`80 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:38) |
| `tests/test_rental.py` | unitário/módulo | `rental` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_replication.py` | unitário/módulo | `replication` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_research_skills.py` | unitário/módulo | `research_skills` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_rotate_local_tokens.py` | unitário/módulo | `rotate_local_tokens` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_route_leaks_m4.py` | unitário/módulo | `route_leaks_m4` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_routes_cognitive.py` | unitário/módulo | `routes_cognitive` | 9 | 0 | PASSOU (sessão anterior) | `02:56` glob `*cognitive*.py` (`104 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_routes_trading.py` | unitário/módulo | `routes_trading` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_rpc_helper_allowlists.py` | unitário/módulo | `rpc_helper_allowlists` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_rpc_host_validation.py` | unitário/módulo | `rpc_host_validation` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_rpc_redirects_l7.py` | unitário/módulo | `rpc_redirects_l7` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_rpc_solana_py.py` | unitário/módulo | `rpc_solana_py` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_rpc_url_redaction_m2.py` | unitário/módulo | `rpc_url_redaction_m2` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_runtime_bugfixes.py` | unitário/módulo | `runtime_bugfixes` | 3 | 0 | PASSOU (sessão anterior) | `01:20`, `03:03`, `03:10` (`74`), `03:48` | `2026-11-16` | NÃO GARANTE HEAD (rodou 03:48; antes de 4367a78 03:49) |
| `tests/test_runtime_regressions_2026_10.py` | unitário/módulo | `runtime_regressions_2026_10` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_runway.py` | unitário/módulo | `runway` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_sandbox_isolation.py` | unitário/módulo | `sandbox_isolation` | 10 | 3 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 3 skips) | — | NÃO EXECUTADO |
| `tests/test_sandbox_profile.py` | unitário/módulo | `sandbox_profile` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_scheduler_handlers.py` | unitário/módulo | `scheduler_handlers` | 31 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:40; durable_scheduler.py alterado 01:21) |
| `tests/test_schema_validator_nonfinite_sv2.py` | unitário/módulo | `schema_validator_nonfinite_sv2` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_schema_version_get_db_r28.py` | unitário/módulo | `schema_version_get_db_r28` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_schema_version_r28.py` | unitário/módulo | `schema_version_r28` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_scripts_rpc_url_redacted.py` | unitário/módulo | `scripts_rpc_url_redacted` | 2 | 0 | PASSOU (sessão anterior) | `02:56` Onboarding+CRI+PQ (`104 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_sec03_resilient_rpc.py` | unitário/módulo | `sec03_resilient_rpc` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_secret_remediation_guards.py` | segurança | `secret_remediation_guards` | 11 | 3 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 3 skips) | — | NÃO EXECUTADO |
| `tests/test_security.py` | segurança | `security` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_self_coding_hardening_b1_b6.py` | segurança | `self_coding_hardening_b1_b6` | 13 | 1 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 1 skip) | — | NÃO EXECUTADO |
| `tests/test_self_improve.py` | unitário/módulo | `self_improve` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_self_improve_bounds_si1.py` | unitário/módulo | `self_improve_bounds_si1` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_self_knowledge.py` | unitário/módulo | `self_knowledge` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_self_wallet.py` | unitário/módulo | `self_wallet` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_self_wallet_and_token.py` | unitário/módulo | `self_wallet_and_token` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_semantic_encoder.py` | unitário/módulo | `semantic_encoder` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_setup_receive_only.py` | unitário/módulo | `setup_receive_only` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_shared_wallet_windows_med3.py` | unitário/módulo | `shared_wallet_windows_med3` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_signer_ata_rent_a1.py` | segurança | `signer_ata_rent_a1` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_signer_e2e.py` | segurança | `signer_e2e` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_signer_fee_h2.py` | segurança | `signer_fee_h2` | 25 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_signer_key_acl.py` | segurança | `signer_key_acl` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_signer_policy_production.py` | segurança | `signer_policy_production` | 14 | 0 | PASSOU (sessão anterior) | `00:38` Segurança/Reconc. (`80 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:38; antes de commits posteriores) |
| `tests/test_signer_policy_tx_totals_and_quorum.py` | segurança | `signer_policy_tx_totals_and_quorum` | 22 | 0 | PASSOU (sessão anterior) | `00:38` Segurança/Reconc. (`80 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:38; antes de commits posteriores) |
| `tests/test_signer_real_funds_hardening.py` | segurança | `signer_real_funds_hardening` | 26 | 1 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 1 skip; gate CI) | — | NÃO EXECUTADO |
| `tests/test_signer_server_policy.py` | segurança | `signer_server_policy` | 29 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_simd_accel.py` | unitário/módulo | `simd_accel` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_skill_evolution.py` | unitário/módulo | `skill_evolution` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_skills.py` | unitário/módulo | `skills` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_social_inbox_r22.py` | unitário/módulo | `social_inbox_r22` | 29 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_social_protocol_strict_sp1.py` | unitário/módulo | `social_protocol_strict_sp1` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_social_relay_interop_r22.py` | unitário/módulo | `social_relay_interop_r22` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_sol_first_dynamic.py` | unitário/módulo | `sol_first_dynamic` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_sol_price.py` | unitário/módulo | `sol_price` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_solana_ecosystem.py` | unitário/módulo | `solana_ecosystem` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_solana_hardening_improvements.py` | segurança | `solana_hardening_improvements` | 2 | 0 | PASSOU (sessão anterior) | `00:18`, `03:10` (`74`), `04:17` (`11`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 04:17; antes de c28ed6c às 04:18 em execute_onchain_burn.py) |
| `tests/test_solana_radar.py` | unitário/módulo | `solana_radar` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_soul_validation_s1.py` | unitário/módulo | `soul_validation_s1` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_spend_ledger.py` | unitário/módulo | `spend_ledger` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_spend_valuation_h1.py` | unitário/módulo | `spend_valuation_h1` | 24 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_spend_window_execution_time_h3.py` | unitário/módulo | `spend_window_execution_time_h3` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_spl_transfer.py` | unitário/módulo | `spl_transfer` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_sprint_a.py` | unitário/módulo | `sprint_a` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_sprint_b2_observability.py` | unitário/módulo | `sprint_b2_observability` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_sprint_b3_memory_retrieval.py` | unitário/módulo | `sprint_b3_memory_retrieval` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_sprint_b4_context_integration.py` | integração | `sprint_b4_context_integration` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_staging_dry_run.py` | unitário/módulo | `staging_dry_run` | 24 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_startup_http.py` | unitário/módulo | `startup_http` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_storefront_probe.py` | integração | `storefront_probe` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_survival3_positions.py` | unitário/módulo | `survival3_positions` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_survival_devnet.py` | unitário/módulo | `survival_devnet` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_task_description_injection_r7.py` | unitário/módulo | `task_description_injection_r7` | 2 | 0 | PASSOU (sessão anterior) | `02:56` Onboarding+CRI+PQ (`104 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou antes de commits posteriores/working tree sujo) |
| `tests/test_task_engine.py` | unitário/módulo | `task_engine` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_tool_error_dict_status.py` | unitário/módulo | `tool_error_dict_status` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_tool_integrity_and_defense.py` | unitário/módulo | `tool_integrity_and_defense` | 48 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_tool_policy_boundary_l4.py` | unitário/módulo | `tool_policy_boundary_l4` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_trade_spend_windows_med2.py` | unitário/módulo | `trade_spend_windows_med2` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_trade_units_t1.py` | unitário/módulo | `trade_units_t1` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_trading_engine.py` | unitário/módulo | `trading_engine` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_trust_provenance_and_isolation.py` | unitário/módulo | `trust_provenance_and_isolation` | 57 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_trusted_host_m1.py` | unitário/módulo | `trusted_host_m1` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_ui_economic_truth.py` | unitário/módulo | `ui_economic_truth` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_unallocated_payment_rematch_api.py` | unitário/módulo | `unallocated_payment_rematch_api` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_uncovered_api_routes_batch1.py` | unitário/módulo | `uncovered_api_routes_batch1` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_uncovered_api_routes_batch2.py` | unitário/módulo | `uncovered_api_routes_batch2` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_uncovered_api_routes_batch3.py` | unitário/módulo | `uncovered_api_routes_batch3` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_usdc_devnet_label_and_zero_budget.py` | unitário/módulo | `usdc_devnet_label_and_zero_budget` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_value_creation_economic_loop.py` | unitário/módulo | `value_creation_economic_loop` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_value_delivery.py` | e2e/integração | `value_delivery` | 28 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_wake_events_e2e_r9.py` | e2e/integração | `wake_events_e2e_r9` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_wallet_rotation_strategy.py` | unitário/módulo | `wallet_rotation_strategy` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_wallet_signer_approval_resume_bc1.py` | segurança | `wallet_signer_approval_resume_bc1` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_wallet_sol_gas_reserve_sv1.py` | unitário/módulo | `wallet_sol_gas_reserve_sv1` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_watchdog.py` | unitário/módulo | `watchdog` | 34 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_web_research_allowlist_w2.py` | unitário/módulo | `web_research_allowlist_w2` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_web_research_no_redirect_w1.py` | unitário/módulo | `web_research_no_redirect_w1` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_web_research_seed_only.py` | unitário/módulo | `web_research_seed_only` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_whitelist_seed_mainnet_w3.py` | unitário/módulo | `whitelist_seed_mainnet_w3` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_work_fulfillment.py` | unitário/módulo | `work_fulfillment` | 7 | 0 | PASSOU (sessão anterior) | `04:08` (`19 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 04:08; antes de 0b9ae5c 04:09) |
| `tests/test_work_fulfillment_model.py` | unitário/módulo | `work_fulfillment_model` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_work_fulfillment_refusal.py` | unitário/módulo | `work_fulfillment_refusal` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_work_inbox_opportunity.py` | unitário/módulo | `work_inbox_opportunity` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_work_receipts.py` | unitário/módulo | `work_receipts` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_x402_buyer.py` | unitário/módulo | `x402_buyer` | 3 | 0 | PASSOU (sessão anterior) | `03:41` (`9 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 03:41; working tree sujo em x402_buyer.py e test_x402_buyer.py) |
| `tests/test_x402_conformance.py` | unitário/módulo | `x402_conformance` | 11 | 0 | PASSOU (sessão anterior) | `00:43` (`109`), `01:42` (`17`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 01:42; antes de work_fulfillment 04:09) |
| `tests/test_x402_delivery_attestation.py` | e2e/integração | `x402_delivery_attestation` | 3 | 0 | PASSOU (sessão anterior) | `01:42`, `03:10` (`74`), `03:41` (`9`), `03:45`, `04:08` | `2026-11-16` | NÃO GARANTE HEAD (rodou 04:08; antes de 0b9ae5c 04:09 e HEAD 04:24) |
| `tests/test_x402_exact_facilitator.py` | unitário/módulo | `x402_exact_facilitator` | 37 | 0 | PASSOU (sessão anterior) | `00:43` x402 6 suítes (`109 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:43; routes_x402.py alterado 00:45, 01:21, 01:43) |
| `tests/test_x402_lightning.py` | unitário/módulo | `x402_lightning` | 5 | 0 | PASSOU (sessão anterior) | `00:43` x402 6 suítes (`109 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:43; routes_x402.py alterado depois) |
| `tests/test_x402_mainnet_receipt.py` | unitário/módulo | `x402_mainnet_receipt` | 7 | 0 | PASSOU (sessão anterior) | `00:43` x402 6 suítes (`109 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:43; routes_x402.py alterado depois) |
| `tests/test_x402_payment_receipt_schema.py` | unitário/módulo | `x402_payment_receipt_schema` | 6 | 0 | PASSOU (sessão anterior) | `00:43` x402 6 suítes (`109 passed`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 00:43; routes_x402.py alterado depois) |
| `tests/test_x402_v2_hardening.py` | segurança | `x402_v2_hardening` | 3 | 0 | PASSOU (sessão anterior) | `00:43` (`109`), `01:20`, `01:42`, `03:41` (`9`) | `2026-11-16` | NÃO GARANTE HEAD (rodou 03:41; c0878df em 00:45; HEAD 04:24) |
| `tests/conftest.py` | configuração (INFERÊNCIA) | `pytest env & DB` | 0 | 0 | Ativo (fixture) | `pytest.ini` / `tests.yml` | `2026-11-16` | NÃO EXECUTADO |
| `tests/fix2_helpers.py` | helper (INFERÊNCIA) | `fix2` | 0 | 0 | Auxiliar | Importado por suítes `fix2` | — | NÃO EXECUTADO |
| `tests/strict_quote.py` | helper (INFERÊNCIA) | `strict_quote` | 0 | 0 | Auxiliar | Importado por suítes quote | — | NÃO EXECUTADO |

### 11.3 Testes Fora de `tests/` (TypeScript & Rust)

| Caminho | Linguagem | Escopo | Estado |
| :--- | :--- | :--- | :--- |
| `ts_executor/test_dlmm_cli.ts` | TypeScript | Meteora DLMM / Solana | **NÃO EXECUTADO NESTA AUDITORIA** |
| `solana_8004/test_import.ts` | TypeScript | `8004-solana` SDK | **NÃO EXECUTADO NESTA AUDITORIA** |
| `native/conway_simd_accel/` | Rust (`cargo test`) | Aceleração SIMD AVX-512/AVX2 | **NÃO EXECUTADO NESTA AUDITORIA** |

---

## 12. Matriz de Cobertura, Lacunas, Riscos e Dívida Técnica

### 12.1 Matriz de Cobertura por Pasta / Módulo

| Pasta / Módulo | Cobertura de Testes | Auditorias Prévias | Situação Atual |
| :--- | :--- | :--- | :--- |
| `security/`, `policy/` | Alta (20+ suítes + gate CI `tests.yml`) | `PHASE_SIGNER_*`, `reports/03_*` | Cobertura forte; rodadas parciais da sessão anterior não garantem `HEAD` |
| `payment_service/`, `api/` | Alta para x402/status/storefront | `AUDITORIA_SOLANA.md`, Blocos 1–4 | Pendentes `MÉDIA-02` e `MÉDIA-04`; `routes_x402.py` alterado após `00:43` |
| `agent_core/`, `economic_core/`, `finance/`, `miner_onboarding/` | Alta (unitários + Red-Team + `2F`/`2G`) | `2F`, `2G`, `SEC-04/05/06/08` | `6` arquivos sujos no working tree afetam `fluid_memory.py` e `x402_buyer.py` |
| `native/conway_simd_accel/` | `test_simd_accel.py` + `cargo test` | `QUAL-01` (`Cargo.lock`) | **NÃO EXECUTADO NESTA AUDITORIA** |
| `ts_executor/`, `solana_8004/` | **Rasa** (apenas 2 scripts smoke/CLI) | `AUDITORIA_SOLANA.md` (`BAIXA-03`), Bloco 2 | `BAIXA-03` pendente; `tsc` não executado aqui |
| `archive/`, `airdrop-tool/`, `tools/`, `temp_automaton/`, `solana-release/`, `scratch/` | **Nenhuma** | **NUNCA AUDITADAS** | Dívida de limpeza/isolamento |

### 12.2 Lacunas, Riscos e Dívida Técnica Priorizados

1. **Risco Alto — Testes `-m net` e `-m devnet` fora do CI padrão (`pytest.ini:11`):** As 15 funções de `tests/test_memecoins.py` e cenários reais de RPC/APIs não rodam no gate padrão.
2. **Risco Alto — `c28ed6c` (`skipPreflight=True`, `maxRetries=0`) sem teste unitário dedicado:** `scripts/execute_onchain_burn.py:125-165` foi alterado às `04:18:42Z` sem asserções em `test_autonomous_burn_engine.py` / `test_solana_hardening_improvements.py`.
3. **Risco Alto — Segurança Operacional & Histórico (`SEC-03` / `.secrets/`):** `.secrets/` (12 arquivos, conteúdo não lido) existe em disco; `scripts/secret_scan.py --history` (obrigatório em `.github/workflows/tests.yml:43`) **não foi executado**; rotação externa do token Cloudflare é não verificável localmente.
4. **Risco Médio — Achados Pendentes de `AUDITORIA_SOLANA.md`:** `MÉDIA-02` (`verify_receipt` síncrono em `async def` em `routes_storefront_api.py:536,603` e `routes_x402.py:826`), `MÉDIA-04` (sem desafio-resposta Ed25519 em `settle_native_card`), `BAIXA-03` (`register_8004_conway.ts:227-228`), e `full_pan`/`cvv="777"` sintéticos em `miner_onboarding/onboarding_service.py:433-475`.
5. **Risco Médio — Cobertura TypeScript rasa e Rust SIMD não re-testado** após os últimos commits.
6. **Dívida Técnica — Working tree sujo (6 arquivos com diff real não-CRLF)** e pastas legadas volumosas (`archive/`, `airdrop-tool/`, `tools/`, `temp_automaton/`, `solana-release/`) nunca auditadas.

---

## 13. Onde Paramos, Próximos Passos, Handover e Itens Não Verificados

### 13.1 Onde Paramos e Próximos Passos

- **Onde paramos:** Branch `feat/cognitive-reasoning-index` em `745ed45` (`2026-11-16 04:24:36Z`), com `6` arquivos modificados no working tree (`6 insertions(+), 1 deletion(-)` mesmo sob `-w` e `--ignore-cr-at-eol`). Todas as rodadas da sessão anterior ocorreram antes de `745ed45` e antes desta auditoria.
- **Próximos passos recomendados:** (1) Inspecionar/commitar ou reverter os 6 arquivos modificados; (2) Rodar `pytest` integral + `cargo test` + `tsc --noEmit` + `secret_scan.py --history`; (3) Corrigir `MÉDIA-02`, `MÉDIA-04`, `BAIXA-03` e adicionar teste para `skipPreflight=True, maxRetries=0` em `execute_onchain_burn.py`.

### 13.2 Checklist de Handover

- [ ] Revisar `git diff` dos 6 arquivos modificados no working tree antes de qualquer merge.
- [ ] Executar `python -m pytest tests -q --tb=short` no `HEAD` limpo.
- [ ] Executar `cargo test` em `native/conway_simd_accel/` e `npx tsc --noEmit` em `ts_executor/` e `solana_8004/`.
- [ ] Executar `python scripts/secret_scan.py --history`.
- [ ] Endereçar `MÉDIA-02`, `MÉDIA-04` (`api/routes_storefront_api.py`), `BAIXA-03` (`solana_8004/register_8004_conway.ts`) e testar `skipPreflight/maxRetries` em `scripts/execute_onchain_burn.py`.

### 13.3 Lista Consolidada de Itens Não Verificados (Exigiria Execução)

1. Execução integral dos `338` arquivos de `tests/` no `HEAD` atual (`745ed45`).
2. `pytest -m net` (`tests/test_memecoins.py`, 15 funções) e `pytest -m devnet`.
3. `cargo test` em `native/conway_simd_accel`.
4. `npx tsc --noEmit`, `ts_executor/test_dlmm_cli.ts` e `solana_8004/test_import.ts`.
5. `python scripts/secret_scan.py --history`.
6. Build/runtime Docker (`Dockerfile`, `docker-compose.yml`).
7. Estado pré-sessão dos `6` arquivos modificados no working tree (`NÃO COMPROVADO`).

---

## 14. Mapa Mental & Fluxograma

```mermaid
mindmap
  root((Conway Agent v3))
    Sessao Anterior (transcript.jsonl)
      18 rodadas parciais (00:08Z-04:17Z)
      691 brutos c/ sobreposicao
      NAO GARANTE HEAD (745ed45)
    Esta Auditoria (Read-Only)
      0 testes executados
      338 arq tests/ | 3.221 def test_ | 26 skips
      51 relatorios (18 espelhos)
    Riscos & Pendencias
      c28ed6c skipPreflight+maxRetries=0 s/ teste
      AUDITORIA_SOLANA: MEDIA-02, MEDIA-04, BAIXA-03
      6 diffs nao-CRLF + pastas nunca auditadas
      secret_scan --history nao rodado
```

```mermaid
flowchart TD
    A["2026-08-27 (7dd81f0)"] --> B["2026-09-21..29: Senior, Containment, Docker, Signer"]
    B --> C["2026-10-11 (1cb9cd1 2F/2G) & 10-25 (SOLANA) & 10-28 (c1409e1 SIMD)"]
    C --> D["2026-11-12..14: SEC-01..09, Blocos 1-4"]
    D --> E["2026-11-16 00:08..04:17Z: Sessao dev anterior (parciais)"]
    E --> F["04:18Z (c28ed6c) & 04:24Z (745ed45 HEAD) + 6 diffs working tree"]
    F --> G["Auditoria Read-Only: 0 execucoes | v3 gerada"]
```
