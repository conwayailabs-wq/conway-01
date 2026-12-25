import pathlib

REPL = {
    "agents_store.py": [
        ("raise KeyError(f\"Agente {aid} não encontrado.\")",
         "raise KeyError(f\"Agent {aid} not found.\")"),
        ("raise KeyError(f\"Agente {agent_id} não encontrado.\")",
         "raise KeyError(f\"Agent {agent_id} not found.\")"),
        ("Criação de agent wallet real recusada nesta fase. Use MockLedger.",
         "Real agent wallet creation refused at this phase. Use MockLedger."),
    ],
    "api/routes_control.py": [
        ("Não é possível retomar um agente DESATIVADO pelo Kill Switch.",
         "Cannot resume an agent DEACTIVATED by the Kill Switch."),
        ("Agente desativado permanentemente até reinício limpo.",
         "Agent permanently deactivated until a clean restart."),
        ("Autonomy loop não inicializado (reinicie o servidor).",
         "Autonomy loop not initialized (restart the server)."),
        ("AUTONOMY_ENABLED=false — loop desligado por política.",
         "AUTONOMY_ENABLED=false — loop disabled by policy."),
        ("DEV_RESET_TOKEN não configurado. Reset recusado.",
         "DEV_RESET_TOKEN not configured. Reset refused."),
        ("Reset token inválido ou ausente.", "Reset token invalid or missing."),
        ("Estado e histórico de demo resetados para valores padrão pelo operador.",
         "Agent state and demo history reset to defaults by the operator."),
        ("Reset manual executado — histórico do agente zerado.",
         "Manual reset executed — agent history cleared."),
        ("Agente e histórico de demo resetados com sucesso.",
         "Agent and demo history reset successfully."),
        ("Operador clicou em RETOMAR AGENTE.", "Operator clicked RESUME AGENT."),
    ],
    "api/routes_replication.py": [
        ("Filho criado (replicação lógica). Funding exige aprovação humana.",
         "Child created (logical replication). Funding requires human approval."),
        ("Filho não encontrado.", "Child not found."),
    ],
    "api/routes_memecoins.py": [
        ("Mint inválido.", "Invalid mint."),
    ],
    "api/routes_economy.py": [
        ("Saque de lucro criado. Aprovação humana obrigatória antes de qualquer emissão.",
         "Profit withdrawal created. Mandatory human approval before any emission."),
    ],
    "api/routes_product.py": [
        ("Fechar 3 design partners no plano Pilot ($149/mês) sem Mainnet.",
         "Close 3 design partners on the Pilot plan ($149/month) without Mainnet."),
    ],
    "api/routes_status.py": [
        ("# Consultas assíncronas reais", "# Real asynchronous queries"),
    ],
    "audit/hash_chain.py": [
        ("Hash anterior incompatível.", "Previous hash mismatch."),
        ("Hash do log incompatível.", "Log hash mismatch."),
        ("Hash-chain de auditoria íntegra.", "Audit hash-chain intact."),
    ],
    "chain/broadcast.py": [
        ("BLOQUEIO PERMANENTE: RPC contém 'mainnet'. Transação bloqueada.",
         "PERMANENT BLOCK: RPC contains 'mainnet'. Transaction blocked."),
    ],
    "chain/readiness.py": [
        ("SIMULATION_MODE=true (obrigatório nesta fase)",
         "SIMULATION_MODE=true (required at this phase)"),
        ("OPERATOR_TOKEN e DEV_RESET_TOKEN configurados",
         "OPERATOR_TOKEN and DEV_RESET_TOKEN configured"),
        ("SOLANA_PRIVATE_KEY não parece mainnet (deixe vazio no mock)",
         "SOLANA_PRIVATE_KEY does not look like mainnet (leave empty in mock)"),
        ("{len(whitelist)} endereço(s) na whitelist",
         "{len(whitelist)} address(es) in whitelist"),
        ("RPC Devnet alcançável (somente leitura)",
         "RPC Devnet reachable (read-only only)"),
        ("RPC indisponível: {rpc_report.get('error')}",
         "RPC unavailable: {rpc_report.get('error')}"),
        ("Probe RPC ignorado neste contexto", "RPC probe skipped in this context"),
        ("Mock local OK. Próximo passo humano: gerar keypair Devnet descartável ",
         "Local mock OK. Next human step: generate a disposable Devnet keypair "),
        ("(scripts/generate_devnet_keypair.py) e só então discutir broadcast.",
         "(scripts/generate_devnet_keypair.py), and only then discuss broadcast."),
        ("Corrija os checks bloqueantes antes de qualquer Devnet real.",
         "Fix blocking checks before any real Devnet."),
    ],
    "economy.py": [
        ("Sem USDC real. Saque do lucro do agente exige aprovação humana.",
         "No real USDC. Agent profit withdrawal requires human approval."),
        ("CREATOR_PAYOUT_WALLET não configurada (ou inválida): saque de lucro ",
         "CREATOR_PAYOUT_WALLET not configured (or invalid): profit withdrawal "),
        ("exige um endereço base58 válido do criador. Nada foi movimentado.",
         "requires a valid creator base58 address. Nothing was moved."),
        ("Saque de lucro do agente {aid} ${amt} aguardando aprovação humana (dest: {recipient[:16]}...).",
         "Agent {aid} profit withdrawal ${amt} awaiting human approval (dest: {recipient[:16]}...)."),
        ("Lucro do agente insuficiente no momento da aprovação.",
         "Agent profit insufficient at approval time."),
    ],
    "tools.py": [
        ("Análise concluída para ", "Analysis completed for "),
        ("Eficiência computacional ", "Computational efficiency "),
        ("STATUS: PENDING_APPROVAL. Requer aprovação do operador humano no Dashboard antes da emissão on-chain.",
         "STATUS: PENDING_APPROVAL. Requires human operator approval in the Dashboard before on-chain emission."),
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
print("part3 done")