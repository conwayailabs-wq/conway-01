# Próximo comando: organizar os fluxos do Conway-01

> Continuação de `docs/PROMPT_AUDITORIA_AGENTE.md`. Leia também `docs/ESTRATEGIA_COFRE_CARTORIO.md` e o `AUDITORIA_SOLANA.md` na raiz.

## 1. Papel do agente

O agente é um **operador e trabalhador**. Ele atende pedidos, cobra por eles, acumula lucro e prepara a remessa desse lucro ao cofre do cartório. Ele não é dono do cartório.

Pode:
- Operar os serviços pagos (trabalho x402, cartório como cliente, cartão, quando liberado).
- Usar a própria carteira, com teto de gasto.
- Preparar remessas de lucro (`agent_core/profit_remit.py`, modo somente staging).
- Monitorar saldos, taxas e reconciliação.

Não pode:
- Ler ou usar a chave de assinatura do cartório (`CARTORIO_SIGNING_SEED_B64`).
- Ler ou usar a chave do cofre de cartões (`CONWAY_CARD_VAULT_KEY`).
- Mover fundos da carteira do criador (cofre do cartório).
- Aprovar a própria remessa.
- Alterar código, configuração, preços ou rotas do cartório.

Essas restrições valem em tempo de execução e também como regra de código, verificada por teste (seção 4).

## 2. Modelo de três carteiras

| Carteira | Papel | Quem assina | Variável / local |
|---|---|---|---|
| Agente (operacional) | Recebe pagamentos do trabalho, paga taxas e rent, envia remessas | Agente, com teto de gasto | Chave do agente (já existe) |
| Criador (cofre do cartório) | Recebe receita do cartório e remessas de lucro. Fria, de preferência multisig | Você, com aprovação | `CREATOR_PAYOUT_WALLET` |
| Assinatura do cartório | Assina certificados. Sem fundos, exceto o mínimo para ancoragem | Serviço de assinatura, sem o agente | `CARTORIO_SIGNING_SEED_B64` |

Regra: os três endereços são distintos. O sistema não sobe se dois forem iguais, ou se a assinatura do cartório coincidir com a carteira do criador ou do agente.

## 3. Fluxos a organizar

**F1. Entrada de receita.** Cliente paga via x402 → recibo verificado (`verify_receipt`, memo obrigatório) → pedido criado → entrega → receita registrada no ledger. Já implementado nas partes críticas; falta documentar o caminho completo e o ledger de cada etapa.

**F2. Lucro do agente para o cofre.** Lucro acumulado passa do limite → agente prepara `OWNER_PROFIT_WITHDRAWAL` para `CREATOR_PAYOUT_WALLET` → você é avisado → você aprova → transação é enviada pela carteira do agente. A execução automática (`PROFIT_REMIT_AUTONOMOUS`) continua **desligada**.

**F3. Cofre do cartório.** Seguir `docs/ESTRATEGIA_COFRE_CARTORIO.md`. Etapa 1 (remover fallback de texto claro) depende da decisão CRÍTICA-01.

**F4. Cartório.** Pagamento obrigatório nas rotas pagas (feito). Assinatura Ed25519 (feito). Ancoragem on-chain (pendente). Só você altera.

**F5. Cartão e passaporte.** Pendentes de decisão de produto (emissão). Não avançar sem aprovação.

## 4. Tarefas em ordem

1. **Verificar a separação de carteiras.** Implementar checagem na inicialização que compara os três endereços e falha se houver igualdade. Teste correspondente.
2. **Teste de arquitetura.** Falha se qualquer módulo de `agent_core/` importar `routes_cartorio`, `card_vault`, `x402_native_card_protocol` ou ler as variáveis de assinatura e do cofre.
3. **Mapear F1 e F2 no código.** Para cada etapa, arquivo e linha, e o que o ledger registra. Não alterar comportamento.
4. **Verificar `CREATOR_PAYOUT_WALLET`.** Confirmar que o valor configurado é o endereço do cofre do cartório, e não a chave de assinatura. Não editar o `.env` diretamente: reportar o valor encontrado e aguardar confirmação.
5. **Testes.** Rodar os focados e a suíte completa, comparando com a linha de base `fe79b43`. Registrar o que falhava antes e o que falha agora.

## 5. Paradas obrigatórias (não decidir sozinho)

- **CRÍTICA-01 (PAN e CVV em texto claro):** escolher entre falhar fechado, trocar a geração do PAN ou congelar a rota. Opções em `AUDITORIA_SOLANA.md`.
- **Fallback de US$ 13,00 em `api/routes_x402.py`:** linha 1708 redefine `load_amount = 10.00` sem aviso ao cliente. Confirmar se é preço-piso intencional ou código morto.
- **Valor de `CREATOR_PAYOUT_WALLET`:** só depois de você confirmar.
- **Ativar `PROFIT_REMIT_AUTONOMOUS`:** nunca sem aprovação explícita.

## 6. Correções ao relatório anterior

O relatório colado pelo outro agente tem três erros, que devem ser corrigidos no `AUDITORIA_SOLANA.md`:

- O arquivo `AUDITORIA_SOLANA.md` **existe** na raiz. Não é preciso criá-lo.
- Os testes **não foram executados**. A seção "Próximos passos" deve dizer isso, e não tratar a confirmação como feita.
- As linhas citadas do fallback de US$ 13,00 estão corretas (1629 e 1708), mas a afirmação de que o valor é "redefinido sem aviso" precisa de teste para ser confirmada.

## 7. Entrega

- Branch `audit/hardening-solana`, com commits separados por tarefa.
- Relatório com: o que mudou (arquivo e linha), o que ficou parado nas paradas obrigatórias, a saída dos testes e as fontes consultadas.
- Nenhum push sem revisão humana.
