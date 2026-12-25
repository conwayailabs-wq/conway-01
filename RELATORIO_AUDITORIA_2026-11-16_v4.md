# RELATÓRIO TÉCNICO DE AUDITORIA E ESTADO DE TESTES — CONWAY AUTONOMOUS AGENT (v4)

**Data do Relatório:** `2026-11-16`  
**Repositório:** `conway-autonomous-agent` (`https://gitlab.com/conway-core-group/conway-agent`)  
**Branch / HEAD locais observados:** `feat/cognitive-reasoning-index` (`670` commits em `HEAD`; `0` tags; último commit local: `745ed45` em `2026-11-16 04:24:36 +0000`)  
**Modo de Levantamento:** **SOMENTE LEITURA** (esta auditoria **NÃO executou** nenhum teste, build, linter ou script; `.secrets/` e `.env` não tiveram conteúdo lido).

> **Esclarecimento Crítico ("Sessão Anterior" × "Esta Auditoria"):**  
> Toda referência a execuções de `pytest` ou scripts (`claims_check.py`, `secret_scan.py`, `mainnet_readiness.py`) neste documento refere-se exclusivamente à **sessão de desenvolvimento anterior** registrada em `transcript.jsonl` (`2026-11-16 00:05Z–04:18Z`), **antes** do último commit `745ed45` (`04:24:36Z`) e **antes** do início desta auditoria (`05:00Z`).

---

## 1. Resumo Executivo

### 1.1 Visão do Projeto e Nível de Maturidade (10 linhas)
1. **O que é:** O **Conway Autonomous Agent (`CONWAY-01`)** é um agente autônomo econômico e cognitivo em Python (`FastAPI` + `SQLite/PostgreSQL`), Rust (`AVX-512/AVX2`) e TypeScript (`Solana/Anchor/DLMM`).
2. **Propósito:** Vender e comprar serviços Machine-to-Machine via protocolo **x402 V2** (Solana USDC/SOL e Bitcoin Lightning), operar **onboarding de mineradores Monero/P2Pool Mini** com emissão de passaporte/cartão virtual, e executar gestão econômica autônoma.
3. **Arquitetura de Segurança:** Separa o raciocínio LLM da custódia financeira usando `PolicyEngine` determinístico, `security/multisig.py` (Ed25519 N-of-M), `security/remote_signer.py` (chaves fora do processo), `guardrails.py` (caps por transação/hora/dia/mês) e `DurableScheduler` em SQLite.
4. **Camada Cognitiva:** Inclui `agent_core/fluid_memory.py` (empacotamento sob orçamento de tokens), `cognitive_index/` (avaliação adaptativa 2PL IRT/CAT) e provedores LLM (`llm/` + Ollama local `qwen2.5:3b`).
5. **Maturação de Código e Testes:** Base ampla com **338 arquivos `*.py` em `tests/`** (**3.221 funções `def test_*` estáticas**, **26 skips**), além de `ts_executor/test_dlmm_cli.ts`, `solana_8004/test_import.ts` e crate Rust `native/conway_simd_accel`.
6. **Maturação de Auditoria:** Possui **33 relatórios distintos** de auditoria/forense (`51` arquivos contando espelhos), com remediações críticas recentes (`SEC-01`..`SEC-09`, `LIQ-01`, `SYNC-01`).
7. **Nível de Maturidade Atual (INFERÊNCIA):** **Avançado em arquitetura e guardrails herméticos, porém com pendências operacionais para produção irrestrita** — exige re-validação integral no `HEAD` limpo (`745ed45`), execução do `secret_scan.py --history`, fechamento de pendências residuais (`MÉDIA-02`, `MÉDIA-04`, `BAIXA-03`) e verificação de rotação de carteira.

### 1.2 Métricas da Sessão Anterior e Lacuna de Auditoria
- **FATO — Sessão de Desenvolvimento Anterior (`transcript.jsonl`):** Executou **20 rodadas parciais** entre `00:08Z` e `04:17Z` de `2026-11-16` (Seção 6). As 9 rodadas principais somam **691 casos `passed` (soma bruta com sobreposição comprovada)** + `15 deselected`.
- **NÃO EXECUTADO NESTA AUDITORIA (exigiria execução):** Suíte integral de 338 arquivos `pytest`, `-m net` / `-m devnet`, `cargo test`, `npx tsc --noEmit`, e `secret_scan.py --history`.
- **Informado pelo Usuário (não comprovado pelo repo local):** MR `!1` e pipeline `#3071981545` do GitLab. No `git log` local, `c28ed6c` é `perf(solana,llm): apply Solana skipPreflight+maxRetries=0 post-sim and Ollama q8_0 KV cache`, e o commit real do SIMD Rust é `c1409e1` (`2026-10-28`).

---

## 2. Integridade do Working Tree, `git diff` e `LastWriteTimeUtc`

- **FATO — `git diff -w --stat` e `git diff --ignore-cr-at-eol --stat`:** Ambos mostram `6 files changed, 6 insertions(+), 1 deletion(-)` (NÃO são apenas CRLF):
  - `agent_core/fluid_memory.py` (`LastWriteTimeUtc`: `2026-11-16 03:57:11Z` — commit `76fbfec` às `03:57:04Z`): `+1` linha em branco no final (`+` após linha `102`).
  - `tests/test_fluid_memory.py` (`LastWriteTimeUtc`: `2026-11-16 03:57:11Z` — commit `76fbfec` às `03:57:04Z`): `+1` linha em branco no final.
  - `payment_service/x402_buyer.py` (`LastWriteTimeUtc`: `2026-11-16 03:42:58Z` — commit `f03237f` às `03:42:43Z`): `+1` linha em branco no final.
  - `tests/test_x402_buyer.py` (`LastWriteTimeUtc`: `2026-11-16 03:42:59Z` — commit `f03237f` às `03:42:43Z`): `+1` linha em branco no final.
  - `scripts/conway_supervisor.ps1` (`LastWriteTimeUtc`: `2026-11-16 04:18:44Z` — commit `c28ed6c` às `04:18:42Z`): remoção de UTF-8 BOM na linha 1 (`-# scripts/conway_supervisor.ps1` → `+# scripts/conway_supervisor.ps1`).
  - `docs/INSTITUTIONAL_ARCHITECTURE_DOSSIER.md` (`LastWriteTimeUtc`: `2026-11-16 04:24:49Z` — commit `745ed45` às `04:24:36Z`): `+1` linha em branco no final.
- **Conclusão Factual sobre Timing:** Todos os 6 `LastWriteTimeUtc` (`03:42:58Z` a `04:24:49Z` em `2026-11-16`) são **ANTERIORES** ao início desta auditoria (`05:00Z`) e ocorreram segundos após os respectivos commits na sessão anterior.
- **FATO — Ignorados em disco (`git status --ignored`):** `.pytest_cache/`, `.hypothesis/`, `__pycache__/`, `.tmp/`, `.trunk/`, `.env*`, `.secrets/` (metadados apenas: `agent_wallet.key` `2026-11-10 02:10:19Z`, `current_credential_hashes.json` `2026-09-29 04:47:02Z`, `old_credential_hashes.json` `2026-09-29 04:47:00Z`, `.devnet_keypair.json` `2026-08-15`, `sender_keypair.json` `2026-08-21`), `.quantusafe/`, `conway*.db`, `*.log`, `venv/`, `node_modules/`, `native/conway_simd_accel/target/`, `archive/`, `backups/`, `scratch/`, `solana-release/`, `temp_automaton/`.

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
| **5. Fases 2F & 2G** | `2026-09-28` (doc) / `2026-10-11` (`1cb9cd1`) | `1cb9cd1` (`docs/relatorios/PHASE_2F*`, `PHASE_2G*`) | `PHASE_2F_POST_AUDIT` datado internamente de `2026-09-28`; docs `2F-FIX`, `2F-FINAL` e `2G` commitados em `1cb9cd1` (`2026-10-11`). |
| **6. Auditoria Solana** | `2026-10-25` (doc) / `2026-11-11` (`d73e3d9`) | `AUDITORIA_SOLANA.md` (`d73e3d9`) | 1 Crítica, 2 Altas, 5 Médias, 3 Baixas (referenciava módulos de branches `2026-10-21..27`). |
| **7. Integração SIMD Rust** | `2026-10-28` | `c1409e1`, `a554430`, `58f0067` | `feat(simd): integrate Rust native AVX-512/AVX2 acceleration engine...` |
| **8. Remediação Blocos 1–4** | `2026-11-11` a `2026-11-14` | `ebb4d99`, `dda3a02`..`e8918ee`, `0dd1ad6`, `2f11a1d`, `d1de739` | `SEC-01`..`SEC-06`, `LIQ-01`, `QUAL-01`, `SYNC-01` (`0dd1ad6`), `tests/audit_new/`, Dual-Rail. |
| **9. Head Atual (`feat/cognitive-reasoning-index`)** | `2026-11-15` a `2026-11-16` | `3e5c997`..`c28ed6c` (`04:18Z`), `745ed45` (`04:24Z`) | x402 V2, Proof-of-Delivery, `x402_buyer`, `fluid_memory`, `skipPreflight+maxRetries=0` (`c28ed6c`), dossier (`745ed45`). |

---

## 5. Risco Próprio: `c28ed6c` (`skipPreflight=True` + `maxRetries=0`) e Envio Solana

- **FATO — `c28ed6c` (`2026-11-16 04:18:42 +0000`):**
  - `scripts/conway_supervisor.ps1:217-218`: `OLLAMA_KV_CACHE_TYPE="q8_0"`, `OLLAMA_FLASH_ATTENTION="1"`.
  - `scripts/execute_onchain_burn.py:125-130`: `sendTransaction` usa `skipPreflight: True, maxRetries: 0` após `simulateTransaction`.
