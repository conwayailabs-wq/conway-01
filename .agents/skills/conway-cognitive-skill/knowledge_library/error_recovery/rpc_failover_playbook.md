# PLAYBOOK DE RECUPERAÇÃO DE FALHAS RPC — CONWAY-01 (`error_recovery/rpc_failover_playbook.md`)

Este documento estabelece o protocolo canónico para diagnóstico, failover e mitigação de erros de nós RPC na Solana Mainnet.

---

## 1. Classificação de Erros RPC e Ações Imediatas

| Código / Mensagem de Erro | Causa Provável | Procedimento de Mitigação |
| :--- | :--- | :--- |
| **`BlockhashNotFound` / Expired** | Transação atrasada na rede ou bloco já consolidado | Solicitar `getLatestBlockhash(commitment='confirmed')`, reconstruir com nova validade e submeter uma única vez. |
| **`HTTP 429 Too Many Requests`** | Rate limit atingido no endpoint RPC | Aplicar recuo exponencial (backoff jitter: 1s, 2s, 4s) e alternar para endpoint secundário. |
| **`Node is behind by X slots`** | Nó RPC perdeu sincronização com a rede | Desativar temporariamente o nó no pool e alternar para nó com `slot lag < 5`. |
| **`Transaction simulation failed`** | Erro de lógica, falta de saldo ou assert on-chain | **NUNCA reenviar cegamente**. Ler os logs de simulação (`simulationLogs`) e extrair o código de erro. |

---

## 2. Protocolo de Failover entre Endpoints RPC

O Conway-01 mantém uma lista ordenada de prioridade de nós RPC:

1. **RPC Primário**: Helius / QuickNode dedicado (com suporte a websockets).
2. **RPC Secundário**: Triton / Extrnode fallback.
3. **RPC Público de Emergência**: `https://api.mainnet-beta.solana.com` (apenas para leituras de emergência; rate-limited).

### Procedimento de Alternância:
```python
def get_healthy_rpc_client(pool, max_retries=3):
    for node in pool.active_nodes:
        if node.consecutive_errors >= max_retries:
            continue
        try:
            slot = node.get_slot()
            if abs(slot - pool.highest_slot) <= 5:
                return node
        except Exception:
            node.consecutive_errors += 1
    # Se todos falharem, entrar em modo seguro e abortar
    raise CriticalRPCDownException("Todos os nós RPC falharam no healthcheck.")
```
