# PHASE 2G-IMPLEMENTATION STEP 1 — SCHEDULER SCHEMA + ATOMIC REPOSITORY

## STATUS: STEP_1_VERIFIED

---

## 1. ARQUIVOS ALTERADOS

| Arquivo | Ação | Descrição |
|---|---|---|
| `database.py` | ALTERADO | `init_db()` — tabela `scheduled_jobs` adicionada com schema completo e migration idempotente |
| `agent_core/scheduler_repo.py` | CRIADO | Repository atômico: `create_job`, `get_job`, `claim_job`, `complete_job`, `fail_job`, `fail_job`, `mark_unknown_recovery`, `requeue_job`, `reclaim_expired_jobs`, `renew_job_lease` |
| `tests/test_phase2g_scheduler_repo.py` | CRIADO | Suíte de 8 testes herméticos |

**Arquivos NÃO alterados (confirmação):**
- `agent_core/auto_executor.py` — intacto
- `agent_core/profit_remit.py` — intacto
- `economic_core/trade_execution.py` — intacto
- `finance/solana_adapter.py` — intacto
- `skills/memecoins/launch_executor.py` — intacto
- `wallet.py` — intacto
- `database.py` tabelas financeiras — intactas

---

## 2. SCHEMA / MIGRATION

```sql
CREATE TABLE IF NOT EXISTS scheduled_jobs (
    id                TEXT PRIMARY KEY,
    agent_id          TEXT NOT NULL DEFAULT 'conway-01',
    job_type          TEXT NOT NULL,
    payload           TEXT NOT NULL DEFAULT '{}',
    status            TEXT NOT NULL DEFAULT 'SCHEDULED',
    next_run_at       REAL NOT NULL,
    locked_until      REAL,
    locked_by         TEXT,
    attempt_count     INTEGER NOT NULL DEFAULT 0,
    max_attempts      INTEGER NOT NULL DEFAULT 3,
    last_error        TEXT,
    idempotency_key   TEXT UNIQUE,
    created_at        REAL NOT NULL,
    updated_at        REAL NOT NULL,
    CHECK (status IN ('SCHEDULED','RUNNING','SUCCEEDED','FAILED','DEAD','UNKNOWN_RECOVERY'))
);

CREATE INDEX IF NOT EXISTS idx_scheduled_jobs_poll
    ON scheduled_jobs(status, next_run_at);
```

**Campos justificados:**

| Campo | Justificativa |
|---|---|
| `id` | UUID do job no scheduler (≠ financial operation_id) |
| `idempotency_key` | UNIQUE — impede double-scheduling do mesmo evento |
| `status` + CHECK | Enforça a state machine no nível de DB |
| `next_run_at` | Único modelo de agendamento temporal; impede execução antecipada |
| `locked_until` / `locked_by` | Lease bidirecional (dono + expiração) |
| `attempt_count` / `max_attempts` | Retry policy persistida por job |
| `last_error` | Diagnóstico observável sem side-effect |
| `payload` | Dados puros — nunca executados como código |
| `created_at` / `updated_at` | Auditoria temporal |

**Migration:**
- `IF NOT EXISTS` em tabela e índice: idempotente em qualquer número de restarts
- Não toca nas tabelas financeiras (`transactions`, `invoice_payments`, `realized_revenues`, etc.)
- `wake_events` / `autonomy_wake_events` preservadas e intactas

---

## 3. API DO REPOSITORY

```python
create_job(agent_id, job_type, payload, next_run_at, idempotency_key, max_attempts=3) -> Optional[str]
    # Retorna job_id ou None (idempotency_key duplicada — silent, sem exceção)

get_job(job_id) -> Optional[Dict]

claim_job(worker_id, lease_duration_s=300.0) -> Optional[Dict]
    # Atômico: SELECT + UPDATE em transação SQLite
    # Critério: status='SCHEDULED' AND next_run_at <= NOW
    # Incrementa attempt_count; define locked_by/locked_until
    # rowcount == 1 valida exclusividade

complete_job(job_id, worker_id) -> bool
    # Precondition: status='RUNNING' AND locked_by=worker_id

fail_job(job_id, worker_id, error_msg, backoff_s=60.0) -> bool
    # Precondition: status='RUNNING' AND locked_by=worker_id
    # attempt_count < max_attempts  -> SCHEDULED + backoff
    # attempt_count >= max_attempts -> DEAD

mark_unknown_recovery(job_id, reason) -> bool
    # Precondition: status='RUNNING'
    # Barreira explícita; sem retry automático

requeue_job(job_id) -> bool
    # Ação administrativa manual
    # Precondition: status IN ('DEAD', 'UNKNOWN_RECOVERY')
    # Zera attempt_count; volta a SCHEDULED

reclaim_expired_jobs() -> int
    # Jobs RUNNING com locked_until < NOW -> UNKNOWN_RECOVERY
    # Retorna count de reclamados
    # Nunca re-executa automaticamente

renew_job_lease(job_id, worker_id, extra_lease_s=300.0) -> bool
    # Precondition: status='RUNNING' AND locked_by=worker_id
```