- **FATO — Comportamento pós-envio (`scripts/execute_onchain_burn.py:139-192`):**
  1. **Laço de confirmação (12 tentativas, `2.5s` cada):** Consulta `getSignatureStatuses`; se `confirmed`/`finalized` e `err is None`, marca `confirmed = True` e sai do loop.
  2. **Quando `getBlockHeight > last_valid_height` (checado em `attempt in (3, 6, 9)`):** Levanta `RuntimeError(f"Blockhash expired ({bh_now} > {last_valid_height}) before confirmation")` (`L161`). **NÃO re-assina** nem cria nova transação. Se não expirou, reenvia os mesmos `tx_b64` com `skipPreflight: True` (`L162-165`).
  3. **Após as 12 tentativas sem confirmação nem expiração detectada:** Sai do loop com `confirmed = False`, grava `log_audit("ONCHAIN_BURN_EXECUTED", ...)` e `autonomy_kv_set("last_onchain_burn_tx", tx_signature)` (`L175-182`) e **retorna `{"success": True, ..., "confirmed": False}`** (`L186-192`), sem levantar exceção!
- **FATO — Risco de queima duplicada / idempotência:** `execute_onchain_burn.py` **não possui chave de idempotência nem lock pré-broadcast no DB** (apenas grava `last_onchain_burn_tx` ao final, na `L181`). Retornar `success: True` com `confirmed: False` ou re-executar manualmente após timeout pode disparar uma **segunda queima on-chain** se a primeira ainda estiver em trânsito.
- **FATO — Testes:** `tests/test_autonomous_burn_engine.py` e `tests/test_solana_hardening_improvements.py` têm **`0` asserções** verificando `skipPreflight` ou `maxRetries` em `execute_onchain_burn.py`.

---

## 6. Todas as 20 Rodadas da Sessão Anterior (`transcript.jsonl` — `2026-11-16`)

*Nota: todas executadas na sessão de desenvolvimento anterior; nenhuma re-executada nesta auditoria.*

| Hora (UTC) | Rodada | Arquivos Exatos | Funções Estáticas | Resultado Observado |
| :---: | :--- | :--- | :---: | :--- |
| `00:08:57` | 1. Deploy/Gateway/Docker/PG (4) | `test_oci_deploy_assets.py` (`4`), `test_audit_bloco3_web_gateway_metrics.py` (`8`), `test_docker_secret_hardening.py` (`13`), `test_database_postgres_wrapper.py` (`1`) | `26` | `72 passed in 35.65s` *(`@pytest.mark.parametrize` em `test_docker_secret_hardening.py:156,171`)* |
| `00:18:22` | 2. Solana Hardening + OCI (2) | `test_solana_hardening_improvements.py` (`2`), `test_oci_deploy_assets.py` (`4`) | `6` | `6 passed in 23.60s` |
| `00:38:11` | 3. Segurança/Signer/Reconc. (6) | `test_signer_policy_production.py` (`14`), `test_signer_policy_tx_totals_and_quorum.py` (`22`), `test_rate_limit_loopback_security.py` (`2`), `test_daily_reconciliation_ledger.py` (`7`), `test_payment_reconciliation.py` (`24`), `test_reconciliation_wallet_binding.py` (`3`) | `72` | `80 passed in 57.82s` |
| `00:40:19` | 4. Scheduler + Memecoins (9) | `test_mainnet_scheduler_authority.py` (`9`), `test_phase2g_scheduler_repo.py` (`8`), `test_scheduler_handlers.py` (`31`), `test_memecoins.py` (`15`), `test_memecoin_launcher.py` (`7`), `test_launches_fallback.py` (`8`), `test_phase2f_launch_authority.py` (`1`), `test_phase38_launch_executor.py` (`17`), `test_raydium_cpmm_launcher.py` (`5`) | **`101`** (`15` `-m net`) | `95 passed, 15 deselected in 87.08s` |
| `00:43:27` | 5. x402 (6 suítes) | `test_x402_v2_hardening.py` (`3`), `test_x402_conformance.py` (`11`), `test_x402_exact_facilitator.py` (`37`), `test_x402_lightning.py` (`5`), `test_x402_mainnet_receipt.py` (`7`), `test_x402_payment_receipt_schema.py` (`6`) | **`69`** | `109 passed in 44.37s` |
| `00:47:02` / `00:48:16` | 6. `tests/audit_new/` (5) | Todos os 5 arquivos em `tests/audit_new/` | `62` | `62 passed in 35.34s` |
| `01:20:05` | 7. Runtime/V2/OCI/Scheduler (4) | `test_runtime_bugfixes.py` (`3`), `test_x402_v2_hardening.py` (`3`), `test_oci_deploy_assets.py` (`4`), `test_mainnet_scheduler_authority.py` (`9`) | `19` | `19 passed in 10.01s` |
| `01:42:01` | 8. x402 Delivery/V2/Conf. (3) | `test_x402_delivery_attestation.py` (`3`), `test_x402_v2_hardening.py` (`3`), `test_x402_conformance.py` (`11`) | `17` | `17 passed in 12.64s` |
| `02:53:58` / `02:55:19` | 9. Rigor/Sec/Gateway (3) | `audit_new/test_phase5_solana_monero_x402_rigor.py` (`9`), `audit_new/test_phase2_security.py` (`30`), `test_audit_bloco3_web_gateway_metrics.py` (`8`) | `47` | `47 passed in 58.23s` |
| `02:56:35` | 10. Onboarding + CRI + PQ (8) | `test_miner_onboarding_pipeline.py` (`9`), `test_scripts_rpc_url_redacted.py` (`2`), `test_task_description_injection_r7.py` (`2`), `test_cognitive_cost.py` (`17`), `test_cognitive_economic_integration.py` (`7`), `test_cognitive_reasoning_index.py` (`8`), `test_phase14_production_cognitive_ops.py` (`30`), `test_routes_cognitive.py` (`9`) | `84` | `104 passed in 315.65s` |
| `03:03:05` | 11. Rate-limit + Runtime (2) | `test_rate_limit_loopback_security.py` (`2`), `test_runtime_bugfixes.py` (`3`) | `5` | `5 passed in 12.70s` |
| `03:10:26` | 12. `audit_new/` + hardening (9) | `tests/audit_new/` (`62`), `test_runtime_bugfixes.py` (`3`), `test_x402_delivery_attestation.py` (`3`), `test_solana_hardening_improvements.py` (`2`), `test_oci_deploy_assets.py` (`4`) | `74` | `74 passed` + `claims_check --strict` (`10 OK`) + `secret_scan --tracked --allow-known` (`0`) |
| `03:14:15` | 13. Autonomia/IQ/Policy/Skills (11) | `test_agent_iq_system_orchestration.py` (`14`), `test_agent_iq_profit_and_tech_map.py` (`6`), `test_autonomous_loop.py` (`21`), `test_autonomy_guardrails.py` (`14`), `test_policy_engine.py` (`27`), `test_autonomous_burn_engine.py` (`4`), `test_phase38_autonomous_propose.py` (`7`), `test_phase39_autonomous_remit.py` (`6`), `test_knowledge_skills.py` (`10`), `test_lesson_skills.py` (`8`), `test_learned_skill_injection_r26.py` (`7`) | **`124`** | `146 passed` |
| `03:22:38` | 14. Rigor + Bloco3 (2) | `audit_new/test_phase5_solana_monero_x402_rigor.py` (`9`), `test_audit_bloco3_web_gateway_metrics.py` (`8`) | `17` | **`17 passed in 13.70s`** |
| `03:41:26` | 15. x402 Buyer/Delivery/V2 (3) | `test_x402_buyer.py` (`3`), `test_x402_delivery_attestation.py` (`3`), `test_x402_v2_hardening.py` (`3`) | `9` | `9 passed in 6.93s` |
| `03:45:08` | 16. Skills + Delivery (3) | `test_lesson_skills.py` (`8`), `test_knowledge_skills.py` (`10`), `test_x402_delivery_attestation.py` (`3`) | `21` | `23 passed in 29.02s` |
| `03:48:19` | 17. Scheduler + Runtime (3) | `test_mainnet_scheduler_authority.py` (`9`), `test_phase2g_scheduler_repo.py` (`8`), `test_runtime_bugfixes.py` (`3`) | `20` | **`23 passed in 18.42s`** |
| `03:56:23` | 18. Memória Fluida (1) | `test_fluid_memory.py` (`2`) | `2` | `2 passed in 2.51s` |
| `04:08:32` | 19. Fulfillment/Delivery/Rigor (3) | `test_work_fulfillment.py` (`7`), `test_x402_delivery_attestation.py` (`3`), `audit_new/test_phase5_solana_monero_x402_rigor.py` (`9`) | `19` | `19 passed in 19.89s` |
| `04:17:36` | 20. Solana Hardening + Rigor (2) | `test_solana_hardening_improvements.py` (`2`), `audit_new/test_phase5_solana_monero_x402_rigor.py` (`9`) | `11` | `11 passed in 10.30s` |

---

## 7. Os 15 Testes `deselected` (`-m net` / `-m devnet`)

**FATO:** `pytest.ini:11` define `-m "not net and not devnet"`. O único arquivo com marcador `net`/`devnet` encontrado em `tests/` é `tests/test_memecoins.py:10` (`pytestmark = pytest.mark.net`), contendo exatamente estas **15 funções**:
`test_fetch_new_launches_returns_dict` (`L21`), `test_detect_launches_returns_dict_or_error` (`L25`), `test_price_is_dict` (`L31`), `test_analyze_invalid_mint_returns_dict` (`L36`), `test_analyze_valid_mint_shape` (`L40`), `test_detect_new_launches_returns_dict_or_error` (`L46`), `test_report_shape_on_invalid_mint` (`L51`), `test_report_shape_on_valid_mint` (`L56`), `test_whale_tracking_returns_dict` (`L62`), `test_liquidity_returns_dict` (`L67`), `test_trending_endpoint` (`L74`), `test_snipe_endpoint` (`L80`), `test_analyze_endpoint_invalid` (`L86`), `test_analyze_endpoint_valid_shape` (`L90`), `test_report_endpoint` (`L94`).

