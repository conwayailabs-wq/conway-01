# Fase 0 — Inventário Técnico e Sincronização de Arquitetura (Conway-01)

**Data da Auditoria:** 2026-11-12 (UTC)  
**Repositório Local:** `C:\Users\jefra\.gemini\antigravity-ide\scratch\conway-autonomous-agent`  
**Modo de Auditoria:** Read-Only no código de produção / Ambiente Local & Devnet (`TEST_ENV=true`)

---

## 1. Árvore do Repositório, Linguagens, Dependências e Scripts

### 1.1 Estrutura de Diretórios Principais
```text
conway-autonomous-agent/
├── .agents/                    # Skills cognitivas e biblioteca de conhecimento (129 blocos semânticos)
├── .claude/                    # Skills de paridade e release-gate
├── .github/workflows/          # Pipelines CI (tests.yml, pylint.yml, python-app.yml)
├── .secrets/                   # Diretório de variáveis sensíveis (.env - gitignored)
├── agent_core/                 # Loop autônomo, DurableScheduler, Survival Engine, Memory, Injection Defense
│   └── skills/                 # Skills declarativas e executáveis do agente
├── airdrop-tool/               # Utilitários de distribuição devnet/mainnet
├── api/                        # Rotas FastAPI (routes_x402.py, storefront_page.py, routes_control.py, etc.)
├── audit/                      # Hash-chain de auditoria imutável (SHA-256 encadeado)
├── chain/                      # Adaptadores JSON-RPC Solana de baixo nível
├── data/                       # Banco SQLite principal (conway_agent.db)
├── docs/                       # Documentação arquitetural, runbooks e relatórios forenses
│   ├── audits/                 # Relatórios de auditoria de fases anteriores (Phase 2A..30, 12B)
│   └── relatorios/             # Relatórios consolidados de engenharia e segurança
├── economic_core/              # Oráculos de preço (SOL/USD), gas refill, position monitor
├── finance/                    # Reconciliação diária, Jito client, Jupiter swap, spend valuation
├── frontend/                   # Portal estático P2Pool (p2pool_portal.html)
├── llm/                        # Gate de LLM local (Ollama / Mock)
├── memory/                     # Persistência de memória episódica e procedural
├── metering/                   # Medição de consumo de inferência e compute credits
├── miner_onboarding/           # Onboarding de mineradores via P2Pool Mini, Stratum Proxy, Passaporte e Card
├── monitoring/                 # Exportador de métricas Prometheus
├── native/conway_simd_accel/   # Crate Rust (cdylib/rlib) para aceleração vetorial SIMD
├── payment_service/            # Verificação de recibos Solana USDC (SPL/Exact) e Bitcoin Lightning (SAT)
├── policy/                     # Regras determinísticas de autorização
├── scripts/                    # 115 scripts operacionais (supervisor, gateway, remote signer, preflight, diagnósticos)
├── security/                   # Guardrails de rede, remote signer client, multisig 2-de-2, resilient RPC, KMS, auth
├── skills/                     # Módulos de ecossistema (community, memecoins)
├── static/                     # Painel privado do operador (/terminal)
├── tests/                      # 3.690 testes automatizados Pytest (herméticos + devnet/net marcados)
├── tools/core_minter/          # Utilitários Node.js
├── ts_executor/                # Executor TypeScript para Meteora DLMM / Anchor (@solana/web3.js)
├── config.py                   # Fonte única de configuração e isolamento de sandbox
├── config_validator.py         # Validação fail-fast de configuração no boot
├── database.py                 # Camada SQLite e migrações idempotentes
├── economy.py                  # Ledger econômico e regras de remessa ao criador
├── guardrails.py               # Limites determinísticos de gasto ($5/tx, $50/h, $200/dia) e auto-pause
├── main.py                     # Aplicação FastAPI principal e ciclo de vida (lifespan)
├── wallet.py                   # Interface de carteira e integração com Remote Signer
└── vizvibe.mmd                 # Mapa visual de trajetória do projeto
```

