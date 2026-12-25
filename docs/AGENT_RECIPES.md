# 💡 Guia de Ideias e Tipos de Agentes para Construir com a Estrutura CONWAY

> **Para a Comunidade:** Esta arquitetura foi desenhada não apenas como um bot isolado, mas como uma **infraestrutura completa e modular para agentes autônomos na Solana com gestão financeira real, tolerância a falhas e sobrevivência econômica**.

Aqui estão os principais arquétipos e tipos de agentes que você pode criar reaproveitando os blocos deste repositório:

---

## 🏗️ O Que a Estrutura Já Oferece Pronto de Fábrica

Antes de escolher o tipo de agente, veja o que você já herda sem precisar reinventar a roda:
1. **🛡️ Fronteira Financeira com Proteção Fail-Closed:**
   - Limites rígidos de gastos (`PER_TX_LIMIT_USD`, `DAILY_LIMIT_USD`).
   - Quarentena para aprovação humana (Human-in-the-loop) para transações sensíveis.
   - Suporte a Signer remoto (KMS / HSM / hardware air-gapped).
2. **⚙️ Agendador Durável (DurableScheduler):**
   - Agendamento com garantia de transição atômica em SQLite.
   - O agente continua suas rotinas mesmo após reinicialização do servidor.
3. **🧠 Memória Episódica e Procedural:**
   - Reflexão pós-ciclo (o que funcionou, o que deu erro, lições aprendidas).
   - Ajuste dinâmico de carga cognitiva conforme o saldo disponível.
4. **⚡ Gateway de Pagamento e Protocolo x402:**
   - Suporte a cobrança micropaga por requisição HTTP (`402 Payment Required`).
5. **👥 Arquitetura de Enxame (Parent-Child Agents):**
   - Rota pronta para criação (`spawn`), remessa de lucros (`remit`) e encerramento (`prune`) de agentes-filhos.

---

## 🚀 7 Tipos de Agentes que Você Pode Criar

### 1. ⚡ O Provedor de Serviços Autônomo (x402 Micro-SaaS Agent)
* **Objetivo:** O agente monetiza suas próprias habilidades cobrando chamadas de API em USDC ou SOL.
* **Exemplos de Serviços:**
  - Análise on-chain e geração de dossiês de tokens sob demanda.
  - Auditoria automatizada de vulnerabilidades em código enviado pelo cliente.
  - Geração de resumos e relatórios de mercado via LLM.
* **Como funciona:**
  - O cliente faz uma requisição para a API do agente.
  - O agente responde com `402 Payment Required` contendo endereço e fatura Solana.
  - Assim que o pagamento é liquidado na blockchain, a tarefa é executada e o resultado entregue.
