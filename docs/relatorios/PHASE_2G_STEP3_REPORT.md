# PHASE 2G-IMPLEMENTATION STEP 3 — DURABLE SCHEDULER WORKER

## STATUS: STEP_3_VERIFIED

---

## 1. ARQUIVOS ALTERADOS / CRIADOS

| Arquivo | Ação | Descrição |
|---|---|---|
| `agent_core/durable_scheduler.py` | CRIADO | Worker principal do DurableScheduler |
| `agent_core/scheduler_repo.py` | ALTERADO | `complete_job`, `fail_job` exigem `worker_id`; `renew_job_lease` adicionado |
| `agent_core/scheduler_handlers.py` | ALTERADO | Re-registro de handlers permitido (idempotente) |
| `tests/test_phase2g_step3.py` | CRIADO | Suíte de testes Step 3 |
| `tests/test_phase2g_scheduler_repo.py` | CORRIGIDO | Env isolation + job creation time |
| `tests/test_phase2g_step2.py` | CORRIGIDO | Env isolation fixture-scoped |

---

## 2. DURABLE SCHEDULER WORKER (`agent_core/durable_scheduler.py`)

`DurableSchedulerWorker` é uma classe com ciclo de vida gerenciado por `threading.Event`.

**Ciclo `_tick()`:**
1. `_ping_liveness()` — atualiza `autonomy_kv.scheduler_liveness_ping`
2. `reclaim_expired_jobs()` — move jobs `RUNNING` com lease expirado para `UNKNOWN_RECOVERY`
3. `claim_job(worker_id)` — tenta adquirir atomicamente um job `SCHEDULED AND next_run_at <= NOW`
4. `execute_job(job_type, payload)` — chama o registry allowlisted
5. Persiste resultado conforme a state machine aprovada

**Nunca chama:** signer, Jupiter, broadcast, multisig, wallet.

---

## 3. LEASE IMPLEMENTATION

- `claim_job`: SET `locked_by = worker_id`, `locked_until = now + lease_s`
- `complete_job(job_id, worker_id)`: UPDATE exige `locked_by = worker_id`
- `fail_job(job_id, worker_id, ...)`: UPDATE exige `locked_by = worker_id`
- `renew_job_lease(job_id, worker_id, extra_s)`: UPDATE exige `locked_by = worker_id`
- Worker B não pode completar/falhar/renovar job de worker A (**enforced por DB constraint**)

---

## 4. RESULT / STATE MAPPING

| JobResultStatus | Transição |
|---|---|
| `SUCCESS` | → `SUCCEEDED` |
| `RETRYABLE_FAILURE` | → `SCHEDULED` (backoff) ou `DEAD` (se `attempt_count >= max_attempts`) |
| `TERMINAL_FAILURE` | → `DEAD` **imediato, direto** (bypass do retry counter) |
| `UNKNOWN_RECOVERY` | → `UNKNOWN_RECOVERY` (barreira; sem retry automático) |
| `REPLAY_PREVENTED` | → `UNKNOWN_RECOVERY` (tratado igual; intervenção manual necessária) |

> **Decisão de design:** `TERMINAL_FAILURE` usa UPDATE direto para `DEAD`, não passa por `fail_job`. Isso garante que handlers que retornam `TERMINAL_FAILURE` (e.g. job_type desconhecido, versão de payload inválida) nunca sejam colocados de volta em `SCHEDULED`.

---

## 5. RETRY / BACKOFF

- `RETRYABLE_FAILURE` → `next_run_at = now + 60s` (configurável em handlers futuros)
- `attempt_count` é incrementado pelo `claim_job` (no UPDATE atômico), não pelo handler
- `max_attempts` é persistido por job no momento da criação
- Quando `attempt_count >= max_attempts`: transição direto para `DEAD`

---

## 6. CRASH RECOVERY

Na inicialização (`start()`):
1. `reclaim_expired_jobs()` é chamado imediatamente
2. Jobs `RUNNING` com `locked_until < NOW` → `UNKNOWN_RECOVERY`
3. O scheduler NÃO tenta re-executar esses jobs automaticamente
4. A dúvida sobre side-effect on-chain pertence ao domínio de reconciliação, não ao scheduler

---

## 7. LIVENESS

`_ping_liveness()` insere/atualiza `autonomy_kv` com `key = 'scheduler_liveness_ping'`.

**Não significa:**
- ciclo financeiro concluído
- job bem-sucedido
- confirmação Solana
- authority ou multisig

---

## 8. GRACEFUL SHUTDOWN

- `stop_event.set()` interrompe o loop interno de sleep
- O job em execução termina naturalmente
- Nenhum job é descartado ou marcado `SUCCEEDED` sem resultado real
- O estado persistido garante que um restart seguro pode reclamar qualquer job ambíguo

---

## 9. CONCURRENCY TESTS

| Teste | Resultado |
|---|---|
| `test_worker_claims_due_job` | PASSED |
| `test_worker_skips_future_job` | PASSED |
| `test_lease_owner_enforced` | PASSED |
| `test_lease_expiration` | PASSED |
| `test_retry_transition` | PASSED |
| `test_max_attempts_to_dead` | PASSED |
| `test_unknown_recovery_is_not_auto_retried` | PASSED |
| `test_unknown_job_type_fail_closed` | PASSED |
| `test_payload_version_fail_closed` | PASSED |
| `test_liveness_ping` | PASSED |
| `test_graceful_shutdown` | PASSED |
| `test_only_one_worker_claims` | PASSED — exatamente 1 handler execution |
| `test_static_check_no_financial_logic_in_step3` | PASSED |

---

## 10. STATIC SECURITY SCAN

`agent_core/durable_scheduler.py` — auditado:
- ❌ `wallet` — ausente
- ❌ `jupiter` — ausente
- ❌ `execute_trade` — ausente
- ❌ `remote_signer` — ausente
- ❌ `broadcast` — ausente
- ❌ `multisig` — ausente
- ❌ Ethereum/EVM/Bitcoin — ausente

---

## 11. SOLANA SCOPE

**Solana Scope: PRESERVED**

- Nenhum adapter Solana existente foi modificado
- Nenhuma chain externa foi introduzida
- Os handlers conceituais (`CYCLE_AUTONOMOUS_EXECUTION`, `PROCESS_PROPOSAL`) só encaminham para os domínios Solana já auditados
- O worker é infraestrutura de orquestração local

---

## 12. AUTONOMYLOOP NÃO INTEGRADO

O `AutonomyLoop` permanece intacto e inalterado.

- `DurableSchedulerWorker` não é iniciado por nenhum `startup_event` do FastAPI
- `DurableSchedulerWorker` só pode ser iniciado via invocação explícita em teste ou código futuro
- O `AutonomyLoop` continua sendo o único motor de execução de ciclos autônomos

---

## 13. RESULTADO DAS SUÍTES COMPLETAS

```
tests/test_phase2g_scheduler_repo.py   8/8  PASSED
tests/test_phase2g_step2.py            9/9  PASSED
tests/test_phase2g_step3.py           13/13 PASSED
------------------------------------------------------
TOTAL                                 30/30 PASSED   (0 failed, 0 skipped)
```

---

**STATUS: STEP_3_VERIFIED**

> Não declarado: PHASE 2G COMPLETE / PRODUCTION READY / REAL-MONEY READY / MAINNET READY
