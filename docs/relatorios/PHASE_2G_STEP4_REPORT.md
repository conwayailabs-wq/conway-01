# PHASE 2G-IMPLEMENTATION STEP 4 — SCHEDULER LIVENESS + WATCHDOG HEALTH CONTRACT

## STATUS: STEP_4_VERIFIED

---

## 1. ARQUIVOS EFETIVAMENTE ALTERADOS

| Arquivo | Ação | Descrição |
|---|---|---|
| `agent_core/scheduler_liveness.py` | CRIADO | Módulo puro de liveness read/write — sem iniciar o DurableScheduler |
| `api/routes_status.py` | ALTERADO | `/api/health` estendido com `scheduler_health` e `autonomy_health` |
| `scripts/watchdog.py` | ALTERADO | `read_scheduler_health()` + `check_scheduler_health()` + chamada em `run_loop` |
| `tests/test_phase2g_step4.py` | CRIADO | 14 testes herméticos conforme especificação |

**Arquivos NÃO alterados (confirmação):**
- `agent_core/durable_scheduler.py` — intacto
- `agent_core/scheduler_repo.py` — intacto
- `agent_core/wake_bridge.py` — intacto
- `agent.py` / `AutonomyLoop` — intactos
- Todos os adapters financeiros Solana — intactos

---

## 2. LINHAS/TRECHOS RELEVANTES — `/api/health`

O endpoint `/api/health` retorna **sempre HTTP 200** (a API está de pé). O payload agora contém três dimensões independentes:

```python
# Campos adicionados ao retorno de /api/health:
{
    "scheduler_health": {
        "state": "NOT_STARTED | FRESH | STALE | UNKNOWN",
        "last_ping_at": float | None,
        "age_s": float | None,
        "stale_threshold_s": 120.0,
    },
    "autonomy_health": {
        "state": "NOT_STARTED | FRESH | STALE | UNKNOWN",
        "last_cycle_at": float | None,
        "age_s": float | None,
    },
}
```

Ambos os blocos são **fail-open**: se a leitura falhar por qualquer razão, o valor default é `{"state": "UNKNOWN"}` e o endpoint retorna 200 normalmente.

---

## 3. LÓGICA DO SCHEDULER LIVENESS (`agent_core/scheduler_liveness.py`)

```python
DEFAULT_STALE_THRESHOLD_S = 120.0   # 2 minutos
_LIVENESS_KEY = "scheduler_liveness_ping"

def read_liveness_ping() -> Dict[str, Any]:
    # Lê autonomy_kv WHERE key = 'scheduler_liveness_ping'
    # Ausência do key -> state = NOT_STARTED  (nunca iniciado)
    # age_s <= 120.0  -> state = FRESH         (saudável)
    # age_s >  120.0  -> state = STALE         (pode ter travado)

def write_liveness_ping() -> None:
    # Chamado por DurableSchedulerWorker._ping_liveness()
    # INSERT/UPDATE com updated_at incluído (NOT NULL constraint do schema)
    # NUNCA chamado automaticamente por este módulo
```

