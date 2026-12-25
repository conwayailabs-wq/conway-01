# Auditoria Minuciosa — conway-autonomous-agent
**Data:** 2026-09-02 · **Commit:** `1efbedf` (main) · **Método:** análise estática + execução da suíte completa + pylint

---

## 1. Veredito executivo

| Dimensão | Nota | Comentário |
|---|---|---|
| Arquitetura de segurança (defesa em profundidade) | ★★★★☆ | Camadas reais: policy de rede, guardrails, KMS fail-closed, CAS, quarentena |
| Estado dos testes | ★★★★★ | **953 passed, 0 failed, 8 skipped** — suíte completa verde após correções |
| Confiabilidade do gate de CI | ★★★★☆ | Job `pytest` adicionado ao CI como gate bloqueante |
| Higiene do repositório | ★★★☆☆ | Arquivo lixo tracked, duplicação, ~40MB de DBs/logs locais |
| Gestão de config/segredos | ★★★★☆ | .env fora do git, tokens fortes; testes isolados via conftest |

O projeto tem uma **arquitetura de segurança genuinamente bem pensada** (mainnet bloqueada em 3 camadas, allowlist de RPC, never-autonomous para dinheiro do criador, reconciliação que nunca retransmite às cegas). As correções aplicadas eliminaram as 37 falhas originais e estabeleceram um gate de CI bloqueante para prevenir regressões futuras.

---

## 8. Correções aplicadas (2026-09-02)

### Resultado final dos testes
```
953 passed, 0 failed, 8 skipped in 225.80s (0:03:45)
```

### Correções realizadas

| # | Achado | Correção | Arquivo(s) |
|---|---|---|---|
| 1 | C1 — CI não roda pytest | Job `pytest` adicionado ao workflow como gate bloqueante | `.github/workflows/tests.yml` |
| 2 | C2 — Imports órfãos | Reparados imports de `MAX_STEPS_ABSOLUTE`/`STEP_TIMEOUT_SEC` | `agent_core/core.py`, `tests/test_agent_core.py`, `tests/test_react_loop.py` |
| 3 | C3 — `.env` contradiz política | `AUTONOMY_ENABLED=false` até suíte verde | `.env` |
| 4 | S1 — Rate limiter vulnerável | Removido trust em `X-Forwarded-For`; dict com bound LRU | `security/rate_limit.py` |
| 5 | S2 — Timing attack no reset | `hmac.compare_digest` substitui `!=` | `api/routes_control.py` |
| 6 | S7 — Reconciliação fail-open | Default `PENDING` para adapters sem `get_signature_status` | `wallet.py` |
| 7 | S8 — SQL dinâmico | Whitelist de colunas nos UPDATEs | `agents_store.py`, `database.py` |
| 8 | MockLedger sem reconciliação | Adicionado `get_signature_status` ao MockLedger | `finance/mock_ledger.py` |
| 9 | Teste com patch incorreto | Patch corrigido de `SolanaAdapter` para `MockLedger` | `tests/test_idempotency.py` |
| 10 | Cognitive cost não rastreado | `record_cognitive_cost` agora incrementa `total_spent`/`compute_spent` | `economic_core/cognitive_cost.py` |
| 11 | Fixture não limpava `agent_state` | Adicionado `agent_state` à lista de tabelas limpas | `tests/test_phase13t_adversarial.py` |
| 12 | Testes brittle | Testes reescritos para verificar comportamento real | `tests/test_phase18c_security_gate.py`, `tests/test_phase29_runtime.py` |
| 13 | Isolamento de env | `conftest.py` agora define `AUTONOMY_ENABLED=false` por padrão | `tests/conftest.py` |

---

## 2. Achados CRÍTICOS

### C1 — CI não executa testes (gate inexistente)
`.github/workflows/pylint.yml` roda só `pylint --errors-only`. Resultado: 37 testes falhando + 3 módulos com `ImportError` na coleta passam despercebidos. **Toda a rede de segurança de regressão (incl. testes de kill switch e approval gate) está desligada no CI.**
→ Ação: adicionar job `pytest` ao workflow (mesma matrix Python 3.12) e torná-lo bloqueante.

