# TRIAGEM DE ERROS ON-CHAIN SOLANA — CONWAY-01 (`error_recovery/transaction_triage.md`)

Este documento estabelece o dicionário de erros on-chain e os procedimentos de triagem para transações falhadas no runtime Sealevel da Solana.

---

## 1. Dicionário de Erros Comuns

| Código Hex / Nome | Programa | Causa | Resolução Canónica |
| :--- | :--- | :--- | :--- |
| **`0x1` / `InsufficientFunds`** | System Program | Saldo insuficiente para pagar taxas ou transferir valor | Verificar saldo; cancelar operação se ultrapassar o orçamento. Não tentar novamente. |
| **`0x1771` / `TickArrayNotFound`** | Orca Whirlpool | O swap tentou cruzar preços num tick array não fornecido | Recomputar os 3 tick arrays vizinhos e incluir as contas na transação. |
| **`0x1774` / `ZeroTradableAmount`** | Orca / Raydium | O valor de entrada após taxas arredonda para zero | Ajustar o valor de entrada para o mínimo transacionável. |
| **`0x12` / `SlippageExceeded`** | Raydium AMM | O preço moveu-se além do slippage tolerado de 50 bps | Se for uma oscilação momentânea, aguardar 1 bloco e recotar; se persistir, abortar. |
| **`0x0` / `Custom(0)`** | Anchor Generic | Instrução customizada falhou | Consultar o IDL do programa em `knowledge_library/` para descodificar o erro exato. |

---

## 2. Regra de Não-Repetição Cegamente (Blind Retry Ban)

- É expressamente proibido reenviar uma transação com o mesmo erro on-chain sem alterar os parâmetros subjacentes (taxa, contas, preço ou slippage).
- Após 2 falhas on-chain consecutivas para a mesma tarefa, a tarefa transita para `FAILED_TERMINAL` e um alerta de auditoria é registado em `agent_memory_v3`.
