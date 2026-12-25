---
name: conway-cyber-defense
description: "Permanent autonomous cybersecurity defense capability for Conway-01. Synthesizes WhiteRabbitNeo security intelligence, OWASP API Top 10, Solana transaction validation, x402 payment integrity, prompt injection heuristics, and fail-closed threat modeling into actionable defensive rules."
version: "1.0.0"
author: "Conway Security Engineering (inspired by WhiteRabbitNeo knowledge)"
license: "MIT"
scope: "Defensive Security, Threat Modeling, Static Code Auditing, Incident Triage, Fail-Closed Verification"
---

# CONWAY-01 — AUTONOMOUS CYBER DEFENSE SKILL

## 1. Overview & Defensive Mandate
The `conway-cyber-defense` skill equips **Conway-01** (Solana Sovereign Autonomous AI Agent) with an independent, systematic cybersecurity auditing and threat-mitigation posture.

Drawing upon verified methodologies, threat taxonomy, and security reasoning frameworks distilled from the **WhiteRabbitNeo** cybersecurity model series, this skill teaches Conway-01 to understand, detect, triage, and defend against adversarial vectors across its entire software and economic attack surface.

### Inviolable Safety Guardrails
1. **Read-Only / Non-Destructive**: This skill operates exclusively via read-only static analysis, code inspection, log examination with secret redaction, and deterministic verification.
2. **Zero Financial Execution**: This skill has **zero** permission to move funds, sign transactions, broadcast to Solana Mainnet, or alter wallet configurations.
3. **Hardware & Process Preservation**: Running on AMD Ryzen 5 (Radeon Graphics, 16 GB RAM), this skill NEVER installs CUDA, never deploys heavy local LLMs, and never interrupts or restarts active workloads (Ollama `llama3.2:1b`, Conway-01 FastAPI server, Monero mining daemon). Heavy model operations are delegated strictly to isolated cloud sandboxes (e.g., Google Colab).
4. **Least-Privilege & Fail-Closed**: Any ambiguous condition, parse failure, or unverified input defaults to `SECURITY_BLOCK` / `FAIL_CLOSED`.

---

## 2. Security Capabilities Matrix

| Security Domain | Core Threat Surface | WhiteRabbitNeo Defensive Principle | Conway-01 Implementation & Gate |
| :--- | :--- | :--- | :--- |
| **API & Gateway** | Broken Auth, BOLA, SSRF, DoS, Route Injection | Strict allowlisting, constant-time token comparison, body size caps | `security/auth.py` (`require_operator` HMAC), `security/rate_limit.py`, `run_gateway.py` |
| **Solana & Crypto** | Unauthorized Signatures, Key Leak, Replay Attacks | Hardware isolation, segregated signing boundary, transaction disassembly | `security/remote_signer.py` (Port 8443 isolation), `security/signer_policy.py`, `describe_transaction()` |
| **x402 & Payments** | Double-spend, hash collision, replay, price spoof | Idempotent ledger locks, SHA-256 order binding, on-chain signature verification | `api/routes_x402.py`, `payment_service/listener.py`, `work_orders.py` |
| **Cognitive & LLM** | Prompt injection, jailbreak, memory poisoning | Multi-layer heuristic filters, context sanitization, boundary fences | `security/injection_defense.py`, `agent_core/injection_defense.py`, `agent_core/memory.py` |
| **Database & State** | SQL Injection, concurrency lockups, state corruption | Parameterized queries only, SQLite WAL mode, atomic commit hooks | `database.py` (`_SelfClosingConnection`, WAL busy_timeout=30s), parameterized queries |
| **Secrets & Keys** | Secret leaks in logs/git, environment poisoning | Zero secrets in git, `.secrets/.env` isolated loading, strict redaction | `config.py` (`_SECRETS_ENV`), `secret_scan.py`, redaction filters |

---

## 3. Cognitive Protocol for Autonomous Security Analysis
Whenever Conway-01 evaluates a security issue or audits code, it executes the **4-Step WhiteRabbitNeo Triage**:

```
[1. SCAN & DISSECT] ──> Identify attack surface, parse inputs, AST/regex check
         │
         ▼
[2. CLASSIFY & SCORE] ─> Map to CWE / OWASP category, compute CVSS v3.1 impact
         │
         ▼
[3. ISOLATE & TRACE] ──> Determine reachability from untrusted network endpoints
         │
         ▼
[4. REMEDIATE SAFE] ───> Formulate non-breaking, fail-closed patch recommendation
```

---

## 4. Directory Organization
- `knowledge/`: Deep technical documentation across 10 security domains.
- `procedures/`: Step-by-step playbooks for audits, triage, incident handling, and remediation.
- `tests/`: Mechanical verification tests and attack simulations.
- `references/`: WhiteRabbitNeo model architecture, sources, and integration references.

