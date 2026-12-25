# REGRAS DO RUNTIME SOLANA — CONWAY-01 (`solana_defi/solana_runtime_rules.md`)

Este documento estabelece as regras canónicas para execução e construção de transações na Solana Mainnet.

---

## 1. Ciclo de Vida do Blockhash Recente

- **Duração**: Um `recentBlockhash` na Solana é válido por cerca de 150 slots (~60 a 90 segundos).
- **Compromisso**: Solicitar sempre o blockhash com commitment `confirmed` ou `finalized`.
- **Estratégia de Expiração**: Se uma transação não for confirmada no prazo de 60 segundos após o envio, o blockhash deve ser considerado expirado. Nunca reenviar a transação antiga sem renovar o blockhash.

---

## 2. Orçamento Computacional e Taxas de Prioridade (SIMD-0038)

- **Compute Unit Limit**: Definir explicitamente o teto de unidades computacionais com `SetComputeUnitLimit(units)`:
  - Swaps Raydium/Orca: 200.000 a 300.000 CU.
  - Transferências simples SPL: 50.000 CU.
  - Nunca utilizar o valor por defeito de 1.400.000 CU para evitar bloqueio desnecessário de capacidade.
- **Compute Unit Price (Priority Fee)**:
  - Adicionar instrução `SetComputeUnitPrice(microLamports)`:
  - Condições normais de rede: 1.000 a 10.000 micro-lamports por CU.
  - Congestão de rede (detectada por atraso de inclusão): até 50.000 micro-lamports por CU.
  - Teto máximo absoluto de taxa de prioridade: **0.001 SOL** por transação.

---

## 3. Gestão de Contas Associadas de Token (ATA)

- Antes de executar qualquer swap ou recebimento de token SPL (ex: USDC, `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`), verificar se a Associated Token Account existe.
- Se não existir, incluir a instrução `CreateAssociatedTokenAccount` na mesma transação atómica antes da instrução de swap.
- Custo de rent exemption: ~0.00203928 SOL por ATA criada. Manter saldo na carteira para cobrir essa taxa.

---

## 4. Oráculo de Preço Pyth (Validação de Sanidade)

- Para qualquer swap superior a 0.01 SOL, consultar o oráculo Pyth (`chain/pyth_oracle.py`) antes de construir a transação.
- Se o preço cotado na DEX divergir em mais de 3% do preço Pyth (spread excessivo ou pool ilíquida), abortar a operação.