### 1.2 Linguagens e Gerenciadores de Dependência

| Linguagem | Manifesto | Lockfile Presente? | Estado de Travamento (Pinning) |
| :--- | :--- | :--- | :--- |
| **Python 3.11+ (Runtime em 3.14 local)** | [requirements.txt](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/requirements.txt) | ❌ **Não** (`requirements.lock` ou `poetry.lock` ausente) | **Parcial (Risco de Supply Chain)**: Apenas `solana==0.40.2` e `solders==0.29.0` possuem pin exato (`==`). Pacotes críticos como `fastapi>=0.100.0`, `uvicorn>=0.22.0`, `pydantic>=2.0`, `cryptography>=41.0.0`, `httpx>=0.24.0`, `requests>=2.28.0` usam `>=`, e `psycopg2-binary` não possui versão alguma. |
| **TypeScript / Node.js** (`ts_executor/`) | [ts_executor/package.json](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/ts_executor/package.json) | ✅ **Sim** (`ts_executor/package-lock.json` e `tools/core_minter/package-lock.json`) | Manifesto usa ranges (`^`), mas o `package-lock.json` trava a árvore (`@coral-xyz/anchor`, `@meteora-ag/dlmm`, `@solana/web3.js`). |
| **Rust (Edition 2021)** (`native/conway_simd_accel/`) | [native/conway_simd_accel/Cargo.toml](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/native/conway_simd_accel/Cargo.toml) | ✅ **Sim** (`native/conway_simd_accel/Cargo.lock`) | Crate `conway_simd_accel v0.1.0` sem dependências externas (`[dependencies]` vazio; stdlib pura). |
| **PowerShell / Bash** | `scripts/*.ps1`, `dev_test.sh` | N/A | Scripts de supervisão Windows (`conway_supervisor.ps1`, `reiniciar_servidor.ps1`) e automação Linux/CI. |

### 1.3 Scripts de Build, Execução e Teste
- **Execução Local Segura (Devnet):** `python main.py` ou `python run_server.py` (escuta em `127.0.0.1:8000`).
- **Hot-Reload Operacional (Windows):** `.\reiniciar_servidor.ps1` (encerra processo na porta 8000, inicia `run_server.py` em background e faz polling em `http://127.0.0.1:8000/health`).
- **Suíte de Testes Hermética:** `pytest tests/ -q` (configurado via [pytest.ini](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/pytest.ini) com `addopts = -m "not net and not devnet" --basetemp=.pytest_tmp`). Em Windows com AppLocker, `dev_test.sh` adiciona `-p no:hypothesis`.
- **Pipelines CI (`.github/workflows/tests.yml`):**
  1. `python scripts/secret_scan.py --tracked` e `--history`
  2. Suíte de regressão de segurança (20 arquivos de teste de signer, multisig, limites e RPC)
  3. Suíte completa hermética (`python -m pytest tests -q --tb=short`)

---

## 2. Estado do Git e Sincronização entre Remotos (Local vs. GitLab vs. GitHub)

### 2.1 Estado Atual do Repositório Local
- **Branch ativa:** `feature/miner-onboarding-p2pool`
- **Último commit (HEAD):** `7ded11f` (`fix(ops): check /health endpoint in reiniciar_servidor.ps1 and add root shortcut`)
- **Commits recentes na branch:**
  - `7ded11f` — `fix(ops): check /health endpoint in reiniciar_servidor.ps1 and add root shortcut`
  - `ebb4d99` — `chore(x402): bind conwayailabs@coinos.io in Lightning test suite and isolate conftest env`
  - `1b60e49` — `feat(x402,monero): harden Bitcoin Lightning SAT rail and Monero P2Pool anti-replay/finite guards`
  - `42b5252` — `feat(ops): add reiniciar_servidor.ps1 script for hot-reloading web server`
  - `052bc9a` — `feat(storefront): update Jupiter Lock metrics to 6.13M locked through Nov 2027`
