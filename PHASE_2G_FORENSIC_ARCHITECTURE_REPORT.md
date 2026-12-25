# PHASE 2G — DURABLE SCHEDULER FORENSIC + ARCHITECTURE AUDIT

## 1. INVENTÁRIO DO SCHEDULER ATUAL
- **AutonomyLoop (`agent_core/autonomy_loop.py`)**: Uma thread *process-local* instanciada dentro da API (uvicorn) que orquestra os ciclos contínuos através de chamadas síncronas bloqueantes (`run_cycle`).
- **Sleep & Wake**: Usa `time.sleep()`. Há uma integração persistente (SQLite) com a tabela `wake_events` e chaves `sleep_until` na `autonomy_kv`. O loop lê o DB para acordar antecipadamente.
- **Task Queue (Execução Financeira)**: A "fila" atual é a leitura direta das tabelas financeiras (`transactions`, `trade_proposals`) através de `execute_ready_launch` e `run_autonomous_execution`, procurando o estado `READY` ou `PENDING_APPROVAL`.
- **Limitações e Sobrevivência**: 
  - Se o servidor reiniciar, o estado *in-memory* (`consecutive_errors`, backoff timeout local) é limpo. 
  - Só existe 1 worker (single-thread), portanto a duplicação não é tratada por locks transacionais, mas sim pela exclusão mútua natural da thread única. 
  - *Crash* durante um ciclo financeiro gera interrupção abrupta, confiando na idempotência financeira inserida na Phase 2F-FIX (estados `PREPARED`) para não haver replay de lado externo.

## 2. REQUISITOS DO DURABLE SCHEDULER
Para garantir tolerância a falhas escalável sem quebrar os *security gates*:
- **identity**: `job_id`, `idempotency_key` (evitar duplo agendamento).
- **execution status**: `SCHEDULED`, `RUNNING`, `FAILED`, `DEAD`, `SUCCEEDED`.
- **temporal boundaries**: `next_run_at` (agendamento futuro), `locked_until` (lease para exclusão mútua), `retry_at`.
- **context**: `agent_id`, `type`, `payload`.
- **observability**: `attempt_count`, `last_error`, `created_at`, `updated_at`.

*(Não usaremos prioridades dinâmicas no momento para manter a simplicidade; a ordem cronológica de `next_run_at` com exclusão `locked_until` é suficiente).*

## 3. MODELO DE ESTADOS E INVARIANTES
### Job State Machine
1. `SCHEDULED` → Worker claim (Update Atômico) → `RUNNING` (define `locked_until`).
2. `RUNNING` → Execução sem erros → `SUCCEEDED`.
3. `RUNNING` → Exceção capturada (retryable) → `SCHEDULED` (aumenta `attempt_count`, novo `next_run_at` com backoff).
4. `RUNNING` → Max attempts atingido ou falha terminal explícita → `DEAD` (DLQ).
5. `RUNNING` → Processo crashou (timeout de lease expira) → `UNKNOWN_RECOVERY`.

### Invariantes:
- O Scheduler é puramente operacional (orquestração). **Ele NUNCA concede autorização financeira.** O código do Job deve sempre evocar `require_multisig()` internamente.
- O Scheduler não pode converter uma *intenção* numa execução silenciosa caso exista *side-effect* dúbio (financial crash state).

## 4. CONCURRENCY E LEASE EM SQLITE
**Atomic Claim:** Para impedir que dois workers assumam o mesmo Job:
```sql
UPDATE scheduled_jobs 
SET status = 'RUNNING', locked_until = ?, locked_by = ? 
WHERE id = ? AND (status = 'SCHEDULED' OR (status = 'RUNNING' AND locked_until < ?))
```
- **Lease duration:** 5 minutos. Renovações (heartbeat local do job) devem ser feitas para jobs pesados, se houver. 
- Se o número de rows alteradas pela query acima for `0`, o worker não conseguiu o lock (assumido por outro) e aborta a execução do *job*. Seguro para SQLite.

