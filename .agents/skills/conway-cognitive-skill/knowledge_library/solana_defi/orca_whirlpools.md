# PROTOCOLO ORCA WHIRLPOOLS — CONWAY-01 (`solana_defi/orca_whirlpools.md`)

Este documento estabelece as diretrizes canónicas para interação com o protocolo Orca Whirlpools (liquidez concentrada) na Solana Mainnet.

---

## 1. Identificadores Canónicos do Programa

- **Orca Whirlpool Program ID**: `whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc`
- **Whirlpool Config Canónica**: `2LecshUwdy9xi7meFgHtFJQNSKk4KdTrcpvaB56dP2NQ`

---

## 2. Restrições de Tick Arrays em Concentrated Liquidity

- Nos pools da Orca Whirlpools, os swaps necessitam de percorrer até 3 `tick_array` PDAs dependendo da direção do preço e do volume negociado.
- Se a conta do `tick_array` relevante não for fornecida nas contas da instrução de swap, a transação falhará on-chain com o erro `0x1771` (`TickArrayNotFound`).
- **Verificação Prévia**: Antes de submeter o swap, calcular os índices dos tick arrays:
  $$\text{startTickIndex} = \text{floor}\left(\frac{\text{currentTickIndex}}{\text{tickSpacing} \times 88}\right) \times (\text{tickSpacing} \times 88)$$
  Garantir que as PDAs correspondentes estão inicializadas e incluídas na transação.

---

## 3. Direção do Swap e Contas de Token

- `aToB = True`: Swap de Token A (ex: SOL) para Token B (ex: USDC). O preço decresce; ticks percorridos para a esquerda.
- `aToB = False`: Swap de Token B (ex: USDC) para Token A (ex: SOL). O preço cresce; ticks percorridos para a direita.
- Limite estrito de slippage: parâmetro `sqrt_price_limit` deve ser fixado rigorosamente em conformidade com o teto de 50 bps de slippage.
