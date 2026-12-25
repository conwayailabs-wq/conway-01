# Auditoria Sênior — CONWAY Autonomous Agent (Solana)

**Data:** 14/09/2026 · **Auditor:** revisão sênior independente, somente leitura
**Repositório:** `conway-autonomous-agent` (branch `main`, HEAD `fcc4840`)
**Método:** leitura de código + execução real (suíte de testes, introspecção do app FastAPI, RPC mainnet somente leitura, SQLite vivo em `mode=ro`, `netstat`, `Get-CimInstance`)
**Regra desta auditoria:** nenhuma afirmação sem evidência reproduzível. Cada achado cita o comando/arquivo/linha que o comprova. Incertezas estão declaradas.

---

## 1. Veredito executivo

O sistema **não é o que a documentação diz que é**, em dois eixos simultâneos:

1. **Segurança:** a carteira mainnet tem **0,181761118 SOL** reais e a chave privada que assina por ela está atrás de um **servidor HTTP sem nenhuma autenticação**, escutando em **todas as interfaces** (`0.0.0.0:8443`). Todos os controles de gasto (PER_TX/HOURLY/DAILY, multisig, quarentena, aprovação humana) são, na prática, **consultivos**: quem alcança a porta 8443 obtém assinaturas ilimitadas para qualquer transação.
2. **Honestidade econômica/operacional:** o agente está num **loop travado de `noop`** (5.327 eventos `LOOP_DETECTED`), decide 97,6% das vezes por um **decider mock determinístico**, e o `total_revenue` de **$100,019** no banco de produção veio de um **botão de demo do dashboard** (sem transferência on-chain) — a receita realmente realizada on-chain é **$0,01**. A documentação declara "NO-GO mainnet" enquanto a configuração efetiva roda **mainnet autônoma com aprovação humana desligada**.

Classificação: **NÃO PRONTO para operação autônoma com dinheiro real.** O núcleo de guardrails é acima da média (fail-closed real, hash chain de auditoria, gate de mainnet avaliado no boot, reconcile que se recusa a retransmitir), mas a fronteira de assinatura anula quase todo o resto, e o estado operacional (processo vivo ≠ código, código não commitado, receita fabricada) torna o sistema inauditável como está.

---

## 2. Achados CRÍTICOS (P0 — corrigir antes de qualquer outra coisa)

### P0-1 · Signer mainnet é oráculo de assinatura sem autenticação, exposto em `0.0.0.0:8443`

**Evidência (executada):**
- `netstat -ano | Select-String ':8443'` → `TCP 0.0.0.0:8443 LISTENING 3660`
- `scripts/remote_signer_server.py:121` → `server_address = ('', port)` (bind em todas as interfaces, não em loopback)
- POST anônimo feito nesta auditoria → **HTTP 400 "Método não suportado"** ⇒ alcançável e **sem credencial alguma**
- `do_POST` **não valida destinatário, valor, política ou origem**: decodifica `params[0]`, assina com `Keypair.from_bytes(...)` e devolve `signature`
- `scripts/start_mainnet_signer.ps1:12,23` → chave privada mainnet em `C:\conway-secrets\signer.key` (90 bytes), injetada via `SIGNER_KEY_FILE`. Confirmado no disco: `C:\conway-secrets` contém `signer.key`, `operator_1.key`, `operator_2.key`
- Saldo real da pubkey do signer (`AwYdAgUomGjh…HNaUc`, do log `MAINNET_SIGNER_READY`): **0,181761118 SOL** (`getBalance` no RPC mainnet, somente leitura) — idêntico ao `agent_state.sol_balance`
- `logs/signer_server.err.log` mostra 6 assinaturas emitidas entre 00:49 e 01:51 de 14/09

**Impacto:** comprometimento total do cofre. Qualquer processo local, qualquer usuário da máquina, ou qualquer host que alcance a 8443 (a porta está aberta em todas as interfaces; a exposição depende só do firewall) pode montar uma transação que drene a carteira e obter a assinatura. `PER_TX_LIMIT_USD=5.00 / HOURLY=3.00 / DAILY=10.00`, `MT_MULTISIG_REQUIRED=2` e quarentena **não passam por esse caminho** — vivem no cliente (`security/*`), não no assinador.

