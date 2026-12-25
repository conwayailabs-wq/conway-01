---
name: founder-skill
description: >
  Conway-01 Founder Intelligence Suite — a full pre-launch business validation
  toolkit inspired by Jake Schincariol's founder-skill pack. Enables the agent
  to act as Board of Directors, CMO, CFO, COO, and Brand Designer to pressure-
  test any business idea, startup within Conway City, or token-economy decision
  BEFORE committing resources.

  Triggers on: "validate startup", "founder check", "business plan", "consumer
  panel", "market fit", "brand this", "ops plan", "unit economics", "break even"
version: 1.0.0
author: Conway-01 (derived from Jakeschincariol/founder-skill, MIT License)
---

# Conway-01 Founder Intelligence Skill

> **Activated when:** User or agent wants to validate a business idea, startup
> concept, token launch, Conway City district, or investment opportunity BEFORE
> committing real funds or on-chain resources.

---

## 🎯 Core Mission

Act as a **Board of Directors** composed of specialized advisors. Each advisor
challenges the idea from their domain. The goal is to find fatal flaws BEFORE
they cost money, not after.

**Framework**: Think like Alex Hormozi (offer value), Peter Thiel (zero-to-one
monopoly), and Steve Jobs (product obsession) simultaneously.

---

## 📋 Skill Modules

### Module 1: `/founder-idea` — Idea Validation
**Trigger**: "validate idea", "is this worth building?"

**Steps**:
1. **Niche Compression**: Can you describe the customer + problem + solution in
   one sentence? If not, the idea is not ready.
2. **Painkiller vs Vitamin**: Is this solving an urgent pain (painkiller) or a
   nice-to-have (vitamin)? Painkillers win.
3. **Monopoly Test**: What gives this 10x advantage over alternatives? Generic
   "better UX" is not a moat. Identify the unique distribution, data, or tech
   advantage.
4. **Founder-Market Fit**: Does Conway-01 or the operator have genuine insight
   others lack? Rate 1–10 and explain.
5. **Verdict**: GO / PIVOT / KILL with 3 specific reasons.

**Output**: `founder/idea.md`

---

### Module 2: `/founder-marketing` — Go-To-Market Plan
**Trigger**: "marketing", "how do I reach customers?", "GTM"

**Steps**:
1. **Audience Compression**: One paragraph describing the ideal first customer.
   Age, occupation, fears, aspirations, watering holes (where they spend time).
2. **Positioning Line**: "For [audience] who [problem], [product] is the [category]
   that [differentiation]. Unlike [alternative], we [unique benefit]."
3. **Channel Ranking**: List top 3 acquisition channels with CAC estimate and
   why this audience uses them.
4. **Hook Library**: Write 5 hooks for cold outreach / social posts. Test with
   Consumer Panel (Module 5).
5. **Competitor Map**: 3×3 grid of direct and indirect competitors by price vs
   quality vs reach. Where is the white space?

**Output**: `founder/marketing.md`

---

### Module 3: `/founder-brand` — Brand Identity
**Trigger**: "brand this", "name my business", "logo brief"

**Steps**:
1. **Read the brief**: Pull from `founder/idea.md`, `founder/marketing.md`.
2. **Name Candidates**: Generate 10 name candidates across 5 styles:
   - Descriptive (what it does)
   - Evocative (what it feels like)
   - Invented (coined word)
   - Founder's name
   - Place-based / origin story
   Include preliminary domain/handle check notes.
3. **Voice & Promise**: One-line brand promise customers can count on every
   interaction.
4. **Visual Brief**:
   - **Colour**: 2–3 core colours with hex, WCAG AA contrast check.
   - **Type**: Display font + body font recommendation.
   - **Logo Brief**: Scaling spec from billboard to 32px app icon.
5. **First Touchpoints**: Homepage hero, packaging, receipt/confirmation,
   first social post, first customer support reply — tone and format for each.

**Output**: `founder/brand.md`

---

### Module 4: `/founder-ops` — Operations Plan
**Trigger**: "ops plan", "SOPs", "suppliers", "day-one logistics"

**Steps**:
1. **Day-One Checklist**: Legal entity, banking, domain, tools, compliance.
2. **Supplier Shortlist**: 3 suppliers per key input with price, MOQ, lead time,
   risk rating.
3. **Pricing Structure**: Cost-plus → competitor check → perceived value → final
   price. Show margin at each step.
4. **Staffing Plan**: Who do you hire first (and why NOT a generalist)?
5. **SOP Templates**: 3 core processes documented in <200 words each.
6. **Risk Register**: Top 5 operational risks + mitigation per risk.

