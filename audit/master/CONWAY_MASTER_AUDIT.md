# CONWAY-01 / CONWAYAI — MASTER AUDIT REPORT (FASES 1–3)

**Data:** 2026-11-17  
**Branch:** `security/conway-cyber-defense-skill` (Somente Leitura + Documentação; nenhuma alteração de código nesta execução)  
**Site Público:** `https://conwayagent.net/`  
**Remote Git:** `https://gitlab.com/conway-core-group/conway-agent.git`  
**Host:** Windows 11 | AMD Ryzen 5 7000 Series | AMD Radeon Graphics (sem CUDA) | 16 GB RAM  

---

## 1. Resumo Executivo

O ecossistema **Conway-01** é um agente autônomo econômico nativo de Solana composto por **2.144 arquivos** (excluindo `venv/`, `node_modules/`, `.git/`, `backups/`), totalizando **175.414 linhas Python** distribuídas em pacotes modulares (`agent_core/`, `api/`, `payment_service/`, `security/`, `economic_core/`, `finance/`, `chain/`, `miner_onboarding/`, `skills/`, `scripts/`).

### Postura Atual Comprovada no Código
- **Pontos Fortes**:
  - Separação estrita de autoridade financeira: servidor FastAPI (`:8000`) nunca carrega chaves privadas Mainnet; assinatura isolada em `remote_signer_server.py` (`:8443`) com decodificação independente (`security/remote_signer.py:describe_transaction`).
  - Public Gateway (`scripts/public_gateway.py` em `:8787` / `:8788`) com allowlist explícita de rotas, remoção de headers `Authorization`/cookies e rate limiting por IP.
  - Zero chamadas perigosas (`eval`, `exec`, `pickle.loads`, `shell=True`) em 219 arquivos de produção escaneados via AST.
  - Injeção de prompt protegida em múltiplas camadas (`security/injection_defense.py`, `agent_core/injection_defense.py`) + `policy_engine.py`.
- **Pontos Críticos de Atenção**:
  1. **Crescimento descontrolado de tabelas SQLite**: `runway_snapshots` (188.082 linhas), `audit_logs` (137.535), `agent_memory_v3` (66.761), `policy_decisions` (62.799) sem política automática de retenção/arquivamento.
  2. **Latência e Concorrência CPU**: `llama3.2:1b` no Ollama (`:11434`) disputa CPU/RAM (16 GB) com `monerod.exe` (sync LMDB ~91–92%), `xmrig.exe`, FastAPI (`:8000`), Public Gateway (`:8788`) e `cloudflared.exe`.
  3. **Exceções silenciosas**: **43 blocos `except ...: pass`** detectados via AST nos pacotes centrais (`api/`, `agent_core/`, `payment_service/`, `security/`), mascarando falhas de RPC ou DB.
  4. **Isolamento ACL Windows pendente**: 3 testes em `tests/test_signer_key_acl.py` permanecem `xfail` aguardando execução humana como Administrador de `scripts/setup_signer_acl.ps1`.

---

## 2. Mapa Completo da Arquitetura

```
Internet (conwayagent.net)
   │
   ▼
[Cloudflare Tunnel (cloudflared.exe)]
   │
   ▼
[Public Gateway :8787/:8788] (scripts/public_gateway.py — Allowlist + Rate Limit)
   │
   ▼
[FastAPI Admin & API :8000] (main.py + api/routes_*.py + payment_service/api.py)
   ├──► [SQLite WAL] (data/conway_agent.db — 79 tabelas, 112 índices)
   ├──► [Ollama Local LLM :11434] (llama3.2:1b — agent_core/llm_adapter.py)
   ├──► [Remote Signer :8443] (security/remote_signer.py — sem chave no server)
   └──► [Solana RPC HTTPS] (chain/rpc.py + security/resilient_rpc.py)

Processos Paralelos Gerenciados por scripts/conway_supervisor.ps1:
   ├── monerod.exe (:18081/:18083) — Priority BelowNormal durante sync
   ├── xmrig.exe — MoneroOcean (-t 1 light) até 100% sync → P2Pool (:3333)
   ├── miner_onboarding/stratum_proxy.py (:3334 → :3333)
   └── scripts/run_community_bot.py (Telegram long-polling)
```

---

## 3. Cobertura da Auditoria

