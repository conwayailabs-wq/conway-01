o # Auditoria de Segurança Solana: Conway-01

**Escopo:** componentes Solana do repositório: fluxo de pagamento x402 (`payment_service/work_receipts.py`, `payment_service/x402_native_card_protocol.py`, `api/routes_x402.py`, `api/routes_x402_native_cards.py`), Cartório Digital (`api/routes_cartorio.py`), adaptador Solana (`finance/solana_adapter.py`) e scripts TypeScript (`solana_8004/`).

**Modo:** somente relato. Nenhum arquivo do código foi alterado.

**Data:** 25/10/2026

---

## 1. Resumo executivo

Encontrei **2 achados críticos/altos com impacto direto em dinheiro ou integridade**, vários médios e alguns baixos. O ponto mais grave é que a verificação de pagamento aceita transferências sem memo para qualquer pedido, o que torna o vínculo pagamento-pedido opcional. O segundo é que o Cartório emite certificados sem pagamento e com "assinatura" que é apenas um hash público, apesar de a documentação prometer assinatura criptográfica.

O código tem pontos bons: a verificação de liquidação é fail-closed (exceções retornam `False`), há restrição `UNIQUE` no banco contra replay de assinatura e o RPC usa `jsonParsed` com commitment `finalized`, conforme a documentação.

| Severidade | Quantidade | Destaque |
|---|---|---|
| Crítica | 1 | Dados de cartão em texto claro e CVV com salt público |
| Alta | 2 | Bypass do memo no pagamento; Cartório sem assinatura real e sem pagamento |
| Média | 5 | Versão de transação, bloqueio do event loop, rate limit, prova de posse da chave, preço SOL fixo |
| Baixa | 3 | Comparação não constante, `PYTEST_CURRENT_TEST`, quotes em memória |

---

## 2. Achados detalhados

### [ALTA-01] Pagamento aceito sem memo, vínculo pedido-pagamento opcional

**Local:** `payment_service/work_receipts.py`, linhas 84-88 (`verify_receipt`).

**Descrição:** o memo só é verificado se a transação já contiver alguma instrução de memo. O código faz `if memo and any(... memo programs ...)`. Quando a transação não tem instrução de memo, a condição é falsa e a verificação do memo é simplesmente pulada. Nesse caso, qualquer transferência do valor exato em USDC para o ATA do tesouro é aceita como recibo de qualquer pedido.

**Impacto:** qualquer pessoa que encontre uma transferência pública sem memo para o tesouro (são todas on-chain) pode submeter a assinatura com o próprio texto de pedido e receber um trabalho sem pagar. Também um cliente que pague sem memo por engano pode ter o recibo reaproveitado por terceiros. O mecanismo de replay só bloqueia quando o pedido original já foi processado com texto diferente, então um recibo ainda não usado é aceito.

**Correção sugerida:** exigir o memo de forma obrigatória. Se `memo` for fornecido, a transação deve conter exatamente uma instrução de memo com esse valor, e a ausência de memo deve retornar `False`.

```python
if memo and not any(
    ix.get("programId") in _MEMO_PROGRAMS and ix.get("parsed") == memo
    for ix in message.get("instructions", [])
):
    return False
```

**Observação:** a documentação oficial da Solana não especifica como validar memo em pagamentos. A exigência acima é uma decisão de engenharia, não um requisito documentado.

---

### [ALTA-02] Cartório: "assinatura" é um SHA-256 público e certificados são emitidos sem pagamento

**Local:** `api/routes_cartorio.py`, linhas 95-97 (`_sign_content`), e usos nas linhas 188, 248, 308, 365, 418, 497. Endpoints em `/api/cartorio/register`, `/notarize-memory`, `/attest-rep`, `/seal-contract`, `/lineage`, `/soul-cert`.

**Descrição, três problemas independentes:**

1. `_sign_content` calcula apenas `sha256(json canônico)`. Não há chave privada. Qualquer pessoa pode recalcular o hash, então o campo `authority_signature` não prova autoria do Cartório.
2. Os endpoints listam preços em USDC/SOL e indicam `payment_required_for_on_chain_anchor`, mas nenhum deles verifica pagamento. Os certificados são emitidos gratuitamente e sem autenticação.
3. A "ancoragem" é `_anchor_to_ledger`, que apenas acrescenta a um JSON local (`_save_ledger`). Não há transação Solana nem memo on-chain, embora o campo `memo_binding` (ex.: `CARTORIO:REG:...`) sugira o contrário. A linha 446 menciona "NIST FIPS 204 ML-DSA-65", que não aparece implementada.

**Impacto:** a credibilidade do Cartório como "notário institucional on-chain" não se sustenta. Um atacante pode gerar certificados com aparência oficial, e o livro-razão pode ser editado diretamente no arquivo JSON, pois não é encadeado por hash nem ancorado.

