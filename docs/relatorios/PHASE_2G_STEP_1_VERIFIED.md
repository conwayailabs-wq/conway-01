# PHASE 2G-IMPLEMENTATION STEP 1 — SCHEDULER SCHEMA + ATOMIC REPOSITORY

## SUMÁRIO DA EXECUÇÃO
Nesta etapa, implementamos estritamente a fundação de dados e a camada transacional do `DurableScheduler`, conforme estipulado pelo documento de arquitetura aprovado (`PHASE_2G_FINAL_ARCHITECTURE_SPEC.md`). Nenhum side-effect financeiro, integração de runtime ou worker daemon foi adicionado ainda. 

### 1. SCHEMA E MIGRATION (`database.py`)
A tabela `scheduled_jobs` foi injetada no `init_db()`.
- **Estados Persistidos:** `SCHEDULED`, `RUNNING`, `SUCCEEDED`, `FAILED`, `DEAD`, `UNKNOWN_RECOVERY` (enforced via `CHECK constraint`).
- **Idempotency:** A coluna `idempotency_key` (UNIQUE) foi criada separada de `id` para previnir double-scheduling.
- **Lease Fields:** `locked_until`, `locked_by` estabelecem o lease.
- **Migration Segura:** O código usa `IF NOT EXISTS` e é completamente iterativo, permitindo múltiplos runs sem corromper as tabelas financeiras ou a antiga tabela `wake_events` (ainda intacta e não referenciada por esta nova camada).

### 2. ATOMIC REPOSITORY (`agent_core/scheduler_repo.py`)
Implementado o repositório puro contendo apenas instruções transacionais atômicas. Funções disponibilizadas:
- `create_job()`: Insere no status `SCHEDULED`, intercepta silent failure se a `idempotency_key` conflitar.
- `claim_job()`: Realiza um claim atômico via `UPDATE ... WHERE status = 'SCHEDULED'` e retorna o job caso `rowcount == 1`. 
- `reclaim_expired_jobs()`: Conforme a regra de negócio rigorosa, qualquer job que excede o tempo de vida do worker (e.g. `status = 'RUNNING' AND locked_until < NOW`) transiciona inexoravelmente para `UNKNOWN_RECOVERY`. Nenhuma suposição de retry implícito é feita.
- `fail_job()`: Controle de backoff e transição `FAILED -> SCHEDULED` ou `FAILED -> DEAD` dependendo de `attempt_count` vs `max_attempts`.
- `complete_job()`: Transição atômica para `SUCCEEDED`.
- `mark_unknown_recovery()` e `requeue_job()`: Controle administrativo.

### 3. ISOLAMENTO (STATIC CHECK)
O repositório do scheduler prova-se *Puro*. Nenhum dos arquivos criados importa as dependências financeiras (`wallet`, `jupiter`, `execute_trade`, `multisig`, `remote_signer`). O repositório é unicamente um gestor de intenções lógicas de tempo, sem side-effects no mundo real.

### 4. TESTES HERMÉTICOS (`tests/test_phase2g_scheduler_repo.py`)
Foram criados e executados com sucesso (8 passed, 0 failures, 7.83s execution time) os testes que verificam:
- `test_create_and_idempotency`
- `test_claim_atomic_and_expired` (valida o fluxo de expiração movendo para UNKNOWN_RECOVERY)
- `test_complete_transition`
- `test_fail_transition` (valida os *retries* explícitos versus a barreira final de *dead*)
- `test_unknown_recovery_and_requeue`
- `test_concurrent_claim` (garantindo que se o mesmo job for disputado, apenas o primeiro claimer resolve a mutation)
- `test_init_db_safe_on_restart`
- `test_static_check_no_financial_logic`

### STATUS
**STEP_1_VERIFIED**

Aguardando diretrizes para a próxima etapa (Step 2 - Migração de Eventos / Handler Adapters). Nenhuma operação real foi desbloqueada.
