# Changelog — `security/conway-cyber-defense-skill`

## [1.0.0] - 2026-11-17

### Added
- **Cyber Defense Skill Package (`skills/conway-cyber-defense/`)**:
  - `SKILL.md` — Defensive security mandate, capabilities matrix, and 4-step WhiteRabbitNeo triage protocol.
  - `README.md` — Directory layout and AMD Radeon / Google Colab hardware alignment guide.
  - `knowledge/` (10 domain files): `cybersecurity-fundamentals.md`, `vulnerability-detection.md`, `api-security.md`, `python-security.md`, `solana-security.md`, `x402-payment-security.md`, `autonomous-agent-security.md`, `prompt-injection-defense.md`, `secrets-management.md`, `incident-response.md`.
  - `procedures/` (4 playbooks): `security-audit.md`, `vulnerability-triage.md`, `incident-handling.md`, `safe-remediation.md`.
  - `tests/` (2 docs): `skill-validation.md`, `security-test-cases.md`.
  - `references/whiterabbitneo-sources.md` — Provenance, model specs, and Colab execution pattern.
- **Skill Registry Integration (`agent_core/skills/cyber_defense_skills.py`)**:
  - Added read-only skills `consult_cyber_defense`, `triage_vulnerability`, and `validate_prompt_safety`.
- **Automated Verification (`tests/test_cyber_defense_skill.py`)**:
  - Added 7 unit/integration tests covering directory completeness, topic search, CVSS triage, prompt injection defense, and `SkillRegistry` execution.
- **Security Audit Report (`security/CONWAY_CYBER_DEFENSE_REPORT.md`)**:
  - Documented AST & Bandit 1.9.4 SAST findings across 219 production Python files (0 High severity issues; 2 Medium in `payment_service/` + 8 Medium in `api/`).

### Preserved
- Zero modifications to `main` or `feat/cognitive-reasoning-index`.
- Zero disruption to running Ollama (`llama3.2:1b`), Conway-01 server (`:8000`), Public Gateway (`:8788`), or Monero mining.
- `ALLOWED_TOOLS` count invariant (`23`) preserved (`tests/test_trust_provenance_and_isolation.py` passing).