**Correção obrigatória:**
1. Bind em loopback: `server_address = ('127.0.0.1', port)`.
2. Autenticar o assinador (token HMAC) **e validar o payload**: allowlist de destinatários/programas, teto por transação, expiração de blockhash, idempotência/anti-replay.
3. Preferir KMS/HSM; se mantiver hot-signer local, ACL restrita ao usuário do agente + firewall.
4. Não usar `MAINNET_SIGNER_ALLOW_HTTP=true` fora de teste: em `security/remote_signer.py:50-60` **uma única flag desliga ao mesmo tempo a exigência de HTTPS e o guard SSRF** (`is_internal_network_url`) — dois controles acoplados ao mesmo booleano.

### P0-2 · O processo em produção roda código diferente do disco (e do git)

**Evidência:**
- Servidor vivo: `python -m uvicorn main:app --host 127.0.0.1 --port 8000`, PIDs 22208/23408, **iniciado em 14/09 14:32:25** (`Get-CimInstance Win32_Process`).
- mtimes: `main.py` 16:20, `api/routes_economy.py` 16:46, `economic_core/sol_price.py` 17:58, `agent_core/survival.py` 17:59, `config.py` 19:34 — **todos depois do start**.
- Prova de execução de versão antiga: `logs/server_err.log` contém repetidos `NameError: name 'config' is not defined` em `api/routes_economy.py:136` (endpoint `/api/economy/dashboard/v2` retornando 500). No arquivo atual existe `from config import config` (linha 11) — o erro é impossível no código de hoje. O HEAD **não contém** esse trecho (0 ocorrências de `from config import` na versão commitada).
- Conclusão: o que está rodando é uma **terceira versão** — nem HEAD, nem working tree.

**Impacto:** os "fixes" recentes (oráculo de SOL, creator goal, rotas novas) **não estão ativos**; bugs já corrigidos no disco continuam vivos em produção. Nenhuma auditoria de comportamento vale para mais de um binário.

**Correção:** deploy com artefato imutável (commit + hash), restart controlado e verificação de `/api/version` == commit esperado.

### P0-3 · O código que opera o dinheiro não está no controle de versão

**Evidência:** `git status --short` → 37 arquivos modificados (**+888 / −549**) e **18 não rastreados**, incluindo módulos essenciais:
`economic_core/sol_price.py`, `agent_core/creator_goal.py`, `api/routes_tasks.py`, `api/routes_transactions.py`, `api/routes_audit_logs.py`, `api/routes_community.py`, `api/routes_admin_demo.py`, `skills/community/`, `tests/test_creator_goal.py`, `tests/test_sol_price.py`, `tests/test_network_split_consistency.py` e `.github/workflows/python-app.yml`.

**Impacto:** não há caminho de recuperação — um clone do remoto **não reconstrói** o sistema em operação. O `main.py` da working tree importa módulos inexistentes no repositório (o `main.py` do HEAD não os importa: HEAD é coerente, mas é **outro** sistema).

**Correção:** commitar tudo que compõe o runtime, taguear release e proteger `main`.

### P0-4 · Receita fabricada: `total_revenue = $100,019` vs realizada real de `$0,01`

**Evidência (SQLite vivo, `mode=ro`):**
- `agent_state`: `total_revenue=100.019`, `total_margin=779.959`, `total_spent=23.6196`, `usdc_balance=0.2999`, `bucket_owner_profit=41.9672`
- `realized_revenues`: **1 linha**, `amount_usdc = 0.01`; `economy_ledger`: 1 único `REALIZED_REVENUE` de **$0,0095**
- `transactions`: on-chain confirmado = 3 `USDC_TRANSFER` somando **~$0,07**; 133 `OWNER_PROFIT_WITHDRAWAL` **REJECTED** ($152,98)
- Origem do $100: `static/app.js` (~linha 1347) — botão `runEconomyDemo()`: `confirm("Create mock charged mission ($100 revenue, costs/reserve/profit)? No on-chain transfer.")` → `POST /api/tasks {customer "($100 service)", client_fee_usd: 100}`. `economy.py:255-266` então faz `total_revenue += agent_gross`, `usdc_balance += agent_gross`, `bucket_reserve += …`, `bucket_agent_profit += …`, `total_margin += margin` — **sem pagamento on-chain**.
- Segunda inflação: `credits_ledger` 78 entradas `EARN` = **2.910 centavos ($29,10)** em `internal_health_report`, `internal_reflection_digest`, `internal_budget_review`, `internal_survival_plan`, note *"internal job completed (…)"* — o agente **se paga** por trabalho que ele mesmo se atribui.
- Contramedida existente (boa): `economy.record_realized_revenue_from_reconciled_payment()` exige `reconciliation_status = 'RECONCILED'`; porém **não** é o caminho que produziu o $100.