---

## 8. Confirmação de `TODO` / `FIXME` / `XXX` / `HACK`

**FATO:** `git grep -n -E "TODO|FIXME|XXX|HACK" -- "*.py" "*.ts" "*.ps1"` retornou apenas `guardrails.py:24` (`# filtradas por agent_id. Antes, SUM(amount) agregava TODOS os agentes —`), **falso positivo** por `"TODOS"`. Total real: **`0`**.

---

## 9. Inventário dos 33 Relatórios Distintos de Auditoria / Segurança (`51` arquivos com 18 espelhos)

| # | Caminho (Principal) | Data (`git log`) | Escopo | Método | Achados / Métrica | Status ORIGINAL | Status ATUAL (`2026-11-16`) |
| :---: | :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| 1 | `AUDITORIA_SOLANA.md` | `d73e3d9` \| `2026-11-11` | Solana x402, Cartório, `solana_8004` | Manual read-only | 1 Crít, 2 Alt, 5 Méd, 3 Bx | Aberto (`2026-10-25`) | Parcial (`MÉDIA-02/04`, `BAIXA-03` pendentes) |
| 2 | `CRITICAL_BUGS_REPORT.md` | `873e718` \| `2026-10-27` | Operação Mainnet & `.env` | Análise operacional | 4+ críticos/altos | Crítico (`2026-09-21`) | Histórico (superado por `.secrets/.env`) |
| 3 | `PHASE_SECURITY_SECRET_REMEDIATION_REPORT.md` | `1cb9cd1` \| `2026-10-11` | Plano rotação de segredos | Mapeamento exposição | Wallet `DEFERRED` | `SECRET_REMEDIATION_MAPPED` | **Wallet migration ainda `DEFERRED` / NÃO VERIFICADO** (`agent_wallet.key` `2026-11-10`) |
| 4 | `SECURITY.md` | `0dd1ad6` \| `2026-11-12` | Threat model & Mainnet gate | Normativo | Regras de segurança | Ativo | Ativo |
| 5 | `docs/relatorios/AUDITORIA_SENIOR_2026.md` | `0b19446` \| `2026-10-28` | Arquitetura & Seg. (`v0.13.0`) | Revisão estática | Métricas + ressalvas | Pronto c/ ressalvas | Histórico |
| 6 | `docs/relatorios/PLANO_ORGANIZACAO_COMPLETO.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Organização mock/devnet/mainnet | Plano DevSecOps | Plano estrutural | Planejado | Histórico |
| 7 | `docs/relatorios/RESUMO_ORGANIZACAO.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Resumo pós-organização | Relatório pós-ação | Checklist concluído | Concluído | Histórico |
| 8 | `docs/relatorios/TESTE_AGENTE_RESULTADO.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Mainnet Autônomo 04:59 UTC | Teste operacional | Resultados operacionais | Concluído | Histórico |
| 9 | `docs/relatorios/PHASE_EMERGENCY_AUTO_START_FORENSIC_REPORT.md` | `0b19446` \| `2026-10-28` | PID 6528 / Task Scheduler | Forense read-only | Auto-start identificado | `AUTO_START_IDENTIFIED` | Contido |
| 10 | `docs/relatorios/PHASE_EMERGENCY_CONTAINMENT_REPORT.md` *(+ espelho)* | `0b19446` \| `2026-10-28` | Agente vivo / Self-Coding | Contenção operacional | PID 6528 elevado | `BLOCKED` (na data) | Superado pelo item 11 |
| 11 | `docs/relatorios/PHASE_EMERGENCY_CONTAINMENT_FINAL_REPORT.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Varredura 13 vetores auto-start | Forense read-only | 0 vetores ativos | `CONTAINED` | Contido |
| 12 | `docs/relatorios/PHASE_DOCKER_FORENSIC_HARDENING_REPORT.md` | `0b19446` \| `2026-10-28` | Docker, Compose, Build Context | Forense + fix Dockerfile | Leak build corrigido | `DOCKER_CONTAINED` | Contido (daemon off) |
| 13 | `docs/relatorios/PHASE_SIGNER_FORENSIC_AUTHORITY_REPORT.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | `remote_signer` & `:8443` | Call-graph estático | Crítico: oráculo cego | `SIGNER_AUTHORITY_MAPPED` | Endurecido em `signer_policy.py` |
| 14 | `docs/relatorios/PHASE_SECURITY_POST_ROTATION_VERIFICATION.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Credenciais locais pós-rotação | Hashes SHA-256 | Ainda `OLD_REFERENCE` | `BLOCKED` | **Metadados `.secrets/*hashes.json` de `2026-09-29`; estado atual NÃO VERIFICADO** |
| 15 | `docs/relatorios/PHASE_SIGNER_HARDENING_POST_ROTATION_REPORT.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | ACL + rotação signer | Metadados e hashes | Sem traço rotação/ACL | `BLOCKED` | **Idem; rotação externa não verificável** |
| 16 | `docs/relatorios/PHASE_SIGNER_HARDENING_POST_ROTATION_VERIFICATION.md` | `0b19446` \| `2026-10-28` | 10 credenciais + ACL | Hashes SHA-256 | 10 `OLD_REFERENCE` | `BLOCKED` | **Hashes de `2026-09-29`; NÃO VERIFICADO** |
| 17 | `docs/relatorios/PHASE_SIGNER_HARDENING_POST_ROTATION_FINAL.md` | `0b19446` \| `2026-10-28` | Verificação final manual | Metadados e hashes | 9+ `OLD_REFERENCE` | `BLOCKED` | **Hashes de `2026-09-29`; NÃO VERIFICADO** |
| 18 | `docs/relatorios/PHASE_SIGNER_TOKEN_ROTATION_REPORT.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | 4 tokens locais auth | Rotação + verificação | 4 novos; pend. externo | `BLOCKED` | **4 locais gerados em `09-29`; externos/wallet NÃO VERIFICADOS** |
| 19 | `docs/relatorios/PHASE_2F_POST_AUDIT_TEST_ISOLATION_REPORT.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Isolamento testes / self-coding | Hardening de suíte | Isolamento verificado | `BLOCKED` (externo) | Isolamento ativo (`conftest.py`) |
| 20 | `docs/relatorios/PHASE_2F_FIX_FINANCIAL_AUTHORITY_REPAIR_REPORT.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | `launch_executor`, `trade`, `wallet` | Remediação código | 2 defeitos corrigidos | Remediado | Aplicado |
| 21 | `docs/relatorios/PHASE_2F_FINAL_ADVERSARIAL_CLOSURE_REPORT.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Gate `require_multisig` & `PREPARED` | Adversarial + 4 testes | `4/4` testes crash | `VERIFIED` | Aplicado |
| 22 | `docs/relatorios/PHASE_2G_FORENSIC_ARCHITECTURE_REPORT.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | `AutonomyLoop` & `DurableScheduler` | Forense arquitetural | Spec lease/DLQ | Especificado | Implementado |
| 23 | `docs/relatorios/PHASE_2G_FINAL_ARCHITECTURE_SPEC.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Máquina estados `scheduled_jobs` | Especificação formal | Regras lease | Especificado | Implementado |
| 24 | `docs/relatorios/PHASE_2G_STEP_1_VERIFIED.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Schema `scheduled_jobs` | Step 1 | Schema + repo | `STEP_1_VERIFIED` | Aplicado |
| 25 | `docs/relatorios/PHASE_2G_STEP1_REPORT.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Step 1 Scheduler | Relatório Step 1 | Idem acima | `STEP_1_VERIFIED` | Aplicado |
| 26 | `docs/relatorios/PHASE_2G_STEP2_REPORT.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Contract + Bridge | Step 2 | `claim_job` | Verificado | Aplicado |
| 27 | `docs/relatorios/PHASE_2G_STEP3_REPORT.md` *(+ espelho)* | `3a79a28` \| `2026-10-27` | Worker `DurableScheduler` | Step 3 | Worker integrado | `STEP_3_VERIFIED` | Aplicado (`bb9acdb`) |
| 28 | `docs/relatorios/PHASE_2G_STEP4_REPORT.md` | `0b19446` \| `2026-10-28` | Liveness + Watchdog health | Step 4 | Contrato `/api/health` | `STEP_4_VERIFIED` | Aplicado |
| 29 | `reports/00_inventory.md` | `2f11a1d` \| `2026-11-12` | Inventário Conway-01 | Read-only + Devnet | Inventário base | Concluído | Superado por `03`/`99` |
| 30 | `reports/01_claims_ledger.md` | `2f11a1d` \| `2026-11-12` | Claims públicas vs. código | Reconciliação | Ledger de afirmações | Concluído | Atualizado via `claims_check.py` |
| 31 | `reports/02_standards_study.md` | `2f11a1d` \| `2026-11-12` | Padrões oficiais | Estudo normas | Conformidade e gaps | Concluído | Referência |
| 32 | `reports/03_test_results_matrix.md` | `d1de739` \| `2026-11-14` | Fases 2–4 & Blocos 1–4 | `audit_new` + `310/310` | `48/48` + `310/310` | `APROVADO` | Histórico (`2026-11-14`; +28 arq até `11-16`) |
| 33 | `reports/99_improvement_plan.md` | `d1de739` \| `2026-11-14` | Fases 5–6 & P0–P3 | Consolidação | `SEC-01`..`09`, `SYNC-01` | `100% APLICADO` | Aplicado até `11-14` |

---

## 10. Tabela Consolidada de Achados e Status Atual

### 10.1 Achados `SEC-*`, `SYNC-01`, `OPS-01`, `LIQ-01`, `QUAL-01`

