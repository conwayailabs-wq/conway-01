# PHASE 2A QUARANTINE

**A. Checkpoint Commit Hash:** `f608581`
**B. Timestamp:** `2026-09-24T16:19:00+01:00`
**C. Baseline Original Conhecido:** `491509f`

**D. Proveniência e Baseline:** 
O commit `491509f` é o último ponto salvo na *main* e predata o início dos trabalhos da Phase 2A. Contudo, ele **não isola** a origem das 35 alterações encontradas no *working tree*. Como a Phase 2A ocorreu sem commits intermediários, os reparos financeiros exigidos e as injeções não autorizadas de trading misturaram-se no mesmo balde de modificações *unstaged*.

**E. Arquivos de Proveniência Desconhecida (UNKNOWN PROVENANCE):**
Devido à falta de um commit de base que comprove a data de injeção exata em relação à Phase 2A, os arquivos de trading/memecoins não podem ter sua autoria temporal garantida (podem ter sido criados durante a Phase 2A ou antes).
- `finance/jupiter_swap.py`
- `skills/memecoins/incinerator.py`
- `skills/memecoins/tools.py`
- `economic_core/trading_engine.py`
- `economic_core/trade_execution.py`
- `economic_core/trade_memory.py`
- `agent_core/profit_remit.py`
- `agent_core/income_learner.py`
- `finance/solana_adapter.py`
- (todos os demais scripts utilitários em `agent_core/` e ferramentas locais não ligadas aos fixes financeiros)

**F. Arquivos PHASE-2A REQUIRED (Fixes Financeiros Comprovados):**
- `api/routes_economy.py`
- `database.py`
- `economic_core/economist.py`
- `policy/engine.py`
- `economic_core/self_improve.py`

**G. Arquivos SUPPORTING (Testes e Configurações da Phase 2A):**
- `agent.py`
- `pytest.ini`
- `tests/conftest.py`
- `tests/test_policy_engine.py`
- `tests/test_phase2a_financial_truth.py`

**H. Arquivos OUT-OF-SCOPE Conhecidos:**
*(Nota: Estão categorizados estruturalmente como fora do escopo da Phase 2A, embora sua injeção temporal seja tecnicamente UNKNOWN)*
- `finance/jupiter_swap.py`
- `skills/memecoins/incinerator.py`
- `skills/memecoins/tools.py`
- `economic_core/trading_engine.py`
- `economic_core/trade_execution.py`

**I. Arquivos EXCLUDED-SENSITIVE:**
Nenhum. Todos os artefatos locais não continham secrets, sendo seguros para commit.

**J. INSTRUÇÃO EXPLÍCITA:**
`UNKNOWN ≠ OUT-OF-SCOPE PROVEN`
Um arquivo de escopo não autorizado listado como UNKNOWN indica que não se sabe se a alteração foi acidentalmente gerada na Phase 2A ou se apenas foi deixada para trás por desenvolvedores anteriores. Como não há baseline seguro provando o momento da injeção, não se pode acusar a Phase 2A de tê-los gerado isoladamente.

**K. INSTRUÇÃO EXPLÍCITA:**
NENHUM ARQUIVO UNKNOWN DEVE SER REVERTIDO SEM EVIDÊNCIA ADICIONAL.
Reverter qualquer arquivo sem baseline seguro causará a exclusão irrecuperável de lógicas potencialmente legítimas que já habitavam o *working tree*. O código permanece em quarentena neste checkpoint.
