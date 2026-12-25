# Especificação de tarefa: auditoria, correção e validação do Conway-01 (Solana)

> Documento para um agente de IA executar a tarefa de ponta a ponta. Leia inteiro antes de alterar qualquer arquivo.

## 1. Objetivo

Auditar, corrigir e validar a camada Solana do repositório Conway-01: pagamentos x402, cartório digital, cartão, registro 8004 e adaptador de transações. A entrega é código corrigido, testes que passam e um relatório com evidências. Não é uma reescrita.

## 2. Contexto do repositório

- Raiz: `conway-autonomous-agent/`. Não é necessário criar um clone novo: o repositório git já existe.
- Remote: `origin` = `[PRIVATE_INTERNAL_REMOTE]` (repositório privado; espelho público curado em `https://github.com/conwayailabs-wq/conway-01`). Branch atual: `feature/x402-storefront-dual-payment`. Último commit: `fe79b43`.
- Estado do working tree: cerca de 190 alterações não commitadas. Parte delas foi feita pela sessão anterior (movimentação de relatórios para `docs/`, correções de pagamento, gate do cartório, assinatura Ed25519). Parte já existia antes e **não deve ser revertida nem atribuída a você**. Antes de qualquer commit, separe os dois grupos.
- Existe um `.git/index.lock` que pode estar travado. Só remova se confirmar que nenhum processo git está rodando.
- Ambiente de testes do usuário: Windows, Python 3.14, venv em `venv\` (criada com `C:\Python314\python.exe`). Dependências em `requirements.txt`. Pacotes binários (`solders`, `pydantic_core`) são específicos de plataforma: não tente reutilizar a venv em Linux.

## 3. Regras obrigatórias

1. **Consulte a documentação oficial da Solana** antes de tocar em RPC, transações, versões, memo, fees ou PDAs. Fontes: `https://solana.com/docs`, `https://solana.com/docs/rpc`, `https://solana.com/agent-registry`, `https://github.com/solana-foundation/solana-improvement-documents`. Registre a fonte de cada afirmação técnica no relatório. Se a fonte não puder ser lida, diga isso.
2. **Não exponha segredos.** Nunca imprima, copie para relatórios ou commite: `llm.env` (apesar de declarar não ter segredos, confirme antes de commitar), `sandbox.env`, `.env`, `.secrets/`, qualquer `*.key`, `*.pem`, `*keypair*.json`, bancos `*.db`. Nunca escreva uma chave real em código, teste ou documento.
3. **Não mude comportamento de produto sem aprovação.** Emissão de cartão, preços, endpoints públicos e formato de resposta são decisões do dono. Se a correção exigir uma dessas mudanças, documente a opção e pare nesse ponto.
4. **Não apague histórico.** Não use `git reset --hard`, `git checkout --` em arquivos alheios ou `git push --force`.
5. **Não faça push para `main`** nem para a branch atual sem revisão humana. Trabalhe numa branch nova, por exemplo `audit/hardening-solana`.
6. **Mudanças mínimas e reversíveis.** Uma correção por commit, com mensagem que cite o achado (ex.: `fix(x402): exigir memo no recibo (ALTA-01)`).

## 4. Achados e estado atual

Estado registrado em `AUDITORIA_SOLANA.md` (seção 5 e 6). Confirme cada linha antes de dar como resolvida.

| ID | Severidade | Local | Estado | Ação esperada |
|---|---|---|---|---|
| ALTA-01 | Alta | `payment_service/work_receipts.py` `verify_receipt` | Corrigido: memo obrigatório | Confirmar com `tests/test_work_receipts.py` (inclui 2 testes novos de regressão) |
| ALTA-02 | Alta | `api/routes_cartorio.py` `_sign_content` | Parcial: assinatura Ed25519 com `CARTORIO_SIGNING_SEED_B64`; sem chave devolve `None` | Confirmar `tests/test_cartorio_signature.py`. **Pendente:** ancoragem on-chain (transação Memo com a raiz dos certificados) |
| ALTA-02b | Alta | `api/routes_cartorio.py` rotas POST | Corrigido: gate de pagamento x402 nas 6 rotas, com anti-replay em tabela `cartorio_payments` | Confirmar `tests/test_cartorio_payment_gate.py` |
| CRÍTICA-01 | Crítica | `payment_service/x402_native_card_protocol.py` (~linhas 153-170, 416, 446-447) | **Aberto.** PAN e CVV gravados em texto claro sem vault; CVV usa salt padrão `conway-autonomous-card-salt-2026`; PAN derivado de `time_ns` | Decisão do dono sobre pausar emissão. Opções: falhar fechado sem vault; exigir `CONWAY_SECURITY_SALT`; gerar PAN com `secrets` |
| MÉDIA-01 | Média | `maxSupportedTransactionVersion` | Corrigido nos módulos de produção e em 6 scripts. Restam scripts em `scripts/archive/` (não são caminho de produção) | Documentar; não é obrigatório mexer em `archive/` |
| MÉDIA-02 | Média | `api/routes_x402.py`, `routes_x402_native_cards.py`, `routes_cartorio.py` | Corrigido com `asyncio.to_thread` | Confirmar que nenhum teste patcha o alvo de forma incompatível |
| MÉDIA-03 | Média | `api/routes_x402.py` ~linhas 826-842 (rate limit) | **Aberto.** Dicionário sem limpeza; bypass por `PYTEST_CURRENT_TEST`; usa `request.client.host` atrás de Nginx | Limpar entradas antigas; remover bypass por variável de ambiente; confirmar `forwarded_allow_ips` |
| MÉDIA-04 | Média | `api/routes_x402_native_cards.py` `CardOrderRequest` | **Aberto.** `agent_pubkey` fornecido pelo cliente sem prova de posse; padrão é a carteira do tesouro | Exigir assinatura desafio-resposta Ed25519 da chave do agente |
| MÉDIA-05 | Média | `payment_service/work_receipts.py` ~linhas 130-132 | **Aberto.** Preço SOL fixo em US$ 160 | Buscar cotação com limite de desvio, ou aceitar só USDC |
| BAIXA-01 | Baixa | comparações de hash | Corrigido com `hmac.compare_digest` | Nenhuma |
| BAIXA-02 | Baixa | `routes_x402_native_cards.py` `_ACTIVE_QUOTES` | **Aberto.** Quotes só em memória, sem limpeza | Persistir com `expires_at` |
| BAIXA-03 | Baixa | `solana_8004/register_8004_conway.ts` ~linhas 227-229 | **Aberto.** Mesma chave como registro e operacional | Chaves separadas por função |
| INFO | — | `api/routes_x402.py` `issue_card_direct` ~linhas 1704-1708 | Fallback de US$ 13,00 com variável `load_amount` não usada | Confirmar intenção com o dono; remover código morto se confirmado |

