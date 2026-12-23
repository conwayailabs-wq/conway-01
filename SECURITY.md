# Security & Threat Model — Conway Autonomous Agent

## ⚠️ CRITICAL WARNING

This software, when configured for **MAINNET AUTONOMOUS MODE** (`MAINNET_AUTOMATON_MODE=true`), operates with **real financial stakes**. 

**Before enabling mainnet mode:**
1. Read this entire document
2. Understand the threat model
3. Configure all required security controls
4. Test on devnet first
5. Get independent review

---

## Threat Model

### Assets Protected

| Asset | Value | Protection |
|-------|-------|------------|
| **Agent Wallet SOL/USDC** | Real funds on mainnet | Remote signer + multisig + spend caps |
| **Creator Wallet** | Profit destination | Whitelist + caps + approval queue |
| **Private Keys** | Signing authority | NEVER in app (remote signer) |
| **API/Access** | Agent control | Operator token + rate limiting |

### Threats Mitigated

| Threat | Mitigation |
|--------|------------|
| **App compromise** | Keys NEVER in app; remote signer required |
| **Single operator compromise** | Multisig (N-of-M) required |
| **Excessive spending** | Hard caps (per-tx/hourly/daily/monthly) |
| **Unauthorized transfers** | Whitelist required; no transfers to non-whitelisted |
| **Trading losses** | Stage-only; human approval required; verdict filtering |
| **Gas drain** | Gas refill caps + cooldown + target level |
| **API abuse** | Rate limiting + operator auth |
| **Mainnet bypass** | Network policy blocks mainnet unless explicitly approved |

---

## Responsible Disclosure & Coordinated Vulnerability Reporting

We welcome responsible security research that helps protect **Conway**, its x402 payment rails, and connected infrastructure.

### How to Report
- **Private advisory**: Open a private Security Advisory on [github.com/conwayailabs-wq/conway-01/security/advisories](https://github.com/conwayailabs-wq/conway-01/security/advisories) (do not disclose vulnerabilities publicly before remediation).
- **Discovery metadata**: Machine-readable contact and policy metadata are served at `/.well-known/security.txt` (RFC 9116).
- **Please include**: Affected endpoint/module, minimal reproducible PoC (against local/devnet only), impact assessment, and suggested remediation if available.

### Scope & Rules of Engagement
- **In scope**: x402 payment-verification bypasses, replay attacks, gateway ACL/auth bypasses (`scripts/public_gateway.py`), signature/passport verification bypasses (`security/pq_passport.py`), SSRF, path traversal, and secret/credential exposure.
- **Strictly prohibited**: Testing against Solana Mainnet-Beta with real funds, accessing operator wallets/private keys, automated volumetric DoS/DDoS against public endpoints, or social engineering.
- **Safe harbor**: Good-faith, non-destructive research conducted strictly within these rules on local or devnet environments will not be treated as hostile activity. Bug bounty rewards, when applicable, are evaluated case by case based on verified severity and reproducibility.
