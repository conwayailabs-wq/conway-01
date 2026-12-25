# CONWAY-01 — AUDITORIA DE BASE DE DADOS E CATÁLOGO DE PRODUTOS

**Módulos Analisados:** `database.py`, `data/conway_agent.db` (leitura `mode=ro`), `api/routes_catalog.py`, `product/plans.py`, `agent_core/memory.py`

## 1. Estado Real do Banco SQLite (`data/conway_agent.db`)
- **Configuração**: `journal_mode=wal`, `PRAGMA busy_timeout=30000`, `_SelfClosingConnection` fecha descritores ao sair de `with get_db() as conn:` (`database.py:90-109, 211-218`), corrigindo vazamentos antigos de handles.
- **Dimensão**: **79 tabelas**, **112 índices**. Maiores tabelas observadas:
  - `runway_snapshots`: **188.082 linhas**
  - `audit_logs`: **137.535 linhas**
  - `agent_memory_v3`: **66.761 linhas**
  - `policy_decisions`: **62.799 linhas**
  - `cognitive_cost_ledger`: **42.667 linhas**
  - `unified_spend_ledger`: **42.279 linhas**
  - `radar_sweeps`: **20.489 linhas**

## 2. Catálogo e Descoberta de Produtos
- **Catálogo Dinâmico (`api/routes_catalog.py:54-75`)**: `GET /api/catalog` retorna lista estática/dicionário em código de capacidades (`research`, etc.), enquanto `product/plans.py:27-100` define planos comerciais (`lab`, `pilot`, `ops`, `enterprise`) e `api/routes_x402.py` define `TARIFFS`.
- **Gap de Integração com o Cérebro**: Os produtos/planos estão espalhados entre `routes_catalog.py`, `product/plans.py`, `routes_x402.py` (`TARIFFS`) e `knowledge_library/` — **não existe uma tabela unificada de produtos no SQLite nem índice semântico único** consultável pelo Ollama.

## 3. Recomendações
- Implementar política de retenção/arquivamento (ex.: mover `runway_snapshots` e `radar_sweeps` com >30 dias para arquivo frio mensal) mantendo `audit_logs` intacto.
- Criar visão consolidada read-only de catálogo (`get_unified_catalog_summary()`) exposta ao briefing do `AgentCore` para o Ollama responder com precisão sobre preços, planos e entregas x402.