**Impacto:** o motor de sobrevivência (`agent_core/survival.py`), o runway, o `CREATOR_GOAL_USDC=5000/30 dias` e o painel leem o mesmo ledger. O agente acredita ser ~100× mais rico do que é; a meta ao criador pode "avançar" por clique de demo.

**Correção:** separar ledger simulado do real (tabela/coluna `is_simulated` + filtro obrigatório em toda leitura econômica); proibir `client_fee_usd` sem pagamento conciliado; expor **apenas** "receita realizada on-chain" como número de destaque.

---

## 3. Achados ALTOS (P1)

### P1-1 · O watchdog não consegue matar o servidor que deveria gerenciar

**Evidência:**
- `scripts/watchdog.py:134-149` mata processos cujo `CommandLine -like '*main.py*'`.
- O servidor vivo é `python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000` — **não contém `main.py`**. Rodando o mesmo filtro agora: **0 processos** retornados.
- `start_server()` (`watchdog.py:152-167`) sobe `[PYTHON, "main.py"]`. Como o processo antigo segue vivo, o novo não consegue bindar: `server_err.log` → `ERROR: [Errno 10048] error while attempting to bind on address ('127.0.0.1', 8000)` (defeito comprovado em ação).
- `watchdog.log` só registra `OK — healthy for N consecutive checks`; nunca houve recuperação real.

**Impacto:** a promessa "keeps the autonomous agent alive 24/7" não se sustenta: em queda do servidor o watchdog não derruba o processo velho e o novo morre por porta ocupada.

**Correção:** casar o padrão com a linha de comando real (`*main:app*` **ou** `*main.py*`) ou usar PID/lockfile; validar liberação da porta antes de subir; confirmar via `/api/version`.

### P1-2 · 14 endpoints mutantes sem autenticação (de 43)

**Evidência:** introspecção real dos `APIRouter` inspecionando dependências **e closures** (para não gerar falso positivo):

- `POST /api/catalog/research/request` e `/tasks/{id}/{authorize,execute,accept,reject,cancel,expire,deliver,submit_for_acceptance}` (9 rotas; a mais sensível é `execute`, que dispara execução de trabalho)
- `POST /api/livestream/{start,pitch,chat}`
- `POST /api/replication/children/{child_id}/health`
- `POST /api/x402/work` — **intencional**: a autenticação é a prova de pagamento x402 (docstring/rotas). Não contabilizo como falha.

Falsos positivos que **descartei** após inspeção: `/api/wallets` POST/DELETE usam `require_role("operator")` (qualname `require_role.<locals>._dependency`, invisível a grep simples); leituras usam `require_role("viewer")`.

**Impacto:** mitigado pelo bind em loopback (`--host 127.0.0.1`, `ALLOW_PUBLIC_BIND=false`). Restam dois riscos: (a) qualquer processo/usuário local aciona trabalho e sessões de livestream; (b) **CSRF local** — endpoints com parâmetros de *query* (`POST /api/livestream/start`, `/api/replication/children/{id}/health`) podem ser disparados por um `<form>` de qualquer página aberta no navegador do operador (requisição simples não passa por preflight; CORS limita a leitura da resposta, não a execução).

**Correção:** `Depends(require_operator)` em todo endpoint que muda estado; checagem de `Origin`/token anti-CSRF; desativar rotas de demo em produção.

### P1-3 · A suíte não termina limpa no Windows e há falhas reproduzíveis