- **Mudanças não commitadas no working tree (`git status -s`):**
  - `M reiniciar_servidor.ps1` (modificação local de fim de linha/atalho)
  - `?? tests/test_qa_audit_14_items.py` (arquivo de teste de auditoria recém-criado; zero alteração em código de produção)

### 2.2 Comparação: Local vs. GitLab (`conway-core-group/conway-agent`) vs. GitHub (`Anonymo-777/conway-solana`)
- **Remotos configurados (`git remote -v`):**
  - `origin` → `https://gitlab.com/conway-core-group/conway-agent.git` (privado)
  - `gitlab` → `https://gitlab.com/conway-core-group/conway-agent.git` (privado)
  - **Nota sobre GitHub (`Anonymo-777/conway-solana`):** Não está configurado como `git remote` ativo na árvore local (evitando push acidental para repositório público), mas consta no histórico do Git (`84aa95d`, `237b43f`, `bd61a1a` — merges de PRs de `Anonymo-777/*` e autor `Anonymo-777 <Anonymo-777@users.noreply.github.com>`).
- **Diferença entre `HEAD` (`feature/miner-onboarding-p2pool`) e `origin/feature/miner-onboarding-p2pool` (11 arquivos alterados/adicionados nos últimos commits locais ainda não enviados ou recém-criados):**
  - `M api/routes_x402.py`
  - `M config.py`
  - `M miner_onboarding/onboarding_service.py`
  - `M miner_onboarding/pricing_policy.py`
  - `A payment_service/lightning_receipts.py`
  - `A reiniciar_servidor.ps1`
  - `A scripts/reiniciar_servidor.ps1`
  - `M tests/conftest.py`
  - `M tests/test_miner_onboarding_pipeline.py`
  - `A tests/test_x402_lightning.py`
  - `M vizvibe.mmd`
- **Diferença entre `HEAD` (`feature/miner-onboarding-p2pool`) e `origin/main` (`14774b9`):**
  - `origin/main` aponta para `14774b9`, que era um snapshot enxuto de superfície pública. A branch `feature/miner-onboarding-p2pool` contém **+620 arquivos versionados adicionais** (incluindo `miner_onboarding/`, `payment_service/lightning_receipts.py`, `native/conway_simd_accel/`, `.agents/skills/`, relatórios de fase `PHASE_*` na raiz e toda a suíte expandida de testes).