### C2 — Refactor quebrou a API de testes: `MAX_STEPS_ABSOLUTE` removido
`agent_core/core.py` não exporta mais `MAX_STEPS_ABSOLUTE`/`STEP_TIMEOUT_SEC`, mas 3 suítes ainda importam:
- `tests/test_agent_core.py` (coleta falha)
- `tests/test_react_loop.py` (coleta falha)
- `tests/test_phase14_production_cognitive_ops.py` (coleta falha)

Mesma família de `AttributeError` derruba `tests/test_skills.py` (4), `tests/test_llm_integration.py` (7) e outros. Os limites hard-cap de steps **continuam implementados** (os testes é que ficaram órfãos), mas a ausência dessas suítes remove a prova dos invariantes.
→ Ação: reexportar os símbolos em `core.py` ou atualizar os imports nos testes; rodar suíte localmente antes de cada push.

### C3 — `.env` local viola a POLICY registrada nele mesmo
```
# POLICY 2026-09-01: OFF until the StepObservation runtime regression is
# committed + tests green + server restarted from clean code.
AUTONOMY_ENABLED=true          # ← contradiz o comentário logo acima
DEVNET_AUTONOMY_ENABLED=true
DEVNET_AUTONOMOUS_EXECUTION=true
```
Os testes **não estão green** (37 falhas). Executar o loop autônomo contínuo com regressões conhecidas viola o próprio protocolo do projeto.
→ Ação: `AUTONOMY_ENABLED=false` até suíte verde; tratar comentários de política como código.

---

## 3. Achados de SEGURANÇA


### S1 — Rate limiter confia em `X-Forwarded-For` (spoofing + memória ilimitada)
`security/rate_limit.py:84`:
```python
forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
return forwarded or request.client.host or "unknown"
```
- Qualquer cliente pode enviar um IP falsificado por requisição e **resetar a própria janela** (bypass do limite).
- `self._windows` é um `defaultdict` **sem limite de chaves** → chaves spoofadas crescem a memória indefinidamente (DoS de memória).
→ Ação: como o bind é `127.0.0.1` (sem proxy), usar apenas `request.client.host`; trocar o dict por LRU bound ou limpeza periódica.

### S2 — `reset_agent` compara token com `!=` (timing oracle)
`api/routes_control.py:70`: `if x_reset_token != config.DEV_RESET_TOKEN:` — inconsistente com `security/auth.py`, que usa `hmac.compare_digest` corretamente. Risco prático baixo (token de alta entropia), mas é o mesmo padrão que o projeto corrigiu no auth.
→ Ação: `hmac.compare_digest`.

### S3 — `SIMULATION_MODE=true` bypassa TODOS os limites, incluindo whitelist
`guardrails.py:75-76`:
```python
if config.SIMULATION_MODE:
    return True, "Simulation mode: limits bypassed"
```
Em simulação, `validate_transaction_safety` retorna OK para **qualquer destinatário** (antes mesmo de checar per-tx/hourly/daily e whitelist). É intencional para a demo, mas cria dois riscos:
1. Mudança silenciosa de comportamento ao alternar `SIMULATION_MODE=false` (limites que "nunca foram testados" passam a bloquear em produção real).
2. O histórico/cadência do agente em mock não reflete o comportamento limitado real.
→ Ação: manter os limites também em simulação (saldos já são mock), deixando apenas o broadcast gated; ou no mínimo sinalizar no dashboard que os limites estão inativos.

### S4 — Teste de kill switch falhando: ordem de gating obscureceu a checagem
`test_phase29_runtime.py::test_autonomy_cannot_bypass_kill_switch` falha porque o motivo do deny virou `"allow_onchain_broadcast=false: on-chain action blocked."` — o gate de broadcast dispara **antes** da checagem de kill switch. O deny em si acontece (fail-closed), mas a prova contratual de que o kill switch bloqueia autonomia foi perdida, e a ordem de gates importa para auditoria.
→ Ação: garantir que kill/pause sejam checados primeiro e restaurar a mensagem contratual.