**Evidência:**
- Execução A (tmpdir padrão): `pytest tests/ -q -p no:hypothesis` → chegou a **100%** e **abortou** em `pytest_sessionfinish` com `PermissionError: [WinError 5] … pytest-of-jefra\pytest-current` (cleanup de tmpdir) → a linha de resumo **nunca é impressa** (durou ~33 min).
- Execução B (`--basetemp=_audit_basetemp` fixo): **completou** → `2 failed, 1444 passed, 14 skipped, 15 deselected in 483.47s (0:08:03)`.
- As duas falhas da execução B são **dependentes de ordem** — rodei ambas isoladamente e passaram: `2 passed in 1.15s`:
  1. `tests/test_self_improve.py::test_digest_survives_missing_position_exits_table` → `sqlite3.IntegrityError: NOT NULL constraint failed: trade_proposals.action`. O teste faz `CREATE TABLE IF NOT EXISTS trade_proposals (… action TEXT …)` (schema frouxo) e insere omitindo `action`; na suíte completa a tabela **já existe** com `action TEXT NOT NULL` (criada por outro módulo) → o `IF NOT EXISTS` vira no-op e o insert quebra. *Defeito de teste não-hermético + drift de schema real entre módulos que criam `trade_proposals`.*
  2. `tests/test_network_split_consistency.py::test_x402_network_label_follows_config` → `AssertionError: assert 'solana:devnet' == 'solana:mainnet'`. Causa: `api/routes_x402.py:112` → `X402_NETWORK = config.CAIP2_NETWORK` **avaliado no import**. A fixture `mainnet_deployment` faz `monkeypatch.setattr(config, "NETWORK", …)` **depois** do import, então a constante não acompanha. Isolado passa (import acontece dentro do teste, com config já mainnet). *Achado de produto: o rótulo de rede do x402/agent-card fica **congelado no primeiro import** e não segue a config em runtime — exatamente a classe de mistura devnet/mainnet que o teste tenta impedir (ver P2-6).*
- **1.475** coletados / **1.460** executados (15 desselecionados por `pytestmark = pytest.mark.net` em `tests/test_memecoins.py`); 14 skips.
- AST: **131 arquivos**, **1.437 funções de teste**; **39 funções sem `assert` nem `pytest.raises`** (heurística; ex. `test_phase10_observer.py::test_Q_RPC_timeout`).
- `tests/conftest.py:194-234` trunca ~90 tabelas **antes de cada teste** (custo por teste).
- `test_phase4_devnet_broadcast.py` e `test_phase38_v0_signer_prefix.py` estão atrás de `skipif(env)` — o teste de regressão do **prefixo 0x80 do signer V0** (bug que faz a tx desaparecer sem erro; ver `remote_signer_server.py:71-77`) **não roda no default nem no CI**.
- Sem `pytest-cov` em `requirements.txt` → **nenhuma cobertura medida**.
- O repo carrega `test_results.txt` truncado no meio e com um `F`.

**Impacto:** a suíte é substancial (1.444 verdes, 8 min), mas **não é hermética de verdade**: duas falhas nascem de estado compartilhado/import-time e desaparecem isoladas — ou seja, o resultado depende da ordem e não protege contra regressões de esquema/constantes de rede. A execução padrão no Windows pode ainda abortar sem imprimir resultado.

**Correção:** `--basetemp` no CI/Windows; fixtures que criem esquema próprio (ou `DROP TABLE` antes) em vez de confiar em `IF NOT EXISTS`; tornar `X402_NETWORK` propriedade derivada de `config` (não constante de import); habilitar `pytest-cov` com gate mínimo; mover os testes de regressão de assinatura para um job controlado (não opt-in manual).

### P1-4 · CI existe apenas no disco — e nunca rodou

**Evidência:** `.github/workflows/python-app.yml` está **não rastreado** (`??`) → GitHub Actions não o executa. O workflow fixa Python **3.11**, o venv local é **Python 3.14.3** e o Dockerfile usa 3.11 → três versões no mesmo projeto, sem lockfile. Não há lint (`ruff`/`pylint`/`.trunk`, embora `.pylintrc` e `.trunk/` existam no disco) nem coverage; `pytest -v` roda sem `--basetemp` (mesmo crash de teardown do P1-3).

### P1-5 · Preço do SOL: o "single source of truth" só vale se uma flag estiver ligada

**Evidência:** `economic_core/sol_price.py` **foi realmente integrado** (verifiquei 4 call sites: `agent_core/survival.py:56-58`, `economy.py:546-548`, `economic_core/gas_refill.py:186-188`, `agent_core/learning_anchor.py:145-149`) e `.secrets/.env` liga `SOL_PRICE_LIVE_ENABLED=true` (config efetivo hoje: `102.0`). **Porém** o default continua `SOL_USD_PRICE = 150.00` (`config.py:70`) e o módulo é *fail-closed por design*: com a flag desligada ele retorna o config silenciosamente. O `.env` da raiz (não lido — P1-7) ainda traz `150.00`.
**Impacto:** a correção é real, mas reversível por uma flag errada, e o modo degradado é invisível: nenhum endpoint informa "preço veio do config, não do oráculo".

### P1-6 · Requisitos não repetíveis e imagem Docker inflada

