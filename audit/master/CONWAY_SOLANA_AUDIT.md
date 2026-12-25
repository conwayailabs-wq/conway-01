# CONWAY-01 — AUDITORIA SOLANA E BLOCKCHAIN

**Módulos Analisados:** `chain/rpc.py`, `security/remote_signer.py`, `security/network.py`, `finance/signing.py`, `api/routes_storefront_api.py`

## 1. Arquitetura On-Chain & Assinatura
- **Isolamento de Chaves (`security/remote_signer.py:1-17`)**: O servidor FastAPI não materializa chaves privadas Mainnet. `SignOperation.from_transaction()` extrai claims via `describe_transaction(tx_bytes)` e envia ao signer remoto (`:8443`), que re-decodifica os bytes e rejeita divergências.
- **Política RPC (`chain/rpc.py:14-56`, `security/network.py:158-249`)**: `_assert_rpc_safe()` exige HTTPS e valida allowlist de endpoints Mainnet/Devnet via `assert_readonly_rpc_allowed()`.
- **Tabela de Operações (`finance/signing.py:60-93`)**: Rastreia `signer_operations` e `last_valid_block_height` para evitar declarar operação expirada sem prova de altura de bloco.

## 2. Problemas Identificados
1. **Chamadas RPC Síncronas no Event Loop / Threadpool (`api/routes_storefront_api.py:56,93`)**:
   - `get_solana_telemetry()` e `get_rpc_blockhash()` são funções síncronas com `timeout=1.5s` e `4.0s`. Em picos de tráfego com cache expirado, threads do Uvicorn ficam bloqueadas esperando RPC.
2. **Exceções Engolidas em `routes_storefront_api.py:60-61,108-109`**:
   - Falhas de RPC retornam cache antigo ou baseline sintético (`slot = 462330000 + ...` na linha 46) sem incrementar métrica de erro de RPC visível.

## 3. Recomendações
- Executar chamadas RPC via `asyncio.to_thread` ou `httpx.AsyncClient` com circuit breaker compartilhado e contador de falha Prometheus.
- Expor flag `"stale": true` quando `/api/solana/telemetry` retornar baseline sintético por falha de RPC.