**Correção sugerida:** (a) usar assinatura Ed25519 com chave do Cartório, mantida fora do código, por exemplo via `solders`; (b) exigir verificação de pagamento (`verify_receipt`) antes de emitir; (c) ancorar a raiz do livro-razão com transação memo na Solana e publicar a assinatura da transação; (d) remover a menção a ML-DSA-65 ou implementá-la de fato.

---

### [CRÍTICA-01] Dados de cartão armazenados em texto claro e CVV com salt público

**Local:** `payment_service/x402_native_card_protocol.py`:
- Linhas 446-447: `stored_pan = masked_pan if use_vault else pan` e `stored_cvv = "***" if use_vault else cvv`. Sem vault, PAN e CVV são gravados em texto claro.
- Linha 167: `secret = os.getenv("CONWAY_SECURITY_SALT", "conway-autonomous-card-salt-2026")`. Se a variável não estiver definida, o HMAC usa um segredo público embutido no código.
- Linhas 155 e 416: o PAN é derivado de `time.time_ns()` e de um hash, não de fonte criptográfica de aleatoriedade.

**Impacto:** qualquer acesso ao arquivo SQLite expõe PAN e CVV completos. Sem a variável de ambiente, o CVV pode ser recalculado por quem conhece o padrão do código. O PAN previsível facilita adivinhação. Se esses dados forem reais, isso representa violação grave de PCI-DSS. Se forem simulados, o risco é menor, mas a documentação e o nome do protocolo sugerem emissão real.

**Correção sugerida:** exigir o vault em produção (falhar na inicialização se `vault_configured()` for falso), remover o salt padrão, gerar o PAN com `secrets` e não armazenar CVV em nenhuma forma recuperável. Se o CVV precisar ser verificado, armazenar apenas um hash com salt aleatório por cartão.

---

### [MÉDIA-01] `maxSupportedTransactionVersion: 0` contraria a documentação oficial

**Local:** `payment_service/x402_native_card_protocol.py`, linha 361.

**Descrição:** a documentação oficial de `getTransaction` e a página de transações versionadas indicam que, com a transação v1 em uso, o valor deve ser `1`. Com `0`, leituras de transações v1 falham com o erro -32015.

**Impacto:** pagamentos feitos com transações v1 seriam rejeitados como "não verificados", negando serviço a clientes legítimos.

**Correção sugerida:** trocar para `"maxSupportedTransactionVersion": 1`. Também verificar a função `_rpc_get_transaction` em `payment_service/reconciliation.py`, que não foi revisada nesta auditoria e pode usar o mesmo parâmetro.

**Positivo:** o uso de `encoding: jsonParsed` e `commitment: finalized` está alinhado com a documentação. Com `jsonParsed`, `accountKeys` já inclui as contas resolvidas por tabelas de lookup, então a indexação de saldos está correta.

---

### [MÉDIA-02] Bloqueio do event loop em handlers assíncronos

**Local:**
- `api/routes_x402.py`, linha 841 (`async def request_work`), chamando `verify_receipt` na linha 954. `verify_receipt` (`work_receipts.py`, linha 70) faz `time.sleep(1.2)` em até 4 tentativas, com até 2 RPCs cada.
- `api/routes_x402_native_cards.py`, linha 96 (`async def settle_card_order`), chamando `settle_and_issue_card`, que faz RPC síncrono com `urllib` e timeout de 10 s (`x402_native_card_protocol.py`, linha 370).

**Impacto:** cada requisição pode bloquear o servidor inteiro por vários segundos. Poucas requisições simultâneas degradam todo o serviço (negação de serviço).

**Correção sugerida:** trocar `async def` por `def` nesses handlers (o FastAPI executa em thread pool) ou usar `asyncio.to_thread` / cliente RPC assíncrono.

---

### [MÉDIA-03] Rate limit baseado em `request.client.host`, sem limite de memória

**Local:** `api/routes_x402.py`, linhas 826-842. O dicionário `_CLIENT_RATE_LIMITS` cresce indefinidamente, pois as chaves nunca são removidas. A exceção `PYTEST_CURRENT_TEST` contorna o limite se a variável existir em produção.

**Impacto:** atrás do Nginx (`infra/nginx/conway.conf`, que envia `X-Forwarded-For`), o IP visto pela aplicação pode ser sempre o do proxy, então todos os clientes compartilham um único balde. Isso pode bloquear clientes legítimos ou, ao contrário, ser contornado se o proxy-headers do Uvicorn estiver mal configurado. Não verifiquei a configuração de `--proxy-headers` / `forwarded_allow_ips` no processo de produção, então este ponto precisa de confirmação.

**Correção sugerida:** limpar entradas antigas periodicamente, confirmar `forwarded_allow_ips` apenas para o IP do Nginx e remover a exceção de teste por variável de ambiente.

---

### [MÉDIA-04] Ausência de prova de posse da chave do agente

