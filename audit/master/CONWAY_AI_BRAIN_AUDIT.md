# CONWAY-01 — AUDITORIA DE IA E CÉREBRO CENTRAL (OLLAMA)

**Módulos Analisados:** `llm.env`, `agent_core/llm_adapter.py`, `agent_core/core.py`, `agent_core/memory.py`, `agent_core/tools.py`, `agent_core/skills/knowledge_skills.py`, `agent_core/skills/cyber_defense_skills.py`

## 1. Configuração Atual do Cérebro Central
- **Provedor e Modelo (`llm.env:8-18`)**: `LLM_PROVIDER=ollama`, `OLLAMA_MODEL=llama3.2:1b`, `OLLAMA_BASE_URL=http://127.0.0.1:11434`.
- **Segurança de Rede (`agent_core/llm_adapter.py:426-430`)**: `OllamaAdapter` recusa qualquer URL que não seja loopback (`127.0.0.1` ou `localhost`).
- **Orçamento de Tokens e Tempo (`agent_core/llm_adapter.py:457`)**: `max_tokens` é travado entre `24` e `80` tokens (`OLLAMA_TIMEOUT_SEC=120.0`) para caber no orçamento de CPU sem estourar o step timeout.

## 2. Como o LLM Recebe Contexto e Acessa Ferramentas
- `_render_context_block()` (`agent_core/llm_adapter.py:54`) renderiza até `max_chars=3000` (priorizando `CONWAY_BRIEFING:` e memórias mais recentes de trás para frente).
- `AgentCore._build_tool_schemas()` (`agent_core/core.py:366-410`) lê `ALLOWED_TOOLS` (filtrando `tool_risk_level == "HIGH"`).
- **Gargalo Descoberto**: Em `OllamaAdapter.decide()` (`agent_core/llm_adapter.py:466`), a descrição de cada ferramenta é truncada em **80 caracteres** (`desc[:80]`) para economizar prompt-eval na CPU.
- **Consequência**: Com 20+ ferramentas e descrições de 80 caracteres, o `llama3.2:1b` tem pouca informação semântica para escolher ferramentas complexas de catálogo ou vendas sem erro.

## 3. Memória e Conhecimento
- `agent_memory_v3` possui **66.761 linhas** distribuídas em 5 camadas (`WORKING`, `EPISODIC`, `SEMANTIC`, `PROCEDURAL`, `RELATIONSHIP` em `agent_core/memory.py:32-37`).
- `consult_knowledge_library` e `consult_cyber_defense` permitem busca determinística sob demanda (RAG local sem peso extra no prompt base).

## 4. Oportunidades de Otimização (Mantendo `llama3.2:1b`)
1. **Prompt Tool Routing Dinâmico**: Em vez de enviar todas as ~20+ ferramentas em todo ciclo, filtrar/priorizar ferramentas por `task_type` (ex.: tarefas de catálogo recebem schemas de catálogo; tarefas de segurança recebem `consult_cyber_defense`).
2. **Briefing de Catálogo Estruturado**: Injetar um resumo compacto (JSON de 300 chars) dos planos ativos (`product/plans.py`) e serviços x402 quando `task_type` for comercial.
3. **Cache de Prompt Estático**: Manter o prefixo do system prompt idêntico entre ciclos para maximizar KV-cache hit no Ollama (`OLLAMA_KEEP_ALIVE=24h`).