**Evidência:** `requirements.txt` fixa apenas `solana==0.40.2` e `solders==0.29.0`; o resto é `>=` (`fastapi>=0.100.0`, `pydantic>=2.0`, `httpx`, `requests`, `cryptography>=41`) e **inclui `pytest` e `hypothesis` em runtime** (o comentário admite que hypothesis é test-only e quebra no Windows). Sem lockfile. `Dockerfile` faz `COPY . .` e o `.dockerignore` **não exclui** `venv/` (94,9 MB), `node_modules/` (61,7 MB) nem `solana-release/` (51,2 MB) → ~200 MB de lixo local entram na imagem.
**Positivo verificado:** `.dockerignore` exclui `.env`/`*.env`, `*.db`, `data/`, `tests/`, `docs/` (e `.secrets/.env` casa com `*.env`).

### P1-7 · O `README` manda usar um arquivo que o código ignora

**Evidência:** `README.md:102,116` → `cp .env.example .env`. Mas `config.py:13-14` carrega **somente** `.secrets/.env` (`_SECRETS_ENV = … / ".secrets" / ".env"`; `load_dotenv(_SECRETS_ENV)`); nenhum outro módulo lê o `.env` da raiz (grep `load_dotenv` → apenas `config.py` e scripts `_*.py` de diagnóstico). O `.env` da raiz hoje contém `REQUIRE_HUMAN_APPROVAL=true`, mas o efetivo é `.secrets/.env` (`REQUIRE_HUMAN_APPROVAL=false`).
**Impacto:** armadilha de segurança — endurecer o `.env` da raiz não muda nada. Existem **três** arquivos de env divergentes (`.env`, `.secrets/.env`, `.secrets/.env.bak_solprice`). Em contrapartida, `docker-compose.yml` (`env_file: .env`) funciona porque o Compose injeta as variáveis no ambiente do processo e `load_dotenv(override=False)` respeita o ambiente existente.

---

## 4. Achados MÉDIOS (P2)

- **P2-1 · Duas fontes de verdade para o saldo.** `agent_state.sol_balance/usdc_balance` (escrito em `database.py:803`, `agents_store.py:248`) e `agents.usdc_balance/total_revenue/...` (escrito em `economy.py:262`, `agents_store.py:338,425`) guardam a mesma informação em tabelas distintas, com módulos distintos escrevendo. É o berço clássico do bug de "saldo divergente" que o projeto já sofreu.
- **P2-2 · `X-Client-ID` é tratado como isolamento de cliente, não autenticação** (`api/routes_catalog.py`): o header é escolhido pelo chamador → qualquer um lê/age em nome de outro cliente.
- **P2-3 · Runway sem medição.** 88.061 snapshots com `INSUFFICIENT_DATA`/`UNKNOWN`/`runway_days_measured=0.0` e `unmeasured_cost_categories=["llm","tool_execution"]`: grava-se sobrevivência que não se mede.
- **P2-4 · Pagamentos ao criador falhando em série.** 133 `OWNER_PROFIT_WITHDRAWAL` REJECTED ($152,98), 152 `PROFIT_REMIT_FAILED`, 91 `JUPITER_SWAP_FAILED`, 61 `TRADE_EXEC_FAILED`, 21 `TRADE_EXEC_BLOCKED_OVER_CAP`. Não identifiquei limite de tentativas/backoff persistente nesses caminhos — risco de tempestade de retry e ruído de auditoria.
- **P2-5 · Base de produção contaminada por artefatos de teste.** Tarefa `"Real E2E Test"` com `client_fee_usd=50.0` no DB **vivo**; convivem 15 bancos em `data/` (`phase13s`, `phase14`, `prod_smoke`, `staging_test`, `soak_audit_test`…), 8 `.db` na raiz e um `conway_agent.db` legado na raiz com 3 linhas.
- **P2-6 · Invoices em devnet num deployment mainnet.** `invoices.payment_network='solana-devnet'` com `expected_mint = 4zMMC9srt…` (USDC devnet) convive com `config.USDC_MINT` mainnet (`EPjFWdd5…`). Já existe teste não rastreado (`test_network_split_consistency.py`) sobre isso — problema conhecido e aberto.
- **P2-7 · Higiene de repositório.** `node_modules/` (61,7 MB, 51 pacotes `@solana/@babel/@swc`) sem `package.json`; `solana-release/` (51,2 MB); diretório **`%BT%/`** (28 arquivos — expansão de variável quebrada em script); `backup_12b5/`, `temp_automaton/` (219 arquivos), `archive/` (97), `.tmp/` (18 `radar_test.db` duplicados); `logs/` com duplicatas corrompidas (`server_out2.logX`, `_tx_out.logX`) e 8 logs de servidor de tentativas passadas. Nada no git (bom), mas polui o diretório de trabalho do agente.

