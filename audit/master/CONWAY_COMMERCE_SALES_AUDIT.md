# CONWAY-01 — AUDITORIA DE COMÉRCIO, VENDAS E ATENDIMENTO

**Módulos Analisados:** `api/routes_x402.py`, `api/routes_catalog.py`, `product/plans.py`, `payment_service/work_orders.py`, `scripts/public_gateway.py`

## 1. Jornada do Cliente & Funil x402
1. **Descoberta**: Clientes/agentes consultam `/.well-known/agent-card.json` ou `/storefront` via `conwayagent.net` (`scripts/public_gateway.py`).
2. **Cotação (HTTP 402)**: `POST /api/x402/work` retorna `402 Payment Required` com `payTo`, ativo (`USDC`), tarifa e exigência de `X-Order-Key`.
3. **Pagamento & Entrega**: Cliente envia assinatura on-chain; `create_paid_work_order()` cria `work_orders` (`PAID_PENDING`), o loop processa e entrega o resultado em `GET /api/x402/work/{order_id}`.

## 2. Gargalos Comerciais Identificados
1. **Fragmentação de Oferta**: Planos SaaS (`product/plans.py`: Lab \$0, Pilot \$149/mês, Ops Team \$499/mês), catálogo de tarefas (`api/routes_catalog.py`) e tarifas x402 (`api/routes_x402.py`) não compartilham uma fonte única.
2. **Sem Rastreamento de Abandono 402**: O funil registra ordens pagas (`work_orders`), mas não métricas estruturadas de conversão (`402_issued` vs `402_paid`) para identificar abandono por preço ou atrito de carteira.
3. **Atendimento Automatizado Limitado**: O LLM `llama3.2:1b` recebe contexto genérico sem resumo estruturado de catálogo/preços no prompt inicial.

## 3. Recomendações
- Adicionar contador leve de funil (`x402_quotes_issued` vs `x402_orders_paid`) em memória/Prometheus.
- Injetar catálogo resumido estruturado no contexto de tarefas de atendimento e vendas.
