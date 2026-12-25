# Triagem de Arquivos Sujos no Working Tree (`G1`)

Gerado na branch `fix/prontidao` a partir da tag `fechamento-inicio` (`4af45e6`).  
Critério aplicado (sem descartar nenhum arquivo):
- **KEEP:** pertence diretamente aos Itens 1 a 6, com teste/evidência comprovando. Commitado em commit pequeno e explicado.
- **DESCONHECIDO:** mudança de sessões/frentes anteriores fora do escopo dos Itens 1 a 6. Mantido intocado no working tree para decisão do dono.
- **LIXO:** diff vazio (apenas CRLF/LF ou linha em branco final) ou artefato gerado em runtime. Mantido intocado para decisão do dono.

---

## 1. KEEP (Commitado)

| Arquivo | `git diff --stat` | Item / Motivo | Prova / Evidência |
| --- | --- | --- | --- |
| `api/storefront_vision.py` | `4 +-` (`+2/-2`) | **Item 3 (Remover afirmações falsas):** remove referência a `cartorio_soul_certificate` e `cartorio_agent_registration` como serviços ativos e corrige o modo de quittance de `Live on Stratum :3334` para `Paused — Stratum :3334 disabled until monerod/P2Pool are synchronized`. | `tests/test_audit_bloco3_web_gateway_metrics.py::test_argo_coherence_audit_refinements`, `tests/test_guardian_item3_no_false_claims.py` e `reports/evidence/g1_dirty_triage.txt`. |

---

## 2. DESCONHECIDO (Mantidos sem descarte para decisão do dono)