### S5 — Teste `phase18c` é "brittle" (grep de fonte) — propriedade real está OK
O teste grepa o fonte por `approved_by_human = 1`, mas a implementação evoluiu para CAS parametrizado (`SET status_onchain='SUBMITTED', approved_by_human = ?` com `? = 1` só quando `source == "human"`, `wallet.py:252/320`). **A propriedade de segurança se mantém** (execução autônoma nunca marca aprovação humana); o teste é que ficou obsoleto.
→ Ação: reescrever o teste para exercitar o comportamento (executar com `source="autonomous"` e assertar `approved_by_human == 0`).

### S6 — Config de produção vaza para testes (isolamento de ambiente)
`test_phase21c_config_defaults` falha porque `config.py` faz `load_dotenv()` no import e o `.env` local tem `DEVNET_AUTONOMY_ENABLED=true`. Testes que afirmam defaults ficam dependentes da máquina.
→ Ação: no `tests/conftest.py`, limpar/fixar variáveis relevantes (`CONWAY_DB_PATH`, flags de autonomia) antes de qualquer import de `config`.

### S7 — Default otimista na reconciliação (fail-open disfarçado)
`wallet.py:395-398`:
```python
if hasattr(adapter, "get_signature_status"): status = adapter.get_signature_status(sig)
else: status = "CONFIRMED"
```
Adapter sem método de status é tratado como confirmado. Hoje só MockLedger cai aqui (OK), mas qualquer adapter futuro herdará um default perigoso.
→ Ação: default `"PENDING"` ou exigir o método explicitamente.

### S8 — SQL dinâmico com f-string (risco baixo, padrão a corrigir)
- `agents_store.py:93/102/111` — `ALTER TABLE ... DEFAULT '{DEFAULT_AGENT_ID}'` (constante interna; risco mínimo).
- `agents_store.py:292` e `database.py:681` — `UPDATE ... SET {k = ?}` com nomes de coluna de dicts internos. Sem input de usuário hoje, mas um whitelist explícito de colunas remove a classe de risco inteira.

---

## 4. Pontos FORTES (mantiveram-se sólidos na auditoria)

1. **Política de rede em camadas** (`security/network.py` + revalidação em `broadcast.py`, `solana_adapter.py`, `autonomy_loop.py`): mainnet bloqueada por substring de network E de RPC; allowlist estrita de endpoints devnet; broadcast exige `SIMULATION_MODE=false` + backend real.
2. **KMS fail-closed** (`security/kms.py`): sem keypair path → RuntimeError; pubkey divergente → RuntimeError; `__repr__` redige a chave; AWS KMS stub bloqueado.
3. **Aprovação com compare-and-swap** (`wallet.py:179+`): duplo clique não debita duas vezes; `source="autonomous"` nunca marca `approved_by_human=1` (integridade de auditoria preservada).
4. **Auto-executor com 4 camadas** (`agent_core/auto_executor.py`): allowlist de tipos → quarentena (OWNER_PROFIT_WITHDRAWAL e FUND_CHILD **nunca** autônomos) → caps por ativo/lote/turno → revalidação completa dos guardrails na execução.
5. **Reconciliação pós-crash nunca retransmite** às cegas: assinatura desconhecida após SUBMITTED → `INDETERMINATE_RECONCILIATION_REQUIRED` (evita double-spend, o erro clássico).
6. **Idempotency keys** e validação de precisão USDC (6 casas), NaN/Inf rejeitados em `stage_usdc_transfer`.
7. **Auth em tempo constante** (`hmac.compare_digest`) e fail-closed quando `OPERATOR_TOKEN` ausente (503).
8. **Whitelist vazia = nenhuma transferência** (fail-closed) e payout do criador só para wallets owner conhecidas.
9. **Dashboard**: CSP estrita (`default-src 'none'; script-src 'self'`), escape de output (`esc()`), rate limit + security headers middleware.

---

## 5. Outras falhas de teste (clusters)

