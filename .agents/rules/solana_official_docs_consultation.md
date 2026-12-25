# Regra Obrigatória: Consulta à Documentação Oficial da Solana

> **MANDATO PERMANENTE DO USUÁRIO**: A partir de agora, o agente deve SEMPRE consultar e referenciar a documentação oficial da Solana antes de projetar, validar, otimizar ou executar qualquer código, transação ou especificação Solana.

---

## 1. Fontes Oficiais Primárias da Solana

Toda operação, instrução, CPI ou RPC deve estar estritamente alinhada com as seguintes referências oficiais:

1. **Documentação Oficial da Solana Foundation:**
   - Core Docs: `https://solana.com/docs`
   - RPC API Reference: `https://solana.com/docs/rpc`
   - Architecture & Runtime (Sealevel, Banking Stage, PoH): `https://solana.com/docs/core`
   - Program Examples & Cookbook: `https://solanacookbook.com`

2. **Solana Improvement Documents (SIMDs) & Standards:**
   - Repositório Oficial: `https://github.com/solana-foundation/solana-improvement-documents`
   - **SIMD-0385**: Formato de Transação v1 (4096 bytes, CPI alargado, Token-2022)
   - **SIMD-0096**: Priority Fees e Compute Unit Pricing

3. **Skills Oficiais de Engenharia Integradas:**
   - `solana-dev-skill`: Práticas oficiais da Solana Foundation (@solana/kit, Anchor 1.2.x, Codama, LiteSVM, Surfpool).
   - `solana-foundation-ecosystem`: Governança, Token-2022 extensions, delegação de validadores.
   - `solana-labs-core-runtime`: Arquitetura do validador, Sealevel parallel VM, Gulf Stream, Turbine.
   - `x402-foundation-protocol`: Padrão aberto oficial x402 Foundation para liquidação nativa de agentes na Solana.

---

## 2. Invariantes de Execução em Relação à Solana

1. **Prioridade de Consulta Oficial:**
   - Em caso de dúvida sobre métodos RPC (ex: `getLatestBlockhash`, `sendTransaction`, `simulateTransaction`), serialização de transações v0/v1, ou cálculo de prioridade (`ComputeBudgetProgram`), verificar sempre os parâmetros da documentação oficial.
2. **Double-Gate Mainnet:**
   - Nenhuma transação pode ser enviada para a Mainnet sem verificação explícita do ambiente, validação de limites de gasto e aprovação quando requerida por guardrails.
3. **Padrão Moderno @solana/kit e Anchor:**
   - Priorizar as interfaces modernas recomendadas pela Solana Foundation, mantendo compatibilidade e verificando seeds com bumps persistentes em PDAs.
