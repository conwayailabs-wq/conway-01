---
name: [nome-da-nova-skill]
description: [Descrição concisa e objetiva do papel funcional e gatilhos de ativação desta skill]
---

# [NOME DA SKILL] — PROTOCOLO OPERACIONAL

## 1. Visão Geral e Âmbito
Descrever o propósito e fronteiras funcionais desta skill cognitiva.

## 2. Dependências Canónicas
- Tópicos de conhecimento consultados: `knowledge_library/<dominio>/<ficheiro>.md`
- Ferramentas requeridas: `[Nome das tools necessárias]`

## 3. Protocolo de Raciocínio Específico
1. **Condição de Entrada**: `[Quando esta skill deve ser chamada]`
2. **Checagem Prévia**: `[Verificações de integridade]`
3. **Execução Segura**: `[Regras de operação]`
4. **Tratamento de Exceções**: `[Fail-closed e contingências]`

## 4. Testes Mandatórios de Validação
Cada nova skill deve vir acompanhada do seu respetivo ficheiro de testes em `tests/test_[nome_da_skill].py`.