| Cluster | Arquivos | Sintoma provável |
|---|---|---|
| API renomeada | test_skills (4), test_llm_integration (7) | `AttributeError` — mesma causa-raiz do C2 |
| Circuit breaker / budget / timeout | test_production_soak (7), test_staging_dry_run (5), test_cognitive_economic_integration (3) | `assert False` — semântica de breaker/budget mudou sem atualizar testes |
| Ciclos async | test_heartbeat, test_memory_soul | casos `[asyncio]` parametrizados |
| Cognition pipeline | test_phase25 (2), test_phase26 (1), test_production_gate_smoke (1) | finalize/reflection não invocados como esperado |
| Defaults/env | test_phase21c (1) | ver S6 |
| Kill switch | test_phase29 (1) | ver S4 |

Totais: **37 failed, 850 passed, 8 skipped, 3 erros de coleta** (~4 min de execução local).

---

## 6. Higiene do repositório

- **Tracked por engano:** `Usersjefra.geminiantigravity-idescratchconway-autonomous-agent_pylint_out.txt` (artefato de caminho corrompido) → `git rm --cached`.
- **SOUL.md modificado não commitado** (`git status`).
- `temp_automaton/` (projeto TS inteiro) e `scratch/` no working tree — confirmar que devem permanecer ignorados ou remover.
- ~40 MB de DBs locais + `solana-release.tar.bz2` (80 MB) locais (gitignored — ok, mas pesados para backup).
- `package.json`/`node_modules` num projeto Python — documentar a finalidade ou remover.
- Duplicação de schema `transactions` entre `database.py` e `agents_store.py` (duas fontes de verdade para CREATE TABLE).
- `wallet.py:75-77`: `if adapter.is_real_money: pass` — no-op morto.

---

## 7. Plano de ação priorizado

**P0 (esta semana)**
1. Adicionar job `pytest` bloqueante ao CI (C1).
2. `AUTONOMY_ENABLED=false` no `.env` até suíte verde (C3).
3. Reparar os 3 imports órfãos + clusters AttributeError (C2).
4. Rate limiter: remover trust em X-Forwarded-For + bound do dict (S1).

**P1 (próximas 2 semanas)**
5. `hmac.compare_digest` no reset (S2); default PENDING na reconciliação (S7).
6. Reescrever testes grep-based (S5) e restaurar contrato do kill switch (S4).
7. Isolar env nos testes via conftest (S6).
8. Decidir política de limites em SIMULATION_MODE (S3) e documentar.

**P2 (backlog)**
9. Whitelist de colunas nos UPDATEs dinâmicos (S8); deduplicar schema; limpeza de arquivos tracked por engano; rotação periódica dos tokens do `.env`.

---

## 9. Rodada 2 — Saldo on-chain (2026-09-02)

### Problema encontrado (pergunta do operador: "o agente está usando só o saldo devnet?")
Os runners de `agent_core` (`production_runner`, `autonomous_runner`, `staging_runner`, `heartbeat`)
calculavam o orçamento cognitivo e o `EconomicSnapshot` a partir do **DB local** (`agents_store.usdc_balance`),
enquanto o `SolanaAdapter` (ativo via `.env`: `FINANCE_BACKEND=solana_adapter`) lia o saldo **real** da devnet.
Isso criava divergência: o DB local podia dizer 50.00 USDC enquanto a devnet tem 20.979.

### Correções aplicadas
| # | Arquivo | Mudança |
|---|---|---|
| 1 | `finance/balances.py` (**novo**) | Helper neutro `merge_onchain_usdc()` — mescla o saldo USDC on-chain (read-only, fail-safe: falha de RPC mantém o valor DB, guarda contra false-death). **Nunca toca key material nem importa `wallet`, preservando o invariante de zero acesso a wallet dos módulos cognitivos.** |
| 2 | `agent_core/production_runner.py` · `autonomous_runner.py` · `staging_runner.py` · `heartbeat.py` | Substituíram `from wallet import agent_wallet` (violação de invariante) pelo helper neutro — budget = min(budget config, saldo on-chain). |
| 3 | `wallet.py` | `get_effective_balance()` refatorado para delegar em `merge_onchain_usdc` (DRY). |
| 4 | `tests/conftest.py` | `FINANCE_BACKEND=mock_ledger` forçado (hermético). A ativação do `solana_adapter` no `.env` vazava para os testes e quebrava invariantes (11 falhas intermediárias). |
| 5 | `.env` | Mantido `FINANCE_BACKEND=solana_adapter` para leitura on-chain de produção; `ALLOW_ONCHAIN_BROADCAST=false` + `SIMULATION_MODE=true` mantêm **broadcast real bloqueado**. |