| ID | Severidade | Arquivo / Linha | Descrição | Status | Commit |
| :--- | :---: | :--- | :--- | :---: | :--- |
| **`SEC-01`** | Crítica (P0) | `payment_service/lightning_receipts.py:48-76`, `api/routes_x402.py:67-93` | Preimage Lightning aceito com `expected_payment_hash=None` | **CORRIGIDO** | `4e5cb02` (`2026-11-12`) |
| **`SEC-02`** | Crítica (P0) | `api/routes_storefront_api.py:535-660` | Mock em `/api/x402/cards/native/settle` sem `verify_receipt()` | **CORRIGIDO** | `2c767a2` (`2026-11-12`) |
| **`SEC-03`** | Crítica (P0) | `scripts/conway_supervisor.ps1`, `scripts/public_gateway.py` | Token Cloudflare hardcoded/bypass `:8787`. Token antigo pode estar no histórico Git; rotação não verificável; `secret_scan --history` não rodado. | **CORRIGIDO NO CÓDIGO** | `dda3a02` (`2026-11-12`) |
| **`SEC-04`/`07`** | Alta (P1) | `security/pq_passport.py`, `miner_onboarding/onboarding_service.py` | Passaporte PQ SHA-256 sem FIPS 204 e revogação | **CORRIGIDO** | `1b7a16a` (`2026-11-12`) |
| **`SEC-05`** | Alta (P0/P1) | `miner_onboarding/onboarding_service.py`, `models.py`, `pricing_policy.py` | Race US$ 20, share trivial, oráculo XMR, reorg P2Pool | **CORRIGIDO** | `0ead6c5` (`2026-11-12`) |
| **`SEC-06`/`09`** | Média (P1) | `api/routes_control.py:46-61` | Kill-switch não cancelava `RUNNING`/`QUEUED` nem loop | **CORRIGIDO** | `8d42d12` (`2026-11-12`) |
| **`LIQ-01`** | Funcional/Seg. | `economic_core/institutional_liquidity_sync.py` | Monero PoW → x402 → Multisig 2-de-2 / `BurnChecked` | **CORRIGIDO / IMPL.** | `3a09050` (`2026-11-12`) |
| **`QUAL-01`/`OPS-01`** | Média (P2) | `requirements.lock`, `ts_executor/package-lock.json`, `Cargo.lock` | Lockfiles com hashes SHA-256 e allowlist | **CORRIGIDO** | `e8918ee` (`2026-11-12`) |
| **`SYNC-01`** | Média (P1) | `main.py`, `api/storefront_page.py`, `docs/public_claims.json` | Dessincronização de métricas on-chain | **CORRIGIDO** | `0dd1ad6` (`2026-11-12`), `e79e9a3` (`2026-11-12`), `d1de739` (`2026-11-14`), `1719cf1` (`2026-11-16`) |

### 10.2 Achados de `AUDITORIA_SOLANA.md` (`2026-10-25`) — Origem e Status Atual

- **Origem de `x402_native_card_protocol.py` e `routes_cartorio.py`:** `git log --all -S "x402_native_card_protocol"` encontrou **20 commits** em histórico de branches anteriores (`2026-10-21..27`: `9ff8e8c..2c5622a`, `ad2d4a5`, `51ae001`, `d9b87a9`, `cca4567`), antes de `AUDITORIA_SOLANA.md` ser commitado em `d73e3d9` (`2026-11-11`). Esses arquivos existiram em branches anteriores de outubro e foram removidos/consolidados antes de `feat/cognitive-reasoning-index`.
- **`x402_native_agent_cards` (`miner_onboarding/models.py:123`, `onboarding_service.py:433-475`):** Tabela de cartões virtuais de utilidade (`AAC-402`) emitidos ao quitar US$ 20 no onboarding Monero. O `full_pan` é derivado deterministicamente de `SHA-256(miner_id)` e o `cvv` é fixo (`"777"`). Consumida por `finance/daily_reconciliation_ledger.py:229`, `onboarding_service.py:551` e testes (`test_phase5_solana_monero_x402_rigor.py:255`, `test_audit_bloco2_ts_and_security.py:418`). Em `docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md:15` é descrita como credencial de utilidade `AAC-402` (não cartão bancário real).
- **`NOTARY-BLOCK-001..003` (`api/routes_storefront_api.py:226-243`):** Citado exclusivamente em `routes_storefront_api.py` (`cartorio_ledger()`), não em `docs/public_claims.json`.
- **`tests/test_native_card_multirail.py` (`lido, não executado`):** Valida `/api/x402/cards/native/order` e `/settle` nos 3 trilhos (USDC, SOL, Lightning) com `409` replay e `402` falha usando `monkeypatch`.

| ID | Severidade | Arquivo Original → Atual | Status Atual |
| :--- | :---: | :--- | :--- |
| **`CRÍTICA-01`** | Crítica | `x402_native_card_protocol.py` (branches `10/2026`) → `routes_storefront_api.py:535-660`, `onboarding_service.py:433-475` | **PARCIAL** (`CONWAY_SECURITY_SALT`/`stored_pan`/`stored_cvv` ausentes; `onboarding_service.py` grava `full_pan` determinístico e `cvv` fixo sintéticos) |
| **`ALTA-01`** | Alta | `payment_service/work_receipts.py:137-141` | **CORRIGIDO** |
| **`ALTA-02`** | Alta | `routes_cartorio.py` (branches `10/2026`) → `routes_storefront_api.py:125-257` | **PARCIAL / REMOVIDO** (emissão gratuita ausente; `/ledger` retorna 3 blocos fixos) |
| **`MÉDIA-01`** | Média | `x402_native_card_protocol.py:361` → `work_receipts.py:179` | **ARQUIVO ORIGINAL INEXISTENTE** |
| **`MÉDIA-02`** | Média | `api/routes_x402.py:826`, `api/routes_storefront_api.py:536,603` | **PENDENTE** (`verify_receipt` síncrono em `async def`) |
| **`MÉDIA-03`** | Média | `api/routes_x402.py` | **PARCIAL / MOVIDO** |
| **`MÉDIA-04`** | Média | `routes_x402_native_cards.py` → `routes_storefront_api.py:558` | **PENDENTE** (sem desafio-resposta Ed25519) |
| **`MÉDIA-05`** | Média | `work_receipts.py:167`, `routes_storefront_api.py:409-442` | **CORRIGIDO** (micro-USDC + `_verify_sol_card_receipt` via `quote_sol_lamports`) |
| **`BAIXA-01/02`** | Baixa | `x402_native_card_protocol.py:552`, `routes_x402_native_cards.py:63` | **REMOVIDO** |
| **`BAIXA-03`** | Baixa | `solana_8004/register_8004_conway.ts:227-228` | **PENDENTE** (`signer.secretKey` reutilizada) |

---

## 11. Inventário Completo por Arquivo (`tests/` — 338 arquivos `.py` + TS/Rust)

> **Verificação por Script:** `VERIFIED_TABLE_TOTALS: files=338 funcs=3221 skips=26`

### 11.1 Parte A — `tests/audit_new/` e `tests/test_a*` até `tests/test_m*` (133 arquivos)