| Arquivo | `git diff --stat` | Resumo do diff observado |
| --- | --- | --- |
| `agent_core/autonomy_loop.py` | `194 +-` (`+106/-88`) | Ajuste de `_release_legacy_authority` e persistência de ciclo passivo `IDLE`. |
| `agent_core/community_bot.py` | `5 +-` | Fallback de `TELEGRAM_COMMUNITY_CHAT_ID` ignorando placeholder `CHANGE_ME`. |
| `agent_core/db_maintenance.py` | `16 +-` | Helper `_open_sqlite` com `PRAGMA busy_timeout = 30000`. |
| `agent_core/durable_scheduler.py` | `48 +-` | Lease de 120s e `reclaim_expired_active_cycle()` no worker durável. |
| `agent_core/scheduler_handlers.py` | `30 +` | Handler recorrente `DB_ONLINE_BACKUP` (24h). |
| `agent_core/work_fulfillment.py` | `132 +-` | Suporte a `deterministic_data` em `_compose_result`. |
| `agents_store.py` | `37 +-` | Migração defensiva de colunas em `agents` / `tasks`. |
| `api/routes_agent_services.py` | `9 +-` | Rate-limit via `RateLimitMiddleware._client_key` e memo `x402:<service_id>:<quote_id[:8]>`. |
| `api/routes_city.py` | `92 +-` | Migração de schema `startup_products` / `city_merchant_checkouts` / `city_plots`. |
| `api/routes_cognitive.py` | `19 +-` | Helper `_run_sync_offloaded` com `asyncio.to_thread`. |
| `api/routes_wallets.py` | `19 +-` | Ajuste na validação/normalização de `api_register_wallet`. |
| `database.py` | `35 +-` | Consumo atômico de `autonomy_wake_events`. |
| `finance/mainnet_cashbox.py` | `5 +-` | Proteção `sol_p is not None and float(sol_p) > 0` no mapa de preços. |
| `frontend/city/city_plots.js` | `6 +-` | Atualiza literais de fallback de burn (`35525375`) e locks (`11998217.10`, `5`) — **não KEEP** por manter literais fixos. |
| `frontend/city/ui_inspector.js` | `4 +-` | Link `/#cartorio` e exibição `SYNCING` quando `monerod` não sincronizado. |
| `frontend/cognitive_index.html` | `2 +-` | Redirecionamento para `/?...#cartorio` em vez de `/api/x402/work?...#cartorio`. |
| `frontend/conway_city.html` | `4 +-` | Links `/#cartorio` em vez de `/api/x402/work#cartorio`. |
| `llm/openai_provider.py` | `10 +-` | Tolera `usage=None` tratando como `{}`. |
| `llm/pricing.py` | `2 +` | Adiciona `qwen2.5:3b` e `qwen3:8b` com custo `0.0` (local). |
| `payment_service/work_receipts.py` | `18 +-` | Função `_is_valid_expected_memo` para validação estrita de memo USDC. |
| `scripts/conway_supervisor.ps1` | `180 +-` | Contadores de saúde (`MoneroRpcFailCount`, `ApiUnhealthyStreak`, `GwUnhealthyStreak`) e `Test-WatchdogActive`. |
| `scripts/jarvis_founder_server.py` | `14 +-` | Correção de regex `\s+` e `_ExclusiveThreadingHTTPServer` no Windows. |
| `scripts/public_gateway.py` | `33 +-` | Prefixo `/startup/`, timeout upstream 25s e captura de `ConnectionResetError`. |
| `scripts/reiniciar_servidor.ps1` | `20 +-` | Grava `data/deployed_commit.txt` antes de subir `run_server.py`. |
| `scripts/remote_signer_server.py` | `6 +-` | Leitura case-insensitive do header `Authorization`. |
| `scripts/seed_scheduler_jobs.py` | `10 +` | Seed do job `DB_ONLINE_BACKUP` (24h). |
| `scripts/start_mainnet_signer.ps1` | `26 +-` | Verificação de saúde autenticada quando o signer já está rodando. |
| `scripts/watchdog.py` | `200 +-` | Rotação de log (10 MB) e timeout de healthcheck para 10s. |
| `security/rate_limit.py` | `36 +-` | Janela curta de burst (5s) em `_SlidingWindow.add_and_check`. |
| `security/signer_policy.py` | `2 +` | Limpeza de `amounts` quando estado é `REJECTED`. |
| `static/app.js` | `5 +-` | Envio de `X-Operator-Token` em `exportAuditLogs()`. |
| `tests/conftest.py` | `23 +-` | `_live_server_running()` para evitar falso positivo de `_work_tree_untouched()` com servidor vivo. |
| `tests/test_e2e_economic_validation.py` | `2 +` | Exclui `.trunk`, `.ruff_cache`, `.hypothesis`, `.tmp` da varredura. |
| `tests/test_phase6_senior_architecture.py` | `4 +-` | Atualiza assert de telemetria offline para `source == "rpc_unavailable"`. |
| `tests/test_real_client_e2e.py` | `18 +-` | Fixture hermética de DNS/HTTP para `example.com`. |
| `tests/test_real_work.py` | `11 +-` | Fixture hermética de teste de trabalho. |
| `tests/test_sprint_m_gps_auction_escrow.py` | `3 +-` | Aceita status `p2pool_live` em `{"ONLINE", "SYNCING", "OFFLINE"}`. |
| `reports/gitleaks-baseline.json` | untracked | Baseline histórica de segredos revogados pré-GitLab (usada pelo `secret_origin_check.py`). |
| `scripts/secret_origin_check.py` | untracked | Script de auditoria somente leitura criado a pedido do dono em rodada anterior. |

---

## 3. LIXO (Artefatos de runtime ou diffs triviais de fim de linha — não descartados)

| Arquivo | `git diff --stat` / Status | Motivo |
| --- | --- | --- |
| `reports/DAILY_REPORT_AND_IMPROVEMENTS.md` | `19 +-` | Relatório diário sobrescrito automaticamente em `2026-11-27 22:38:29 UTC` pelo daemon vivo. |
| `reports/FINAL_REPORT.md` | `1 +` | Apenas 1 linha em branco no final do arquivo. |
| `tests/test_guardian_item5_readiness_check.py` | `1 +` | Apenas 1 linha em branco no final do arquivo. |
| `tests/test_autonomy_idle_not_restart_loop.py` | `1 +` | Apenas 1 linha em branco no final do arquivo. |
| `tests/test_phase5_hardening.py` | `0` (somente aviso CRLF/LF) | Nenhuma linha de código alterada. |
| `skills/memecoins/launch_executor.py` | `0` (somente aviso CRLF/LF) | Nenhuma linha de código alterada. |
| `reports/readiness_2026-11-28.json` | untracked | Saída JSON gerada em runtime pelo `scripts/readiness_check.py`. |
| `reports/work_orders/` | untracked | Diretório de entregas/artefatos gerado em runtime. |

