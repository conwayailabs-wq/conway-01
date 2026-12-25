# Fase 1 — Estudo de Padrões Oficiais vs. Implementação Conway-01 (`reports/02_standards_study.md`)

**Data da Auditoria e Consulta às Fontes Oficiais:** `2026-11-12`  
**Repositório Oficial Auditado:** GitLab `https://gitlab.com/conway-core-group/conway-agent.git` (`feature/miner-onboarding-p2pool` @ `7ded11f`)  
**Regra Aplicada:** Apenas fontes primárias/oficiais citadas com URL e data de leitura (`2026-11-12`).

---

## 1. Protocolo x402 (HTTP 402 Payment Required — V2 & V1)

### 1.1 Fontes Oficiais Consultadas
- **x402 Foundation / Coinbase Official Spec Repository:** https://github.com/x402-foundation/x402 (lido em `2026-11-12`)
- **x402 Official Documentation (`docs.x402.org`):** https://docs.x402.org (lido em `2026-11-12`)
- **Chain Agnostic Improvement Proposals — CAIP-2 (Blockchain ID Specification):** https://chainagnostic.org/CAIPs/caip-2 (lido em `2026-11-12`)

### 1.2 O Que o Padrão Oficial Exige vs. O Que o Conway-01 Faz

| Requisito do Padrão x402 V2 | Especificação Oficial (`x402Version: 2`) | Implementação no Conway-01 | Conformidade / Divergência |
| :--- | :--- | :--- | :--- |
| **Header de Desafio (`402`)** | `PAYMENT-REQUIRED`: payload JSON serializado e codificado em Base64 contendo `x402Version: 2`, `error`, `resource` e lista `accepts[]`. | [api/routes_x402.py:213-222](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/routes_x402.py#L213-L222) emite `PAYMENT-REQUIRED` em Base64 (`x402Version: 2`) **e** retorna corpo JSON retrocompatível (`x402Version: 1`, `accepts`, `paymentRequirements`). | **CONFORME** (Suporte dual V2 Header + V1 Body). |
| **Header de Pagamento do Cliente** | `PAYMENT-SIGNATURE`: Base64 JSON contendo `x402Version: 2`, `scheme` (`"exact"`), `network` (CAIP-2) e `payload` (transação assinada ou assinatura/prova). | [api/routes_x402.py:28-36](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/routes_x402.py#L28-L36) e [payment_service/x402_exact.py:55-97](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/payment_service/x402_exact.py#L55-L97) aceitam `PAYMENT-SIGNATURE` (V2) e `X-Payment` (V1), suportando tanto `{payload: {transaction: "<base64>"}}` (facilitator style) quanto `{payload: {signature: "<base58>"}}` ou string direta. | **CONFORME** (com extensão de recibo já liquidado on-chain). |
| **Header de Resposta (`200 OK`)** | `PAYMENT-RESPONSE` (V2) / `X-PAYMENT-RESPONSE` (V1): Base64 JSON com `{success: true, transaction: "<sig>", network: "<caip2>"}`. | [api/routes_x402.py:130-137, 297-302](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/routes_x402.py#L130-L137) retorna ambos `PAYMENT-RESPONSE` e `X-PAYMENT-RESPONSE` codificados em Base64. | **CONFORME**. |
| **Identificador de Rede CAIP-2 (`svm`)** | CAIP-2 para Solana usa o prefixo dos 32 primeiros caracteres do genesis hash:<br>• Mainnet: `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`<br>• Devnet: `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1` | 1. [payment_service/x402_exact.py:26-29](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/payment_service/x402_exact.py#L26-L29) define os IDs CAIP-2 corretos (`SOLANA_MAINNET_CAIP2` / `SOLANA_DEVNET_CAIP2`).<br>2. Porém, [config.py:1061-1062](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/config.py#L1061-L1062) define `CAIP2_NETWORK = f"solana:{NETWORK}"` (`"solana:mainnet"` ou `"solana:devnet"`), que é emitido em `accepts[0].network` ([routes_x402.py:173](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/routes_x402.py#L173)).<br>3. Posts públicos mencionavam `solana:EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` (que é o mint do USDC, não o genesis hash da rede). | **DIVERGÊNCIA MÉDIA**: Clientes x402 V2 estritos que validam `accepts[0].network == "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"` podem estranhar `"solana:mainnet"`. (`x402_exact.py:138` aceita ambos na entrada). |
| **Regras do Esquema `exact` no SVM** | No esquema `exact` para Solana (SVM), a transação deve transferir exatamente `maxAmountRequired` unidades atômicas do token (`asset`) para a ATA de `payTo`, sem instruções maliciosas onde o `feePayer`/facilitador seja signatário de transferências ou drains. | Conway-01 implementa dois modos em `/api/x402/work`:<br>• **Modo Recibo Pré-Liquidado**: [payment_service/work_receipts.py:36-93](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/payment_service/work_receipts.py#L36-L93) exige que o próprio cliente transmita a TX na Solana com Memo `conway-work:<sha256>` e verifica `postTokenBalances - preTokenBalances == amount` com `commitment="finalized"`.<br>• **Modo Transação Parcial (`x402_exact.py`)**: Verifica programa SPL Token (`Tokenkeg...`), opcode `TransferChecked (12)`, mint, decimals (`6`), destino ATA e exige que o agente **não** seja `feePayer` nem autoridade da transferência ([x402_exact.py:217-222](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/payment_service/x402_exact.py#L217-L222)). | **CONFORME E MAIS RESTRITIVO** (O agente não patrocina gás de terceiros, eliminando ataques de gas-drain no facilitador). |
| **Extensões Proprietárias Conway-01** | `extra` object em `accepts[]` permite metadados customizados do recurso. | Conway-01 adiciona:<br>• `X-Order-Key` (segredo de 32–128 chars do cliente para bind do memo `conway-work:` evitando front-running de assinatura pública).<br>• Segundo rail em `accepts[1]` com `scheme: "lightning"`, `network: "bitcoin:mainnet"`, `asset: "SAT"`.<br>• Headers documentados `X-Agent-Passport-ID` e `X-Agent-PQ-Signature` (ainda não validados no endpoint). | **EXTENSÃO DOCUMENTADA** (`X-Order-Key` é excelente prática de segurança; headers PQ ainda não são verificados no código). |

---

## 2. Solana, SPL Token, Token-2022 e Jupiter Lock

### 2.1 Fontes Oficiais Consultadas
- **Solana Core Documentation (Commitments & Transaction Confirmation):** https://solana.com/docs/core/transactions (lido em `2026-11-12`)
- **SPL Token & Token-2022 (Token Extensions) Official Docs:** https://solana.com/docs/tokens/extensions (lido em `2026-11-12`)
- **SPL Associated Token Account (ATA) Specification:** https://spl.solana.com/associated-token-account (lido em `2026-11-12`)
- **SPL Memo Program:** https://spl.solana.com/memo (`MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr`) (lido em `2026-11-12`)

### 2.2 Análise Técnica vs. Implementação Conway-01
1. **`Transfer` (opcode 3) vs. `TransferChecked` (opcode 12):**
   - `TransferChecked` exige a conta `mint` na lista de contas da instrução e valida explicitamente o byte `decimals` (6 para USDC).
   - Em [payment_service/x402_exact.py:194-224](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/payment_service/x402_exact.py#L194-L224), o Conway-01 exige `data[0] == 12` (`_SPL_TRANSFER_CHECKED_DISCRIMINATOR`), `decimals == 6` e confere a conta `mint == USDC_MINT`.
   - Em [payment_service/work_receipts.py:75-91](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/payment_service/work_receipts.py#L75-L91), o Conway-01 inspeciona diretamente o delta contábil produzido pelo runtime da Solana (`meta.postTokenBalances` menos `meta.preTokenBalances`) na ATA exata da tesouraria, exigindo `b["mint"] == mint`, `b["owner"] == recipient` e `units["decimals"] == 6`.
2. **SPL Token (`Tokenkeg...`) vs. Token-2022 (`TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`):**
   - **Para pagamentos em USDC (`/api/x402/work`):** O USDC oficial na Solana (`EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`) é um token SPL clássico (`TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA`), sem `TransferFeeConfig` nem `TransferHook`. Tanto `x402_exact.py` quanto `work_receipts.py` rejeitam qualquer token que pertença ao `Token-2022` ou a outro mint quando esperam USDC.
   - **Para o token `$Conway-Sol` (`9247829...pump`):** Trata-se de um token criado sob o programa **Token-2022** (`TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`). Em [main.py:397-417](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/main.py#L397-L417) e [api/storefront_page.py:2356](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/storefront_page.py#L2356), o projeto identifica corretamente o programa Token-2022 e os 2 contratos de custódia no **Jupiter Lock** (`LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn`).
3. **Derivação de ATA:**
   - Em [payment_service/reconciliation.py:224-243](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/payment_service/reconciliation.py#L224-L243), `_derive_treasury_usdc_ata` usa `Pubkey.find_program_address([bytes(owner), bytes(token_program), bytes(mint)], ata_program)` com o programa oficial `ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL`.
4. **Níveis de Commitment (`processed` vs `confirmed` vs `finalized`):**
   - `processed`: nó local processou, sem votos de supermaioria (vulnerável a rollback/fork).
   - `confirmed`: supermaioria (66%+) de stake votou no bloco (otimista).
   - `finalized`: 31+ blocos confirmados construídos sobre o slot (irreversível na prática).
   - Em [payment_service/reconciliation.py:254](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/payment_service/reconciliation.py#L254), `_rpc_get_transaction` envia `"commitment": "finalized"`. Em [payment_service/x402_exact.py:324](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/payment_service/x402_exact.py#L324), `_confirm_signature` aguarda `confirmationStatus == "finalized"`. Isso garante que o serviço nunca é liberado com transação apenas `processed`.
5. **Expiração de Blockhash (~150 blocos / 60–90s) e Janela de Frescor:**
   - `work_receipts.py:61` exige `0 <= time.time() - stamp <= 600` (10 minutos) além de `UNIQUE(payment_signature)` permanente no SQLite (`paid_work_orders`), impedindo replay de transações antigas.

---

## 3. Monero (`monerod`) e P2Pool Mini

### 3.1 Fontes Oficiais Consultadas
- **Monero Official Documentation (`getmonero.org` — Node Pruning & RPC):** https://www.getmonero.org/resources/moneropedia/pruning.html (lido em `2026-11-12`)
- **P2Pool Official Repository (`SChernykh/p2pool`):** https://github.com/SChernykh/p2pool (lido em `2026-11-12`)

### 3.2 Análise Técnica vs. Implementação Conway-01
1. **Nó Podado (`--prune-blockchain`):**
   - Preserva 100% dos cabeçalhos, ring signatures do conjunto recente e 1/8 (12,5%) dos dados históricos de transações por stripe, reduzindo o disco de ~220 GB para ~75–85 GB sem perder validação criptográfica completa.
   - Em [scripts/conway_supervisor.ps1:40](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/scripts/conway_supervisor.ps1#L40), `monerod.exe` sobe com `--prune-blockchain --zmq-pub tcp://127.0.0.1:18083 --out-peers 64 --in-peers 32`.
2. **P2Pool Mini (`--mini`) e Janela PPLNS (`2160` blocos):**
   - A sidechain P2Pool Mini tem tempo de bloco alvo de ~10 segundos e janela PPLNS de `2160` blocos (~6 horas). Um share só gera pagamento em XMR se estiver dentro da janela PPLNS quando a pool encontrar um bloco Monero mainnet **e** se o bloco da sidechain não sofrer reorg (virar órfão/uncle descartado).
3. **Divergências Críticas no Onboarding de Mineradores (`miner_onboarding/`):**
   - **Bypass do Proxy Stratum:** [miner_onboarding/stratum_proxy.py:23](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/miner_onboarding/stratum_proxy.py#L23) foi escrito para escutar na porta `3334` e repassar para `127.0.0.1:3333`. Porém, o supervisor não inicia `stratum_proxy.py` e o Storefront manda mineradores conectarem direto em `pool.conwayagent.net:3333`.
   - **Crédito Imediato Sem Confirmação na Sidechain (Vulnerável a Reorg):** [miner_onboarding/onboarding_service.py:220-360](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/miner_onboarding/onboarding_service.py#L220-L360) soma `credit_usd` e emite o Passaporte imediatamente na chamada `record_share()`, sem verificar na API/log do P2Pool se o share foi incluído na sidechain Mini e se sobreviveu a reorganizações (reorgs).
   - **Dificuldade Pós-Benchmark Não Validada:** [miner_onboarding/onboarding_service.py:242-243](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/miner_onboarding/onboarding_service.py#L242-L243) aceita qualquer `difficulty > 0` (ex.: `0.001`) após o minerador ter sido aprovado no benchmark inicial de `300 H/s`.
   - **Oráculo XMR Fail-Open:** [miner_onboarding/pricing_policy.py:66-69](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/miner_onboarding/pricing_policy.py#L66-L69) usa `DEFAULT_XMR_PRICE_USD = 160.00` quando o preço não é informado ou é `<= 0`, e não possui limite máximo (`MAX_XMR_PRICE_USD`), permitindo que um oráculo corrompido (ex.: `1e9`) quite US$ 20 com um único micro-share.

---

## 4. Bitcoin Lightning Network (BOLT #11, LNURL-pay LUD-06 e Lightning Address LUD-16)

### 4.1 Fontes Oficiais Consultadas
- **BOLT #11 (Invoice Protocol for Lightning Payments):** https://github.com/lightning/bolts/blob/master/11-payment-encoding.md (lido em `2026-11-12`)
- **LNURL Specifications — LUD-06 (`payRequest`) & LUD-16 (`Internet Identifier`):** https://github.com/lnurl/luds (lido em `2026-11-12`)

### 4.2 Análise Técnica vs. Implementação Conway-01
1. **O que os padrões BOLT #11, LUD-06 e LUD-16 determinam:**
   - Um Lightning Address (`conwayailabs@coinos.io`, LUD-16) resolve para `https://coinos.io/.well-known/lnurlp/conwayailabs` (LUD-06).
   - Para que um servidor confirme que **um pedido específico (`order_id`)** foi pago com **pelo menos `S` satoshis** antes da **expiração da invoice**, o servidor deve:
     1. Emitir uma invoice BOLT #11 única vinculada ao `order_id` (armazenando o `payment_hash` $H$, o valor esperado em msats/sats e o `expires_at` no banco de dados local); **e**
     2. Ao receber o `preimage` $R$ de 32 bytes do cliente, verificar em tempo constante se $\text{SHA256}(R) == H_{\text{armazenado}}$ **ou** consultar a API autenticada do provedor custodiante/nó LND (`coinos.io`) para confirmar `settled == true` e `amount_received >= amount_required`.
2. **Falha Crítica na Implementação Atual ([payment_service/lightning_receipts.py:48-76](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/payment_service/lightning_receipts.py#L48-L76)):**
   - `verify_lightning_preimage(preimage_hex, expected_payment_hash=None)` retorna `True` para **qualquer** string hexadecimal de 64 caracteres se `expected_payment_hash` for `None`!
   - Em [api/routes_x402.py:67-93](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/routes_x402.py#L67-L93), `_extract_lightning_proof` lê `expected_payment_hash` **do próprio header enviado pelo cliente** (`data.get("paymentHash")`), sem comparar com nenhuma invoice gerada pelo servidor e sem consultar a Coinos!
   - **Impacto:** Qualquer cliente pode gerar 32 bytes aleatórios localmente (`os.urandom(32).hex()`), enviar `PAYMENT-SIGNATURE: <64-hex>` para `/api/x402/work` e obter `200 OK` gratuitamente (bypass de 100% do pagamento).

---

## 5. Criptografia Pós-Quântica (NIST FIPS 203 & FIPS 204)

### 5.1 Fontes Oficiais Consultadas
- **NIST FIPS 203 (Module-Lattice-Based Key-Encapsulation Mechanism Standard — ML-KEM):** https://csrc.nist.gov/pubs/fips/203/final (lido em `2026-11-12`)
- **NIST FIPS 204 (Module-Lattice-Based Digital Signature Standard — ML-DSA):** https://csrc.nist.gov/pubs/fips/204/final (lido em `2026-11-12`)

### 5.2 Comparação de Parâmetros Criptográficos (FIPS 203/204 vs. Código Atual)

| Parâmetro | Padrão Oficial NIST (`FIPS 203` / `FIPS 204`) | O Que o Código Faz Hoje ([onboarding_service.py:341-348](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/miner_onboarding/onboarding_service.py#L341-L348)) | Status |
| :--- | :--- | :--- | :--- |
| **Algoritmo de Assinatura** | `ML-DSA-65` (FIPS 204, Nível de Segurança NIST 3) | Grava a string literal `"ML-DSA-65+ML-KEM-768"` na coluna `pq_algorithm`, mas calcula apenas `hashlib.sha256(...)`. | **NÃO CONFORME (Simulado com SHA-256)** |
| **Tamanho da Chave Pública (`ML-DSA-65`)** | **1.952 bytes** (3.904 chars hex) | `pq_public_key_hex` tem **32 bytes** (64 chars hex = digest `SHA-256`). | **NÃO CONFORME** |
| **Tamanho da Assinatura (`ML-DSA-65`)** | **3.309 bytes** (6.618 chars hex) | `pq_signature_hex` tem **32 bytes** (64 chars hex = digest `SHA-256`). | **NÃO CONFORME** |
| **Tamanho da Chave Pública (`ML-KEM-768`)** | **1.184 bytes** (Ciphertext: **1.088 bytes**) | Nenhuma chave `ML-KEM-768` é gerada ou encapsulada. | **NÃO CONFORME** |
| **Hash de Selo Notarial** | Storefront anuncia `SHA3-256` ([storefront_page.py:4241](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/storefront_page.py#L4241)) | `onboarding_service.py:341` usa `hashlib.sha256` (SHA-2). | **DIVERGENTE** |
| **Validade do Passaporte** | Storefront anuncia `25 years` (`9125` dias) ([storefront_page.py:4253](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/storefront_page.py#L4253)) | `onboarding_service.py:345` soma `10 * 365 * 86400` (`10 years`). | **DIVERGENTE** |
| **Verificação nos Headers HTTP** | `X-Agent-Passport-ID` e `X-Agent-PQ-Signature` | Nenhuma rota em `api/` lê ou valida esses headers; não há função de verificação nem checagem de revogação. | **NÃO IMPLEMENTADO** |

---

## 6. Segurança Geral de APIs e Agentes LLM (OWASP API Top 10 2023 & OWASP LLM Top 10 2025)

### 6.1 Fontes Oficiais Consultadas
- **OWASP API Security Top 10 (2023):** https://owasp.org/API-Security/editions/2023/en/0x11-t10/ (lido em `2026-11-12`)
- **OWASP Top 10 for Large Language Model Applications (2025):** https://genai.owasp.org/llm-top-10/ (lido em `2026-11-12`)

### 6.2 Mapeamento nos Módulos do Conway-01
- **LLM01:2025 (Prompt Injection) & LLM06:2025 (Excessive Agency):**
  - **Ponto Forte Real do Conway-01:** O projeto possui separação exemplar entre cognição e execução em [agent_core/injection_defense.py](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/agent_core/injection_defense.py), [agent_core/policy_engine.py](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/agent_core/policy_engine.py) e [guardrails.py](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/guardrails.py).
  - Textos vindos de `EXTERNAL_UNTRUSTED` (descrições de produtos, memos, payloads HTTP) nunca podem escalar proveniência (`core.py:206-209` remove chaves `_origin`/`provenance`/`is_authenticated` dos argumentos gerados pelo LLM) e qualquer ferramenta nas categorias `financial`, `outbound_Read`, `replication` ou `self_mod` é bloqueada deterministicamente (`verdict = "deny"`) quando a proveniência efetiva é `EXTERNAL_UNTRUSTED`.
- **LLM10:2025 (Unbounded Consumption):**
  - Mitigado no ciclo cognitivo por `MAX_STEPS_ABSOLUTE = 5` ([agent_core/core.py:70](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/agent_core/core.py#L70)), `LoopDetector` ([agent_core/loop_detector.py](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/agent_core/loop_detector.py)) e `TokenBudget`.
- **API2:2023 (Broken Authentication) & API6:2023 (Unrestricted Access to Sensitive Flows):**
  - Vulnerabilidades encontradas nos fluxos recém-adicionados:
    1. Liquidação Lightning em `/api/x402/work` aceitando preimage arbitrário sem invoice liquidada.
    2. Endpoint `POST /api/x402/cards/native/settle` ([api/routes_storefront_api.py:375-396](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/api/routes_storefront_api.py#L375-L396)) emitindo cartão virtual ativo sem validar a transação Solana.
    3. `submit_test_battery` ([miner_onboarding/onboarding_service.py:148-159](file:///c:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/miner_onboarding/onboarding_service.py#L148-L159)) aceitando qualquer string de 40+ caracteres como pagamento da taxa de US$ 0,50 sem chamar `verify_receipt`.
- **API8:2023 (Security Misconfiguration):**
  - `conway_supervisor.ps1:58` expondo a porta `8000` diretamente no Cloudflare Tunnel em vez do `public_gateway.py` (`8787`), e token do túnel hardcoded na linha 18.

