# PHASE 2G-IMPLEMENTATION STEP 2 — JOB HANDLER CONTRACT + SAFE EVENT BRIDGE

## SUMÁRIO DA EXECUÇÃO
Nesta etapa (Step 2), consolidamos a arquitetura do `DurableScheduler` conectando as tabelas e o repositório atômico (criados no Step 1) a abstrações de software rígidas (Contract + Bridge). O Worker Daemon (`AutonomyLoop`) não foi modificado, e nenhuma execução de domínio de fato (finanças/multisig/signer/mainnet) foi injetada. 

### 1. CLAIM TIME ELIGIBILITY — CORREÇÃO
Durante a transição para esta fase, notou-se a requisição estrita de que a operação do SQLite Update (o *claim atômico*) também considerasse imperativamente a barreira do tempo para prevenir execução antecipada. A função `claim_job` em `agent_core/scheduler_repo.py` foi reforçada.
```sql
UPDATE scheduled_jobs SET ... WHERE id = ? AND status = 'SCHEDULED' AND next_run_at <= ?
```
Os testes `test_future_job_cannot_be_claimed` e `test_due_job_can_be_claimed` provam sua corretude.

### 2. JOB HANDLER CONTRACT (`agent_core/scheduler_handlers.py`)
Criamos um contrato puro `JobHandler(job) -> JobResult`.
- Definimos a state machine em memória `JobResultStatus` contendo estritamente os resultados esperados: `SUCCESS`, `RETRYABLE_FAILURE`, `TERMINAL_FAILURE`, `UNKNOWN_RECOVERY`, `REPLAY_PREVENTED`.
- Foi garantido o isolamento completo contra o domínio financeiro, o contrato apenas orquestra retornos sem tocar na Solana ou assinar nada.

### 3. HANDLER REGISTRY
- Baseado num *allowlist* explícito, decorador `@register_handler`.
- **Nenhum dynamic import arbitrário** é utilizado; se o `job_type` não foi estritamente registrado no load time, a transação retorna fail-closed (`TERMINAL_FAILURE`).

### 4. WAKE_EVENT BRIDGE (`agent_core/wake_bridge.py`)
Criamos a tradução segura: `wake_event -> scheduled_job`.
- **Idempotência**: Geramos chaves do tipo `legacy_wake_{event_id}` para assegurar a correspondência matemática (1:1). Um `wake_event` não pode gerar 2 jobs no escalonador.
- **Não Destrutivo**: Os *wake events* antigos não são deletados por este bridge. Apenas é assegurado que cada um conste no scheduler.

### 5. PAYLOAD VERSIONING
O interpretador *fail-closed* baseia-se na propriedade `payload_version`. Os handlers exigem nativamente a versão estrita que suportam, prevenindo que esquemas obsoletos passem na validação durante falhas de migração ou downgrades não previstos da base.

### 6. RUNTIME ISOLATION & STATIC SCAN
Nenhum handler concebido possui lógica financeira própria. Todos os handlers configurados (`CYCLE_AUTONOMOUS_EXECUTION`, `PROCESS_PROPOSAL`) apenas atuarão como adaptadores chamando os domínios já auditados. O `AutonomyLoop` permanece sendo o único motor isolado da infraestrutura, portanto, *nenhum dos scheduled_jobs* está rodando de forma assíncrona ainda.
As verificações estáticas comprovam zero chamadas para `Jupiter`, `wallet.py` ou `remote_signer`.

### 7. SOLANA SCOPE
**Solana Scope: PRESERVED**. A arquitetura da solução não introduz adapters novos, bibliotecas para chains externas nem compromete os já blindados adapters do ecossistema Solana.

### STATUS
**STEP_2_VERIFIED**

A arquitetura da Step 2 funciona de forma puramente lógica. Nenhum risco de concorrência financeira vazou. Aguardo liberação para o próximo passo.