- **Arquivos fantasma (referenciados no código/site mas INEXISTENTES em qualquer branch atual):**
  - `payment_service/agent_attestation.py` (citado em [api/storefront_vision.py](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/storefront_vision.py#L135), mas não existe no disco).
  - `payment_service/agent_credit_card.py` (citado em [api/storefront_vision.py](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/storefront_vision.py#L136), mas não existe no disco).
  - `tests/test_card_adversarial.py` (citado em [api/storefront_vision.py](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/storefront_vision.py#L137), mas não existe no disco).

---

## 3. Serviços, Portas, Saúde e Modo de Falha

| Serviço | Porta / Bind | Como Sobe | Verificação de Saúde | O Que Acontece se Cair (Modo de Falha) |
| :--- | :--- | :--- | :--- | :--- |
| **1. Conway FastAPI Server** | `127.0.0.1:8000` (HTTP) | `python run_server.py` (gerenciado por `scripts/conway_supervisor.ps1` a cada 15s) | `GET http://127.0.0.1:8000/health` → `200 OK {"status":"ok","healthy":true}` | O `conway_supervisor.ps1` detecta falha no `/health` e reinicia `run_server.py`. Enquanto fora do ar, o Cloudflare Tunnel retorna `502 Bad Gateway`. |
| **2. Public Gateway** (`scripts/public_gateway.py`) | `127.0.0.1:8787` (ou `8788`) | `python scripts/run_gateway.py` | `GET http://127.0.0.1:8787/.well-known/agent-card.json` | ⚠️ **DIVERGÊNCIA CRÍTICA**: Embora `docs/GO_PUBLIC_RUNBOOK.md` exija que o túnel aponte para `:8787`, o `conway_supervisor.ps1` (linha 58) aponta o `cloudflared` **diretamente para `http://127.0.0.1:8000`**, ignorando o gateway de allowlist! |
| **3. Remote Signer** (`scripts/remote_signer_server.py`) | `127.0.0.1:8443` (HTTP/HTTPS loopback) | `powershell -File scripts/start_mainnet_signer.ps1` | POST autenticado com `Bearer <SIGNER_AUTH_TOKEN>` | **Fail-Closed**: O agente principal não possui a chave privada em memória; qualquer tentativa de transação on-chain falha com erro de conexão e nenhum fundo se move. |
| **4. Solana RPCs (Primário + Failover)** | Outbound HTTPS (`443`) | Configurado via `SOLANA_RPC_URL` e `SOLANA_RPC_FALLBACK_URLS` em [security/resilient_rpc.py](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/security/resilient_rpc.py) | `GET /api/solana/telemetry` ou `rpc_call_with_fallback("getSlot")` | Em `429`, `5xx` ou timeout, comuta automaticamente para os endpoints de fallback (`api.mainnet-beta.solana.com`, `solana-rpc.publicnode.com`). Se todos falharem, lança `ResilientRPCError` e recusa recibos x402 (*fail-closed*). |
| **5. Monerod Podado (`monerod.exe`)** | `127.0.0.1:18081` (RPC), `127.0.0.1:18083` (ZMQ), `0.0.0.0:18080` (P2P) | Iniciado por `conway_supervisor.ps1` com `--prune-blockchain --restricted-rpc` | `POST http://127.0.0.1:18081/json_rpc` (`method: "get_info"`) | Se cair ou estiver sincronizando (`synchronized == false`), o supervisor mantém o `xmrig.exe` apontado para o pool de backup (`gulf.moneroocean.stream:10128`) e `/api/stats` lê o último progresso do `bitmonero.log`. ⚠️ Nota: `--rpc-bind-ip 0.0.0.0` está ativo com `--restricted-rpc`. |
| **6. P2Pool Mini (`p2pool.exe`)** | `0.0.0.0:3333` (Stratum), `0.0.0.0:37888` (P2P) | Iniciado por `conway_supervisor.ps1` com `--mini --wallet <XMR_WALLET>` | Verifica processo `p2pool` e arquivos em `p2pool-data` / porta `3333` | O supervisor reinicia em até 15s. Se `monerod` não estiver 100% sincronizado, o P2Pool não consegue validar blocos da sidechain Mini. |
| **7. Conway Stratum Proxy** ([stratum_proxy.py](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/miner_onboarding/stratum_proxy.py)) | `0.0.0.0:3334` -> upstream `127.0.0.1:3333` | `asyncio.start_server` em `miner_onboarding/stratum_proxy.py` | Conexão TCP JSON-RPC (`{"method":"login"}`) na porta `3334` | ⚠️ **NÃO SOBE NO SUPERVISOR**: `conway_supervisor.ps1` não inicia o `stratum_proxy.py` na porta `3334`, e o Storefront instrui mineradores a conectarem na porta `3333` (`pool.conwayagent.net:3333`), que bate direto no `p2pool.exe` sem passar pelo interceptor Python de quitação! |
| **8. Lightning / LNURL (`coinos.io`)** | Outbound / LUD-16 (`conwayailabs@coinos.io`) | Configurado via `LIGHTNING_ADDRESS` em `.secrets/.env` | Leitura de `accepts[]` no `402` de `/api/x402/work` | ⚠️ **FALHA ABERTA (CRÍTICO)**: O backend atual não faz chamada HTTP para a API da Coinos/LND ao receber um preimage; valida apenas se o hex tem 32 bytes e não foi repetido no SQLite. |
| **9. Banco de Dados (SQLite)** | Arquivo local `data/conway_agent.db` | Inicializado no boot por `database.init_db()` e `init_miner_db()` | Queries SQLite locais + backup online via `scripts/backup_sqlite_online.ps1` | **Fail-Closed**: Em caso de erro de escrita/leitura, `create_paid_work_order` e `guardrails.validate_transaction_safety` lançam exceção e negam a operação. |
| **10. Ollama LLM Daemon** | `127.0.0.1:11434` | Iniciado por `conway_supervisor.ps1` (`ollama serve`) | `GET http://127.0.0.1:11434/api/tags` | Supervisor reinicia o processo se não responder `200 OK`. |

---

## 4. Configuração e Variáveis de Ambiente (Auditoria de Defaults)

Foram auditados `config.py`, `.env.example`, `llm.env` e `scripts/conway_supervisor.ps1` (sem exibir valores secretos).

### 4.1 Arquivos de Configuração
- `.secrets/.env`: Único arquivo `.env` lido por `config.py` (evita injeção via CWD).
- `.env`, `.env.bak_20261110_012621`, `.env.bak_20261110_021019`: Presentes na raiz do workspace. Embora `config.py` leia `.secrets/.env`, manter cópias `.env.bak_*` na raiz aumenta o risco de exposição acidental.
- `sandbox.env.disabled`: Perfil de trava sandbox (atualmente desabilitado por sufixo `.disabled`).
- `llm.env`: Overlay não-secreto com allowlist estrita de 9 chaves (`LLM_PROVIDER`, `OLLAMA_MODEL`, etc.).

### 4.2 Variáveis com Valor Padrão Perigoso ou Problemático

| Variável / Parâmetro | Local | Valor Padrão Atual | Risco / Por que é perigoso |
| :--- | :--- | :--- | :--- |
| **`$TunnelToken`** | [scripts/conway_supervisor.ps1:18](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/scripts/conway_supervisor.ps1#L18) | String JWT em texto claro no código | **CRÍTICO**: Token real do Cloudflare Tunnel commitado em script versionado. Permite sequestro do domínio `conwayagent.net`. |
| **`DEFAULT_XMR_PRICE_USD`** | [miner_onboarding/pricing_policy.py:13](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/miner_onboarding/pricing_policy.py#L13) | `160.00` (usado como fallback silencioso quando cotação `<= 0` ou `None`) | **ALTO**: Não falha fechado quando o oráculo XMR cai ou retorna erro, e não possui teto máximo (`MAX_XMR_PRICE_USD`). |
| **`BTC_USD_PRICE_APPROX`** | [config.py:1064](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/config.py#L1064) | `95000.0` (estático) | **MÉDIO**: A conversão de USD para Satoshis no rail Lightning (`api/routes_x402.py:197`) usa preço fixo de US$ 95.000/BTC em vez de oráculo vivo. |
| **`SOL_USD_PRICE` & `SOL_PRICE_LIVE_ENABLED`** | [config.py:274-285](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/config.py#L274-L285) vs [.env.example:210-217](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/.env.example#L210-L217) | `105.00` (`LIVE=true` em `config.py`) vs `150.00` (`LIVE=false` em `.env.example`) | **MÉDIO**: Divergência entre código e `.env.example`. Se `SOL_PRICE_LIVE_ENABLED=false` for copiado do `.env.example`, o agente superestima sua liquidez em SOL em ~45%. |
| **`DAILY_LIMIT_USD` / `HOURLY_LIMIT_USD`** | [config.py:217-219](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/config.py#L217-L219) vs [.env.example:65-67](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/.env.example#L65-L67) | `config.py`: `$5/tx`, `$3/h`, `$10/dia`<br>`.env.example`: `$5/tx`, `$50/h`, `$200/dia` | **BAIXO (Seguro, porém divergente)**: O default em `config.py` é mais restritivo (`$3/h`, `$10/dia`) do que o documentado (`$50/h`, `$200/dia`), mas causa confusão se as variáveis não estiverem definidas no `.secrets/.env`. |
| **`OPERATOR_TOKEN` / `DEV_RESET_TOKEN`** | [.env.example:195-196](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/.env.example#L195-L196) | `local-dev-operator` / `local-dev-reset` | **MÉDIO**: Se o operador copiar `.env.example` para `.secrets/.env` sem trocar esses dois tokens, qualquer atacante local pode acionar `/api/kill` ou `/api/reset`. (Em `config.py`, o default sem `.env` é `""`, que falha fechado). |
| **`--rpc-bind-ip 0.0.0.0`** | [scripts/conway_supervisor.ps1:40](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/scripts/conway_supervisor.ps1#L40) | `0.0.0.0:18081` (com `--restricted-rpc`) | **BAIXO/MÉDIO**: Expõe a porta RPC do `monerod` na rede local/host em vez de restringir a `127.0.0.1`. |

---

## 5. Tabela de Sincronização (Código ↔ Documentação ↔ Site ↔ On-Chain ↔ Posts Públicos)

### 5.1 Esclarecimento sobre `conwayai.net` vs. `conwayagent.net`
- **`conwayai.net`**: Domínio planejado inicialmente em [scripts/setup_permanent_domain.py](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/scripts/setup_permanent_domain.py#L30) (referenciando a Invoice `IN84620831` e porta `8788`). Ainda consta na lista `API_ALLOWED_HOSTS` e `CORSMiddleware` ([main.py:218](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/main.py#L218)) e no lookup do Cartório ([routes_storefront_api.py:122](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/routes_storefront_api.py#L122)).
- **`conwayagent.net`**: Domínio ativo em produção no Cloudflare Tunnel ([conway_supervisor.ps1:6](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/scripts/conway_supervisor.ps1#L6)), usado em `build_agent_card()` ([routes_x402.py:45](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/routes_x402.py#L45)), no Storefront ([storefront_page.py:2285](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/storefront_page.py#L2285)) e registrado no `x402scan`.

### 5.2 Matriz de Sincronização Item por Item

| Item / Dimensão | Código de Produção | Documentação (`docs/`, `SECURITY.md`, `README.md`) | Site / Storefront (`storefront_page.py`, `/api/stats`) | On-Chain / Ambiente Real | Posts Públicos | Status de Sincronização |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Versão do Protocolo x402** | Híbrido: corpo JSON diz `x402Version: 1` (`routes_x402.py:30`), mas header `PAYMENT-REQUIRED` Base64 envia `x402Version: 2` (`routes_x402.py:239`). | `README.md` e `docs/` descrevem x402 genérico sem distinguir V1/V2. | Exibe `x402-SVM ExactScheme` e `Verified x402 Spec (OpenAPI 3.1)`. | Registrado no `x402scan` via `/openapi.json` e `/.well-known/x402`. | Afirmam conformidade x402 e listagem no `x402scan`. | ⚠️ **Parcialmente Divergente** (corpo HTTP 402 usa V1 `x402Version: 1` + `X-Order-Key`, header Base64 usa V2). |
| **Identificador CAIP-2 da Rede Solana** | `config.CAIP2_NETWORK` retorna `"solana:mainnet"` / `"solana:devnet"` (`config.py:364`), enquanto `x402_exact.py:36` usa o CAIP-2 oficial `"solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"`. | Não especifica o genesis hash CAIP-2. | Exibe `"solana:mainnet"` no card e no JSON de `/api/x402/payto`. | Padrão CAIP-2 oficial da Solana exige o genesis hash truncado (`5eykt4Us...`). | Alguns posts usam `solana:<mint>` ou `solana:mainnet`. | ❌ **Inconsistente** entre `config.py` (`solana:mainnet`), `x402_exact.py` (`solana:5eykt4Us...`) e posts (`solana:<mint>`). |
| **Rail Bitcoin Lightning (`SAT`)** | `routes_x402.py` anuncia `conwayailabs@coinos.io`, mas `lightning_receipts.py` valida só formato hex de 32 bytes + `hmac.compare_digest` local; **não consulta API da Coinos/LND**. | Não documentado em `SECURITY.md` nem em `README.md`. | Anunciado no servidor e nos headers x402. | Endereço `conwayailabs@coinos.io` existe, mas o backend aceita qualquer preimage 32-byte inédito sem checar liquidação real. | Afirmam liquidação Lightning SAT com verificação HTLC constant-time e anti-replay. | ❌ **Desincronizado / Vulnerável** (`hmac.compare_digest` e anti-replay existem, mas falta verificar a invoice no nó Lightning). |
| **Passaporte Pós-Quântico (`ML-DSA-65` + `ML-KEM-768` + `SHA3-256`)** | `onboarding_service.py:342` grava a string `"ML-DSA-65+ML-KEM-768"`, mas calcula apenas `hashlib.sha256(...)` (SHA-2 de 32 bytes). Não há biblioteca FIPS 204/203 instalada. | Não documentado em `SECURITY.md`. | `storefront_page.py:3296` exibe `DIGITAL SEAL (SHA3-256)` e validade de **25 anos** (`2051-10-21`), enquanto `onboarding_service.py:326` emite com validade de **10 anos**. | Off-chain (SQLite `sovereign_agent_passports`); `storefront_vision.py:19` diz `On-chain credential standard (planned)`. | Afirmam Passaporte ML-DSA-65 (FIPS 204) + ML-KEM-768 (FIPS 203), selo SHA3-256 e validade de 25 anos (2051). | ❌ **Contradito pelo Código** (usa SHA-256 simples, sem ML-DSA-65 real, e validade no código é 10 anos vs. 25 anos no site). |
| **Headers `X-Agent-Passport-ID` e `X-Agent-PQ-Signature`** | **Inexistentes** no código Python (`0` ocorrências em todo o repositório). | Não constam em `docs/`. | O verso do cartão 3D (`storefront_page.py:3370`) mostra `X-Agent-Card-ID`, `X-Cartorio-Seal` e `X-Payment-Signature`. | Não são lidos nem validados em `/api/x402/work`. | Citados como headers de autenticação pós-quântica nas requisições x402. | ❌ **Inexistente no Código** (nunca implementados no middleware/endpoint). |
| **Token `$Conway-Sol` (`5wyVHQ...pump`) e Programa (`Token-2022` vs `SPL`)** | `execute_onchain_burn.py:27` usa `TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb` (`Token-2022`) com 6 decimais. | `README.md` não menciona o mint; `config.py:585` define `CONWAY_TOKEN_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"`. | `storefront_page.py:2352` exibe `TOKEN · SPL Token-2022` e link Solscan do mint. | Mint `5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump` na Solana Mainnet sob programa `Token-2022` (`TokenzQd...`). | Afirmam Token-2022, mint `5wyVHQ...pump`. | ✅ **Sincronizado** para `$Conway-Sol` (porém o USDC de pagamento x402 usa o programa `SPL Token` clássico `Tokenkeg...`). |
| **Jupiter Lock (6.132.564 até 12/11/2027)** | `main.py:409` (`/api/stats`) ainda retorna `"locked_tokens": 4546584.390888` na conta `BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR`. | `vizvibe.mmd` registra lock adicional de `+1.59M` totalizando `6.13M` até Nov 2027. | `storefront_page.py:2357` exibe `6.13M LOCKED (THROUGH 2027)`, mas o link aponta para a carteira `6xdr...` em vez da conta de escrow do novo lock. | Escrow original `BP5H7...` tinha `4.546.584,39`; falta cadastrar o endereço da 2ª conta de escrow (dos `+1.585.980`) em `main.py` e `check_agent_wallet_tokens.py`. | Afirmam `6.132.564` bloqueados em Jupiter Lock até `12/11/2027`. | ⚠️ **Parcialmente Desincronizado** (`storefront_page.py` diz `6.13M`, mas `/api/stats` em `main.py:409` ainda diz `4.546.584,39`). |
| **Queima On-Chain (2.000 queimados)** | `main.py:385` (`/api/stats`) registra `"conway_sol_burned": 2000`. | Registrado nos logs de auditoria e commits. | ⚠️ **Inconsistência visual interna em `storefront_page.py`**: Linha `4072` mostra `2,000 $Conway-Sol Destroyed` (com os links das TXs Burn #1 de 1.000 e Burn #2 de 1.000), mas as linhas `2373` (banner topo) e `4057` (Card 4) ainda dizem `1,000 CONWAY BURNED`! | 2 transações reais na Mainnet (`468VSN...` e `2XydNK...`), somando 2.000 tokens queimados. | Afirmam 2.000 tokens queimados on-chain. | ⚠️ **Comprovado On-Chain, mas com 2 badges desatualizados (`1,000`) no HTML do Storefront**. |
| **Carteira do Agente vs. Cartório (Tríade Soberana)** | Signer ativo: `6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt`. Em `main.py:400`, `cold_vault` é `7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE`. | `SECURITY.md` documenta que a chave privada nunca fica no app e saques exigem aprovação humana / whitelist. | `storefront_page.py:40` usa `6xdr...`, mas a linha `3899` ainda exibe o prefixo antigo `2FhK...8Vr7` no card de arquitetura! | O agente não possui a chave privada da `cold_vault` (`7hZL5...`) nem do criador; só pode enviar para destinos na whitelist. | Afirmam que o agente não tem acesso à chave da carteira do Cartório (só envia, sem saque). | ⚠️ **Verdadeiro para `cold_vault`, mas o Storefront tem um texto residual `2FhK...8Vr7` na linha 3899**. |
| **Onboarding P2Pool Mini (300 H/s, US$ 20, Stratum)** | `pricing_policy.py` exige `300 H/s` e `target = $20.00` ($10 passaporte + $10 cartão). Porém `stratum_proxy.py` escuta na porta `3334` e não é iniciado pelo supervisor. | Termos em `/api/miner/terms` (`routes_miner.py`). | `storefront_page.py:2376` diz `75.1% Synchronized`, linha `4027` diz `~67% Synced`, e `main.py:313` calcula `73.3%`. Instrução XMRig aponta para `pool.conwayagent.net:3333`. | Nó `monerod` local sincronizando; P2Pool Mini rodando na porta `3333`. | Afirmam onboarding por mineração RandomX (mín. 300 H/s, US$ 20 em valor esperado de shares). | ⚠️ **Parcial** (regras de 300 H/s e US$ 20 existem, mas há race condition, falta integrar porta `3334` no supervisor e validar taxa de teste on-chain). |
| **Contagem de Testes ("107/107" vs. "1.800+ hermetic")** | `pytest tests/ --collect-only -q` coleta **3.690 testes** (3.675 herméticos selecionados por padrão + 15 `net`/`devnet`). | `README.md:176` afirma *"over 1,800 hermetic tests"*. `vizvibe.mmd` cita `"117/117"` e a bateria focada x402/Monero rodou `"107/107"`. | N/A | N/A | Posts mencionam "107/107 testes" (bateria focada dos módulos novos) e "1.800+ testes hermetic" (suíte global histórica). | ✅ **Reconciliado (Sem contradição de falha, mas números desatualizados)**: A suíte total hoje tem **3.675 testes herméticos** (superando os 1.800+ do README), enquanto 107/107 refere-se apenas aos 9 arquivos de teste dos rails x402/Solana/Lightning/Monero. |