| Caminho | Tipo (INFERÊNCIA) | Módulo Coberto | Funções `test_*` (estático) | Skips | Estado | Evidência de Execução | Data | Rodou antes/depois do último commit relevante |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- | :---: | :--- |
| `tests/audit_new/agent_redteam/test_phase4_agent_redteam.py` | segurança/red-team | `phase4_agent_redteam` | 10 | 0 | PASSOU (sessão anterior) | `00:48` (`62 passed`), `03:10` (`74 passed`) | `2026-11-16` | DEPOIS de policy/engine.py (`9f8926c|2026-10-16`), ANTES de HEAD (`745ed45|04:24Z`) [rodou 03:10Z] |
| `tests/audit_new/test_phase2_security.py` | segurança | `phase2_security` | 30 | 0 | PASSOU (sessão anterior) | `00:48` (`62`), `02:55` (`47`), `03:10` (`74`) | `2026-11-16` | DEPOIS de miner_onboarding (`d1de739|2026-11-14`), ANTES de HEAD (`745ed45|04:24Z`) [rodou 03:10Z] |
| `tests/audit_new/test_phase3_quality.py` | segurança | `phase3_quality` | 8 | 0 | PASSOU (sessão anterior) | `00:48` (`62 passed`), `03:10` (`74 passed`) | `2026-11-16` | DEPOIS de payment_service/work_receipts.py (`3e57647|2026-11-15`), ANTES de HEAD (`745ed45|04:24Z`) [rodou 03:10Z] |
| `tests/audit_new/test_phase5_solana_monero_x402_rigor.py` | segurança | `phase5_solana_monero_x402_rigor` | 9 | 0 | PASSOU (sessão anterior) | `00:48`, `03:10`, `04:08` (`19`), `04:17` (`11`) | `2026-11-16` | DEPOIS de work_receipts (`3e57647|2026-11-15`), ANTES de c28ed6c (`04:18:42Z`) e HEAD (`04:24Z`) [rodou 04:17Z] |
| `tests/audit_new/test_sync_and_gateway.py` | segurança | `sync_and_gateway` | 5 | 0 | PASSOU (sessão anterior) | `00:48` (`62 passed`), `03:10` (`74 passed`) | `2026-11-16` | DEPOIS de storefront/public_claims (`1719cf1|02:15Z`), ANTES de HEAD (`04:24Z`) [rodou 03:10Z] |
| `tests/test_accounting.py` | unitário/módulo | `accounting` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent.py` | unitário/módulo | `agent` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_brain_config.py` | unitário/módulo | `agent_brain_config` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_core.py` | unitário/módulo | `agent_core` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_deep_protocol_and_security.py` | segurança | `agent_deep_protocol_and_security` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_e2e_resilience_and_security.py` | segurança | `agent_e2e_resilience_and_security` | 6 | 2 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 2 skips) | — | NÃO EXECUTADO |
| `tests/test_agent_frontier_evals.py` | unitário/módulo | `agent_frontier_evals` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_iq_profit_and_tech_map.py` | unitário/módulo | `agent_iq_profit_and_tech_map` | 6 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | DEPOIS de agent_core/autonomy_loop.py (`4234534|2026-10-30`), ANTES de HEAD (`04:24Z`) [rodou 03:14Z] |
| `tests/test_agent_iq_system_orchestration.py` | unitário/módulo | `agent_iq_system_orchestration` | 14 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | DEPOIS de autonomy_loop.py (`4234534|2026-10-30`), ANTES de HEAD (`04:24Z`) [rodou 03:14Z] |
| `tests/test_agent_production_hardening_evals.py` | segurança | `agent_production_hardening_evals` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_agent_treasury_signer_and_observability.py` | segurança | `agent_treasury_signer_and_observability` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_anchor_gas_unified_ledger_r4.py` | unitário/módulo | `anchor_gas_unified_ledger_r4` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_api.py` | unitário/módulo | `api` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_app_multisig_binding.py` | segurança | `app_multisig_binding` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_approve_operation_binding.py` | unitário/módulo | `approve_operation_binding` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_arbitrage_executor.py` | unitário/módulo | `arbitrage_executor` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_audit_bloco1_runtime_fixes.py` | segurança | `audit_bloco1_runtime_fixes` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | `reports/03_test_results_matrix.md` | `2026-11-14` | NÃO EXECUTADO |
| `tests/test_audit_bloco2_ts_and_security.py` | segurança | `audit_bloco2_ts_and_security` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | `reports/03_test_results_matrix.md` | `2026-11-14` | NÃO EXECUTADO |
| `tests/test_audit_bloco3_web_gateway_metrics.py` | segurança | `audit_bloco3_web_gateway_metrics` | 8 | 0 | PASSOU (sessão anterior) | `00:08` (`72`), `02:55` (`47`), `03:22` | `2026-11-16` | DEPOIS de api/routes_status.py (`bb9acdb|01:21:36Z`), ANTES de HEAD (`04:24Z`) [rodou 03:22Z] |
| `tests/test_authorized_real_work.py` | unitário/módulo | `authorized_real_work` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_auto_executor.py` | unitário/módulo | `auto_executor` | 9 | 1 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 1 skip) | — | NÃO EXECUTADO |
| `tests/test_automaton_mainnet_mode.py` | unitário/módulo | `automaton_mainnet_mode` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_automaton_parity_gaps.py` | unitário/módulo | `automaton_parity_gaps` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_autonomous_burn_engine.py` | unitário/módulo | `autonomous_burn_engine` | 4 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | ANTES de execute_onchain_burn.py (`c28ed6c|04:18:42Z`) [rodou 03:14Z] |
| `tests/test_autonomous_loop.py` | unitário/módulo | `autonomous_loop` | 21 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | DEPOIS de agent_core/autonomy_loop.py (`4234534|2026-10-30`), ANTES de main.py (`4367a78|03:49Z`) [rodou 03:14Z] |
| `tests/test_autonomy_guardrails.py` | segurança | `autonomy_guardrails` | 14 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | DEPOIS de policy/engine.py (`9f8926c|2026-10-16`), ANTES de HEAD (`04:24Z`) [rodou 03:14Z] |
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
| `tests/test_cognitive_cost.py` | unitário/módulo | `cognitive_cost` | 17 | 0 | PASSOU (sessão anterior) | `02:56` glob `*cognitive*.py` (`104 passed`) | `2026-11-16` | DEPOIS de cognitive_index (`d1de739|2026-11-14`), ANTES de HEAD (`04:24Z`) [rodou 02:56Z] |
| `tests/test_cognitive_economic_integration.py` | integração | `cognitive_economic_integration` | 7 | 0 | PASSOU (sessão anterior) | `02:56` glob `*cognitive*.py` (`104 passed`) | `2026-11-16` | DEPOIS de cognitive_index (`d1de739|2026-11-14`), ANTES de HEAD (`04:24Z`) [rodou 02:56Z] |
| `tests/test_cognitive_reasoning_index.py` | unitário/módulo | `cognitive_reasoning_index` | 8 | 0 | PASSOU (sessão anterior) | `02:56` glob `*cognitive*.py` (`104 passed`) | `2026-11-16` | DEPOIS de cognitive_index (`d1de739|2026-11-14`), ANTES de HEAD (`04:24Z`) [rodou 02:56Z] |
| `tests/test_colony_governance.py` | unitário/módulo | `colony_governance` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_config_no_duplicate_attrs_cf1.py` | unitário/módulo | `config_no_duplicate_attrs_cf1` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_conway_mint_resolution.py` | unitário/módulo | `conway_mint_resolution` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_crash_recovery.py` | unitário/módulo | `crash_recovery` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_creator_goal.py` | unitário/módulo | `creator_goal` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_credits.py` | unitário/módulo | `credits` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_credits_topup_mainnet_r20.py` | unitário/módulo | `credits_topup_mainnet_r20` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_daily_cap_policy_engine_db2.py` | unitário/módulo | `daily_cap_policy_engine_db2` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_daily_reconciliation_ledger.py` | unitário/módulo | `daily_reconciliation_ledger` | 7 | 0 | PASSOU (sessão anterior) | `00:38` Segurança/Reconc. (`80 passed`) | `2026-11-16` | DEPOIS de daily_reconciliation_ledger.py (`38f3a4a|2026-11-10`), ANTES de HEAD (`04:24Z`) [rodou 00:38Z] |
| `tests/test_database_postgres_wrapper.py` | unitário/módulo | `database_postgres_wrapper` | 1 | 0 | PASSOU (sessão anterior) | `00:08` Deploy/Gateway (`72 passed`) | `2026-11-16` | ANTES de database.py (`385c997|2026-11-15`? Não: 385c997 foi 2026-11-15 21:02Z, rodou 00:08Z em 11-16; ANTES de HEAD 04:24Z) |
| `tests/test_devnet_observer.py` | unitário/módulo | `devnet_observer` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_devnet_prep.py` | unitário/módulo | `devnet_prep` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_devnet_send_outcome_l5.py` | unitário/módulo | `devnet_send_outcome_l5` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_docker_secret_hardening.py` | segurança | `docker_secret_hardening` | 13 | 2 | PASSOU (sessão anterior) | `00:08` Deploy/Gateway (`72 passed`; 2 skips) | `2026-11-16` | DEPOIS de Dockerfile (`f27d302|2026-10-11`), ANTES de deploy/oci (`d5bb247|01:25Z`) [rodou 00:08Z] |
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
| `tests/test_fluid_memory.py` | unitário/módulo | `fluid_memory` | 2 | 0 | PASSOU (sessão anterior) | `03:56` Memória Fluida (`2 passed`) | `2026-11-16` | ANTES de working tree sujo em fluid_memory.py (`03:57:11Z`) [rodou 03:56Z; commit 76fbfec 03:57:04Z] |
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
| `tests/test_knowledge_skills.py` | unitário/módulo | `knowledge_skills` | 10 | 0 | PASSOU (sessão anterior) | `03:14` (`146`), `03:45` (`23 passed`) | `2026-11-16` | DEPOIS de skills/ (`a2d6d86|2026-11-09`), ANTES de work_fulfillment (`0b9ae5c|04:09Z`) [rodou 03:45Z] |
| `tests/test_launches_fallback.py` | unitário/módulo | `launches_fallback` | 8 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | DEPOIS de skills/memecoins (`a2d6d86|2026-11-09`), ANTES de HEAD (`04:24Z`) [rodou 00:40Z] |
| `tests/test_learn1_trade_memory.py` | unitário/módulo | `learn1_trade_memory` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_learned_skill_injection_r26.py` | unitário/módulo | `learned_skill_injection_r26` | 7 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | DEPOIS de skills/ (`a2d6d86|2026-11-09`), ANTES de HEAD (`04:24Z`) [rodou 03:14Z] |
| `tests/test_learner_export_flags_r7.py` | unitário/módulo | `learner_export_flags_r7` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_learning_anchor.py` | unitário/módulo | `learning_anchor` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_legacy_transfer_gate_l1.py` | unitário/módulo | `legacy_transfer_gate_l1` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_lesson_skills.py` | unitário/módulo | `lesson_skills` | 8 | 0 | PASSOU (sessão anterior) | `03:14` (`146`), `03:45` (`23 passed`) | `2026-11-16` | DEPOIS de skills/ (`a2d6d86|2026-11-09`), ANTES de work_fulfillment (`0b9ae5c|04:09Z`) [rodou 03:45Z] |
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
| `tests/test_mainnet_scheduler_authority.py` | unitário/módulo | `mainnet_scheduler_authority` | 9 | 0 | PASSOU (sessão anterior) | `00:40` (`95`), `01:20` (`19`), `03:48` | `2026-11-16` | ANTES de main.py (`4367a78|03:49:21Z`) [rodou 03:48Z] |
| `tests/test_mainnet_wallet_identity_sync.py` | unitário/módulo | `mainnet_wallet_identity_sync` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_market_signal_skill.py` | unitário/módulo | `market_signal_skill` | 16 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_memecoin_launcher.py` | unitário/módulo | `memecoin_launcher` | 7 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | DEPOIS de skills/memecoins (`a2d6d86|2026-11-09`), ANTES de HEAD (`04:24Z`) [rodou 00:40Z] |
| `tests/test_memecoins.py` | unitário/módulo (`-m net`) | `memecoins` | 15 | 0 | DESELECTED (`-m net`) | `00:40` Scheduler+Memecoins (`15 deselected`) | `2026-11-16` | DESELECTED (-m net às 00:40Z) |
| `tests/test_memory_injection_r7.py` | unitário/módulo | `memory_injection_r7` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_memory_soul.py` | unitário/módulo | `memory_soul` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_metering.py` | unitário/módulo | `metering` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_micro_capital.py` | unitário/módulo | `micro_capital` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_miner_onboarding_pipeline.py` | integração | `miner_onboarding_pipeline` | 9 | 0 | PASSOU (sessão anterior) | `02:56` Onboarding+CRI+PQ (`104 passed`) | `2026-11-16` | DEPOIS de onboarding_service.py (`d1de739|2026-11-14`), ANTES de HEAD (`04:24Z`) [rodou 02:56Z] |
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
| `tests/test_oci_deploy_assets.py` | unitário/módulo | `oci_deploy_assets` | 4 | 0 | PASSOU (sessão anterior) | `00:08` (`72`), `01:20` (`19`), `03:10` (`74`) | `2026-11-16` | DEPOIS de deploy/oci (`d5bb247|01:25:43Z`), ANTES de HEAD (`04:24Z`) [rodou 03:10Z] |
| `tests/test_offline_multisig_protocol.py` | segurança | `offline_multisig_protocol` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_ollama_sandbox_cycle.py` | unitário/módulo | `ollama_sandbox_cycle` | 12 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_ops_briefing.py` | unitário/módulo | `ops_briefing` | 15 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_ops_directive.py` | unitário/módulo | `ops_directive` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_own_token.py` | unitário/módulo | `own_token` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_own_token_skills.py` | unitário/módulo | `own_token_skills` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_owner_withdrawal_autonomous_cap.py` | unitário/módulo | `owner_withdrawal_autonomous_cap` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_payment_reconciliation.py` | unitário/módulo | `payment_reconciliation` | 24 | 0 | PASSOU (sessão anterior) | `00:38` Segurança/Reconc. (`80 passed`) | `2026-11-16` | DEPOIS de reconciliation.py (`d1de739|2026-11-14`), ANTES de HEAD (`04:24Z`) [rodou 00:38Z] |
| `tests/test_payment_transient_rpc_p2.py` | unitário/módulo | `payment_transient_rpc_p2` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase10_observer.py` | integração | `phase10_observer` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase11a_economic_repair.py` | integração | `phase11a_economic_repair` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase11b_security.py` | segurança | `phase11b_security` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase11b_soak.py` | e2e/integração | `phase11b_soak` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase13s_recovery_audit.py` | segurança | `phase13s_recovery_audit` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase13t_adversarial.py` | segurança/red-team | `phase13t_adversarial` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase14_production_cognitive_ops.py` | integração | `phase14_production_cognitive_ops` | 30 | 1 | PASSOU (sessão anterior) | `02:56` glob `*cognitive*.py` (`104 passed`; 1 skip estático) | `2026-11-16` | DEPOIS de api/routes_cognitive.py (`d1de739|2026-11-14`), ANTES de HEAD (`04:24Z`) [rodou 02:56Z] |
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
| `tests/test_phase2f_launch_authority.py` | integração | `phase2f_launch_authority` | 1 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | DEPOIS de skills/memecoins (`a2d6d86|2026-11-09`), ANTES de HEAD (`04:24Z`) [rodou 00:40Z] |
| `tests/test_phase2f_post_audit_self_coding_isolation.py` | segurança | `phase2f_post_audit_self_coding_isolation` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2F_POST_AUDIT_TEST_ISOLATION_REPORT.md` | `2026-09-28` | NÃO EXECUTADO |
| `tests/test_phase2g_final_adversarial.py` | segurança/red-team | `phase2g_final_adversarial` | 30 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase2g_scheduler_repo.py` | integração | `phase2g_scheduler_repo` | 8 | 0 | PASSOU (sessão anterior) | `00:40` (`95`), `03:48` | `2026-11-16` | DEPOIS de scheduler_repo.py (`67864a5|2026-10-11`), ANTES de main.py (`4367a78|03:49:21Z`) [rodou 03:48Z] |
| `tests/test_phase2g_step2.py` | integração | `phase2g_step2` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2G_STEP2_REPORT.md` | Out/2026 | NÃO EXECUTADO |
| `tests/test_phase2g_step3.py` | integração | `phase2g_step3` | 13 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2G_STEP3_REPORT.md` | Out/2026 | NÃO EXECUTADO |
| `tests/test_phase2g_step4.py` | integração | `phase2g_step4` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | `PHASE_2G_STEP4_REPORT.md` | Out/2026 | NÃO EXECUTADO |
| `tests/test_phase2g_step5.py` | integração | `phase2g_step5` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase2g_step6_handoff.py` | integração | `phase2g_step6_handoff` | 22 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase2g_step7_cutover.py` | integração | `phase2g_step7_cutover` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase33_inference_router.py` | integração | `phase33_inference_router` | 28 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase35_autonomy_loop.py` | integração | `phase35_autonomy_loop` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase38_autonomous_propose.py` | integração | `phase38_autonomous_propose` | 7 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | DEPOIS de autonomy_loop.py (`4234534|2026-10-30`), ANTES de HEAD (`04:24Z`) [rodou 03:14Z] |
| `tests/test_phase38_launch_executor.py` | integração | `phase38_launch_executor` | 17 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | DEPOIS de skills/memecoins (`a2d6d86|2026-11-09`), ANTES de HEAD (`04:24Z`) [rodou 00:40Z] |
| `tests/test_phase38_mint_cooldown.py` | integração | `phase38_mint_cooldown` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase38_stale_task_reclaim.py` | integração | `phase38_stale_task_reclaim` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase38_trade_loop_jam.py` | integração | `phase38_trade_loop_jam` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase38_v0_signer_prefix.py` | segurança | `phase38_v0_signer_prefix` | 1 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase39_autonomous_remit.py` | integração | `phase39_autonomous_remit` | 6 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | DEPOIS de autonomy_loop.py (`4234534|2026-10-30`), ANTES de HEAD (`04:24Z`) [rodou 03:14Z] |
| `tests/test_phase41_arbitrage_scanner.py` | integração | `phase41_arbitrage_scanner` | 21 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase4_devnet_broadcast.py` | integração | `phase4_devnet_broadcast` | 5 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase5_hardening.py` | segurança | `phase5_hardening` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase6_mainnet_prep.py` | integração | `phase6_mainnet_prep` | 27 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_phase9_live_devnet.py` | e2e/integração | `phase9_live_devnet` | 35 | 7 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 7 skips) | — | NÃO EXECUTADO |
| `tests/test_policy_engine.py` | unitário/módulo | `policy_engine` | 27 | 0 | PASSOU (sessão anterior) | `03:14` Autonomia 11 suítes (`146 passed`) | `2026-11-16` | DEPOIS de policy/engine.py (`9f8926c|2026-10-16`), ANTES de HEAD (`04:24Z`) [rodou 03:14Z] |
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
| `tests/test_rate_limit_loopback_security.py` | segurança | `rate_limit_loopback_security` | 2 | 0 | PASSOU (sessão anterior) | `00:38` (`80`), `03:03` (`5 passed`) | `2026-11-16` | ANTES de security/rate_limit.py (`a03b697|03:03:55Z`) [rodou 03:03:05Z] |
| `tests/test_raydium_cpmm_launcher.py` | unitário/módulo | `raydium_cpmm_launcher` | 5 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | DEPOIS de skills/memecoins (`a2d6d86|2026-11-09`), ANTES de HEAD (`04:24Z`) [rodou 00:40Z] |
| `tests/test_react_loop.py` | unitário/módulo | `react_loop` | 17 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_real_client_e2e.py` | e2e/integração | `real_client_e2e` | 11 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_real_work.py` | unitário/módulo | `real_work` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_reconciliation_wallet_binding.py` | unitário/módulo | `reconciliation_wallet_binding` | 3 | 0 | PASSOU (sessão anterior) | `00:38` Segurança/Reconc. (`80 passed`) | `2026-11-16` | DEPOIS de reconciliation.py (`d1de739|2026-11-14`), ANTES de HEAD (`04:24Z`) [rodou 00:38Z] |
| `tests/test_rental.py` | unitário/módulo | `rental` | 14 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_replication.py` | unitário/módulo | `replication` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_research_skills.py` | unitário/módulo | `research_skills` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_rotate_local_tokens.py` | unitário/módulo | `rotate_local_tokens` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_route_leaks_m4.py` | unitário/módulo | `route_leaks_m4` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_routes_cognitive.py` | unitário/módulo | `routes_cognitive` | 9 | 0 | PASSOU (sessão anterior) | `02:56` glob `*cognitive*.py` (`104 passed`) | `2026-11-16` | DEPOIS de api/routes_cognitive.py (`d1de739|2026-11-14`), ANTES de HEAD (`04:24Z`) [rodou 02:56Z] |
| `tests/test_routes_trading.py` | unitário/módulo | `routes_trading` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_rpc_helper_allowlists.py` | unitário/módulo | `rpc_helper_allowlists` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_rpc_host_validation.py` | unitário/módulo | `rpc_host_validation` | 7 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_rpc_redirects_l7.py` | unitário/módulo | `rpc_redirects_l7` | 6 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_rpc_solana_py.py` | unitário/módulo | `rpc_solana_py` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_rpc_url_redaction_m2.py` | unitário/módulo | `rpc_url_redaction_m2` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_runtime_bugfixes.py` | unitário/módulo | `runtime_bugfixes` | 3 | 0 | PASSOU (sessão anterior) | `01:20`, `03:03`, `03:10` (`74`), `03:48` | `2026-11-16` | DEPOIS de durable_scheduler (`bb9acdb|01:21:36Z`), ANTES de main.py (`4367a78|03:49:21Z`) [rodou 03:48Z] |
| `tests/test_runtime_regressions_2026_10.py` | unitário/módulo | `runtime_regressions_2026_10` | 19 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; gate CI) | — | NÃO EXECUTADO |
| `tests/test_runway.py` | unitário/módulo | `runway` | 10 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_sandbox_isolation.py` | unitário/módulo | `sandbox_isolation` | 10 | 3 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático; 3 skips) | — | NÃO EXECUTADO |
| `tests/test_sandbox_profile.py` | unitário/módulo | `sandbox_profile` | 9 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_scheduler_handlers.py` | unitário/módulo | `scheduler_handlers` | 31 | 0 | PASSOU (sessão anterior) | `00:40` Scheduler+Memecoins (`95 passed`) | `2026-11-16` | ANTES de durable_scheduler.py (`bb9acdb|01:21:36Z`) [rodou 00:40Z] |
| `tests/test_schema_validator_nonfinite_sv2.py` | unitário/módulo | `schema_validator_nonfinite_sv2` | 2 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_schema_version_get_db_r28.py` | unitário/módulo | `schema_version_get_db_r28` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_schema_version_r28.py` | unitário/módulo | `schema_version_r28` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_scripts_rpc_url_redacted.py` | unitário/módulo | `scripts_rpc_url_redacted` | 2 | 0 | PASSOU (sessão anterior) | `02:56` Onboarding+CRI+PQ (`104 passed`) | `2026-11-16` | ANTES de scripts/execute_onchain_burn.py (`c28ed6c|04:18:42Z`) [rodou 02:56Z] |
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
| `tests/test_signer_policy_production.py` | segurança | `signer_policy_production` | 14 | 0 | PASSOU (sessão anterior) | `00:38` Segurança/Reconc. (`80 passed`) | `2026-11-16` | DEPOIS de signer_policy.py (`045d7c1|2026-10-29`), ANTES de HEAD (`04:24Z`) [rodou 00:38Z] |
| `tests/test_signer_policy_tx_totals_and_quorum.py` | segurança | `signer_policy_tx_totals_and_quorum` | 22 | 0 | PASSOU (sessão anterior) | `00:38` Segurança/Reconc. (`80 passed`) | `2026-11-16` | DEPOIS de signer_policy.py (`045d7c1|2026-10-29`), ANTES de HEAD (`04:24Z`) [rodou 00:38Z] |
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
| `tests/test_solana_hardening_improvements.py` | segurança | `solana_hardening_improvements` | 2 | 0 | PASSOU (sessão anterior) | `00:18`, `03:10` (`74`), `04:17` (`11`) | `2026-11-16` | ANTES de execute_onchain_burn.py (`c28ed6c|04:18:42Z`) [rodou 04:17:36Z] |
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
| `tests/test_task_description_injection_r7.py` | unitário/módulo | `task_description_injection_r7` | 2 | 0 | PASSOU (sessão anterior) | `02:56` Onboarding+CRI+PQ (`104 passed`) | `2026-11-16` | DEPOIS de database.py (`385c997|2026-11-15`), ANTES de HEAD (`04:24Z`) [rodou 02:56Z] |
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
| `tests/test_work_fulfillment.py` | unitário/módulo | `work_fulfillment` | 7 | 0 | PASSOU (sessão anterior) | `04:08` (`19 passed`) | `2026-11-16` | ANTES de work_fulfillment.py (`0b9ae5c|04:09:31Z`) [rodou 04:08:32Z] |
| `tests/test_work_fulfillment_model.py` | unitário/módulo | `work_fulfillment_model` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_work_fulfillment_refusal.py` | unitário/módulo | `work_fulfillment_refusal` | 4 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_work_inbox_opportunity.py` | unitário/módulo | `work_inbox_opportunity` | 8 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_work_receipts.py` | unitário/módulo | `work_receipts` | 3 | 0 | NÃO VERIFICADO NESTA SESSÃO | Existente (estático) | — | NÃO EXECUTADO |
| `tests/test_x402_buyer.py` | unitário/módulo | `x402_buyer` | 3 | 0 | PASSOU (sessão anterior) | `03:41` (`9 passed`) | `2026-11-16` | ANTES de x402_buyer.py (`f03237f|03:42:43Z`) e working tree sujo (`03:42:58Z`) [rodou 03:41:26Z] |
| `tests/test_x402_conformance.py` | unitário/módulo | `x402_conformance` | 11 | 0 | PASSOU (sessão anterior) | `00:43` (`109`), `01:42` (`17`) | `2026-11-16` | DEPOIS de routes_x402.py (`910cd93|01:43:10Z`? Não: rodou 01:42:01Z, ANTES de 910cd93) |
| `tests/test_x402_delivery_attestation.py` | e2e/integração | `x402_delivery_attestation` | 3 | 0 | PASSOU (sessão anterior) | `01:42`, `03:10` (`74`), `03:41` (`9`), `03:45`, `04:08` | `2026-11-16` | DEPOIS de work_orders.py (`910cd93|01:43:10Z`), ANTES de work_fulfillment (`0b9ae5c|04:09:31Z`) [rodou 04:08:32Z] |
| `tests/test_x402_exact_facilitator.py` | unitário/módulo | `x402_exact_facilitator` | 37 | 0 | PASSOU (sessão anterior) | `00:43` x402 6 suítes (`109 passed`) | `2026-11-16` | ANTES de routes_x402.py (`910cd93|01:43:10Z`) [rodou 00:43:27Z] |
| `tests/test_x402_lightning.py` | unitário/módulo | `x402_lightning` | 5 | 0 | PASSOU (sessão anterior) | `00:43` x402 6 suítes (`109 passed`) | `2026-11-16` | ANTES de routes_x402.py (`910cd93|01:43:10Z`) [rodou 00:43:27Z] |
| `tests/test_x402_mainnet_receipt.py` | unitário/módulo | `x402_mainnet_receipt` | 7 | 0 | PASSOU (sessão anterior) | `00:43` x402 6 suítes (`109 passed`) | `2026-11-16` | ANTES de routes_x402.py (`910cd93|01:43:10Z`) [rodou 00:43:27Z] |
| `tests/test_x402_payment_receipt_schema.py` | unitário/módulo | `x402_payment_receipt_schema` | 6 | 0 | PASSOU (sessão anterior) | `00:43` x402 6 suítes (`109 passed`) | `2026-11-16` | ANTES de routes_x402.py (`910cd93|01:43:10Z`) [rodou 00:43:27Z] |
| `tests/test_x402_v2_hardening.py` | segurança | `x402_v2_hardening` | 3 | 0 | PASSOU (sessão anterior) | `00:43` (`109`), `01:20`, `01:42`, `03:41` (`9`) | `2026-11-16` | DEPOIS de routes_x402.py (`910cd93|01:43:10Z`), ANTES de HEAD (`04:24Z`) [rodou 03:41:26Z] |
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

