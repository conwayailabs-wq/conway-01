# PHASE 2G-FINAL — ARCHITECTURE & DESIGN SPECIFICATION

Este documento consolida o design arquitetural final para o DurableScheduler, corrigindo as ambiguidades da especificação prévia e formalizando regras rígidas de recuperação de estado e idempotência de acordo com as restrições operacionais e financeiras críticas.

## 1. STATE MACHINE CONSISTENCY
A máquina de estados dos jobs refletirá estritamente o modelo de persistência garantido em banco. Não haverá estados em memória soltos.

- **`SCHEDULED`**: Estado base. Job aguardando a chegada temporal de `next_run_at` para ser capturado.
- **`RUNNING`**: Em andamento. Requer `locked_until` (uma *lease* ativa) e `locked_by` (identidade da thread/worker).
- **`SUCCEEDED`**: Estado terminal. Execução finalizou de forma conclusiva e bem-sucedida.
- **`FAILED`**: Falha interceptada controlada. A exceção capturada (ex: timeout RPC temporário) ocorreu ANTES de side-effects opacos ou a infraestrutura financeira confirmou explicitamente que a transação NÃO foi transmitida. O job volta imediatamente para `SCHEDULED` (incrementando attempts) com um `next_run_at` via backoff.
- **`DEAD`**: Estado terminal explícito para jobs que exauriram as retentativas (max attempts) através de `FAILED` ou que sofreram rejeições de regra de negócio terminais explícitas pela camada inferior (e.g. `replay_prevented`).
- **`UNKNOWN_RECOVERY`**: Estado terminal de intervenção humana gerado estritamente por *Lease Reclaim*. Qualquer job financeiro que atingir `locked_until < NOW` com o status `RUNNING` será capturado pelo processo de reclaim e movido forçadamente para este estado. Representa que um worker colapsou no meio da execução sem reportar erro controlado. A presença ou ausência de side-effects externos é INDETERMINADA, logo o job NUNCA retenta automaticamente.

## 2. SEMÂNTICA DE LEASE RECLAIM & AT-LEAST-ONCE
O modelo base de execução paralela provê garantias do tipo **At-Least-Once**. 
- Um Worker travado ou falido perde a validade de sua lease (`locked_until < NOW`).
- Quando um *reclaimer* captura uma *expired lease*:
  - A menos que uma classe de job se declare puramente idempotente de leitura (Ex: `CACHE_WARMUP`), **o default absoluto é transicionar `RUNNING` ➔ `UNKNOWN_RECOVERY`**.
  - **Invariante Crítico:** Um *crash* que extingue o Worker nunca pode ser interpretado matematicamente como "a transação financeira externa falhou em ser postada". Assumir ausência do commit local como ausência de *side-effect* arriscaria dupla despesa real; portanto o *reclaimer* congela a operação financeira em vez de requeueá-la.
  - Apenas falhas interceptadas e provadas pelo contexto de exceção explícito geram `FAILED` e requeue para `SCHEDULED`. 

## 3. `retry_at` vs `next_run_at`
**Opção Escolhida:** Opção A (`next_run_at` único).
**Justificativa:** Semânticamente, um *retry* é indistinguível de um *first-run scheduling* atrasado. Separar a intenção em duas colunas tornaria a query principal de busca atômica mais complexa (requerendo validação OR) e índices compostos piores no SQLite.
A query raiz será apenas `SELECT ... WHERE status = 'SCHEDULED' AND next_run_at <= NOW`. O estado de falha prévio está preservado e perfeitamente legível nos campos contadores `attempt_count` e string `last_error`.

## 4. IDEMPOTENCY SEMANTICS (SEPARAÇÃO DE PODERES)
As três camadas de identidade devem ser estanques:
- **`job_id`**: O UUID interno do escalonador de fila.
- **`idempotency_key`**: UNIQUE field no banco do scheduler. Impede que a camada de origem da intenção (e.g. o código chamador web ou um trigger temporal) crie agendamentos duplicados ao bater um botão duas vezes. Ex: `generate_profit_remit_17129492` evita enfileirar dois jobs que gerariam as *proposals*.
- **`financial operation_id` (Domain):** A verdadeira chave de proteção atômica (ex: `proposal_id`). Se um job de retry do scheduler rodar, ele o fará injetando o exato payload inicial que contém o mesmo `proposal_id`. O domínio financeiro se valerá do status de sua própria tabela (ex: já estando em `PREPARED`) e não duplicará o processo ou criará uma nova identidade.