## 5. Verificação de Solana (checklist)

Use este checklist no relatório. Cada item deve ter "conforme", "não conforme" ou "não revisado", com arquivo e linha.

- `getTransaction`: encoding `jsonParsed`, commitment `finalized` na liquidação, `maxSupportedTransactionVersion: 1` (doc: valor `0` falha em v1, erro -32015).
- Contas de tabelas de lookup: com `jsonParsed`, `accountKeys` já inclui as contas resolvidas. Confirmar que nenhum caminho usa encoding `raw` sem anexar `loadedAddresses`.
- Memo: não especificado na doc oficial; a validação é decisão de engenharia. Confirmar que o memo é exigido e comparado com igualdade exata.
- Prioridade de fees: revisar uso de `ComputeBudgetProgram` (v0) e do campo de fee total no formato v1. Não revisado até agora.
- Assinaturas e chaves: nenhum código deve carregar chave privada de arquivo versionado. Conferir `solana_8004/*.ts` e `airdrop-tool/airdrop.ts`.
- Registro 8004: o script usa `createCollection` e `registerAgent` do pacote `8004-solana`. Confirmar a versão do pacote contra o `package.json` e a versão publicada.
- Simulação antes de broadcast em qualquer caminho de mainnet. Gate duplo: `MAINNET_AUTOMATON_MODE` e `ALLOW_ONCHAIN_BROADCAST`.

## 6. Validação obrigatória

Execute nesta ordem e registre a saída.

1. **Compilação** de todos os `.py` alterados: `python -m py_compile <arquivo>` para cada um.
2. **Testes focados** (no Windows, com a venv do projeto):

   ```
   venv\Scripts\python.exe -m pytest tests/test_work_receipts.py tests/test_cartorio_payment_gate.py tests/test_cartorio_signature.py -q -p no:hypothesis
   ```

3. **Suíte completa**:

   ```
   venv\Scripts\python.exe -m pytest tests -q -p no:hypothesis
   ```

   Compare com a linha de base: rode a suíte também no commit `fe79b43` (em um `git worktree` separado, fora do diretório principal) e liste apenas os testes que mudam de estado. Não aceite "passou" sem comparar.
4. **Varredura de segredos** no diff: procure padrões de chave privada, `CARTORIO_SIGNING_SEED`, `PRIVATE_KEY`, `secret_key` com valores literais. Nenhum deve aparecer em código novo.
5. **Revisão do diff**: `git diff --stat` e `git diff` por arquivo. Nenhuma alteração fora da lista da seção 4 sem justificativa escrita.

Os testes podem falhar por motivos que não são seus (ambiente, rede, RPC real). Classifique cada falha como: (a) causada pela mudança, (b) já falhava na linha de base, (c) falha de ambiente. Só (a) é bloqueante.

## 7. Critérios de aceite

- Todos os testes de regressão novos passam.
- Nenhum teste que passava na linha de base passa a falhar.
- Nenhum segredo no diff.
- Cada correção tem commit próprio e cita o ID do achado.
- O relatório `AUDITORIA_SOLANA.md` reflete o estado real, com os itens abertos marcados como abertos.
- Itens que exigem decisão (CRÍTICA-01, fallback de US$ 13,00, preço SOL, emissão de cartão) estão listados como perguntas ao dono, não resolvidos por suposição.

## 8. Entrega

1. Branch `audit/hardening-solana` com commits separados.
2. `AUDITORIA_SOLANA.md` atualizado.
3. Um resumo com: o que foi corrigido (ID, arquivo, linha), o que ficou aberto e por quê, a saída dos comandos da seção 6 e a lista de fontes oficiais consultadas.
4. Nenhum push sem revisão humana.

## 9. Fora de escopo

- Reescrever a arquitetura ou migrar para Anchor, `@solana/kit` ou PostgreSQL.
- Criar novos produtos ou endpoints.
- Alterar preços, políticas de pagamento ou emissão de cartão sem aprovação.
- Mudar arquivos em `scripts/archive/`, exceto para registrar que existem.