**Local:** `api/routes_x402_native_cards.py`, linhas 35-41 (`CardOrderRequest`). O campo `agent_pubkey` é fornecido pelo cliente, com valor padrão igual à carteira do tesouro (`2FhK...`). O passaporte é verificado apenas pelo `agent_id`.

**Impacto:** qualquer cliente com um `agent_id` que tenha passaporte ativo pode vincular um cartão a qualquer chave pública, inclusive a do tesouro. Não há assinatura desafio-resposta provando controle da chave.

**Correção sugerida:** exigir que o agente assine uma mensagem com a chave (nonce + order_id) e verificar com Ed25519 (`solders` ou `nacl`) antes de emitir.

---

### [MÉDIA-05] Preço SOL fixo no código e uso de relógio fixo

**Local:** `payment_service/work_receipts.py`, linhas 130-132: `min_lamports = price / Decimal("160.0")` e exceção `price <= 0.01 and received >= 10000`.

**Impacto:** o valor mínimo em SOL usa um preço hardcoded de US$ 160. Se o SOL variar, o cliente pode pagar bem menos do que o equivalente em USD (ou ser cobrado a mais). A exceção por `price <= 0.01` aceita valores muito pequenos de forma independente do preço real.

**Correção sugerida:** buscar a cotação em fonte confiável com limite de desvio, ou aceitar apenas USDC para pagamentos de trabalho.

---

### [BAIXA-01] Comparação de segredo não constante no tempo

**Local:** `x402_native_card_protocol.py`, linha 552: `if h == row_dict["client_key_hash"]`. Também em `get_card` (linha 552).

**Correção:** usar `hmac.compare_digest(h, row_dict["client_key_hash"])`. O módulo `hmac` já é importado no arquivo.

---

### [BAIXA-02] Quotes em memória sem persistência

**Local:** `api/routes_x402_native_cards.py`, linha 63 (`_ACTIVE_QUOTES`). A docstring fala em TTL, mas não há limpeza por expiração. Um reinício do servidor invalida todas as quotes pendentes, e o dicionário cresce sem limite.

**Correção:** persistir as quotes no banco com `expires_at` ou usar cache com TTL.

---

### [BAIXA-03] Chave privada reutilizada entre papéis

**Local:** `solana_8004/register_8004_conway.ts`, linhas 227-229. A mesma chave do registro é usada como "carteira operacional" (`Keypair.fromSecretKey(signer.secretKey)`).

**Impacto:** o comprometimento de uma função compromete a outra. Além disso, a chave é passada como JSON em variável de ambiente, o que pode vazar em logs ou histórico do shell.

**Correção:** usar chaves separadas por função e um cofre de segredos.

---

## 3. Aderência à documentação oficial da Solana

| Tema | Recomendação oficial | Código | Situação |
|---|---|---|---|
| `getTransaction`: encoding | `jsonParsed` | `jsonParsed` (`x402_native_card_protocol.py`, l. 359) | Conforme |
| `getTransaction`: commitment | `finalized` para liquidação | `finalized` (l. 360) | Conforme |
| `maxSupportedTransactionVersion` | `1` com transações v1 | `0` (l. 361) | Não conforme (MÉDIA-01) |
| Contas de tabelas de lookup | `accountKeys` do `jsonParsed` já inclui as contas resolvidas | Usa `accountKeys` | Conforme |
| Prioridade de fees | Preço por CU via ComputeBudget (v0) ou valor total no formato v1 | Não revisado nesta auditoria | Pendente |
| Memo em pagamentos | Não especificado na documentação oficial | Memo opcional (ALTA-01) | Decisão própria, falha de segurança |

---

## 4. Limitações desta auditoria

Os domínios `solana.com` e `github.com` foram bloqueados pela política de rede do ambiente para acesso direto. A consulta à documentação oficial foi feita apenas por pesquisa indexada, o que não permite ler integralmente as SIMDs (incluindo SIMD-0385 e SIMD-0096, citadas no `AGENTS.md`). As referências à documentação acima devem ser conferidas diretamente nas páginas oficiais.

Não encontrei programas on-chain em Rust/Anchor no repositório, então a auditoria cobre a camada off-chain (backend Python e scripts TypeScript). Não executei testes nem simulei transações. A configuração real de produção (variáveis de ambiente, proxy, chaves) não estava disponível para verificação. Os scripts TypeScript foram analisados por busca de padrões, não por leitura linha a linha.

---

## 5. Próximos passos recomendados

Prioridade imediata: corrigir ALTA-01 e CRÍTICA-01 antes de qualquer tráfego real. Depois, ALTA-02 e MÉDIA-01. As demais podem seguir no backlog. Recomendo também uma nova revisão após as correções e, para o programa on-chain (se existir em outro repositório), uma auditoria específica com revisão de contas, signers e PDAs.