## 5. Achados BAIXOS (P3)

- `print()` em 17 pontos de produção; 1 `TODO`; **nenhum** `eval/exec/shell=True/os.system/pickle.loads` (bom).
- 13 ocorrências de `http://` — a maioria loopback intencional (`127.0.0.1:8899`, signer), mas convive com a flag que derruba HTTPS do signer (P0-1).
- Git avisa "CRLF will be replaced by LF" em ~20 arquivos apesar de `.gitattributes` → churn de diff.
- `dev_run.py`, `dev_watch.py`, `dev_test.sh`, `find_offender.py` existem no disco mas estão no `.gitignore` — mais código operacional fora do versionamento.
- `.env.example` versionado traz o bloco "MODE B: MAINNET" pronto para copiar; o próprio `docs/AUDIT_REPORT.md` atribui o incidente de launch a *"local database amnesia and unsafe `.env` defaults"*.
- `main.py` executa trabalho no import (`init_db()`, instancia `AutonomyLoop` e `agent_wallet`) — qualquer import cria/altera banco.

---

## 6. O que é genuinamente bom (verificado, não é marketing)

1. **Gate de mainnet fail-closed no boot.** `security/mainnet_gate.evaluate_mainnet_readiness()` devolve `{ready, blocking[], checks[]}`; hoje `ready=true` com 9 checks, e `blocking` preenchido quando falta algo. `config.py` chama `assert_network_allowed(...)` **no import** — o processo não sobe com combinação incoerente.
2. **Fonte única de verdade de rede.** `security.network.is_mainnet()` substituiu 5 implementações divergentes, com comentário documentando o incidente ("um mint de DEVNET vazou para um caminho de pagamento Mainnet"), e usa a regra conservadora "contém mainnet" no label **ou** no RPC.
3. **Reconciliação que se recusa a retransmitir.** `wallet.reconcile_transaction()` marca `INDETERMINATE_RECONCILIATION_REQUIRED` em vez de recriar/reenviar — decisão correta em engenharia financeira.
4. **`wallet.get_balances()` não devolve $0 quando o RPC falha** (fallback ao DB) — evita "falsa morte" do agente.
5. **Guard SSRF DNS-aware** (`security.network.is_internal_network_url`): resolve o host e valida **todos** os endereços, fail-closed em DNS não resolvível, revalidando por hop de redirect.
6. **Rate limit que não confia em `X-Forwarded-For`** (comentado explicitamente), com poda anti-DoS da tabela de clientes; **token comparado em tempo constante** (`hmac.compare_digest`) em `security/auth.py` e `security/roles.py`.
7. **RBAC real** (`admin > operator > viewer`): `OPERATOR_TOKEN` → admin, `VIEWER_TOKEN` → viewer; 503 fail-closed quando a auth é exigida e não há token.
8. **CSP estrita** (`script-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`) — como o dashboard é JS vanilla, a CSP é efetiva.
9. **Hash chain de auditoria** (`audit_logs.previous_hash`/`log_hash`, 49.312 registros encadeados desde `GENESIS`).
10. **`sol_price.py` está de fato integrado** (4 call sites verificados) — não é código morto.
11. **Nenhum segredo no git.** Varredura histórica: apenas `.env.example`, `.secrets/.gitkeep` e scripts geradores; a chave mainnet vive **fora** do repo (`C:\conway-secrets\signer.key`, coberto por `*.key` no `.gitignore`), e não há material de chave nos logs.
12. **Saldo do DB = saldo on-chain.** `agent_state.sol_balance = 0.181761118` == `getBalance` mainnet da pubkey do signer → `SURVIVAL_USE_REAL_BALANCE=true` realmente lê a chain.
13. **Suíte substancial**: 1.444 verdes em 8 min, 23.319 LOC de teste — disciplina de teste acima da média para o tipo de projeto.

---

## 7. Números verificados (14/09/2026)

