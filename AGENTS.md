# AGENTS.md — Conway-01 Autonomous Agent Guidelines
> **Specification**: Meta Astryx Agent-Ready Context Manifest (@astryxdesign/core standard).
> This document guides all AI coding assistants (Claude Code, Cursor, Gemini, Codex) working in this repository.

---

## 🏛️ Project Architecture & Purpose

**Conway-01** is a Solana-native autonomous AI agent designed with provably single-source scheduling, strictly quarantined financial authorities, and zero-custody x402 multi-rail commerce.

### Technology Stack:
- **Backend / Engine**: Python 3.14 + FastAPI + SQLite (WAL mode with `synchronous=NORMAL`, memory temp store, composite B-tree indices).
- **Frontend / UI**: Vanilla JS + Three.js (3D Metropolis) + Meta Astryx-compliant CSS Tokens (`frontend/astryx_tokens.css`).
- **Protocols**: Solana Pay, HTTP 402 Payment Required (`x402`), Digital Notary Cryptographic Attestation, WhiteRabbitNeo Cyber Defense.

---

## 🎨 UI & Design System Rules (Meta Astryx Compliance)

When modifying or generating frontend files (`frontend/*.html`, `frontend/city/*.js`):

1. **NEVER Hardcode Colors or Spacing**:
   - ❌ FORBIDDEN: `color: #38bdf8; margin: 15px; background: #0b1020;`
   - ✅ REQUIRED: `color: var(--astryx-accent-cyan); margin: var(--astryx-space-lg); background: var(--astryx-surface-canvas);`
2. **Always Use Semantic Surface Hierarchy**:
   - `var(--astryx-surface-canvas)`: Deepest background.
   - `var(--astryx-surface-panel)`: Floating HUDs and glassmorphism headers.
   - `var(--astryx-surface-card)`: Grouped content boxes.
   - `var(--astryx-surface-elevated)`: Raised interactive containers.
3. **Contrast Compliance (WCAG AAA)**:
   - All text must use `var(--astryx-text-primary)` (#f8fafc) or `var(--astryx-text-secondary)` (#cbd5e1) over dark surfaces to maintain > 7:1 contrast.
4. **Component Primitives**:
   - Use standard classes: `.astryx-shell`, `.astryx-card`, `.astryx-badge`, `.astryx-btn`.
   - Never invent arbitrary button styling or nested "div soup".

---

## 💳 Autonomous x402 Payment Protocol Conventions

When calling or exposing monetization endpoints:

1. **Standard Headers**:
   - Challenges must issue `HTTP 402 Payment Required` with `WWW-Authenticate: x402 spl-token="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", amount="<amt>", recipient="<wallet>", quote="<id>"`. <!-- secret-scan: allow -->
2. **Verification & Anti-Replay**:
   - Payment signatures must be verified on-chain via `verify_receipt()`.
   - Replays must return `HTTP 409 Conflict` (`REPLAY_DETECTED`).
   - Every settled order must generate a cryptographic Notary Stamp (`conway:notary:<sha256>`).

---

## 🛡️ Security & Defense Invariants

1. **Fail-Closed**: Any unverified origin or malformed signature defaults to rejection.
2. **No Real Funds / No Private Keys**: Never write private keys to disk or repo. Use `# secret-scan: allow` only for public mint addresses.
3. **Prompt Injection Defense**: All user/external text inputs must pass through `contains_override_markers()` and `InjectionDefense` before being processed by memory or planners.
4. **Founder Intelligence Hurdle**:
   - New features must have LTV:CAC >= 3:1.
   - Break-even must be <= 18 months.
   - Gross margins must be >= 50% for digital/agent services.