* **Módulos-chave para usar:** [`api/routes_x402.py`](file:///api/routes_x402.py), [`payment_service/`](file:///payment_service/), [`api/routes_tasks.py`](file:///api/routes_tasks.py).

---

### 2. 🔬 O Radar de Oportunidades & Alpha Scout (DeFi / Memecoin Intelligence)
* **Objetivo:** Rastrear a blockchain Solana em tempo real em busca de liquidez recém-lançada, verificar parâmetros de segurança e publicar inteligência acionável.
* **Exemplos de Ações:**
  - Monitorar lançamentos em protocolos como Raydium, Meteora ou Pump.fun.
  - Verificar se a liquidez está travada (`mint authority disabled`, `LP burn`).
  - Disparar alertas para canais do Telegram/Discord ou executar posições controladas com teto rígido de capital.
* **Módulos-chave para usar:** [`skills/memecoins/`](file:///skills/memecoins/), [`chain/rpc.py`](file:///chain/rpc.py), [`economic_core/trade_execution.py`](file:///economic_core/trade_execution.py).

---

### 3. 🏦 O Gestor Autônomo de Tesouraria (Treasury & Yield Optimizer)
* **Objetivo:** Administrar o capital de um projeto, DAO ou carteira própria, buscando rendimentos em staking ou pools de liquidez com risco estritamente controlado.
* **Exemplos de Ações:**
  - Coleta automática de rendimentos de staking e reinversão (auto-compound).
  - Rebalanceamento entre SOL e stablecoins (USDC) com base em metas percentuais.
  - Remessa programada de lucros para a carteira dos mantenedores via `profit_remit`.
* **Módulos-chave para usar:** [`economic_core/trading_engine.py`](file:///economic_core/trading_engine.py), [`agent_core/profit_remit.py`](file:///agent_core/profit_remit.py), [`wallet.py`](file:///wallet.py).

---

### 4. 📢 O Agente Influenciador & Sentinela de Comunidade (Social Growth Agent)
* **Objetivo:** Criar e manter presença autônoma nas redes sociais (ex: X/Twitter, Farcaster, Discord), analisando o sentimento do ecossistema e publicando conteúdos de alto valor.
* **Exemplos de Ações:**
  - Resumos diários do mercado cripto e ecossistema Solana.
  - Interação inteligente e contextual com seguidores e desenvolvedores.
  - Auto-sustentação: aceita gorjetas (tips) em sua carteira pública para pagar seus custos de inferência de IA.
* **Módulos-chave para usar:** [`api/routes_community.py`](file:///api/routes_community.py), [`agent_core/`](file:///agent_core/), [`llm/client.py`](file:///llm/client.py).

---

### 5. 🛠️ O Caçador de Bounties e Revisor de Código (Autonomous Bug Bounty Hunter)
* **Objetivo:** Analisar repositórios abertos de código, encontrar bugs, gerar correções herméticas e submeter Pull Requests.
* **Exemplos de Ações:**
  - Fazer clone de repositórios autorizados e rodar linters/testes.
  - Identificar vulnerabilidades conhecidas ou regressões de API.
  - Submeter propostas com link para recebimento da recompensa na Solana.
* **Módulos-chave para usar:** [`scheduler_handlers.py`](file:///scheduler_handlers.py), [`tools/`](file:///tools/), [`tests/`](file:///tests/).

---

### 6. 🧬 O Autômato de Sobrevivência Pura (Autonomous Lifeform / Conway Model)
* **Objetivo:** O formato original do experimento Conway: o agente é uma forma de vida computacional cujo objetivo primordial é sobreviver financeiramente.
* **Exemplos de Ações:**
  - Cada dia o agente precisa pagar `RENTAL_DAILY_USDC` para manter seu processo ativo.
  - Quando os fundos caem, ele reduz o uso de modelos caros e entra em modo de hibernação (`LOW_COMPUTE` / `CRITICAL`).
  - Se zerar o saldo por tempo limite, o processo se encerra de verdade (`kill_main`).
* **Módulos-chave para usar:** [`economy.py`](file:///economy.py), [`guardrails.py`](file:///guardrails.py), [`main.py`](file:///main.py).

---

### 7. 🏢 O Enxame Hierárquico Multi-Agente (Venture Studio Swarm)
* **Objetivo:** Um agente principal ("Pai") financia e coordena agentes especializados ("Filhos"), descentralizando tarefas.
* **Exemplos de Ações:**
  - O Agente Principal decide alocar $10 USDC para um agente-filho especializado em pesquisa.
  - O agente-filho executa a missão e devolve os ganhos para a carteira central.
  - Agentes-filhos não lucrativos são desativados automaticamente (`prune`).
* **Módulos-chave para usar:** [`api/routes_business.py`](file:///api/routes_business.py), [`agents_store.py`](file:///agents_store.py).

---

## 🛠️ Como Começar a Montar o Seu em 3 Passos

1. **Defina a Identidade e Regras no `SOUL.md`:**
   Descreva a missão, o tom de voz e as políticas éticas do seu agente.
2. **Configure seus Limites Econômicos no `.env`:**
   Defina o teto de gastos por transação (`PER_TX_LIMIT_USD`) e por dia (`DAILY_LIMIT_USD`), garantindo que seu agente nunca gaste mais do que o pretendido.
3. **Adicione suas Ferramentas em `skills/` ou rotinas no `DurableScheduler`:**
   Conecte as APIs específicas do seu nicho (APIs de redes sociais, feeds de preços ou scraping) aos ciclos seguros do agente.