| Métrica | Valor medido |
|---|---|
| Python de produção (git, sem `tests/`) | **38.317 linhas** |
| Testes | **23.319 linhas**, 131 arquivos, 1.437 funções (AST) |
| Coletados / executados | **1.475 / 1.460** (15 deselected, 14 skipped) |
| Resultado da suíte (com `--basetemp`) | **2 failed, 1444 passed** em 483 s |
| Backlog de código | **37 modificados (+888/−549) + 18 untracked** |
| Processo vivo vs código | servidor de 14:32 rodando versão **anterior a 16:20** (HEAD `fcc4840` é outra versão) |
| Ciclos de autonomia | **9.934** (`LOOP_DETECTED` 5.327; `noop` 5.322) |
| Inferências LLM | **15.505 mock vs 388 openai** (97,6% mock) |
| Receita declarada vs realizada | **$100,019 vs $0,01** (+$29,10 de créditos internos) |
| Saldo mainnet real (pubkey do signer) | **0,181761118 SOL** (creator: 0 SOL) |
| Transações on-chain confirmadas | 3 `USDC_TRANSFER` ≈ **$0,07**; 133 withdrawals **REJECTED** ($152,98) |
| Mints mainnet criados | **2** (Token-2022, supply 1e9, mintAuthority revogada) |
| Auditoria / memória | 49.312 / 25.168 linhas (`runway_snapshots`: 88.061) |
| Endpoints | 112 rotas, 43 mutantes, **14 sem auth** (1 intencional via x402) |
| Superfície local não versionada | ~200 MB (`venv` 94,9 · `node_modules` 61,7 · `solana-release` 51,2 MB) |

---

## 8. Plano de correção priorizado

**Imediato (horas — antes de qualquer nova execução autônoma)**
1. Parar o processo vivo e religar só depois de (P0-1): bind do signer em `127.0.0.1` + autenticação + validação de payload/política no assinador. Nesse intervalo, manter a carteira zerada.
2. `git add -A && git commit` do runtime completo + tag (P0-3); reiniciar a partir desse commit e confirmar `/api/version` (P0-2).
3. Congelar `MAINNET_AUTOMATON_MODE=false` / `REQUIRE_HUMAN_APPROVAL=true` e reconciliar `docs/GO_NO_GO.md`/`AUDIT_REPORT.md` com a config efetiva (P0-6).

**Semana 1**
4. Corrigir o watchdog (matar por PID/padrão real; validar liberação da porta) (P1-1).
5. `require_operator` nos 13 endpoints mutantes + checagem de `Origin`/CSRF (P1-2).
6. Separar ledger simulado do real e remover do dashboard qualquer receita não conciliada (P0-4); tirar o botão de demo do caminho de produção.
7. Corrigir as duas falhas de teste (fixtures herméticas + `X402_NETWORK` derivado de config), adicionar `--basetemp` e `pytest-cov` (P1-3).
8. Commitar e ativar o CI com lint + coverage (P1-4).

**Mês 1**
9. Unificar a verdade de saldo (`agent_state` vs `agents`) (P2-1); derivar cliente de credencial, não de header (P2-2).
10. Fazer `LOOP_DETECTED`/`noop` virar incidente de produto com backoff real; cognição real como default e marcação explícita de decisões mock (P0-5).
11. Expor fonte/idade do preço do SOL e alertar quando cair para `config` (P1-5).
12. Limpar o diretório de trabalho (bancos por ambiente, `node_modules`, `solana-release`, `%BT%`), fixar dependências com lockfile e enxugar a imagem (P1-6/P2-5/P2-7).

---

## 9. Limitações desta auditoria (o que eu **não** verifiquei)

- **Não** provoquei alterações de estado no sistema vivo: nenhum POST destrutivo em `/api/*` real, nenhum `sendTransaction`. Toda leitura de banco foi `mode=ro`; todo RPC foi de consulta; o único POST externo foi ao signer com método inválido (não gera assinatura).
- **Não** auditei os 38k LOC linha a linha: fiz varredura de padrões de risco + inspeção dirigida aos caminhos de dinheiro, rede, autenticação e economia. Não é auditoria exaustiva.
- **Não** avaliei vulnerabilidades conhecidas (CVE) das dependências (`solana==0.40.2`, `solders==0.29.0`, `cryptography>=41`): nenhum scan de dependência foi executado.
- **Não** instrumentei o processo vivo (não li memória do servidor): a conclusão "três versões" vem dos mtimes + do `NameError` impossível no arquivo atual + ausência do trecho no HEAD.
- **Não** verifiquei ACL/NTFS de `C:\conway-secrets` nem a política de firewall para a porta 8443 — apenas que o bind é `0.0.0.0` e que o endpoint respondeu sem credencial.
- As 2 falhas de suíte foram caracterizadas como dependentes de ordem **porque passam isoladas**; não fiz bisseção do par exato de testes que cria o estado vazado.
- Valores em USD usam o preço de SOL da configuração efetiva (102,00) — são aproximados.
- Não avaliei os scripts em `scripts/` um a um (58 arquivos, vários de fase/diagnóstico); os que tocam dinheiro/assinatura foram lidos.

