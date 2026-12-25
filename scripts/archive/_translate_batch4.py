import pathlib

REPL = {
    "guardrails.py": [
        ("BLOQUEIO DE SEGURANÇA: Agente foi DESATIVADO (Kill Switch acionado).",
         "SECURITY BLOCK: Agent has been DEACTIVATED (Kill Switch triggered)."),
        ("AGENTE PAUSADO: Nenhuma operação financeira permitida enquanto pausado.",
         "AGENT PAUSED: No financial operation allowed while paused."),
        ("Saldo insuficiente de USDC ({usdc_bal} USDC) para transferir {amount} USDC.",
         "Insufficient USDC balance ({usdc_bal} USDC) to transfer {amount} USDC."),
        ("Limite por transação excedido (${amount:.2f} > ${per_tx:.2f})",
         "Per-transaction limit exceeded (${amount:.2f} > ${per_tx:.2f})"),
        ("Limite de ${per_tx:.2f} por transação excedido!",
         "Per-transaction limit of ${per_tx:.2f} exceeded!"),
        ("Limite de gastos por hora excedido (${hourly_spent + amount:.2f} > ${hourly_lim:.2f})",
         "Hourly spending limit exceeded (${hourly_spent + amount:.2f} > ${hourly_lim:.2f})"),
        ("Limite de gastos por hora (${hourly_lim:.2f}) atingido!",
         "Hourly spending limit (${hourly_lim:.2f}) reached!"),
        ("Limite diário de gastos excedido (${daily_spent + amount:.2f} > ${daily_lim:.2f})",
         "Daily spending limit exceeded (${daily_spent + amount:.2f} > ${daily_lim:.2f})"),
        ("Limite diário de gastos (${daily_lim:.2f}) atingido!",
         "Daily spending limit (${daily_lim:.2f}) reached!"),
        ("Owner payout autorizado (wallet do criador).",
         "Owner payout authorized (creator wallet)."),
        ("BLOQUEIO DE SEGURANÇA: whitelist vazia. Nenhuma transferência autorizada.",
         "SECURITY BLOCK: empty whitelist. No transfer authorized."),
        ("Whitelist vazia: nenhuma transferência autorizada.",
         "Empty whitelist: no transfer authorized."),
        ("Destinatário não autorizado pela whitelist VIP.",
         "Recipient not authorized by the VIP whitelist."),
        ("Transação dentro dos limites de segurança.",
         "Transaction within the safety limits."),
        ("PARADA AUTOMÁTICA DE SEGURANÇA DISPARADA: ",
         "AUTOMATIC SAFETY STOP TRIGGERED: "),
    ],
    "replication.py": [
        ("Nome do filho é obrigatório.", "Child name is required."),
        ("Genesis prompt é obrigatório.", "Genesis prompt is required."),
        ("Governança empresarial: {reason}", "Business governance: {reason}"),
        ("Progenitor DESATIVADO: não pode criar filhos.",
         "Progenitor DEACTIVATED: cannot create children."),
        ("Progenitor {parent.get('status')} não pode spawnar filhos.",
         "Progenitor {parent.get('status')} cannot spawn children."),
        ("Geração máxima ({cap_gen}) atingida para esta linhagem.",
         "Maximum generation ({cap_gen}) reached for this lineage."),
        ("Filho {child_id} não encontrado.", "Child {child_id} not found."),
        ("Transição inválida {from_state} → {to_state}.",
         "Invalid transition {from_state} -> {to_state}."),
        ("Filho não pertence a este progenitor.",
         "Child does not belong to this progenitor."),
        ("apply_child_funding: transação incompleta.",
         "apply_child_funding: incomplete transaction."),
        ("Filho {child_id} não encontrado no registry.",
         "Child {child_id} not found in the registry."),
        ("Filho em estado ", "Child in state "),
        (": funding bloqueado (invariante).", ": funding blocked (invariant)."),
        ("Progenitor não está em condições de financiar filhos.",
         "Progenitor is not in a condition to fund children."),
        ("Filho está desativado: funding bloqueado.",
         "Child is deactivated: funding blocked."),
        ("Funding bloqueado pelos guardrails: ",
         "Funding blocked by guardrails: "),
        ("aguardando aprovação humana.", "awaiting human approval."),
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
print("part4 done")