---

## 4. STATE TRANSITION MATRIX

```
                     SCHEDULED  RUNNING  SUCCEEDED  FAILED  DEAD  UNKNOWN_RECOVERY
SCHEDULED            —          claim_job  —         —       —     —
RUNNING              fail_job*  —          complete   —       fail† —
                                           _job       _job‡  _job‡
                                                      (→SCHED)
RUNNING(expired)     —          —          —          —       —     reclaim_expired_jobs
RUNNING(explicit)    —          —          —          —       —     mark_unknown_recovery
SUCCEEDED            —          —          —          —       —     —  (terminal)
DEAD                 requeue_job —          —          —       —     —  (admin only)
UNKNOWN_RECOVERY     requeue_job —          —          —       —     —  (admin only)

* fail_job -> SCHEDULED quando attempt_count < max_attempts (+ backoff next_run_at)
† fail_job -> DEAD quando attempt_count >= max_attempts
‡ TERMINAL_FAILURE no worker vai direto para DEAD (bypass do contador — ver Step 3)
```

**Transições inválidas rejeitadas silenciosamente por `rowcount == 0`:**
- SUCCEEDED → qualquer coisa
- SCHEDULED → SUCCEEDED direto
- DEAD → RUNNING direto

---

## 5. TESTES EXECUTADOS

```
tests/test_phase2g_scheduler_repo.py   8/8  PASSED   (5.98s)
```

| Teste | O que verifica |
|---|---|
| `test_create_and_idempotency` | Criação; `idempotency_key` duplicada retorna None |
| `test_claim_atomic_and_expired` | Claim correto; segundo worker não consegue; lease expirada → UNKNOWN_RECOVERY |
| `test_complete_transition` | `RUNNING → SUCCEEDED`; rejeita transição de estado inválido |
| `test_fail_transition` | Retry (attempt_count < max) → SCHEDULED; max_attempts → DEAD |
| `test_unknown_recovery_and_requeue` | RUNNING → UNKNOWN_RECOVERY; `requeue_job` → SCHEDULED (admin) |
| `test_concurrent_claim` | N threads disputando mesmo job → exatamente 1 vencedor |
| `test_init_db_safe_on_restart` | `init_db()` repetido não corrompe schema nem perde dados |
| `test_static_check_no_financial_logic` | Prova ausência de wallet/jupiter/signer/broadcast no repositório |

---

## 6. STATIC SECURITY CHECK

`agent_core/scheduler_repo.py` — auditado linha a linha:

| Dependência proibida | Presente? |
|---|---|
| `wallet` | ❌ Ausente |
| `jupiter` | ❌ Ausente |
| `execute_trade` | ❌ Ausente |
| `remote_signer` | ❌ Ausente |
| `broadcast` | ❌ Ausente |
| `multisig` | ❌ Ausente |
| `require_authority` | ❌ Ausente |
| `financial operation_id` | ❌ Ausente |

Imports reais do arquivo: `uuid`, `time`, `json`, `typing`, `database.get_db` — zero dependências de domínio financeiro ou Solana.

---

## 7. IDEMPOTENCY — DISTINÇÃO EXPLÍCITA

| Identidade | Responsável | Escopo |
|---|---|---|
| `job_id` | Scheduler | UUID gerado no `create_job`; identidade do registro no scheduler |
| `idempotency_key` | Caller | Chave determinística do evento; UNIQUE constraint impede double-scheduling |
| `financial operation_id` | Domínio financeiro | Gerado pelo executor Solana; completamente fora do scheduler |

O scheduler não cria, lê, escreve nem modifica `financial operation_id`.

---

## 8. BLOCKERS RESIDUAIS

Nenhum para Step 1.

Observações para etapas posteriores (não são blockers desta etapa):
- `wake_events` producers ainda não foram migrados para `scheduled_jobs` (cutover planejado para Step seguinte)
- `AutonomyLoop` não integrado (intencional nesta etapa)
- DurableScheduler worker não iniciado (implementado e verificado no Step 3, mas não ativado em produção)

---

> **Não declarado:** PRODUCTION READY / MAINNET READY / REAL-MONEY READY / PHASE 2G COMPLETE
