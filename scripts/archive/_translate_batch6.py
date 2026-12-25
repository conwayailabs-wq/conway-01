import pathlib

REPL = {
    "economic_core/business.py": [
        ("Saldo do progenitor {usdc} < seed mínimo do filho ({seed}).",
         "Progenitor balance {usdc} < minimum child seed ({seed})."),
        ("Progenitor saudável para expandir (spawn de filho aprovado pela governança).",
         "Progenitor healthy to expand (child spawn approved by governance)."),
        ("{loss_days:.0f} dias consecutivos de prejuízo",
         "{loss_days:.0f} consecutive days of loss"),
        ("filho nunca gastou nem lucrou (inativo)",
         "child never spent nor profited (inactive)"),
        ("custos já no piso — nada a reduzir",
         "costs already at the floor - nothing to reduce"),
        ("Agente {aid} em SURVIVAL — custos otimizados: {actions[0]}",
         "Agent {aid} in SURVIVAL - costs optimized: {actions[0]}"),
        ("Filho {child_id} não encontrado na linhagem.",
         "Child {child_id} not found in the lineage."),
        ("Valor da remessa deve ser positivo.",
         "Remittance amount must be positive."),
        ("Lucro do filho insuficiente ({profit:.4f} < {amt}).",
         "Child profit insufficient ({profit:.4f} < {amt})."),
        ("Remessa ao progenitor {parent_id} {note}",
         "Remittance to progenitor {parent_id} {note}"),
        ("Retenção do filho ({child_id})", "Child retention ({child_id})"),
        ("Remessa recebida do filho {child_id} {note}",
         "Remittance received from child {child_id} {note}"),
        ("Filho {child_id} remeteu ${remit:.4f} ao progenitor {parent_id} (retenção ${keep:.4f}).",
         "Child {child_id} remitted ${remit:.4f} to progenitor {parent_id} (retention ${keep:.4f})."),
    ],
    "economic_core/credits.py": [
        ("Gasto de créditos deve ser positivo.",
         "Credit spending must be positive."),
        ("Créditos insuficientes ({balance:.0f} < {amt:.0f}).",
         "Insufficient credits ({balance:.0f} < {amt:.0f})."),
        ("Topup USDC ${amt_usd:.2f} → créditos",
         "Topup USDC ${amt_usd:.2f} -> credits"),
        ("Agente {aid} converteu ${amt_usd:.2f} em {credits_added:.0f} créditos de compute.",
         "Agent {aid} converted ${amt_usd:.2f} into {credits_added:.0f} compute credits."),
        ("Créditos acima do limiar de bootstrap.",
         "Credits above the bootstrap threshold."),
        ("Créditos baixos ({credits:.0f}). Considere topup para continuar trabalhando.",
         "Low credits ({credits:.0f}). Consider a topup to keep working."),
        ("Créditos críticos ({credits:.0f}). Topup necessário em breve.",
         "Critical credits ({credits:.0f}). Topup needed soon."),
        ("Créditos esgotados. Sem compute para trabalhar — aguardando topup.",
         "Credits exhausted. No compute to work - awaiting topup."),
    ],
    "product/plans.py": [
        ("Ligar Mainnet e deixar o agente ganhar sozinho",
         "Enable Mainnet and let the agent earn on its own"),
        ("Sem custódia, soak, multisig nem compliance.",
         "No custody, soak, multisig, nor compliance."),
        ("Prometer retorno garantido / trading sem risco",
         "Promising guaranteed returns / risk-free trading"),
        ("Enganoso e fora do modelo de produto.",
         "Misleading and outside the product model."),
        ("Usar carteira principal ou fundos reais sem controles",
         "Using the main wallet or real funds without controls"),
        ("Risco de perda total; viola política Go/No-Go.",
         "Total-loss risk; violates the Go/No-Go policy."),
        ("1 agente mock local", "1 local mock agent"),
        ("Demo 2 USDC com aprovação humana",
         "2 USDC demo with human approval"),
        ("Auditoria hash-chain local", "Local hash-chain audit"),
        ("Kill switch / pause", "Kill switch / pause"),
        ("Custódia de fundos", "Fund custody"),
        ("Retorno financeiro", "Financial returns"),
        ("Até 3 agentes mock", "Up to 3 mock agents"),
        ("Whitelist e limites", "Whitelist and limits"),
        ("Export de auditoria", "Audit export"),
        ("Suporte async no piloto", "Async pilot support"),
        ("Promessa de ROI", "Promised ROI"),
        ("Broadcast on-chain automático", "Automatic on-chain broadcast"),
        ("Até 10 agentes", "Up to 10 agents"),
        ("Papéis de operador", "Operator roles"),
        ("Retenção de logs 90 dias", "90-day log retention"),
        ("Onboarding assistido", "Guided onboarding"),
        ("Custódia de fundos do cliente", "Client fund custody"),
        ("Garantia de rendimento", "Yield guarantee"),
        ("Cockpit seguro para agentes autônomos: autonomia com aprovação humana, ",
         "Safe cockpit for autonomous agents: autonomy with human approval, "),
        ("limites, whitelist e auditoria. Cobramos o software, não o saldo mock.",
         "limits, whitelist and audit. We bill the software, not the mock balance."),
        ("FinOps/ops cripto 2–15 pessoas que precisam de aprovação e auditoria",
         "Crypto FinOps/ops teams of 2-15 needing approval and audit"),
        ("Founders de agentes que querem guardrails white-label",
         "Agent founders who want white-label guardrails"),
        ("Quem busca bot de enriquecimento automático ou Mainnet no dia 1",
         "Anyone seeking an auto-enrichment bot or Mainnet on day 1"),
    ],
}
for rel, pairs in REPL.items():
    p = pathlib.Path(rel)
    if not p.exists():
        print(f"MISSING {rel}")
        continue
    text = p.read_text(encoding="utf-8")
    orig = text
    for old, new in pairs:
        if old in text:
            text = text.replace(old, new)
    if text != orig:
        p.write_text(text, encoding="utf-8")
        print(f"UPDATED {rel}")
    else:
        print(f"NO-CHANGE {rel}")
print("part6 done")