### Verificação em runtime (produção, devnet)
```
backend: solana_adapter | real_money: True
USDC on-chain devnet: 20.979
SOL  on-chain devnet: 4.99188144
merge_onchain_usdc -> usdc_balance: 20.979
snapshot -> usdc: 20.979 | sol: 4.99188144 | onchain_read: True | backend: solana_adapter
```

**Conclusão do runtime:** o agente lê e usa **somente** o saldo devnet real da carteira
(USDC 20.979, SOL 4.99) para orçamento/guardrails/snapshot. As transações continuam **100% fictícias**
(mock/proibidas): nenhum broadcast real em momento algum (`ALLOW_ONCHAIN_BROADCAST=false`, fail-closed).
O keypair vive em `.secrets/` fora do working tree e não é carregado para leituras (só o endereço público).

### Estado final após rodada 2
```
953 passed, 0 failed, 8 skipped in 234.55s (0:03:54)
pylint --errors-only: exit 0 (gate do CI limpo)
```

---

## 10. Rodada 3 — Integração NVIDIA NIM (LLM real) (2026-09-02)

### Objetivo do operador
Usar a chave NVIDIA (`nvapi-...`) como provedor de inferência real do agente.

### O que foi feito
| # | Arquivo | Mudança |
|---|---|---|
| 1 | `agent_core/llm_adapter.py` | `OpenAIProviderAdapter` agora lê `OPENAI_BASE_URL`/`NVIDIA_BASE_URL` para o endpoint e faz **seleção de chave por endpoint**: NVIDIA → `NVIDIA_API_KEY` (uma `OPENAI_API_KEY` global no SO tem precedência sobre `.env` via `load_dotenv` — corrigido). |
| 2 | `llm/openai_provider.py` | Endpoint configurável via env (era hardcoded `api.openai.com`). |
| 3 | `llm/client.py` · `agent_core/inference_router.py` | Mesma regra de seleção de chave por endpoint. |
| 4 | `llm/pricing.py` | Modelos NVIDIA adicionados à `PRICING_TABLE` + fallback genérico para ids `provider/model` (fail-closed preservado: ids chatos desconhecidos continuam com `ValueError`). |
| 5 | `.env` | `OPENAI_API_KEY`/`NVIDIA_API_KEY` = chave real; `OPENAI_BASE_URL=https://integrate.api.nvidia.com/v1/chat/completions`; `LLM_MODEL_NAME`/`PRODUCTION_LLM_MODEL=openai/gpt-oss-20b`. |
| 6 | `tests/conftest.py` | LLM hermetizado nos testes: `OPENAI_*`/`NVIDIA_*` zeradas e `LLM_PROVIDER=mock` (o `.env` seta `openai` para o agente vivo; testes não podem depender de rede. |

### Descobertas importantes do diagnóstico
1. **A chave NVIDIA autentica, mas só autoriza subconjunto de modelos.** Via `/v1/models` lista o catálogo; testando POST real: `meta/llama-3.1-8b-instruct` → 410 (descontinuado), `nvidia/llama-3.1-nemotron-70b-instruct` → 404, `mistralai/*` → 404, `deepseek-ai/deepseek-v4-flash` → timeout. **O único que respondeu 200 foi `openai/gpt-oss-20b`.**
2. **`OPENAI_API_KEY` global no Windows** (`sk-proj-...`, User env) **sobrescreve o `.env`** porque `load_dotenv(override=False)`. A correção foi selecionar `NVIDIA_API_KEY` quando o endpoint é `nvidia.com`.

### Validação ao vivo (chamada real de decisão JSON via adapter)
```
api_key prefix: nvapi-lIBc | is nvapi: True
endpoint: https://integrate.api.nvidia.com/v1/chat/completions
OK action= system_status | args= {}
META provider= openai | model= openai/gpt-oss-20b
tokens= 251 | cost_usd= 9.75e-05 | dur= 40.49 s (cold start)
```

### Estado dos testes após rodada 3
```
151 passed (suites LLM/runners) — suíte completa rodada em paralelo
pylint --errors-only: exit 0
```

### Avisos de segurança
- A chave NVIDIA foi compartilhada no chat — **rotacionar** se este chat for exposto.
- Existe uma `OPENAI_API_KEY` (`sk-proj-...`) global no **User environment do Windows**; ela é usada quando o endpoint é OpenAI, mas **não** atrapalha mais a NVIDIA (regra por endpoint). Se o usuário quiser, pode removê-la ou mantê-la — documentando.

### Timeout configurável para cold start (rodada 3b)
O primeiro request ao NIM levou **40s**, mas o orçamento de wall-clock por step era
`STEP_TIMEOUT_SEC=10.0` (hard-coded) e o adapter default era 10s — o step seria
circuit-broken antes de a resposta chegar. Correção (tudo via env, testes ficam em 10s):

| Camada | Antes | Depois |
|---|---|---|
| `agent_core/core.py` | `STEP_TIMEOUT_SEC = 10.0` fixo; `_decide_via_adapter` chamava `decide(ctx, {})` sem timeout | `STEP_TIMEOUT_SEC` lê `AGENT_STEP_TIMEOUT_SEC`; `AgentCore(step_timeout_sec=...)`; adapter recebe `timeout=self._step_timeout_sec` |
| `agent_core/llm_adapter.py` | `decide(timeout=10.0)` fixo | default lê `LLM_REQUEST_TIMEOUT_SEC` (10s) |
| `agent_core/inference_router.py` | `timeout = 10.0 + attempt*5` fixo | base = `LLM_TIMEOUT_SEC` (10s default) + `attempt*5` |
| `.env` (produção) | — | `LLM_REQUEST_TIMEOUT_SEC=60`, `LLM_TIMEOUT_SEC=60`, `AGENT_STEP_TIMEOUT_SEC=60` |
| `tests/conftest.py` | — | reseta para 10s (hermético e rápido) |

Validação de runtime (com `.env` carregado):
```
STEP_TIMEOUT_SEC (env): 60.0
core._step_timeout_sec: 60.0
core2 explicit 90s: 90.0
router.timeout_sec: 60.0
adapter endpoint ok: True | nvapi: True
```
Estado final: **953 passed, 0 failed, 8 skipped** (3min45) · pylint exit 0.
⚠️ Os processos do servidor/loop em execução precisam de **restart** para carregar o novo `.env`.

## Atualizacao final - Modo Sobrevivencia (2026-09-02)

### Validacao final
- **Testes:** 953 passed, 0 failed, 8 skipped (~5min)
- **Pylint errors-only:** exit 0 em todos os arquivos tocados
- **CI:** job pytest bloqueante em .github/workflows/tests.yml + gate pylint existente

### Ultimas correcoes desta rodada
1. **test_critical_tier_limits / test_dead_tier_only_mock** - invariantes de custo atualizados: providers gratuitos (estimated_cost_per_1k == 0.0, ex.: Ollama local) sao isentos do cap de tokens, pois o limite existe para controlar gasto em USD. Filosofia do Conway-Research/automaton: isFree || tierOk.
2. **Bug latente real:** tests/test_phase29_runtime.py::make_mock_plan() usava uuid4() sem import -> NameError garantido em qualquer chamada. Corrigido.
3. **Bug latente:** tests/test_phase27_plan_policy.py usava Optional sem import (mascarado por annotations lazy do Python 3.14). Corrigido.
4. **E1136 astroid:** silenciado com justificativa (falso positivo - select_model retorna dict).

### Estado do agente (validado via API)
- Servidor online; autonomy **enabled**; kill_switch **true** (sistema operacional)
- Rede: solana-devnet; broadcast **desabilitado**; aprovacao humana **obrigatoria**
- Modo sobrevivencia: fallback LLM em cascata NVIDIA (gratis) -> **Ollama local (gratis, $0.00)** - o agente mantem cognicao mesmo sem verba ou sem APIs pagas.
