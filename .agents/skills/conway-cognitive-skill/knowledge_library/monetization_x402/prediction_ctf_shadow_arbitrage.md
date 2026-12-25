# Polymarket CTF Parity Shadow Telemetry & Paper Maker Simulation

## Escopo e Limite de Segurança (Invariante Absoluto)

- **Modo obrigatório:** `SHADOW_READ_ONLY` (`skills/finance/prediction_arb_scanner.py`).
- **O que o agente NÃO faz hoje (por segurança):** não mantém chaves privadas da Polygon, não assina ordens na CLOB e **não executa compras ou merges CTF automáticos** na Polymarket.
- **Allowlist de rede:** somente `https://gamma-api.polymarket.com` e `https://clob.polymarket.com`, sem redirects e com cap de `2 MB` por resposta.

## Modelo Matemático Canônico (Paridade Binária CTF)

Em mercados binários (`YES/NO` ou `UP/DOWN`), cada par completo (`1 YES + 1 NO`) liquida em exatamente **\$1.00 USDC** via `merge` no Conditional Token Framework (CTF).

1. **Ordenação do Livro (`/book`):** a CLOB da Polymarket devolve `asks` em ordem **decrescente**. É obrigatório ordenar `asks` em ordem ascendente e caminhar a liquidez (`walk_ask_depth`) antes de calcular `ask_yes` e `ask_no`.
2. **Custo Bruto Taker (FOK):** `gross_pair_cost = ask_yes + ask_no`, `gross_edge = 1.0 - gross_pair_cost`.
3. **Taxa Dinâmica Taker:** `fee(C, p, bps) = C * (bps / 10_000) * p * (1 - p)`.
   - Em contratos de curto prazo (`5m`, `15m`) com `taker_base_fee_bps = 1000` próximo de `p = 0.50`, cada perna paga `~2.5%`, totalizando `~$0.05/par`.
   - **`net_taker_edge_per_pair = gross_edge - (fee_yes + fee_no) / shares`**.
   - Por isso, robôs `FOK` ingênuos frequentemente apresentam `gross_edge > 0` mas **prejuízo líquido (`EATEN_BY_TAKER_FEES`)**.
4. **Paridade Maker (`Post-Only`):** `maker_pair_cost = bid_yes + bid_no`, `maker_edge_per_pair = 1.0 - maker_pair_cost` (sem fee de taker).

## Modelo de Receita Atual e Evolução Empírica

1. **Monetização imediata (risco zero):** entregar telemetria verificada em tempo real nos serviços pagos `HTTP x402 V2` (`mev_arbitrage_scan`, `defi_intelligence`, `analysis`), roteando prompts de `5m`, `15m`/`updown` ou `crypto` no `agent_core/work_fulfillment.py`.
2. **Base estatística para Simulador Paper Maker:** acumular ciclos em `data/prediction_arb_shadow.jsonl` e simular em paper mode (`simulate_maker_parity_from_logs` / `--maker-sim`) a taxa de preenchimento duplo (`BOTH_FILLED_RISK_FREE_MERGE`) contra o risco real de inventário preso (`ONE_LEG_STRANDED_INVENTORY`) antes de qualquer decisão futura de execução.

