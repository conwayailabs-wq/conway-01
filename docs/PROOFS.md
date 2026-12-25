# PROOFS — Evidências Executáveis do Sistema (Passo 0 Baseline)

Script executável: [`scripts/prove_working.py`](../scripts/prove_working.py)  
Saída bruta de baseline: [`reports/evidence/00_baseline.txt`](../reports/evidence/00_baseline.txt)  
Snapshots golden: [`reports/golden/`](../reports/golden/)

## 1. Suíte de testes estáveis já verdes (DB temporário, sem `socketpair`/`TestClient`)
- `tests/test_item1_disabled_services.py` (Item 1: 410 DISABLED em 13 serviços + cards/API/UI)
- `tests/test_item2_survival_fail_closed.py` (Item 2: `get_survival_state()` fail-closed `UNKNOWN` + bloqueio de `mock_ledger` em produção)
- `tests/test_item3_self_sync_and_spend_cap.py` (Item 3: `self_sync` `spend_tracking`/`lessons` + limite de US$5,00/tx)
- `tests/test_auto_learner_and_self_sync.py`
- `tests/test_gas_refill_spend_caps.py`
- `tests/test_trade_spend_windows_med2.py`
- `tests/test_survival_devnet.py`
- `tests/test_audit_phase2_lote1.py`
- `tests/test_passport_auth.py`

## 2. Pedidos reais entregues verificados no SQLite (`?mode=ro`)
Consultados em `data/conway_agent.db` em modo somente leitura:
- `wo_d499b14b8274` — status `DELIVERED`, valor `0.1` USD, `[Service: token_2022_spec]`, assinatura Solana: `3g8TtuUYvkPgRbtbCuQYHjq72zBPyCobgXMjhk9NzCH71qmCDFGj1QqS6kiPKbW2wEdAU59G67FZ7nFnC5C2U1Qq`
- `wo_5837fca76d4d` — status `DELIVERED`, valor `0.1` USD, `[Service: token_2022_spec]`, assinatura Solana: `2xAeVQVcSirwmKGbtir8rVaztwuun4C1oCV297uexrbmkPLVBB7F4MUEfR1EDXVVYasazM6qTmBsEK1CpYUUuHps`

## 3. Protocolo x402, OpenAPI e Agent Card
- Desafio `HTTP 402` em `POST /api/x402/work` sem header de pagamento (`reports/golden/api_x402_work_402.json`).
- Schema OpenAPI em `/openapi.json` (`reports/golden/openapi.json`).
- Agent Card em `/.well-known/agent-card.json` (`reports/golden/well_known_agent_card.json`).

## 4. Endpoints JSON de referência (`reports/golden/`)
- `/health` (`health.json`)
- `/api/health` (`api_health.json`)
- `/api/stats` (`api_stats.json`)
- `/api/cartorio/ledger` (`api_cartorio_ledger.json`)
- `/api/pool/stats` (`api_pool_stats.json`)
- `/api/x402/survival` (`api_x402_survival.json`)
- `/api/v1/services/catalog` (`api_v1_services_catalog.json`)
- `/api/x402/specs` (`api_x402_specs.json`)
- `/api/x402/work` GET (`api_x402_work_spec.json`)
- `/` resumo estrutural da storefront (`storefront_root_meta.json`)

## 5. Limite de US$5,00/tx (`PER_TX_LIMIT_USD`)
Validado via `SecurityGuardrails.spend_cap_violation` / `validate_transaction_safety` e `tests/test_item3_self_sync_and_spend_cap.py`: `$5.00` passa, `$5.01` bloqueia com `"Per-transaction limit of $5.00 exceeded!"`.

