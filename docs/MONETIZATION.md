# Conway — Monetization Plan (Pre-Mainnet)

Product version: `0.11.0-saas-packaging`
Model: **SaaS software for agent supervision**, not an investment fund.

## 1. What we sell

We sell **control, auditability, and autonomy with guardrails**:
- Task decomposition
- Human approval queue
- Whitelisting / limits / kill switch
- Hash-chain audit trail
- Safe mock mode for pilots

**We do not sell**:
- Guaranteed returns
- "AI that prints money"
- Risk-free automated trading
- Client fund custody on Mainnet (this phase)

## 2. Prohibited paths (product policy)

| Prohibited | Reason |
|---|---|
| Enabling Mainnet now and "letting the agent earn on its own" | No custody, no compliance, no soak test |
| Promising ROI / yield / risk-free returns | Illegal/deceptive and destroys trust |
| Using the founder primary wallet | Risk of total loss |
| Real funds without limits + multisig + human approval | Outside Go/No-Go |

## 3. ICP (ideal customer profile)

### Primary — Crypto Pilot Ops / FinOps
- Small teams (2-15 people) moving test/ops USDC
- Need human approval and auditability
- Willing to pay monthly software to reduce operational error

### Secondary — Agent/autonomy Founders
- Want a white-label guardrails dashboard
- Still on Devnet/mock

### Anti-ICP
- Anyone looking for a "bot that enriches itself"
- Anyone demanding Mainnet on day 1
- Anyone who does not accept human approval

## 4. Offering and pricing (billable MVP)

Currency: USD/month. Billing for the **software**, not the mock balance.

| Plan | Price | Includes | Limit |
|---|---:|---|---|
| **Lab (Free)** | $0 | 1 local mock agent, demo 2 USDC, local audit | Localhost / simulation only |
| **Pilot** | $149 | Up to 3 mock agents, whitelist, audit export, async support | No Mainnet; Devnet optional post-Go |
| **Ops Team** | $499 | Up to 10 agents, operator roles, 90d log retention, onboarding | No client fund custody |
| **Enterprise** | custom | SSO, VPC, SLA, white-label | Contract + compliance |

Future add-on (only after stable real Devnet):
- **Devnet Connect** +$99/mo — disposable keypair + RPC probe + signing after approval (still no Mainnet)

## 5. Billable MVP (what must exist to charge Pilot)

Already have:
- Stable mock
- Human approval
- Operator auth
- Hash-chain audit
- Devnet prep checklist

To close the first paid pilot (no Mainnet):
1. Plans API page (this release)
2. 30-60 day pilot contract (design partner)
3. Onboarding: install locally or on customer private VM
4. Weekly exported audit report
5. Support channel (email/Slack)

Still **not** required to charge Pilot:
- Full Stripe (manual invoice is fine for the first month)
- Mainnet
- Multisig

## 6. Financial target (90 days)

| Metric | Target |
|---|---|
| Paid design partners | 3 |
| MRR | $447-$1,497 (3x Pilot or mix) |
| Churn | 0 in the pilot quarter |
| Mainnet incidents | 0 (Mainnet off) |

## 7. Execution order (CEO)

1. Stable mock — **done**
2. SaaS packaging / pricing / ICP — **this release**
3. 3 paying pilot customers — **next commercial focus**
4. Real Devnet with disposable keypair — **technical, post-pilot or in parallel**
5. Mainnet only with minimum capital + multisig + compliance — **later**

## 8. Sales message (one sentence)

> "Conway is the safe cockpit for value-moving agents: autonomy with human approval, limits and auditability — starting in simulation, promising no returns."
