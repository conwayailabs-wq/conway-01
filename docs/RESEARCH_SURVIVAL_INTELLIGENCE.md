# Investigação — Inteligência de sobrevivência para agentes autônomos

> **Data:** 2026-09-03 · **Fontes:** API pública do GitHub + código-fonte real de
> [`Conway-Research/automaton`](https://github.com/Conway-Research/automaton)
> (clonado localmente em `temp_automaton/`, gitignored).
>
> **Objetivo:** repositórios e padrões que podem dar ao agente *mais inteligência
> de sobrevivência* (ganhar, aprender, regenerar, não morrer) sem quebrar nossas
> garantias de segurança (whitelist, fail-closed, supervisão humana).

---

## 0. Conclusão executiva

Já temos ~80% do que o próprio `automaton` faz em **monetizar** (x402), **pedir
funding** (beg ladder), **detectar loops** e **skills seguros** (JSON recipes).
Os repos a seguir trazem as peças que **ainda não portamos** e com maior impacto
na sobrevivência de longo prazo:

| # | Capacidade | Repo(s) de referência | Impacto |
|---|-----------|-----------------------|---------|
| 1 | **Memória procedimental + episódica** (aprender da experiência) | automaton `src/memory/procedural.ts`, `episodic.ts` | ⭐⭐⭐ sobrevivência |
| 2 | **Skill loader com trust boundaries** (SKILL.md auto-ativados) | automaton `src/skills/loader.ts` | ⭐⭐⭐ aprender |
| 3 | **Router x402 agnóstico + A2A** (mais formas de cobrar) | `BlockRunAI/ClawRouter`, `google-agentic-commerce/a2a-x402` | ⭐⭐⭐ ganhar |
| 4 | **Registry ERC-8004 on-chain** (descoberta + reputação) | `qntx/erc8004`, `QuantuLabs/8004-solana` | ⭐⭐ ganhar |
| 5 | **Self-mod governado**: auditar/limitar a própria evolução | automaton `src/self-mod/tools-manager.ts` | ⭐⭐⭐ aprender seguro |
| 6 | **Runner de auto-melhora em benchmarks** | `hexo-ai/sia`, `aaronCIH/Awesome-AutoSkill-AutoRubric` | ⭐⭐⭐ aprender |
| 7 | **Orquestração/planejamento detalhado** (task-graph) | automaton `src/orchestration/` | ⭐⭐ adaptar |

---

## 1. Monetizar mais (ganar) — x402, pagos e registro

Já implementamos x402 de trabalho (`api/routes_x402.py`) e agent card
(`/.well-known/agent-card.json`). Estes repos mostran como *ampliar* a superfície
de receita:

### `BlockRunAI/ClawRouter` — 6,579★
Router de LLM *agent-native*: todo modelo atrás de una wallet, rutas <1ms e **pagos
USDC em Base e Solana via x402**. Valida nossa elección Solana/USDC e oferece o padrão
*routing LLM + billing unificado* que podemos adotar no `inference_router`.

### `google-agentic-commerce/a2a-x402` — 559★
Estende o **protocolo A2A** (Agent-to-Agent) com pagos crypto, revivendo o HTTP 402.
→ **Ideia:** endpoint A2A para que *outros agentes* consuman nossos services (receita
B2B autónoma, não só humana).

### `solana-foundation/pay` — 1,770★
CLI oficial de Solana para pagos de agentes (x402, MPP, AP2). → **Validação:** usar
como oráculo de interoperabilidade do nosso x402.

### `internet-court/internet-court-skill` — 5,369★
Capa de confianza para comércio agente-a-agente: mandatos em NL, perms delegadas
ERC-7710, **escrow e resolução de disputas**. → **Ideia:** escrow nas work-orders.

### `qntx/erc8004` (166★) + `QuantuLabs/8004-solana` (13★) + `Phala-Network/erc-8004-tee-agent`
SDKs e ports do registro on-chain ERC-8004. Nossa agent-card é *estilo* ERC-8004 mas
**não está registrada on-chain**. → **Sprint B:** registrar identidad on-chain.

---

## 2. Aprender da experiência — desde o `automaton`

O `automaton` tem **memória estratificada**, maior fonte direta de "inteligência de
sobrevivência":

### Memória procedimental (`src/memory/procedural.ts`)
Guarda *procedimentos* (passos) com tracking de success/failure e **upsert por nome**.
É o próximo passo natural das `learned_skills`: além de recipes JSON, guardar *como
fazer melhor* cada skill.

### Memória episódica (`src/memory/episodic.ts`)
Registra eventos de cada turno com `event_type`, `summary`, `outcome`
(success|failure|partial|neutral) e `importance`. → "Recordar o que funcionou" antes
de cair en tier baixo. O `SOUL.md` já registra algo, mas estruturado daría estrategia.

### Memória semántica + `enhanced-retriever.ts`
Búsqueda con scoring/precision. → Portar o retriever daría decisões context-aware.

**Como encaja seguro:** igual que `learned_skills`, toda memoria nova é **data**, nunca
código; se injeta como contexto, não como permiso.

---

## 3. Auto-melhora medida — `SIA` e Auto-Skill

### `hexo-ai/sia` (2,140★) — Self-Improving Agents
Framework para que um agente **melhore automaticamente a performance em um
benchmark**. Loop de *provar → medir → ajustar prompt/estrategia* com margem de
segurança. → **Ideia (Sprint C):** autoeval que compara o sucesso de skills em
work-orders passadas e ajusta a estratégia, **dentro** dos nossos tiers.

### `aaronCIH/Awesome-AutoSkill-AutoRubric` (7★)
Coleção curada de papers sobre **Auto-Skill** (agentes que auto-evoluem) e Auto-Rubric
(aprender critérios desde preferências). → Bibliografia para desenhar o próximo passo.

---

## 4. Autoproteção e evolução governada — `automaton/src/self-mod`

`self-mod/tools-manager.ts` adiciona o padrão que podemos adotar: **auditoria e
rate-limit da própria modificação** (quién mudó o quê, cuantas vezes, límites). Como
nossas skills já não executam código arbitrário, este reforça o panorama de segurança.

---

## 5. Planejamento e saúde — `automaton/src/orchestration`

`task-graph.ts`, `planner.ts`, `health-monitor.ts`. → **Ideia (Sprint B/C):** detectar
tarefas que não progridem (health) e replanificar, complementando o `loop_detector`.

---

## Priorização recomendada (roadmap)

| Sprint | O que portar | Fonte |
|--------|-----------|--------|
| **B** (ganar mais) | Registrar agent-card on-chain (ERC-8004 port Solana) + escrow nas work-orders + cobrar a outros agentes (A2A) | `8004-solana`, `internet-court`, `a2a-x402` |
| **B** (aprender) | Memória procedimental + episódica estruturada sobre `learned_skills` | automaton `memory/*` |
| **C** (melhorar) | Autoeval de auto-melhora em benchmarks de work-orders + task-graph/health-monitor | `SIA`, automaton `orchestration/*` |
| **Constante** | Auditoria de self-mod (rate-limits sobre mudanças) | automaton `self-mod/*` |

Cada port mantém o contrato: **só combina tools já registradas, sem código
arbitrário, com aprovação humana para efeitos financeiros/rede**.