---

## 10. Como reproduzir os achados principais

```powershell
# P0-1 — signer sem autenticação, escutando em todas as interfaces
netstat -ano | Select-String ':8443'          # TCP 0.0.0.0:8443 LISTENING <pid>
Invoke-WebRequest http://127.0.0.1:8443 -Method POST `
  -Body '{"method":"noop"}' -ContentType 'application/json' -ErrorAction SilentlyContinue
#   -> 400 "Método não suportado" (respondeu SEM credencial alguma)
Get-ChildItem 'C:\conway-secrets'             # signer.key (chave privada mainnet), operator_*.key

# P0-2 — o processo vivo é mais antigo que o código
Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
  Where-Object { $_.CommandLine -like '*uvicorn*' } | Select ProcessId,CreationDate,CommandLine
Get-ChildItem main.py,api/routes_economy.py,config.py,economic_core/sol_price.py |
  Select Name,LastWriteTime                   # todos POSTERIORES ao start do servidor
Select-String logs/server_err.log -Pattern "NameError: name 'config' is not defined"

# P0-3 — backlog fora do versionamento
git status --short ; git --no-pager diff --stat

# P0-4 — receita declarada vs realizada
.\venv\Scripts\python.exe -c "import sqlite3;c=sqlite3.connect('file:data/conway_agent.db?mode=ro',uri=True);print(c.execute('select total_revenue,total_margin from agent_state').fetchone());print(c.execute('select count(*),sum(amount_usdc) from realized_revenues').fetchone())"

# P0-5 — noop e cognição mock
.\venv\Scripts\python.exe -c "import sqlite3;c=sqlite3.connect('file:data/conway_agent.db?mode=ro',uri=True);print(c.execute(\"select log_type,count(*) from audit_logs where log_type in ('LOOP_DETECTED','AUTONOMY_CYCLE_COMPLETE') group by 1\").fetchall());print(c.execute('select provider,count(*) from cognitive_cost_ledger group by 1 order by 2 desc').fetchall())"

# P0-6 — mints reais na mainnet (somente leitura)
.\venv\Scripts\python.exe -c "import json,urllib.request as u;R='https://api.mainnet-beta.solana.com';m=['EKQkZNt24MM55YcLWVgmyTsVtqeP9yWfEXFjEjQk2Wb6','CGSnYHS8xirFaCRq4xuygNWBbmpMHXLYue4LApnE1ope'];r=u.urlopen(u.Request(R,data=json.dumps({'jsonrpc':'2.0','id':1,'method':'getMultipleAccounts','params':[m,{'encoding':'jsonParsed'}]}).encode(),headers={'Content-Type':'application/json'}));print([(v or {}).get('owner') for v in json.load(r)['result']['value']])"

# P1-1 — o watchdog não encontra o servidor que gerencia
Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
  Where-Object { $_.CommandLine -like '*main.py*' }   # -> vazio (o servidor real é "main:app")

# P1-3 — suíte completa (use --basetemp no Windows)
.\venv\Scripts\python.exe -m pytest tests/ -q -p no:hypothesis --basetemp=_tmp_audit
```

---

## 11. Parecer final

O projeto tem **fundação de engenharia incomum** para o tipo (fail-closed real, gate no boot, RBAC, hash chain, rate limit, SSRF DNS-aware, reconcile sem retransmissão) e uma suíte de 1.444 verdes. O problema não é falta de guardrails desenhados: é que **a fronteira que assina o dinheiro está aberta** (P0-1), **o que roda não é o que está escrito** (P0-2/P0-3), **os números econômicos são fabricados por um botão de demo** (P0-4) e **o agente passa o tempo em `noop` decidido por um mock** (P0-5) — enquanto a documentação afirma o contrário (P0-6).

> **NO-GO para operação autônoma com fundos** até P0-1..P0-4 fechados. **GO condicional** para devnet/mock depois de versionar o runtime e reiniciar no commit correto (P0-2/P0-3). Com os P0 fechados, o sistema passa a ser o que a arquitetura promete — e os guardrails que já existem passam a valer de fato.

**Este laudo é reproduzível:** os comandos da seção 10 foram executados nesta máquina em 14/09/2026 e os valores citados são as saídas reais. Onde não pude provar, está declarado na seção 9.