## 5. RESTART E RECOVERY
- **(A) Crash antes do claim:** Job permanece `SCHEDULED`. Retomado no restart.
- **(B) Crash pós-claim (durante inicialização da task):** Job fica preso como `RUNNING`. Quando `locked_until` passar, outro worker (ou o mesmo pós-restart) assumirá.
- **(C) Crash durante execução financeira:** Aqui a integração com a Phase 2F-FIX brilha. O Scheduler tentará dar reclaim pós-timeout, e executará o Job novamente. Porém, a rotina financeira do Job apontará que o `status_onchain` da proposal é `PREPARED`. A função abortará por `replay_prevented`. O Job, vendo o erro explícito de repetição insegura, mudará para `DEAD` (requer atenção humana), protegendo os fundos de repetição de *broadcast*.
- **Conclusão:** O Scheduler delega ao domínio de negócio saber distinguir entre "não executado" e "possível side effect".

## 6. WAKE EVENTS
**Absorção:** `wake_events` deve ser DEPRECATED e **absorvido** pelo DurableScheduler. 
Atualmente, "acordar" o agente é um comando passivo ("execute um ciclo produtivo genérico agora"). No novo modelo, um `wake_event` será convertido num *Job* com `next_run_at = NOW` e um payload específico de domínio. Isso traz deduplicação natural (via `idempotency_key`) e garante que não percamos gatilhos por um *crash* que ocorra enquanto os *wake events* eram consumidos pela thread.

## 7. WATCHDOG LIVENESS E AUTONOMIA
A falha identificada na Phase 2E era: `watchdog.py` lê `GET /api/health`. Se a API está viva (200 OK), mas a thread do `AutonomyLoop` crasbou no fundo, o Watchdog nunca reinicia o serviço.
- **Solução:** O endpoint `/api/health` deve incluir um sub-check para a idade do último ciclo de agendamento (ou criar `/api/health/scheduler`).
- **Métrica necessária:** `last_successful_cycle_at`. Se `(time.time() - last_successful_cycle_at) > (3 * interval)`, o endpoint retorna HTTP 503. O Watchdog nativamente detectará o 503 e fará o restart.

## 8. RETRY, BACKOFF E DLQ
- Retries não são automáticos para todo tipo de erro. Erros de rede (Ex: timeout no Solana RPC) são *retryable*.
- O cálculo do `next_run_at` será base + `(backoff_multiplier ^ attempt_count)`.
- **DLQ (Dead Letter Queue):** Qualquer Job com `status = DEAD`. Interrompe a execução, mas permite que o administrador, via dashboard, inspecione a falha (e.g. problema de financiamento, RPC fora) e clique num botão "Requeue", convertendo-o manualmente de volta para `SCHEDULED`.

## 9. FINANCIAL DOMAIN BOUNDARY
- **Scheduler = QUANDO** (garante invocações periódicas ou agendadas duráveis).
- **Executor = COMO** (ex: `trade_execution.py`).
- **Authority = PERMISSÃO** (`multisig.py`, continua intacto dentro do Executor).
- **Idempotency = PROTEÇÃO** (o `PREPARED` state de transações, que previne o Scheduler de estragar as coisas).
- O Scheduler *não toca* nas tabelas de transação. Ele invoca a função *Python* wrapper (e.g. `run_autonomous_execution()`), que por sua vez obedece todas as diretrizes financeiras estabelecidas. Nenhuma authority é garantida ou contornada pelo fato da invocação vir do Scheduler.

## 10. TASK QUEUE INTEGRATION
As tabelas `transactions`, `trade_proposals`, e `memecoin_launches` contêm intenções de domínio. O Scheduler conterá a intenção de **execução sistêmica**.
- **Permanecem separadas.** O Scheduler não precisa duplicar o proposal inteiro em seu payload. Ele pode apenas agendar um Job do tipo `CYCLE_AUTONOMOUS_EXECUTION` a cada X segundos. Esse job invocará a verificação sobre aquelas tabelas de domínio. Opcionalmente, pode agendar Jobs específicos `PROCESS_PROPOSAL` com `payload: {"id": "123"}`, atuando como disparador atômico. Recomendado: Modelo híbrido.

## 11. MULTI-AGENT E CHILD AGENTS
O `agent_id` no schema permite particionamento. Se o Agent X agendar uma task para amanhã, o scheduler filtrará a execução passando o contexto daquele agente para a função resolvida. A autonomia financeira do agente filho continua submetida à sua carteira isolada. O agendamento da tarefa de um filho não herda os tokens de autoridade do criador.

