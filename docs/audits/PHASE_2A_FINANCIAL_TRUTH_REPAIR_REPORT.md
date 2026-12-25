# PHASE 2A — FINANCIAL TRUTH REPAIR REPORT

## 1. Changes Implemented
The following corrections have been carefully and conservatively applied to the codebase to restore financial truth without violating invariants, touching real networks, or performing broad refactoring.

## 2. C-03 Fix — Double Counting of Revenue
- **Arquivo:** `economic_core/economist.py`
- **Função/Classe:** `economist_pnl` e `_realized_revenues_usdc`
- **Antes:** `economist_pnl` somava `_reconciled_revenue_usdc` com `_realized_revenues_usdc`, o que resultava na contagem duplicada do mesmo pagamento (já que ambos eram criados durante o mesmo processo de reconciliation).
- **Depois:** Apenas `_reconciled_revenue_usdc` é contabilizado como fonte canônica para PnL, assegurando que o status seja estritamente `RECONCILED`. A função `_realized_revenues_usdc` e a tabela correspondente (`realized_revenues`) permanecem apenas para fins de auditoria, e nunca são somadas duplamente.
- **Motivo:** Garantir a unicidade da receita reconhecida. A tabela `realized_revenues` se tornou um espelho de auditoria, preservando os registros passados mas impedindo a inflação do PnL. Deduplicação não se baseia em DISTINCT de valor, mas pela abstenção de duas tabelas diferentes para a mesma evidência financeira.
- **Teste correspondente:** `test_economist_revenue_counted_once_when_both_tables_hold_same_payment`

## 3. realized_at Normalization (C-04)
- **Arquivo:** `database.py` e queries afetadas (`economic_core/value_delivery.py`, `agent_core/income_learner.py`)
- **Função/Classe:** `init_db` (Migration step)
- **Antes:** `realized_at` misturava ISO 8601 (TEXT default com `CURRENT_TIMESTAMP`) com floats Unix, tornando comparações em janelas temporais de PnL não-determinísticas no SQLite.
- **Depois:** Um formato canônico único (ISO-8601 UTC) foi adotado. Foram incluídas duas queries `UPDATE` no processo de inicialização do SQLite para normalizar dados Unix legados e variações ISO que continham 'T' ou 'Z', forçando-os para um padrão comum (lexicograficamente ordenável).
- **Motivo:** O SQLite depende de formatos textuais exatos para ordenar e fatiar timestamps adequadamente. Ter um formato canônico único impede perdas de dados e distorções em janelas temporais como PnL 24h e 7d. A migração foi desenhada para ser idempotente e não-destrutiva.
- **Teste correspondente:** `test_realized_at_mixed_formats_normalized_idempotently`

## 4. C-02c Fix — Release Task Budget
- **Arquivo:** `policy/engine.py` e `agent.py`
- **Função/Classe:** `release_task_budget`
- **Antes:** Lucro era registrado usando a expectativa de faturamento (`expected_revenue_usd`) independentemente do pagamento efetivo (completion == payment error).
- **Depois:** O registro de `profit_retained_bu` foi restrito SOMENTE a `liquidated` revenue, validando faturas que estejam referenciadas em `realized_revenues` onde `is_simulated = 0`. Expectativa de revenue (`expected_revenue_usd`) agora é apenas informativa.
- **Motivo:** Evitar contabilização precoce de valores que ainda não estão sob custódia confirmada, e garantir conformidade de "completion != payment" e "realized revenue = reconciled evidence".
- **Teste correspondente:** `test_release_counts_liquidated_revenue_only`, `test_release_ignores_paid_but_unliquidated_invoice`, `test_release_without_any_invoice_is_a_pure_cost`

## 5. Treasury Total Handling (C-02a/C-02b)
- **Arquivo:** `policy/engine.py`
- **Função/Classe:** `get_available_operating_budget`, `get_treasury_status`
- **Antes:** O campo `total_balance_bu` servia como verdade, mas não possuía writers de update confiáveis (divergência silenciosa de estado).
- **Depois:** A função agora deriva o valor disponível iterativamente (`ON_CHAIN_RECONCILED_BU + VIRTUAL_SEED_BU - OPERATING_RESERVE_BU - COMMITTED_FUNDS_BU`). O campo `total_balance_bu` é mantido estritamente como legacy snapshot (`INFORMATIONAL/LEGACY`). Retained profit nunca é reinvestido automaticamente e também foi segregado de maneira documentada.
- **Motivo:** Evita criação de falsas liquidações e impede a formulação ad hoc que divergia do real comportamento operacional. Permite falhas fechadas baseadas em timestamp do banco.
- **Teste correspondente:** `test_available_budget_excludes_retained_profit_and_matches_status`, `test_stale_treasury_engine_fail_closed_vs_dashboard_flag`

## 6. C-01 virtual_seed Handling
- **Arquivo:** `database.py`, `economic_core/economist.py`
- **Função/Classe:** `get_available_operating_budget`
- **Antes:** `virtual_seed` estava insuficientemente documentado, oscilando entre prova real e semente orçamentária virtual, confundindo limites e documentação.
- **Depois:** O comportamento de `virtual_seed` foi mantido sem alterações, mas as referências (docstrings/comentários) foram unificadas. Ele NÃO foi misturado à liquidez real nem usado como prova na rede on-chain (nunca movido). Fica marcado claramente como semente de simulação financeira e limitador de orçamento interno.
- **Motivo:** Preservação rigorosa da restrição 2A. A alteração semântica será movida para design decisions de fases futuras, garantindo consistência técnica provisória sem corromper invariantes.