## 5. MIGRAÇÃO DE WAKE_EVENTS
Um *cutover* instantâneo não é realista pois wake events podem ser postados imediatamente antes, durante e após a recarga dos serviços.
1. O schema de `scheduled_jobs` é criado sem derrubar a tabela de `wake_events`.
2. A API e subsistemas emitem estritamente pela nova tabela (`scheduled_jobs`).
3. Uma rotina de inicialização em `init_db()` faz uma migração One-Off (lê todos `wake_events`, insere via `INSERT OR IGNORE ... idempotency_key='legacy_wake_' || id` e marca o event como consumido).
4. O `AutonomyLoop`, em background, durante um período de transição manterá uma *fallback sweep* lendo a tabela legada e portando eventos atrasados pro novo scheduler antes de rodar os jobs normais. Após alguns releases, a tabela velha pode sofrer DROPs.

## 6. SCHEMA DEFINITIVO DA TABELA `scheduled_jobs`
```sql
CREATE TABLE scheduled_jobs (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL DEFAULT 'conway-01',
    job_type TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'SCHEDULED', -- SCHEDULED, RUNNING, SUCCEEDED, FAILED, DEAD, UNKNOWN_RECOVERY
    next_run_at REAL NOT NULL,
    locked_until REAL,
    locked_by TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    last_error TEXT,
    idempotency_key TEXT UNIQUE, -- UNIQUE block de repetição da mesma intenção.
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX idx_scheduled_jobs_poll ON scheduled_jobs(status, next_run_at);
```

## 7. WATCHDOG LIVENESS
Basear-se em *last successful cycle* gera falso-positivos críticos em situações de `intentional idle` (gate bloqueada por limites de configuração) ou longas noites de backoff exponencial em que `AutonomyLoop` está descansando (dormindo validamente).
- **Métrica Definitiva de Liveness:** O Loop Principal da Thread de Orquestração, enquanto opera o `while not _stop_event:`, atualizará em K/V Store do SQLite uma chave atômica contínua `scheduler_liveness_ping` a cada _tick_ real (mesmo que seja um tick que apenas faça idle sleep de 1 segundo), **no máximo a cada 15 segundos.**
- O Watchdog verificará se `NOW - scheduler_liveness_ping > 60s`. Se ultrapassar, significa que a thread principal colapsou num *deadlock*, crash silenciado sem captura, ou CPU freeze indesejado.
- Assim, a métrica dissocia *Saúde de Execução do Domínio* (Jobs concluídos) de *Saúde da Infraestrutura Operacional* (Thread Viva).

## 8. IMPLEMENTATION ORDER (Strict Sequence)
1. **Schema & Models:** Setup the `scheduled_jobs` SQLite schema, indices, and DTO definitions.
2. **Atomic Repository Layer:** Cópia das operações base de transação SQLite garantindo lock atômico (claims and reclaims baseados em tempo).
3. **Migração & Backward Compat:** Rotinas automáticas para conversão de `wake_events`.
4. **Job Routers & Handlers:** Componente de interface onde string `job_type` encaminha para as respectivas funções alvo (e.g. `AUTONOMOUS_CYCLE`).
5. **Worker Daemon Pool:** Loop de background, leitura, dispatch, handling de falha e rotina de Reclaim varrendo jobs órfãos em direção a `UNKNOWN_RECOVERY`.
6. **Watchdog Ping Loop Integration:** Implementar ping temporal da thread.
7. **Testes Herméticos Agressivos (Phase 2H):** Atomic claims test, DLQ tests, Reclaim tests, Replay Isolation Tests.
8. **Substituição de Subsistema:** Corte das chamadas originárias `AutonomyLoop` pro sistema novo, aposentando o sistema velho.

## VERDICT
**STATUS: READY_FOR_IMPLEMENTATION**

A base arquitetônica obedece rigorosamente às restrições de separação de autoridade, não deduz *side effects* falsos baseados na ausência de commits, e fornece concorrência tolerante a falha atestável sem comprometer o *core* financeiro existente. O sistema está validado teoricamente para iniciar sua codificação faseada em isolamento.
