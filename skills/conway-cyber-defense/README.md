# Conway Cyber Defense Skill (`conway-cyber-defense`)

Autonomous cybersecurity analysis and threat intelligence capability for **Conway-01**, distilled from the **WhiteRabbitNeo** security knowledge base and tailored for high-assurance Solana autonomous systems.

## Purpose
This skill allows Conway-01 to conduct continuous, automated self-auditing of its codebase, API endpoints, Solana transaction structures, x402 payment rails, and cognitive inputs, ensuring that no vulnerability goes undetected while strictly preserving the agent's real-time operational state.

## Architecture

```
skills/conway-cyber-defense/
├── SKILL.md                          # Main skill specification & behavioral contract
├── README.md                         # Human-readable guide and architecture overview
├── knowledge/                        # Domain-specific security intelligence
│   ├── cybersecurity-fundamentals.md # Core concepts, defense-in-depth, threat modeling
│   ├── vulnerability-detection.md    # Static analysis, pattern matching, AST heuristics
│   ├── api-security.md               # FastAPI protection, OWASP API Top 10, rate limiting
│   ├── python-security.md            # Secure Python coding, deserialization, type safety
│   ├── solana-security.md            # Solana transaction validation, CPI boundaries, signers
│   ├── x402-payment-security.md      # HTTP 402 protocol, USDC settlement, replay defense
│   ├── autonomous-agent-security.md  # Agent privileges, memory protection, tool allowlisting
│   ├── prompt-injection-defense.md   # Jailbreak prevention, indirect injection, delimiters
│   ├── secrets-management.md         # Key hygiene, env isolation, zero-leak verification
│   └── incident-response.md          # Triage, containment playbooks, forensic logging
├── procedures/                       # Operational playbooks for the autonomous agent
│   ├── security-audit.md             # How to run safe, non-destructive static audits
│   ├── vulnerability-triage.md       # Severity calculation (CVSS), blast radius assessment
│   ├── incident-handling.md          # Playbook for handling active security anomalies
│   └── safe-remediation.md           # Engineering guidelines for creating non-breaking fixes
├── tests/                            # Validation suites
│   ├── skill-validation.md           # Acceptance criteria for this skill
│   └── security-test-cases.md        # Concrete test scenarios covering all 10 domains
└── references/                       # Source provenance & model references
    └── whiterabbitneo-sources.md     # WhiteRabbitNeo model architecture, papers, and Colab guide
```

## Hardware Compatibility
Built specifically for host environments with AMD Ryzen 5 / Radeon integrated graphics (no CUDA):
- Zero GPU overhead.
- Zero local LLM weight installation.
- 100% compatible with concurrent Ollama (`llama3.2:1b`), FastAPI server, and Monero mining workloads.
- Optional heavy model offloading to Google Colab with zero secret sharing.

