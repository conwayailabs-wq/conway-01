# Cybersecurity Fundamentals & Threat Modeling for Autonomous Agents

## 1. The CIA Triad in Autonomous AI Systems
- **Confidentiality**: Protection of agent private keys, operator authentication tokens, API credentials, and internal memory representations against extraction attacks.
- **Integrity**: Assurance that the code executed by the agent, transaction payloads submitted to signers, ledger records, and learned knowledge represent authentic, un-tampered states.
- **Availability**: Resilience of the FastAPI server, gateway, and autonomous loops against Denial-of-Service (DoS), resource exhaustion, memory leaks, and scheduler deadlocks.

## 2. WhiteRabbitNeo Defense-in-Depth Principles
WhiteRabbitNeo emphasizes layered defensive barriers where no single component is trusted implicitly:
1. **Perimeter Layer**: Cloudflare Tunnel + Public Gateway (`scripts/run_gateway.py`) with strict route allowlisting and header normalization.
2. **Transport Layer**: HTTPS/TLS, strict CORS headers, and CSP (`Content-Security-Policy`) preventing XSS and frame injection.
3. **Application Layer**: FastAPI parameter validation via Pydantic schemas, HMAC-based constant-time token verification, and explicit rate limiting.
4. **Cognitive Layer**: Input sanitization via `InjectionDefense` heuristic filters, model output verification against JSON schemas, and execution boundaries where LLM outputs cannot directly execute shell or transfer funds.
5. **Execution Layer**: Isolated remote signer daemon, fail-closed policy engine, and deterministic SQLite ledger with transaction rollbacks.

## 3. Threat Modeling Methodology (STRIDE for Agents)
- **Spoofing**: Attackers impersonating operators or payment facilitators. Defense: Ed25519 signatures, HMAC tokens.
- **Tampering**: Altering SQLite ledger records or prompt contexts. Defense: SHA-256 hash chains, immutable memory tiers.
- **Repudiation**: Denying payment execution or administrative commands. Defense: Comprehensive audit logs with timestamps and fingerprints.
- **Information Disclosure**: Leaking secrets via error stack traces or open `/docs` routes. Defense: Redaction filters and customized exception handlers.
- **Denial of Service**: Overwhelming the LLM context or saturating SQLite with locked transactions. Defense: Character budgets, `busy_timeout=30000`, process isolation.
- **Elevation of Privilege**: Agent tool breakout or arbitrary code execution via deserialization. Defense: Strict `ALLOWED_TOOLS` allowlist with zero `eval` or `subprocess`.

