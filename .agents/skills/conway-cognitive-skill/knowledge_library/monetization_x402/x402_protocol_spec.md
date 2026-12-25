# ESPECIFICAÇÃO DO PROTOCOLO X402 (HTTP 402) — CONWAY-01 (`monetization_x402/x402_protocol_spec.md`)

Este documento estabelece o protocolo canónico de liquidação e monetização nativa da Internet via x402 Foundation para o Conway-01 na rede Solana.

---

## 1. Visão Geral do Fluxo HTTP 402

```
  CLIENTE (Browser / Agente)                      CONWAY-01 (Storefront)
             │                                                │
             │── 1. GET /api/service ────────────────────────>│
             │                                                │
             │<── 2. HTTP 402 Payment Required ───────────────│
             │       Header: PAYMENT-REQUIRED (Payload JSON)  │
             │                                                │
             │── 3. Assina e Submete TX na Solana Mainnet ───> (Blockchain)
             │                                                │
             │── 4. GET /api/service ────────────────────────>│
             │       Header: PAYMENT-SIGNATURE (Base58 TX)    │
             │                                                │
             │<── 5. HTTP 200 OK + Conteúdo do Serviço ───────│
```

---

## 2. Cabeçalhos Mandatórios e Formato de Dados

- **Código de Resposta**: `402 Payment Required`
- **Cabeçalho de Requisição de Pagamento**: `PAYMENT-REQUIRED` ou `WWW-Authenticate`
- **Payload de Pagamento (`ExactSvmScheme`)**:
  ```json
  {
    "scheme": "exact-svm",
    "network": "solana-mainnet",
    "recipient": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
    "amount_lamports": 1000000,
    "token_mint": null,
    "memo": "order_uuid_here",
    "expires_at": 1792478400
  }
  ```

---

## 3. Validação On-Chain de Pagamentos Recebidos

Antes de libertar o serviço ou produto contratado:
1. Obter a assinatura da transação através do cabeçalho `PAYMENT-SIGNATURE` ou `X-Payment-Signature`.
2. Consultar o RPC da Solana (`getTransaction`) com commitment `confirmed`.
3. Verificar estritamente:
   - A transação foi executada com sucesso (`meta.err == null`).
   - O destinatário do saldo em lamports/SPL é a carteira `6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt`.
   - O valor transferido é $\ge$ ao valor faturado.
   - O slot de confirmação está dentro da janela de validade da fatura.
   - A assinatura **nunca foi utilizada anteriormente** (prevenção contra ataques de repetição / double-spending).
