# CONWAY-01 — AUDITORIA DE x402 E PAGAMENTOS

**Módulos Analisados:** `api/routes_x402.py`, `payment_service/work_orders.py`, `payment_service/x402_buyer.py`, `payment_service/treasury_identity.py`

## 1. Fluxo Completo de Cobrança e Settlement
- **Descoberta**: `GET /.well-known/agent-card.json` e `GET /.well-known/x402.json` (`api/routes_x402.py:85-88`) publicam tarifas em USDC, endereço `payTo` e obrigatoriedade de `order_key`.
- **Idempotência de Ordem (`payment_service/work_orders.py:27-69`)**:
  - `work_orders.payment_signature` possui restrição `UNIQUE` no SQLite.
  - `create_paid_work_order()` compara `order_key_hash`, `request` e `price_usd`; reutilizar assinatura para outro pedido lança `ValueError("payment already bound to another order")`.
- **Buyer M2M (`payment_service/x402_buyer.py`)**:
  - Limite padrão `DEFAULT_MAX_PER_BUY_USD = 0.25`, reservas mínimas `0.10 USDC` / `0.01 SOL`, gate `X402_BUYER_ALLOW_LIVE=false` por padrão e recibo `SHA-256` da entrega.

## 2. Problemas Identificados
1. **Leitura de Resposta Sem Teto em `x402_buyer.py:172,211`**: `resp.read()` sem limite máximo pode alocar memória excessiva se um servidor malicioso retornar payload gigante.
2. **Validação DNS Ausente em `_is_public_https_url()` (`x402_buyer.py:31-47`)**: Verifica literais IP e `.local`, mas não resolve DNS (`is_internal_network_url()`), permitindo bypass teórico via DNS apontando para IP privado.
3. **Redirecionamento HTTP (Corrigido na Branch de Segurança)**: `urllib.request.urlopen` seguia `3xx` com header `PAYMENT-SIGNATURE`; substituído por `urlopen_no_redirect` na branch `security/conway-cyber-defense-skill`.

## 3. Recomendações
- Migrar `_is_public_https_url()` para usar `security.network.is_internal_network_url()` após checagem `scheme == "https"`.
- Adicionar limite de leitura (`2 MB`) em `x402_buyer.py` (atualizando o mock `_FakeResp.read(self, n=None)` em `tests/test_x402_buyer.py`).
