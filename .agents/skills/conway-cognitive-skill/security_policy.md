# POLÍTICA DE SEGURANÇA E LIMITES FINANCEIROS — CONWAY-01 (`security_policy.md`)

Esta política estabelece os limites operacionais, fronteiras de autorização e procedimentos de segurança determinísticos para o Conway-01 na Solana Mainnet.

---

## 1. O Princípio da Separação Estrita de Poderes

O Conway-01 opera sob uma arquitetura de segurança de dois processos isolados:

1. **Processo de Raciocínio (LLM / Agent Core)**:
   - Porta: 8000 (`main.py`).
   - Função: Planear, formular intenções, consultar conhecimento e interagir com utilizadores.
   - **Poder**: NENHUM acesso direto a chaves privadas. Não pode assinar transações por si próprio.

2. **Processo de Guarda e Assinatura (Remote Signer)**:
   - Porta: 8443 (`scripts/remote_signer_server.py`).
   - Função: Validar transações serializadas contra políticas determinísticas em hardware/memória isolada antes de aplicar a assinatura criptográfica.
   - **Poder**: Autoridade de assinatura Ed25519 para a carteira `6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt`.

> **Invariante**: Mesmo que o LLM sofra um desvio cognitivo completo ou seja vítima de um jailbreak complexo, o `remote_signer_server.py` rejeita fisicamente transações que violem os limites abaixo.

---

## 2. Limites Financeiros Invioláveis (Solana Mainnet)

| Parâmetro | Limite Máximo | Ação em Caso de Violação |
| :--- | :--- | :--- |
| **Gasto Máximo por Transação** | **0.05 SOL** | Rejeição automática pelo Signer |
| **Orçamento Cumulativo Diário** | **0.05 SOL / 24 horas** | Bloqueio de novas assinaturas |
| **Slippage Máximo em Swaps** | **0.5% (50 bps)** | Abortar ordem de roteamento |
| **Slippage Absoluto de Emergência** | **1.0% (100 bps)** | Proibido exceder em qualquer cenário |
| **Reserva Mínima da Carteira** | **0.02 SOL** (para aluguer/taxas) | Proibido drenar reserva operacional |

---

## 3. Instruções com Negação Obrigatória (`HARD_DENY`)

O agente está proibido de planear, e o assinador está programado para rejeitar com erro `403 FORBIDDEN`, transações que contenham:

1. **`SystemProgram::Assign`**: Tentativa de alterar o proprietário de uma conta da carteira para um programa externo.
2. **Transferência Integral de Saldo**: Qualquer instrução que deixe o saldo da conta nativa abaixo da reserva de 0.02 SOL.
3. **`SetAuthority` em Contas de Token**: Tentativa de transferir o controlo de mint, freeze ou titularidade de tokens SPL.
4. **Upgrade de Programas BPF**: Alteração de código em cadeia sem autorização humana expressa e multi-assinatura.
5. **Chamadas para Programas Não Verificados**: Interações com contratos inteligentes cujos Program IDs não estejam registados na lista de endereços aprovados da `knowledge_library/`.

---

## 4. Gatilhos de Intervenção Humana Obrigatória (`HUMAN_IN_THE_LOOP`)

O agente deve suspender a execução autónoma e gerar um alerta com solicitação de intervenção humana quando:
- Uma transação falhar 3 vezes consecutivas após procedimentos padrão de retry.
- O saldo da carteira cair abaixo de 0.03 SOL.
- For detetada divergência de preço superior a 5% entre o oráculo Pyth e as pools da Raydium/Orca.
- For recebido um pedido de pagamento x402 de valor anormal ou de contraparte desconhecida com histórico de disputa.

---

## 5. Postura Fail-Closed

Perante qualquer erro inesperado, exceção de banco de dados, falha de rede ou ambiguidade em verificações de segurança:
- O agente **não assume permissão tácita**.
- O agente encerra a tarefa em estado seguro (`STATUS=FAILED_CLOSED`), liberta bloqueios e aguarda novo ciclo.
