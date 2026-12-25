# CONWAY-01 — AUDITORIA DE ARQUITETURA E ENGENHARIA DE SOFTWARE

**Módulos Analisados:** `main.py`, `run_server.py`, `config.py`, `database.py`, `agent_core/autonomy_loop.py`, `agent_core/durable_scheduler.py`, `scripts/conway_supervisor.ps1`

## 1. Fluxo Geral de Execução
- `scripts/conway_supervisor.ps1` atua como watchdog de 9 daemons no Windows (Monerod, P2Pool, Cloudflared, FastAPI `:8000`, Public Gateway `:8787/:8788`, XMRig, Ollama `:11434`, Stratum Proxy `:3334`, Community Bot).
- `run_server.py` injeta variáveis públicas (`STOREFRONT_PUBLIC_URL`, `X402_PUBLIC_URL`, `API_ALLOWED_HOSTS`) e inicia `uvicorn.run("main:app", host="127.0.0.1", port=8000)`.
- `main.py` inicializa DB (`init_db()`), valida config (`config_validator.py`), monta 22+ routers FastAPI e gerencia `AutonomyLoop` + `DurableSchedulerWorker` + `payment_service.listener_loop` no `lifespan`.

## 2. Problemas Identificados (Comprovados no Código)
1. **Exceções Silenciosas (43 ocorrências `except ...: pass`)**:
   - Ex.: `api/routes_status.py:38,54,77,121`, `api/routes_storefront_api.py:61,109,212`, `agent_core/auto_buyback.py:133,146`, `agent_core/heartbeat.py:102`.
   - **Consequência**: Falhas silenciosas mascaram degradação de RPC, timeouts ou erros de DB.
2. **Proliferação de Arquivos na Raiz e `archive/`**:
   - Raiz possui `119` arquivos (incluindo scripts ad-hoc `check_*.py`, `run_eval_debug.py`, `.db` antigos) e `archive/` possui `417` arquivos.
3. **Ponto Único de Falha (Single-Process Uvicorn)**:
   - `run_server.py` roda Uvicorn single-worker em `127.0.0.1:8000`. Um endpoint bloqueante satura o event loop/threadpool.
4. **Modo de Agendamento Dual (LEGACY vs DURABLE)**:
   - `DurableSchedulerWorker` roda em `LEGACY mode` quando `scheduling_authority` não possui lease válido (`agent_core/durable_scheduler.py:56-80`), exigindo o padrão *job-chain* nos handlers.

## 3. Melhorias Recomendadas
- Substituir `except Exception: pass` por logging estruturado (`logger.debug/warning`) com throttling.
- Consolidar scripts de diagnóstico da raiz em `scripts/diagnostics/`.
- Documentar formalmente o contrato single-worker SQLite WAL para evitar tentativas futuras de `--workers > 1` sem Postgres.
