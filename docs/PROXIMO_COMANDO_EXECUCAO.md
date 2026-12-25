# Próximo comando: execução dos itens desbloqueados

> Continuação de `docs/PROXIMO_COMANDO_FLUXOS.md`. Branch: `audit/hardening-solana`. Baseline: `fe79b43`.
> Leia antes: `AUDITORIA_SOLANA.md` (seções 5 a 7) e `docs/PROMPT_AUDITORIA_AGENTE.md` (regras).

## 0. Regras que continuam valendo

- Não alterar `payment_service/x402_native_card_protocol.py`, `api/routes_x402.py` (trecho do fallback de US$ 13,00) nem `.env`. Esses três pontos aguardam decisão do dono.
- Não fazer push. Commits pequenos, um por item, citando o ID do achado.
- Não remover nem reverter alterações que já existiam no working tree antes da auditoria.
- Se o git não responder no ambiente (erro de socket), registre isso e siga; os comandos git podem ser rodados depois na máquina do dono.

## 1. Itens desbloqueados, em ordem

### T1. Suíte completa contra a linha de base

Rode a suíte inteira em duas etapas, para não estourar o tempo:

```
venv\Scripts\python.exe -m pytest tests -q -p no:hypothesis --co -q
venv\Scripts\python.exe -m pytest tests -q -p no:hypothesis -x --maxfail=50 > resultado_atual.txt
```

Rode também a linha de base num `git worktree` separado, no commit `fe79b43`, fora do diretório principal. Compare os dois resultados e liste **apenas** os testes que mudam de estado (passou→falhou e falhou→passou). Não resuma como "passou" sem essa comparação. Classifique cada falha nova como causada pela mudança, de ambiente ou já existente na linha de base.

Entrega: arquivo `docs/RESULTADO_SUITE.md` com a lista de diferenças.

### T2. Rate limit (MÉDIA-03)

Arquivo: `api/routes_x402.py`, trecho de `_is_rate_limited` (~linhas 826-837).

- Limpar entradas com mais de 60 segundos a cada chamada, para o dicionário não crescer sem limite.
- Trocar o bypass por `PYTEST_CURRENT_TEST` por uma variável explícita, `CONWAY_RATE_LIMIT_DISABLED`, e fazer o `conftest.py` definir essa variável. Assim, um ambiente de produção que por acaso tenha `PYTEST_CURRENT_TEST` deixa de contornar o limite.
- Documentar em `docs/` a configuração de `forwarded_allow_ips` do Uvicorn atrás do Nginx. Não alterar a configuração do servidor sem confirmação.

Testes: um teste que estoura o limite e recebe 429; um teste que confirma a limpeza; um teste que confirma que a variável antiga não desliga mais o limite.

### T3. Quotes em memória (BAIXA-02)

Arquivo: `api/routes_x402_native_cards.py`, `_ACTIVE_QUOTES`.

- Adicionar limpeza de quotes expiradas (usar o `expires_at` já presente na quote).
- Não mudar o formato de resposta nem o esquema do banco. A persistência em banco fica para uma etapa posterior, documentada.

Testes: quote expirada é removida; quote válida continua disponível.

### T4. Rascunhos de issues

Crie `docs/issues/` com um arquivo por achado ainda aberto, no formato: título, severidade, arquivo e linha, descrição, correção proposta, critério de aceite. Itens: MÉDIA-04, MÉDIA-05, BAIXA-03, ALTA-02 (ancoragem on-chain). Para cada um, marque se a correção depende de decisão do dono, e qual.

Não implementar MÉDIA-04 nem MÉDIA-05 aqui: ambos mudam contrato de API ou produto.

### T5. Scripts de arquivo

Em `scripts/archive/`, há scripts com `maxSupportedTransactionVersion: 0`. Não alterar o código. Criar `scripts/archive/LEIA-ME.md` listando os arquivos afetados e o motivo de não serem corrigidos (não são caminho de produção).

### T6. Atualizar o relatório

Em `AUDITORIA_SOLANA.md`, adicionar seção 8 com: resultado de T1, T2, T3, os rascunhos de T4 e o estado de cada achado. Manter a seção 7 como está.

## 2. Paradas obrigatórias

Não avançar nestes pontos sem resposta do dono:

1. **CRÍTICA-01:** falhar fechado (A), trocar a geração do PAN (B) ou congelar a rota (C).
2. **Fallback de US$ 13,00:** preço-piso intencional ou código morto.
3. **`CREATOR_PAYOUT_WALLET`:** endereço Solana do cofre.
4. **MÉDIA-05:** aceitar só USDC para o trabalho, ou manter SOL com cotação e limite de desvio.
5. **MÉDIA-04:** exigir prova de posse da chave do agente. Isso muda o contrato da API, então precisa de aprovação.

## 3. Critérios de aceite

- T1 entregue com a lista de diferenças, sem nenhum teste novo falhando sem explicação.
- T2 e T3 com testes passando e commit próprio.
- T4 com rascunhos completos para os quatro itens.
- T5 e T6 concluídos.
- Nenhum segredo no diff. Verificar com busca por padrões de chave privada antes de cada commit.

## 4. Entrega

Resumo com: commits (hash e mensagem), resultado de cada teste rodado (comando e saída), itens que pararam nas paradas obrigatórias e fontes consultadas.