**Decisão:** `write_liveness_ping()` permanece no [`durable_scheduler.py`](file:///<REPO_ROOT>/agent_core/durable_scheduler.py) — o módulo `scheduler_liveness.py` é somente a camada de **leitura compartilhada** (health endpoint + watchdog).

---

## 4. LÓGICA DO AUTONOMYLOOP LIVENESS

Lida no `/api/health` via:
```python
SELECT value FROM autonomy_kv WHERE key = 'last_cycle_at'
```

- Ausente → `NOT_STARTED`
- `age_s <= 180.0` → `FRESH` (3 minutos — ciclos de autonomia são mais longos)
- `age_s > 180.0` → `STALE`

O `AutonomyLoop` continua escrevendo `last_cycle_at` no seu próprio ciclo; nenhuma alteração feita no `AutonomyLoop`.

---

## 5. CRITÉRIOS HTTP 200 vs 503

| Condição | HTTP |
|---|---|
| API FastAPI respondendo | **200** sempre |
| `scheduler_health.state = NOT_STARTED` | **200** — não é falha |
| `scheduler_health.state = FRESH` | **200** — saudável |
| `scheduler_health.state = STALE` | **200** — warning no payload, não erro HTTP |
| `autonomy_health.state = qualquer` | **200** — idem |
| `/api/health/db` com falha de integridade | **503** (endpoint separado) |

> O watchdog decide sobre restart baseado em `server_healthy()` (HTTP 200/não-200), não no conteúdo do payload de scheduler. O payload é para **observabilidade**, não para triggering.

---

## 6. LÓGICA DE RESTART DO WATCHDOG

```
run_loop():
  1. rental_verdict()  → se dead: kill_server + kill_signer + return
  2. signer_healthy()  → se down: restart_signer()
  3. gateway_enabled() → se down + backoff expirado: restart_gateway()
  4. server_healthy()  → se down: restart_server()
     └── se up:  check_scheduler_health()  [somente logging; sem restart]
  5. sleep(CHECK_INTERVAL_S)
```

`check_scheduler_health()` **nunca** chama `restart_server()`. A função apenas:
- `NOT_STARTED` → loga info
- `STALE` → loga warning
- `FRESH` / `UNKNOWN` → silêncio

---

## 7. PROVA: `scheduler_not_started` NÃO PROVOCA RESTART

Teste `test_watchdog_disabled_scheduler`:
```python
with patch.object(watchdog, "restart_server") as mock_restart:
    watchdog.check_scheduler_health()  # state = NOT_STARTED

mock_restart.assert_not_called()  # PASSED ✓
```

O log contém `"not started"` mas `restart_server` nunca é chamado.

---

## 8. PROVA: MOCK CONTINUA SEM PROCESSOS EXTERNOS

Teste `test_mock_watchdog_zero_external_process`:
```python
with patch("subprocess.Popen", ...) as mock_popen, \
     patch("subprocess.run", ...) as mock_run, \
     patch("agent_core.process_gate.assert_process_allowed", return_value="MOCK_BLOCKED"):
    watchdog.kill_stale_server()
    watchdog.start_server()

assert spawned == []   # ZERO processos spawned — PASSED ✓
assert "MOCK_EXTERNAL_PROCESS_BLOCKED" in log_text
```

O `process_gate.assert_process_allowed` retorna `"MOCK_BLOCKED"` → o código verifica `if _blocked is not None: return` antes de qualquer `subprocess.Popen` ou `subprocess.run`.

---

## 9. NÚMEROS EXATOS DE PYTEST

```
tests/test_phase2g_step4.py          14/14  PASSED   }
tests/test_phase2g_scheduler_repo.py  8/8   PASSED   }  44 passed
tests/test_phase2g_step2.py           9/9   PASSED   }   0 failed
tests/test_phase2g_step3.py          13/13  PASSED   }   0 skipped
─────────────────────────────────────────────────────   0 errors
TOTAL                                44/44  PASSED   (46.74s)
```

---

## 10. CONFIRMAÇÃO: AUTONOMYLOOP NÃO FOI MIGRADO

- `agent.py` — intacto (0 linhas alteradas)
- `AutonomyLoop` continua sendo o único motor de execução de ciclos autônomos
- O `DurableSchedulerWorker` não é iniciado por nenhum startup do FastAPI
- Nenhum `wake_events` foi removido ou migrado

---

## 11. CONFIRMAÇÃO: DURABLESCHEDULER NÃO INICIA AUTOMATICAMENTE

- `DurableSchedulerWorker.start()` não é chamado em nenhum `@app.on_event("startup")`
- `main.py` não foi alterado
- `agent_core/scheduler_liveness.py` **só lê** — nunca inicia o worker
- O único código que pode iniciar o scheduler é uma chamada explícita de `DurableSchedulerWorker().start()` que não existe em nenhum path de produção ainda

---

## 12. SOLANA SCOPE: PRESERVED

| Requisito | Status |
|---|---|
| Solana como blockchain-alvo | ✅ Preservado — nenhum novo adapter de chain |
| SOL/SPL como ativos on-chain | ✅ Inalterado |
| Remote Signer Solana | ✅ Inalterado |
| Jupiter / execução de swaps | ✅ Inalterado |
| `scheduler_liveness.py` imports | ✅ `uuid, time, typing, database.get_db` apenas |
| `scripts/watchdog.py` novo código | ✅ `json, urllib.request` apenas — zero dependências Solana adicionadas |
| Nenhum novo suporte multi-chain | ✅ Confirmado |

---

> **Não declarado:** PHASE 2G COMPLETE / PRODUCTION READY / REAL-MONEY READY / MAINNET READY
