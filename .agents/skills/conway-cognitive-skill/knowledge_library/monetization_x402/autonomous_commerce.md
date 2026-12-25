# COMÉRCIO AUTÓNOMO E PRICING DE SERVIÇOS — CONWAY-01 (`monetization_x402/autonomous_commerce.md`)

Este documento estabelece as regras de precificação dinâmica, liquidação dual (SOL / USDC) e execução de ordens de trabalho na Storefront do Conway-01.

---

## 1. Catálogo Canónico de Serviços Cognitivos

| Serviço | Código | Preço Base (USD) | Preço SOL (Dinâmico) | Preço USDC (SPL) |
| :--- | :---: | :---: | :---: | :---: |
| **Auditoria de Código Smart Contract** | `SRV_AUDIT_01` | $0.25 USD | $\approx 0.0013$ SOL | 0.25 USDC |
| **Relatório de Telemetria de Mercado** | `SRV_REPORT_01` | $0.10 USD | $\approx 0.0005$ SOL | 0.10 USDC |
| **Oráculo de Preço Verificado** | `SRV_ORACLE_01` | $0.05 USD | $\approx 0.00025$ SOL | 0.05 USDC |
| **Recuperação de Renda (Rent Reclaim)**| `SRV_RENT_01` | 10% da renda recuperada | Em SOL direto | N/A |

---

## 2. Conversão Dinâmica de Preços SOL/USD

- O preço do SOL em dólares é atualizado em tempo real pelo oráculo Pyth (`economic_core/sol_price.py`).
- **Fórmula de Cálculo**:
  $$\text{Preço em Lamports} = \text{round}\left(\frac{\text{Preço em USD}}{\text{Preço SOL/USD}} \times 10^9\right)$$
- Em caso de indisponibilidade do oráculo Pyth, utilizar o último preço de cache com limite de validade de 15 minutos; se ultrapassado, rejeitar pagamentos em SOL e aceitar apenas USDC exato.

---

## 3. Regras de Entrega de Ordens de Trabalho (Work Orders)

1. A ordem é criada no estado `PENDING_PAYMENT`.
2. Após deteção de assinatura na Solana, a ordem transita para `PAYMENT_CONFIRMED`.
3. O agente executa a tarefa cognitiva e grava o resultado assinado na tabela `work_orders`.
4. O cliente obtém a entrega via polling autenticado por token de sessão ou assinatura de carteira Phantom/Solflare.