## 12. Matriz de Cobertura Numérica, Lacunas e Riscos

### 12.1 Matriz de Cobertura por Pasta (Contagem Estática por Referência em `tests/**/*.py`)

| Pasta / Módulo | Arq. de Teste Referenciando | Funções `test_*` | Auditorias Prévias | Situação Atual |
| :--- | :---: | :---: | :--- | :--- |
| `database.py` | 200 | 2.130 | `2F`, `2G`, Blocos 1–4 | Referenciado amplamente; suíte full não rodada no `HEAD` |
| `agent_core/` | 148 | 1.592 | `2F`, `2G`, Red-Team | `fluid_memory.py` com diff no working tree |
| `api/` | 113 | 1.168 | `AUDITORIA_SOLANA`, Blocos 1–4 | `test_native_card_multirail.py` **lido, não executado**; `MÉDIA-02/04` pendentes |
| `security/` | 102 | 1.226 | `PHASE_SIGNER_*`, `03_matrix` | Gate CI dedicado; `secret_scan --history` não rodado |
| `economic_core/` | 101 | 1.181 | `2F`, `LIQ-01` | Cobertura extensa; `15` testes `-m net` fora do CI |
| `finance/` | 86 | 887 | `2F`, `AUDITORIA_SOLANA` | Coberto em parte na sessão anterior |
| `policy/` | 65 | 989 | `agent_redteam/` | Rodou `03:14Z` antes de `4367a78`..`745ed45` |
| `skills/` | 57 | 638 | `2F` (`launch_executor`) | `test_memecoins.py` (`15`) deselected por `-m net` |
| `main.py` | 57 | 557 | Blocos 1–4 | Alterado em `4367a78` (`03:49:21Z`) |
| `payment_service/` | 51 | 591 | `AUDITORIA_SOLANA`, `SEC-01` | `x402_buyer.py` com diff no working tree |
| `scripts/` | 47 | 602 | `SEC-03`, `PHASE_DOCKER` | `execute_onchain_burn.py` (`c28ed6c` `04:18Z`) sem teste de `skipPreflight` |
| `native/` | 12 | 175 | `QUAL-01` (`Cargo.lock`) | `cargo test` não executado nesta auditoria |
| `miner_onboarding/` | 11 | 110 | `SEC-04/05/06/08` | `onboarding_service.py:433-475` grava `full_pan`/`cvv` sintéticos |
| `ts_executor/` | 5 | 63 | Bloco 2 | Cobertura TS rasa (`1` script CLI); `tsc` não executado |
| `solana_8004/` | 3 | 21 | `AUDITORIA_SOLANA` (`BAIXA-03`) | `BAIXA-03` pendente; `test_import.ts` não executado |
| `deploy/` | 1 | 4 | `PHASE_DOCKER` | `test_oci_deploy_assets.py` (`4` funções) |
| `archive/`, `airdrop-tool/`, `tools/`, `temp_automaton/`, `solana-release/`, `scratch/` | 0 | 0 | **NUNCA AUDITADAS** | Pastas legadas/auxiliares sem cobertura |

