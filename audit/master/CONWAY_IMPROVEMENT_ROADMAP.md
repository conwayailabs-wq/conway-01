# CONWAY-01 — PLANO DE MELHORIAS PRIORIZADO (TOP 20)

Ordenado por **Impacto**, **Risco de Implementação** e **Custo**, mantendo Ollama (`llama3.2:1b`), Conway-01 e Monero intactos.

| # | Melhoria | Área | Impacto | Risco | Custo | Estado / Evidência |
| :-: | :--- | :--- | :---: | :---: | :---: | :--- |
| 1 | Executar `scripts/setup_signer_acl.ps1` como Admin (ACL `C:\conway-secrets`) | Segurança | Crítico | Baixo | Baixo | **PENDENTE (Ação Admin Windows)** — `tests/test_signer_key_acl.py` (3 xfailed) |
| 2 | Migrar `urllib.request.urlopen` para `urlopen_no_redirect` (`x402_buyer.py`, `routes_storefront_api.py`) | Segurança / x402 | Alto | Baixo | Baixo | **CONCLUÍDO (Fase 0B)** |
| 3 | Expor 3 skills `conway-cyber-defense` ao cérebro central LLM via `ALLOWED_TOOLS` | IA / Segurança | Alto | Baixo | Baixo | **CONCLUÍDO (Fase 0B)** |
| 4 | Validar DNS em `_is_public_https_url()` usando `is_internal_network_url()` | Segurança / x402 | Alto | Baixo | Baixo | **CONCLUÍDO (Fase 4)** — `payment_service/x402_buyer.py` |
| 5 | Converter `/api/solana/telemetry` e `/api/rpc/blockhash` para `asyncio.to_thread` | Desempenho / Solana | Alto | Baixo | Baixo | **CONCLUÍDO (Fase 4)** — `api/routes_storefront_api.py` |
| 6 | Política de retenção/arquivamento para `runway_snapshots` e `radar_sweeps` (+ coreset episódico) | DB / Performance | Alto | Médio | Médio | **CONCLUÍDO (Fases 6 & 9)** — `agent_core/db_maintenance.py` |
| 7 | Roteamento contextual de ferramentas no prompt do Ollama (reduzir prompt-eval CPU) | IA / Performance | Alto | Médio | Médio | **CONCLUÍDO (Fase 10)** — `select_contextual_tool_schemas()` em `agent_core/llm_adapter.py` |
| 8 | Unificar visão read-only do catálogo (`plans.py` + `routes_catalog.py` + `TARIFFS`) para o LLM | Comércio / IA | Alto | Baixo | Médio | **CONCLUÍDO (Fase 6)** — `unified_catalog_summary()` em `product/plans.py` |
| 9 | Substituir `except ...: pass` silenciosos por logging estruturado com rate-limit | Arquitetura / Obs | Médio | Baixo | Médio | **CONCLUÍDO (Fase 4)** — `api/routes_status.py`, `lightning_receipts.py`, `onchain_telemetry.py` |
| 10 | Adicionar limite de leitura (`2 MB`) em `x402_buyer.py` (`_read_bounded`) | Segurança / x402 | Médio | Baixo | Baixo | **CONCLUÍDO (Fase 4)** — `payment_service/x402_buyer.py` |
| 11 | Adicionar limite de linha TCP (`16 KB`) em `StratumClientSession.handle()` (`:3334`) | Mineração / Segurança | Médio | Baixo | Baixo | **CONCLUÍDO (Fase 4)** — `miner_onboarding/stratum_proxy.py` |
| 12 | Métricas de funil x402 (`quotes_402_issued` vs `orders_paid`) | Comércio / Vendas | Médio | Baixo | Baixo | **CONCLUÍDO (Fase 6)** — `api/routes_x402.py`, `monitoring/prometheus.py` |
| 13 | Flag `"stale"` + `"source"` em `/api/solana/telemetry` quando usar baseline sintético | Solana / Obs | Médio | Baixo | Baixo | **CONCLUÍDO (Fase 6)** — `api/routes_storefront_api.py` |
| 14 | Padronizar `run_gateway.py` para usar `urlopen_no_redirect` | API / Segurança | Baixo | Baixo | Baixo | **CONCLUÍDO (Fase 4)** — `scripts/run_gateway.py` |
| 15 | Consolidar scripts ad-hoc da raiz (`119` arquivos) em `scripts/diagnostics/` | Arquitetura | Baixo | Baixo | Médio | **OPCIONAL (Operador)** — limpeza organizacional futura de scripts de diagnóstico |
| 16 | Substituir f-strings SQL por queries explícitas (zerar Bandit B608) | Segurança / Código | Baixo | Baixo | Baixo | **CONCLUÍDO (Fase 6)** — `api/routes_cognitive.py`, `api/routes_economy.py` (0 B608 Médio/Alto) |
| 17 | Monitorar RAM (`FreePhysicalMemory`) na transição automática para `p2pool.exe` / `xmrig.exe` | Infra / Mineração | Alto | Baixo | Baixo | **CONCLUÍDO (Fase 10)** — `scripts/conway_supervisor.ps1` (fallback `light` se RAM `< 1024 MB`) |
| 18 | Prefixo estático consistente + ordenação determinística no prompt do Ollama para KV-cache | IA / Latência | Médio | Baixo | Baixo | **CONCLUÍDO (Fase 10)** — `STATIC_SYSTEM_PREFIX` + `sorted(prompt_schemas.keys())` em `agent_core/llm_adapter.py` |
| 19 | Configurar `TWITTER_API_KEY` e `TELEGRAM_COMMUNITY_CHAT_ID` (se desejado pelo operador) | Comércio / Social | Baixo | Baixo | Baixo | **OPCIONAL (Credencial Operador)** — `.secrets/.env` |
| 20 | Auditar `ts_executor/*.ts`, `native/` (Rust) e `api/storefront_page.py` + hardening multi-stack | Segurança / Cobertura | Médio | Baixo | Médio | **CONCLUÍDO (Fases 5 & 6)** — Rust SIMD AVX2 UB sanado, `Approve` decodificado, `build_cpmm_tx.ts` validado |

> **Extras Implementados (Fases 7–10):** Padrões A2A / ERC-8004 + P2Pool `--local-api` (Fase 7), alinhamento completo ao GitLab e eliminação de vestígios `Anonymo-777` (Fase 8), Motor de Compressão de IA `u8×i8` SIMD / `1-bit` / Pruning / Destilação (Fase 9), e correção do watchdog do Ollama + rotas do Gateway (Fase 8/10).