### Áreas Efetivamente Analisadas (Com Evidência Direta)
- **A. Arquitetura**: `main.py`, `run_server.py`, `config.py`, `scripts/conway_supervisor.ps1`, `agent_core/autonomy_loop.py`, `agent_core/durable_scheduler.py` ([CONWAY_ARCHITECTURE_AUDIT.md](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/audit/master/CONWAY_ARCHITECTURE_AUDIT.md)).
- **B. Cérebro Central & IA**: `llm.env`, `agent_core/llm_adapter.py`, `agent_core/core.py`, `agent_core/memory.py`, `agent_core/tools.py`, `agent_core/skills/` ([CONWAY_AI_BRAIN_AUDIT.md](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/audit/master/CONWAY_AI_BRAIN_AUDIT.md)).
- **C. Cibersegurança**: `security/auth.py`, `security/network.py`, `security/remote_signer.py`, `security/injection_defense.py`, `security/policy_engine.py`, scan Bandit 1.9.4 + AST ([CONWAY_CYBERSECURITY_AUDIT.md](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/audit/master/CONWAY_CYBERSECURITY_AUDIT.md)).
- **D. x402 & Pagamentos**: `api/routes_x402.py`, `payment_service/work_orders.py`, `payment_service/x402_buyer.py`, `payment_service/treasury_identity.py` ([CONWAY_X402_PAYMENT_AUDIT.md](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/audit/master/CONWAY_X402_PAYMENT_AUDIT.md)).
- **E. Solana**: `chain/rpc.py`, `finance/signing.py`, `api/routes_storefront_api.py` ([CONWAY_SOLANA_AUDIT.md](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/audit/master/CONWAY_SOLANA_AUDIT.md)).
- **F. Mineração Monero**: `scripts/conway_supervisor.ps1`, `miner_onboarding/stratum_proxy.py` ([CONWAY_MONERO_MINING_AUDIT.md](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/audit/master/CONWAY_MONERO_MINING_AUDIT.md)).
- **G. Base de Dados & Catálogo**: `database.py`, `data/conway_agent.db` (read-only `mode=ro`), `api/routes_catalog.py`, `product/plans.py` ([CONWAY_DATABASE_CATALOG_AUDIT.md](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/audit/master/CONWAY_DATABASE_CATALOG_AUDIT.md)).
- **H. Comércio & Vendas**: `api/routes_catalog.py`, `api/routes_x402.py`, `product/plans.py`, `scripts/public_gateway.py` ([CONWAY_COMMERCE_SALES_AUDIT.md](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/audit/master/CONWAY_COMMERCE_SALES_AUDIT.md)).
- **I. APIs & Integrações**: `main.py`, `scripts/public_gateway.py`, `api/routes_control.py`, `api/routes_storefront_api.py` ([CONWAY_API_INTEGRATIONS_AUDIT.md](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/audit/master/CONWAY_API_INTEGRATIONS_AUDIT.md)).
- **J. Infraestrutura & Desempenho**: `llm.env`, `scripts/conway_supervisor.ps1`, `database.py` ([CONWAY_PERFORMANCE_AUDIT.md](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/audit/master/CONWAY_PERFORMANCE_AUDIT.md)).

### Áreas Ainda Não Analisadas Linha a Linha
- `ts_executor/*.ts` (TypeScript Raydium CPMM/DLMM builders)
- `native/` (módulo Rust SIMD AVX-512 / AVX2)
- `archive/` (417 arquivos históricos legados)
- `frontend/` e HTML inline em `api/storefront_page.py` (análise XSS/DOM completa)
- Conteúdo interno de `.secrets/.env` (intencionalmente não lido por regra de segurança)

---

## 4. Classificação Consolidada de Problemas

- **CRÍTICO (0 abertos no código auditado)** — Nenhum bypass ativo de assinatura ou vazamento de chave encontrado no código Python de produção; porém **Pendente Humano**: execução de `scripts/setup_signer_acl.ps1` (ACL Windows em `C:\conway-secrets`).
- **ALTO**:
  1. `runway_snapshots` (188k linhas) e `audit_logs` (137k linhas) crescendo sem rotação/purga programada.
  2. `api/routes_storefront_api.py` e `payment_service/x402_buyer.py` possuíam `urllib.request.urlopen` direto (já corrigido na branch `security/conway-cyber-defense-skill`, pendente aprovação de merge).
  3. Endpoints `/api/solana/telemetry` e `/api/rpc/blockhash` fazem chamadas síncronas (`def`, não `async def`) com `urlopen_no_redirect` bloqueando worker threads do Uvicorn durante timeouts RPC.
- **MÉDIO**:
  1. **43 blocos `except ...: pass`** silenciosos em `api/`, `agent_core/`, `payment_service/`.
  2. `_is_public_https_url()` em `payment_service/x402_buyer.py:31` não resolve DNS (diferente de `security/network.py:is_internal_network_url`).
  3. `AgentCore` usa `llama3.2:1b` com `max_tokens=80` e descrições de ferramentas truncadas em 80 chars, limitando raciocínio complexo multi-etapas sobre catálogo e vendas.
  4. `archive/` (417 arquivos) e múltiplos scripts soltos na raiz (`119` arquivos em `(root)`) aumentam superfície de confusão.
- **BAIXO**:
  1. `api/routes_economy.py` e `api/routes_cognitive.py` disparam alertas Bandit `B608` por interpolação de constantes SQL internas (não é entrada de usuário, mas dificulta auditoria automática).

---

## 5. Roadmap & Próximas Fases
Ver plano detalhado e as **20 melhorias priorizadas** em [CONWAY_IMPROVEMENT_ROADMAP.md](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/audit/master/CONWAY_IMPROVEMENT_ROADMAP.md).
