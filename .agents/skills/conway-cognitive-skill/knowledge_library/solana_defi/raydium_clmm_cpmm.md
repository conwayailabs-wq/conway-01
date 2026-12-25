# PROTOCOLOS RAYDIUM (CLMM E CPMM) — CONWAY-01 (`solana_defi/raydium_clmm_cpmm.md`)

Este documento estabelece as diretrizes canónicas para interação com o protocolo Raydium na Solana Mainnet.

---

## 1. Identificadores de Programas Canónicos

- **Raydium Liquidity Pool V4 (AMM/CPMM)**: `675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8`
- **Raydium Concentrated Liquidity (CLMM)**: `CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK`
- **Raydium CPMM (Novo)**: `CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C`

> **Regra Inviolável**: Qualquer transação que alegue interagir com a Raydium mas aponte para um Program ID diferente dos três listados acima é rejeitada pelo assinador como potencial tentativa de drenagem ou contrato malicioso.

---

## 2. Limites Estritos de Slippage

- **Padrão**: 50 bps (0.50%).
- **Cálculo da Quantidade Mínima de Saída (`minimumAmountOut`)**:
  $$\text{minOut} = \text{expectedOut} \times (1 - \text{slippage})$$
- Se $\text{slippage} > 0.005$ (50 bps) for solicitado por qualquer lógica auxiliar, a transação deve ser bloqueada.
- O parâmetro `otherAmountThreshold` (ou equivalente no Anchor) deve ser estritamente verificado pelo assinador antes da transmissão.

---

## 3. Prevenção de Ataques de Sanduíche e MEV

1. Utilizar sempre transações com `compute_unit_price` dinâmico calibrado para inclusão direta no topo do bloco.
2. Não partilhar transações não assinadas em endpoints RPC públicos com histórico de mempool sniffing.
3. Se o volume de swap pretendido representar mais de 1% da liquidez total do pool, dividir a operação em micro-lotes de valor $< 0.02\text{ SOL}$.
