# BLA (Blind LLM Agents) — Defesa de Borda e Proteção Anti-Exaustão

## Conceito e Limites no Ecossistema Conway-01

**BLA (`bla-agents`)** é uma técnica de defesa contra agentes automatizados de engenharia reversa por IA baseada em três camadas: **Poison** (iscas semânticas/honeypots), **Exhaustion** (estouro de janela de contexto/parsers) e **Entanglement** (amarração por hash).

### Invariantes Obrigatórios no Conway-01

1. **Onde NÃO aplicar BLA:**
   - **Proibido** ofuscar repositórios públicos Zero-Trust (`conway-01`, `plugin-conway-x402`), artefatos auditáveis do Cartório PQC ou bancos `conway_agent.db` (destruiria auditabilidade offline e gera risco de falso-positivo AV por uso dual).
   - **Não substitui criptografia:** confidencialidade real vem de `ML-KEM-768`, `AES-256-GCM` e isolamento de chaves (`security/remote_signer.py`).

2. **Uso Defensivo 1 — Canary Traps na Borda HTTP (`scripts/public_gateway.py`):**
   - Rotas iscas (`/.env`, `/.git/config`, `/api/internal/keys`, `/api/debug/env`, `/backup.sql`, etc.) são interceptadas localmente antes de tocar `:8000`.
   - Retornam `403` com marcação `X-Conway-Canary: trapped` (sem vazar falsos segredos que confundam scanners) e aplicam quarentena temporária (`429`) ao IP externo em `_canary_banned`, visível apenas localmente em `/__gateway_health`.

3. **Uso Defensivo 2 — Blindagem Anti-BLA quando o Conway lê código/APIs externas:**
   - Ao ingerir sites, APIs ou repositórios externos, o agente deve sempre impor **teto estrito de bytes** (ex.: `_MAX_RESPONSE_BYTES`), timeouts curtos, sanitização de controle e classificação `ContentOrigin.EXTERNAL_CONTENT` em `agent_core/injection_defense.py`, evitando que armadilhas de ruído/exaustão drenem tokens ou contexto do LLM local.