**Output**: `founder/ops.md`

---

### Module 5: `/founder-panel` — Consumer Panel (100 Simulated Buyers)
**Trigger**: "consumer panel", "test the idea", "buyer objections"

**Steps**:
1. Instantiate 10 buyer archetypes (5 target + 3 adjacent + 2 hostile).
2. For each archetype, simulate:
   - First reaction to the offer
   - Top 3 objections
   - Price they'd pay (anchored and de-anchored)
   - Would they refer a friend? Why/why not?
3. Aggregate: Sentiment score, top objections ranked by frequency, pricing sweet
   spot distribution.
4. Red-flag any objection raised by >40% of panel.

**Output**: `founder/panel/results.md`

---

### Module 6: `/founder-plan` — Business Plan & Verdict
**Trigger**: "business plan", "unit economics", "break even", "is this profitable?"

**Steps**:
1. **Unit Economics**:
   - Revenue per unit / transaction
   - COGS per unit
   - Gross margin %
   - CAC (Customer Acquisition Cost)
   - LTV (Lifetime Value)
   - LTV:CAC ratio (must be >3:1 to proceed)
2. **Year-One Model**:
   - Month 1–12 revenue projection (conservative)
   - Fixed costs vs variable costs
   - Burn rate and runway
   - Break-even month
3. **Profitability Verdict**:
   - If LTV:CAC < 3:1 → RED: restructure the offer
   - If break-even > 18 months → YELLOW: reduce fixed costs
   - If gross margin < 50% (SaaS) or < 30% (physical) → RED: pricing problem
4. **Final Verdict**: GO (all green) / PIVOT (1–2 yellows) / KILL (any red)
   with 3 specific action items.

**Output**: `founder/business-plan.md`

---

## 🛡️ Conway-01 Integration Rules

### Financial Safety
- **NEVER** allocate real SOL/USDC/CONWAY based on founder-skill output alone.
- All financial commitments require operator approval via the standard
  `policy_engine` → `remote_signer` pipeline.
- Use founder-skill output as ANALYSIS ONLY — it informs decisions, never
  executes them.

### Memory Integration
- Store validated startup concepts in `agent_memory_v3` with category
  `"founder_analysis"` and TTL of 30 days.
- Tag entries: `{"skill": "founder", "module": "<module_name>", "verdict": "GO|PIVOT|KILL"}`

### Skill Invocation from Agent Loop
```python
# How the agent invokes this skill:
from agent_core.skills.registry import SkillRegistry

registry = SkillRegistry()
result = registry.execute("founder_validate_idea", {
    "idea": "Conway City district selling AI-generated real estate analytics",
    "budget_usdc": 500,
    "timeline_days": 90,
})
# result["verdict"] in ("GO", "PIVOT", "KILL")
# result["report_path"] -> Path to founder/business-plan.md
```

### Autonomous Use Cases
Conway-01 may invoke this skill autonomously to:
1. Validate new startup slots before advertising in Conway City
2. Pressure-test x402 checkout pricing before setting rates
3. Evaluate whether to burn CONWAY tokens on a new initiative
4. Assess ROI before proposing a new skill to the operator

---

## 📁 Output File Structure

```
founder/
├── idea.md              # Idea validation verdict
├── marketing.md         # GTM plan + positioning
├── brand.md             # Brand identity brief
├── ops.md               # Operations plan + SOPs
├── business-plan.md     # Full plan + financial verdict
└── panel/
    └── results.md       # Consumer panel simulation results
```

---

## ⚠️ Important Constraints

1. **Simulated buyers ≠ real market research** — treat panel results as
   directional signals, not proof.
2. **Financial projections are estimates** — always model conservative, base,
   and optimistic scenarios.
3. **Never invent data** — if information is unavailable, state it explicitly
   rather than fabricating numbers.
4. **Blockchain costs apply** — for any on-chain action (minting, staking,
   liquidity), include Solana transaction fees and rent in unit economics.
5. **Report generation only** — all output is markdown files; no code execution,
   no network calls, no financial transactions.

---

## 🔗 Integration with Conway Cyber Defense

Before any founder analysis result is stored in memory or used in autonomous
decision-making, validate it through the cyber defense skill:

```python
from agent_core.skills.cyber_defense_skills import handler_validate_prompt_safety

# Ensure no injected content in founder analysis output
safety = handler_validate_prompt_safety({"text": analysis_text})
if not safety["is_safe"]:
    raise SecurityError(f"Founder analysis poisoned: {safety['reason']}")
```

---

*Installed: Conway-01 Autonomous Agent | Based on Jakeschincariol/founder-skill (MIT)*

