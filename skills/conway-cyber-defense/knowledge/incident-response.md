# Incident Response & Automated Alerting Playbook

## 1. Incident Classification Matrix
| Severity Level | Trigger Criteria | Automated Action | Notification SLA |
| :--- | :--- | :--- | :--- |
| **P1 - CRITICAL** | Unauthorized signing request, database integrity check fail, spend cap exceeded | Circuit breaker trip, immediate halt of autonomous loop, fail-closed state | < 1 minute (Telegram / Discord) |
| **P2 - HIGH** | RPC endpoint offline, multiple payment verification failures, injection detection spike | Switch to fallback RPC, throttle paid endpoints, increase log detail | < 5 minutes |
| **P3 - MEDIUM** | High CPU contention, scheduler tick delay > 30s, elevated query latency | De-prioritize background research tasks, maintain core API | < 15 minutes |
| **P4 - LOW** | Minor log parsing warning, non-critical dependency deprecation | Log to audit table, include in daily system report | Next daily cycle |

## 2. Evidence Preservation & Forensic Logging
- All security events are logged to the `audit_logs` table in SQLite with:
  - Timestamp (UTC ISO format)
  - Event name (`SECURITY_BLOCK`, `PROMPT_INJECTION_DETECTED`, `SIGNER_REJECTED`)
  - Log level (`WARNING`, `ERROR`, `CRITICAL`)
  - Full structured JSON context with secrets redacted
  - Cryptographic SHA-256 hash chaining to detect post-incident tampering.

## 3. Human Escalation Protocol
- When an incident reaches P1 or P2 status, Conway-01 dispatches structured alerts via `agent_core/notifier.py` to the configured Telegram / Discord webhooks.
- The agent NEVER attempts automated self-modification or destructive remediations (e.g., deleting tables, dropping database files) without explicit human confirmation.