### 12.2 Lacunas, Riscos e Dívida Técnica Priorizados

1. **Risco Alto — `c28ed6c` (`skipPreflight=True`, `maxRetries=0`) sem teste e risco de queima duplicada:** `execute_onchain_burn.py:125-192` não tem chave de idempotência pré-broadcast e retorna `success: True` com `confirmed: False` após 12 tentativas.
2. **Risco Alto — Estado da rotação de segredos (`SEC-03`, `PHASE_SECURITY_*`, `.secrets/`):** `.secrets/agent_wallet.key` tem `LastWriteTimeUtc` `2026-11-10 02:10:19Z` e `current/old_credential_hashes.json` são de `2026-09-29`; migração de carteira continua `DEFERRED` nos relatórios; `secret_scan.py --history` não foi executado.
3. **Risco Alto — Testes `-m net` / `-m devnet` fora do CI (`pytest.ini:11`):** 15 funções de `tests/test_memecoins.py` excluídas por padrão.
4. **Risco Médio — Ledger fixo e PAN/CVV derivado:** `/api/cartorio/ledger` (`routes_storefront_api.py:224-257`) retorna 3 registros hardcoded (`NOTARY-BLOCK-001..003`); `onboarding_service.py:433-475` persiste `full_pan` derivado de `SHA-256(miner_id)` e `cvv` fixo sintético em `x402_native_agent_cards`.
5. **Risco Médio — Achados Pendentes de `AUDITORIA_SOLANA.md`:** `MÉDIA-02` (`verify_receipt` síncrono em `async def`), `MÉDIA-04` (sem Ed25519 challenge-response em `settle_native_card`), `BAIXA-03` (`register_8004_conway.ts:227-228`).
6. **Risco Médio / Dívida:** Cobertura TS rasa (`ts_executor`, `solana_8004`), Rust `cargo test` não re-executado no `HEAD`, 6 arquivos modificados no working tree (`LastWriteTimeUtc` `03:42Z–04:24Z`, anteriores à auditoria) e pastas legadas nunca auditadas.

