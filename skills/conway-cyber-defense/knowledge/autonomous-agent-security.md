# Autonomous Agent Security & Least-Privilege Architecture

## 1. Autonomous Agent Attack Vectors
Autonomous AI agents that interact with external data, databases, and financial systems face unique risks:
- **Autonomous Spend Runaways**: Agent loop repeatedly spending gas or compute in a retry loop.
- **Memory Poisoning**: Adversaries injecting malicious records into working or episodic memory to bias future agent decisions.
- **Privilege Escalation**: Agent convincing itself that guardrails can be bypassed because of an emergent "emergency".
- **Infinite Loop / Resource Exhaustion**: Unbounded cognitive cycles draining CPU, memory, and API quotas.

## 2. WhiteRabbitNeo-Inspired Agent Guardrails

### A. Strict Tool Allowlisting (`ALLOWED_TOOLS`)
- The cognitive loop can ONLY invoke tools explicitly declared in `ALLOWED_TOOLS`.
- Any tool call not in the dictionary is blocked before execution (`TOOL_BLOCKED`), logging a security warning.
- Tools are pure functions: they return deterministic dictionaries and cannot trigger arbitrary shell commands or network sweeps.

### B. Circuit Breaker & Survival Tiers
- **Circuit Breakers**: If an action fails 3 consecutive times, the circuit breaker opens and transitions the task to quarantined status.
- **Survival Tiers**:
  - `NORMAL`: Full cognitive reasoning, standard task execution.
  - `LOW_COMPUTE`: Throttled cycles, simplified reasoning, preservation of remaining balance.
  - `CRITICAL`: Zero speculative tasks, read-only maintenance.
  - `DEAD`: Hard stop, zero compute, fail-closed alert to human operator.

### C. Hard Step Limits (`MAX_STEPS_ABSOLUTE`)
- Every cognitive turn has an immutable hard ceiling of steps (e.g., maximum 10-15 steps per cycle).
- When the ceiling is reached, execution halts deterministically, preventing infinite loops.

