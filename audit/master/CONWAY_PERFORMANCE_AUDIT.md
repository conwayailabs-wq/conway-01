# CONWAY-01 — AUDITORIA DE INFRAESTRUTURA E DESEMPENHO

**Hardware Real:** AMD Ryzen 5 série 7000 | AMD Radeon Graphics (integrada, sem CUDA) | 16 GB RAM | Windows 11  
**Módulos Analisados:** `llm.env`, `scripts/conway_supervisor.ps1`, `agent_core/llm_adapter.py`, `database.py`, `api/routes_storefront_api.py`

## 1. Contenção de Recursos Observada
- **Concorrência de 9 Daemons**: `monerod.exe` (sync LMDB), `xmrig.exe`, `ollama.exe` (`llama3.2:1b`), `run_server.py`, `run_gateway.py`, `cloudflared.exe`, `stratum_proxy.py`, `run_community_bot.py`, e `p2pool.exe` (pós-sync).
- **Mitigações Já Presentes**:
  - `monerod.exe` rebaixado para `BelowNormal` (`conway_supervisor.ps1:81`).
  - `xmrig.exe` mantido em `-t 1 --randomx-mode=light --cpu-priority=0` durante o sync do Monero (`conway_supervisor.ps1:183`).
  - `Ollama`: `OLLAMA_KEEP_ALIVE=24h`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_FLASH_ATTENTION=1` (`conway_supervisor.ps1:223-226`).

## 2. Gargalos de Desempenho Comprovados
1. **Latência de Ciclo LLM (~330s/ciclo citado em `llm.env:13`)**: Prompt-eval em CPU de 26 ferramentas + 3.000 chars de memória consome CPU significativa.
2. **Crescimento de Tabelas SQLite (188k + 137k + 66k + 62k linhas)**: Consultas sem filtro temporal ou sem arquivamento aumentam tamanho da página em cache e tempo de checkpoint WAL.
3. **Endpoints Síncronos Bloqueantes**: `get_solana_telemetry()` e `get_rpc_blockhash()` em `api/routes_storefront_api.py` bloqueiam threads do Uvicorn durante timeouts de rede.

## 3. Otimizações Sem Interromper Serviços
- Reduzir tamanho do prompt de ferramentas enviado ao Ollama (roteamento contextual por `task_type`).
- Converter endpoints RPC de `routes_storefront_api.py` para `async def` + `asyncio.to_thread()`.
- Arquivar snapshots antigos (`runway_snapshots` > 30 dias) em janela de baixa carga.
