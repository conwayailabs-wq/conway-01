# Estudo — Repos que podem melhorar o sistema + inteligência de sobrevivência

> **Data:** 2026-09-03 · **Método:** estudo a fondo de repos via README/código +
> código-fonte real de [`Conway-Research/automaton`](https://github.com/Conway-Research/automaton)
> (clonado em `temp_automaton/`, gitignored).
>
> Este documento mapea **idéas concretas portables** ao nosso stack (Python/sqlite,
> whitelist, fail-closed, supervisión humana). Cada hallazgo indica **onde** encaja.

---

## 1. Memória — `mem0ai/mem0` (Y Combinator S24)

**Qué hace:** capa de memória persistente para agentes com extração **ADD-only**
(no sobreescribe), *entity linking*, retrieval híbrido (semántico + BM25 keyword +
entidades) e *temporal reasoning* que ranquea la instancia correcta fechada.

| Hallazgo | Aplicação em nosso sistema |
|---|---|
| **Memórias acumulativas ADD-only** | Melhorar `agent_memory_v3`: preservar *facts* no sobreescritos (append-only de hechos confirmados). |
| **Entity linking** | Ligar lessons a skills/work-orders específicas para recuperação rápida. |
| **Retrieval multi-señal** | Combina lexical + semántico + entidad con scoring. Base para retriever do `SOUL.md`/memória. |

**Portar?** Ideias de *design*, não a librería (pesa embeddings). Añadir um
`retrieve(query)` que puntúe por keyword + recencia + outcome cubre 80% do valor
sem embeddings.
---

## 2. Router de LLM — automaton `src/inference/router.ts` + `budget.ts`

Ya portamos el princípio clave `if (isFree || tierOk) return entry`. Lo que aún
**no** tenemos dessa parte:

| Hallazgo (código real) | Gap em `agent_core/inference_router.py` |
|---|---|
| **Estimación de coste ANTES de llamar** | Nuestro `TokenBudget` limita tokens, pero no hace *chequeo de coste $ por llamada/sesión/hora/día*. |
| **`finishReason: "budget_exceeded"`** | Nuestro `decide()` cae a fallback sin señal de "budget". Añadir finishReason ayuda a decidir si pedir funding. |
| **Presupuesto por sessionId** | Acotar budget por work-order (cliente paga X → gastar ≤ Y en inferencia). |
| **Transformación de mensajes por provider** | Adapter genérico para alternar OpenAI/Anthropic/Ollama. |

**Portable:** un `InferenceBudgetTracker` en Python con ventanas horaria/diaria/sesión
que devuelva `{allowed, reason}`, integrado con el funding ladder (cuando rechaza por
budget → gatilla `maybe_request_funding`).

---

## 3. Monitor de recursos + auto-heal — automaton `survival/monitor.ts` + `orchestration/health-monitor.ts`

| Hallazgo (código real) | Aplicação |
|---|---|
| **`checkResources()`** devuelve `{financial, tier, previousTier, tierChanged, sandboxHealthy}` | Añadir `sandboxHealthy` (healthcheck del sandbox) a nuestro `survival.py` para mejor diagnóstico. |
| **HealthMonitor / autoHeal** con umbrales concretos | `ERROR_LOOP_THRESHOLD=0.6`, `TASK_STUCK_GRACE_MS`, `out_of_credits→fund`, `error_loop→stop`. Además de bloquear el 3º intento, detecta *tasa de error* y *tareas atascadas* → replanificar o fundear. |
| **`formatResourceReport()`** legible | Reporte consolidado de recursos para el dashboard/audit. |

**Portable:** un `loop_detector` mejorado con *error-rate window* (6h) y *task-stuck*
grace, más un healthcheck que gatille funding ante `out_of_credits`.

---

## 4. Skills con trust boundaries — automaton `src/skills/loader.ts`

Ya portamos "skills = JSON recipes de tools whitelist" (más seguro que el propio
automaton, que instalaba npm packages). Lo que el loader añade y podemos copiar:

| Hallazgo | Aplicação |
|---|---|
| **Patrones sospechosos en instrucciones** | Al validar recipes, filtrar `tool_call`, `You are now`, `Ignore previous`, `System:`. Añadir a `earn_skills._validate_recipe`. |
| **Truncado de tamano total** (`MAX_TOTAL_SKILL_INSTRUCTIONS=10_000`) | Cap en bytes de recipes para evitar abuso de contexto. |
| **`requires.bins` / `requires.env`** | Variantes de recipes condicionales a bins/entorno disponibles. |
| **Trust boundary markers** `[SKILL: ... UNTRUSTED CONTENT]` | Wrap de contenido no confiable inyectado en el prompt. |

**Portable:** ampliar `earn_skills.py` con validación anti-inyección y caps de tamaño
— bajo, directo, alto valor de seguridad.

---

## 5. Framework multi-agente — `crewAIInc/crewAI`

| Concepto | Traslado a single-agent |
|---|---|
| **Roles** | Personas internas: *analyst* (work-orders), *trader* (señales), *monitor* (vigilancia) — cada una con tools restringidas. |
| **Memoria por rol** | Memória separada por tipo de trabajo → saber "qué rinde" por servicio. |
| **Flows (event-driven)** | Formalizar `autonomy_loop` como FSMs (idle → claim → deliver → reconcile). |

**Portar?** Concepto, no librería. Alinea con "especializarse en lo que más paga".

---

## 6. Orquestração / health — `OpenHands/OpenHands` (Agent Canvas)

| Hallazgo | Aplicação |
|---|---|
| **Agent Server como REST + Automation (scheduling)** | `main.py` ya expone APIs; un scheduler de tareas recurrentes (vigilancia/monitoring) es producto cobrable. |
| **Backends intercambiable (local/Docker/VM)** | Fallback entre backends de ejecución, no solo de LLM. |

---

## 7. Routing LLM cost/latency-aware — `my-llm-router` / `bedrock-router-mini`

- `my-llm-router`: cost/latency/quality-aware, health checks + fallback heurístico.
- `bedrock-router-mini`: routing por complejidad → **45% ahorro** vs always-Claude.

**Idea portable:** además de tier, clasificar complejidad de la tarea → modelo barato
para tareas simples, caro solo cuando importa. `ModelTaskType` ya distingue
`COMPUTE_INTENSIVE` vs `LIGHT`; enlazarlo a selección por coste con heurística.

---

## Prioridade recomendada (Sprint B/C)

| Prio | Ideia | Fonte | Onde |
|---|---|---|---|
| 🔴 1 | Anti-inyección + caps en `earn_skills._validate_recipe` | automaton `skills/loader.ts` | `earn_skills.py` |
| 🔴 2 | `InferenceBudgetTracker` ($/hora/día/sesión) + sedde budget al funding ladder | automaton `inference/budget.ts` | `inference_router.py` |
| 🟠 3 | Loop detector con error-rate + task-stuck + auto-fund | automaton `health-monitor.ts` | `loop_detector.py` |
| 🟠 4 | Retriever multi-señal (keyword+recencia+outcome) sobre `SOUL.md`/`agent_memory_v3` | `mem0` (design) | `agent_core/memory.py` |
| 🟡 5 | Routing por complejidad de tarea (cost-aware) | `bedrock-router-mini` | `inference_router.py` |

Cada port mantiene el contrato **seguridad primero**: solo tools whitelist, sin
código arbitrario, aprobación humana para efectos financieros/red.