## 12. SCHEMA DESIGN
```sql
CREATE TABLE scheduled_jobs (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL DEFAULT 'conway-01',
    job_type TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'SCHEDULED', -- SCHEDULED, RUNNING, SUCCEEDED, FAILED, DEAD
    next_run_at REAL NOT NULL,
    locked_until REAL,
    locked_by TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    last_error TEXT,
    idempotency_key TEXT UNIQUE,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE INDEX idx_scheduled_jobs_poll ON scheduled_jobs(status, next_run_at);
```
- **Migration:** Sem perdas ( backward-compatible ). As antigas tarefas periódicas no cron serão traduzidas para um seeding no `init_db()`.

## 13. OBSERVABILITY
O painel administrativo deve refletir uma query equivalente a:
- *Alive?* (via ping endpoint)
- *Total Pendentes:* count onde `status = SCHEDULED` e `next_run_at <= NOW`.
- *Total Processando:* count onde `status = RUNNING`.
- *DLQ Size:* count onde `status = DEAD`.
- *Atraso (Lag):* `NOW - MIN(next_run_at)` dos jobs pendentes.

## 14. FAILURE MATRIX
| Failure | Observed State | Expected Durable State | Recovery Action | Auto-Retry? | Human Attn? |
|---------|---------------|-------------------------|-----------------|-------------|-------------|
| Process crash (pre-claim) | Nenhum | `SCHEDULED` | Worker pega após restart | Sim | Não |
| Process crash (mid-RUNNING, no RPC) | DB Timeout | `RUNNING` (timeout) | Reclaim pós-timeout | Sim | Não |
| RPC Timeout pós broadcast | `PREPARED` e Timeout | `DEAD` (pela repulsa do módulo financeiro na 2a vez) | Abortado | **NÃO** | **SIM** |
| Duplicate worker init | Ambos tentam UPDATE id = X | Só um consegue `rows_affected = 1` | Perdedor ignora a tarefa | N/A | Não |
| Watchdog silent death | `/api/health` acusa falha | N/A | Watchdog mata o host do scheduler e o reinicia | N/A | Não |

## 15. TEST PLAN (Para Implementação Futura)
- `test_atomic_claim_concurrency`: Provar que N threads tentando capturar a mesma `job_id` resultam em apenas 1 ganho e N-1 rejects.
- `test_stale_lease_recovery`: Provar que após avançar o clock simulado, um job `RUNNING` bloqueado vira capturável.
- `test_dlq_transition_on_replay`: Provar que, ao agendar um job que executa um swap já no estado `PREPARED`, o reject financeiro transforma o job permanentemente em `DEAD` para não engarrafar o pipeline com repetições.
- `test_watchdog_scheduler_stall_detection`: Provar que travar o relógio interno (ou simular não-processamento prolongado) faz o health endpoint cair de 200 para 503, forçando o restart pelo guardião externo.

## 16. IMPLEMENTATION SEQUENCE (Não implementar agora)
- **Step 1:** Schema modification (`database.py` + migrations) & Models.
- **Step 2:** Atomic DB layer repository operations (`claim_job`, `fail_job`, `complete_job`).
- **Step 3:** Componente `DurableScheduler` (Worker Thread pool, polling tick).
- **Step 4:** Endpoint `/api/health/scheduler` e atualização do Watchdog payload rules.
- **Step 5:** Migrar o `AutonomyLoop` herdado, substituindo por inserções de jobs agendados e remover velhos `wake_events`.
- **Step 6:** Testes Concurrency, DLQ e Lease Timeout (Herméticos).
- **Step 7:** Phase 2G adversarial verification.

## VERDICT
**STATUS: READY_FOR_IMPLEMENTATION**

A arquitetura provada garante autonomia contínua durável. O bloqueio atômico de *lease* sobre SQLite, emparelhado com a blindagem de autorização pre-existente e as regras de *fail-closed* / DLQ para caminhos financeiros indeterminados (RPC side-effects), cumprem os rigorosos requisitos de proteção e resiliência deste sistema.