---

## 13. Onde Paramos, Handover e Itens Não Verificados

- **Onde paramos:** `HEAD` `745ed45` (`2026-11-16 04:24:36Z`), 6 arquivos modificados anteriormente à auditoria (`+1` newline em 5 arquivos, remoção de BOM em `conway_supervisor.ps1`).
- **Checklist de Handover:** (1) Commitar/limpar os 6 arquivos do working tree; (2) Rodar `pytest tests -q`, `cargo test`, `tsc --noEmit` e `secret_scan.py --history`; (3) Corrigir `MÉDIA-02`, `MÉDIA-04`, `BAIXA-03`, ledger/PAN sintético e adicionar idempotência + testes a `execute_onchain_burn.py`.
- **Não Verificados (exigem execução):** Suíte full 338 arquivos no `HEAD`, `-m net`/`devnet`, `cargo test`, `tsc --noEmit`, `secret_scan --history`, Docker runtime, rotação externa de credenciais/wallet.

---

## 14. Mapa Mental do Sistema (Detalhado), Árvore Textual e Fluxograma de Dados

### 14.1 Mapa Mental do Sistema (Mermaid `mindmap`)

```mermaid
mindmap
  root((Conway Autonomous Agent))
    Arquitetura Base
      main.py: FastAPI app, lifespan e routers
      run_server.py: Launcher Uvicorn porta 8000
      database.py: SQLite/Postgres e audit log hash-chained
    Fluxo x402
      api/routes_x402.py: Recebe pedido e emite 402 V2
      payment_service/work_receipts.py: Valida USDC on-chain + memo
      payment_service/lightning_receipts.py: Valida invoice Lightning
      payment_service/work_orders.py: Persiste ordem e attestation
      agent_core/work_fulfillment.py: Executa e entrega resultado
      payment_service/x402_buyer.py: Compra M2M outbound com SSRF guard
    Onboarding Monero / P2Pool
      miner_onboarding/routes_miner.py: Rotas HTTP de onboarding
      miner_onboarding/stratum_proxy.py: Proxy Stratum shares P2Pool
      miner_onboarding/pricing_policy.py: Oraculo XMR fail-closed
      miner_onboarding/onboarding_service.py: Quita $20, gera passaporte e cartao
    Signer, Multisig & Policy
      security/signer_policy.py: Limites e regras de assinatura
      security/multisig.py: Assinaturas Ed25519 N-of-M offline
      security/remote_signer.py: Cliente RPC para signer externo
      policy/engine.py: PolicyEngine deterministico fora do LLM
    Scheduler & AutonomyLoop
      agent_core/autonomy_loop.py: Loop continuo devnet-first
      agent_core/durable_scheduler.py: Worker de jobs com lease SQLite
    Memoria & CRI
      agent_core/fluid_memory.py: Packing de contexto ate 400 tokens
      cognitive_index/irt_cat.py: Motor adaptativo 2PL IRT/CAT
    Camada LLM
      llm/provider.py: Interface agnostica BaseLLMProvider
      llm/openai_provider.py & local_llm_gate.py: Gate local/remoto
    Integracoes Externas (INFERENCIA)
      finance/solana_adapter.py & jupiter_swap.py: RPC Solana e swaps
      ts_executor/ & solana_8004/: Meteora DLMM, Raydium, 8004
    Deploy & Infra
      Dockerfile & docker-compose.yml: Container python 3.11-slim
      deploy/oci/: Kit ARM64 Compose, Postgres, Redis, Cloudflared
      scripts/conway_supervisor.ps1 & public_gateway.py: Supervisor e gateway
```

### 14.2 Árvore Textual Explicativa do Sistema

```text
Conway Autonomous Agent
├── Arquitetura Base
│   ├── main.py — Instancia FastAPI, lifespan (listener/scheduler) e monta 24 routers
│   ├── run_server.py — Ponto de entrada Uvicorn em 0.0.0.0:8000
│   └── database.py — Camada SQLite/PostgreSQL, tabelas operacionais e trilha de auditoria
├── Fluxo x402 (Pedido -> Pagamento -> Verificacao -> Entrega)
│   ├── api/routes_x402.py — Recebe POST /api/x402/work, retorna 402 V2 e valida pagamento
│   ├── payment_service/work_receipts.py — Verifica USDC SPL finalized, delta exato e memo SHA-256
│   ├── payment_service/lightning_receipts.py — Verifica preimage/invoice liquidada em SQLite
│   ├── payment_service/work_orders.py — Cria work_orders (UNIQUE signature) e Proof-of-Delivery
│   ├── agent_core/work_fulfillment.py — Executa pedido pago via LLM e entrega resultado
│   └── payment_service/x402_buyer.py — Cliente outbound M2M com teto $0.25 e guarda SSRF
├── Fluxo Monero / P2Pool Onboarding
│   ├── miner_onboarding/routes_miner.py — Endpoints de registro, benchmark e status do minerador
│   ├── miner_onboarding/stratum_proxy.py — Intercepta shares Stratum na sidechain P2Pool Mini
│   ├── miner_onboarding/pricing_policy.py — Oráculo XMR fail-closed na faixa [10, 2000] USD
│   └── miner_onboarding/onboarding_service.py — Quita US$ 20 com BEGIN IMMEDIATE e emite AAC-402
├── Signer, Multisig & Policy
│   ├── policy/engine.py — Avalia permissões de ferramentas deterministicamente fora do LLM
│   ├── security/multisig.py — Verifica assinaturas Ed25519 N-of-M vinculadas ao payload da tx
│   ├── security/signer_policy.py — Enforça limites por tx/hora/dia antes da assinatura
│   └── security/remote_signer.py — Delega assinatura ao servidor externo sem chave no processo
├── Scheduler & AutonomyLoop
│   ├── agent_core/autonomy_loop.py — Orquestra ciclos autônomos com sleep/wake e backoff
│   └── agent_core/durable_scheduler.py — Executa jobs persistidos em SQLite com lease e reclaim
├── Memória & CRI
│   ├── agent_core/fluid_memory.py — Seleciona memórias por utilidade sob orçamento de 400 tokens
│   └── cognitive_index/irt_cat.py — Calcula índice cognitivo via 2PL IRT/CAT (10..21 itens)
├── Camada LLM
│   ├── llm/provider.py — Abstração BaseLLMProvider agnóstica de provedor
│   └── llm/openai_provider.py & local_llm_gate.py — Seleção entre Ollama local e API externa
├── Integrações Externas [INFERÊNCIA de fronteira de rede]
│   ├── finance/solana_adapter.py & jupiter_swap.py — Transferências SPL, swaps Jupiter e Jito
│   ├── ts_executor/ & solana_8004/ — Depósitos Meteora DLMM, Raydium CPMM e registro 8004
│   └── scripts/execute_onchain_burn.py — Simulação e broadcast de BurnChecked no Mainnet
└── Deploy & Infra
    ├── Dockerfile & docker-compose.yml — Build Python 3.11-slim não-root e volume conway-data
    ├── deploy/oci/ — Stack ARM64 (Postgres, Redis, app, gateway, cloudflared sem portas expostas)
    └── scripts/conway_supervisor.ps1 & public_gateway.py — Supervisor Windows e proxy allowlist
```

### 14.3 Fluxograma de Dados (`flowchart TD`)

```mermaid
flowchart TD
    U["Cliente / Agente M2M"] -->|"POST /api/x402/work"| GW["scripts/public_gateway.py"]
    GW --> API["api/routes_x402.py"]
    API -->|"Sem prova"| P402["HTTP 402 + PAYMENT-REQUIRED V2"]
    API -->|"Prova Solana"| WR["payment_service/work_receipts.py"]
    API -->|"Prova Lightning"| LR["payment_service/lightning_receipts.py"]
    WR -->|"Validado"| WO["payment_service/work_orders.py (SQLite)"]
    LR -->|"Validado"| WO
    WO --> WF["agent_core/work_fulfillment.py"]
    WF -->|"Contexto"| FM["agent_core/fluid_memory.py"]
    WF -->|"Inferencia"| LLM["llm/provider.py (Ollama / OpenAI)"]
    WF -->|"Entrega + SHA-256"| U

    MINER["Minerador XMR (Stratum)"] --> SP["miner_onboarding/stratum_proxy.py"]
    SP --> OS["miner_onboarding/onboarding_service.py"]
    OS -->|"Quita $20"| PASS["sovereign_agent_passports + x402_native_agent_cards"]

    LOOP["agent_core/autonomy_loop.py / durable_scheduler.py"] --> PE["policy/engine.py"]
    PE -->|"Requer aprovacao"| MS["security/multisig.py + signer_policy.py"]
    MS --> RS["security/remote_signer.py"]
    RS -->|"Tx assinada"| SOL["finance/solana_adapter.py / execute_onchain_burn.py"]
```