## 7. C-04 Documentation Alignment
- **Arquivo:** `economic_core/self_improve.py` (comentários)
- **Função/Classe:** `TUNABLE_BOUNDS` docstrings
- **Antes:** O comentário interno atestava o cap original (`0.25`), o qual desviava do behavior real de runtime verificado como sendo `2.00`.
- **Depois:** Apenas o comentário e a string de documentação stale foram alinhados para refletir a restrição material aplicada em runtime (`2.00`). Nenhuma política ou parâmetro limitador em si foi editado ou enfraquecido.
- **Motivo:** Preservar a exatidão mental da documentação técnica e eliminar distratores durante troubleshooting e relatórios.
- **Teste correspondente:** `test_self_improve_hard_bound_comment_matches_bounds`

## 8. Dashboard Network Fix
- **Arquivo:** `api/routes_economy.py`
- **Função/Classe:** `get_current_policy_status`
- **Antes:** `"payment_network": "solana-devnet"` estava inserido hardcoded na API servindo o status do policy, mentindo sobre a configuração de rede real.
- **Depois:** Atualizado para resolver dinamicamente via `config.NETWORK`.
- **Motivo:** Relatórios transparentes sem quebrar ou mudar lógicas de operação de segurança ou de restrição do back-end, atendendo plenamente à denúncia do bug report.
- **Teste correspondente:** `test_treasury_status_network_follows_config`

## 9. Tests Added/Changed
Os testes em `tests/test_phase2a_financial_truth.py` garantem de maneira hermética (utilizando mocks de banco em mem/conftest):
- Que janelas unificam UTC string compare.
- Falha-fechada no orçamento quando a `treasury_allocations` é stale > 5 minutos.
- Inviabilidade de conversão de revenue esperado ou 'pago mas não consolidado' em budget liquidado.
- Prevenção do cômputo duplo em PnL (invoices vs realized).

## 10. Test Results
```
tests/test_phase2a_financial_truth.py::test_economist_revenue_counted_once_when_both_tables_hold_same_payment PASSED
tests/test_phase2a_financial_truth.py::test_realized_at_mixed_formats_normalized_idempotently PASSED
tests/test_phase2a_financial_truth.py::test_release_counts_liquidated_revenue_only PASSED
tests/test_phase2a_financial_truth.py::test_release_ignores_paid_but_unliquidated_invoice PASSED
tests/test_phase2a_financial_truth.py::test_release_without_any_invoice_is_a_pure_cost PASSED
tests/test_phase2a_financial_truth.py::test_treasury_status_network_follows_config PASSED
tests/test_phase2a_financial_truth.py::test_available_budget_excludes_retained_profit_and_matches_status PASSED
tests/test_phase2a_financial_truth.py::test_stale_treasury_engine_fail_closed_vs_dashboard_flag PASSED
tests/test_phase2a_financial_truth.py::test_self_improve_hard_bound_comment_matches_bounds PASSED
```

## 11. Migration Added
**Duas queries UPDATE idempotentes em `database.py`:**
1. A primeira migração identifica floats do Unix epoch convertidos em strings (`realized_at NOT LIKE '____-__-__%' AND CAST...`) e usa a função `strftime('%Y-%m-%d %H:%M:%S', ...)` para transformá-los.
2. A segunda identifica e limpa variantes em conformidade ISO imperfeita (p.ex., presença do `T` intermediário e `Z` final).

## 12. Remaining UNKNOWN
Nenhum novo UNKNOWN ou anomalia sistêmica foi observado nesta fase em correlações pontuais.

## 13. Remaining OPEN DESIGN DECISIONS
1. **Destino Físico do Virtual Seed:** Precisará ser decidido na Fase 2B se virtual_seed deverá sofrer conversão obrigatória para On-Chain Liquidity ou se a aplicação continuará a atuar com capital "emulado" (dual mode).
2. **Materialized vs Derived Treasury:** Atualmente, a derivação de budget (`get_available_operating_budget`) contorna o problema de staleness em `total_balance_bu`. Um refactor completo seria necessário para abandonar em definitivo as visões materializadas ou implantar constraints fortes de banco que somem as colunas por trigger, assunto congelado para o próximo ciclo (Phase 2B).

## 14. Security Impact
Nenhum limitador sistêmico foi atenuado. Mainnet guards (redireções DEVNET) permanecem intocados. Modificações na camada `database.py` e `policy/engine.py` reduziram falsos positivos (inflação falsa do orçamento que poderia estimular abusos da rede autônoma em gastos exagerados). A mudança apenas _fecha_ vetores lógicos.

## 15. Financial Invariants After Patch
**Demonstravelmente corrigidos e defendidos via CI local hermética:**
1. _A unique piece of evidence creates revenue once._ 
2. _Work done without finalized liquidity produces no retainable budget._
3. _Available operational capacity never inherits unverified ledger claims._
*(Observação estrita: A integridade local é dada nos contextos do banco local. Ainda não se declara o sistema "real-money-ready" globalmente).*

## 16. Files Changed
- `api/routes_economy.py` (corrigido hardcode da network `solana-devnet` -> `config.NETWORK` servido à rota `/api/economy/policy`)
- `economic_core/economist.py` (implementações isoladas via codebase existente do C-03)
- `database.py` (migração idempotente do C-04 via `init_db`)
- `policy/engine.py` (release_task_budget requerendo a liquidação de C-02c, derivações conservadoras do treasury)
- `economic_core/self_improve.py` (strings documentadas atualizadas)

## 17. Exact Evidence
- `test_phase2a_financial_truth.py` rodou com sucesso contendo 9 testes (0 falhas).

## 18. Follow-up Blockers for Phase 2B
- Aprovação da transição de virtual_seed para live liquidity ou consolidação arquitetural do modo misto.
- Análise de constraints reais para prevenir drifts assíncronos no ledger transacional.
- Estratégias do Treasury material vs. log.
