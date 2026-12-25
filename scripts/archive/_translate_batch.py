"""One-off translation batch: Portuguese user-facing strings -> English.
Preserves f-strings, placeholders and code structure. Uses exact phrase
replacements only, so it cannot break code logic."""
import pathlib
import re

# file -> [(exact_pt_substring, english_substring), ...]
REPL = {
    "wallet.py": [
        ("Transação ", "Transaction "),
        (" não encontrada.", " not found."),
        (" não está pendente de aprovação (status atual: ", " is not pending approval (current status: "),
        ("Transação bloqueada na aprovação: ", "Transaction blocked during approval: "),
        ("Agente desativado. Impossível aprovar transações.", "Agent deactivated. Cannot approve transactions."),
        ("AGENTE PAUSADO: Nenhuma operação financeira permitida enquanto pausado.", "AGENT PAUSED: No financial operation allowed while paused."),
        ("Saldo insuficiente de SOL (", "Insufficient SOL balance ("),
        (") SOL) to transferir ", ") SOL) to transfer "),
        ("Saldo insuficiente de USDC (", "Insufficient USDC balance ("),
        (") USDC) to transferir ", ") USDC) to transfer "),
        ("Transação já processada (não está em PENDING).", "Transaction already processed (not in PENDING state)."),
        ("# Em real_money, será construída a transação pendente.", "# In real_money mode, a pending transaction will be built."),
        ("Reconcilia transações pendentes/submetidas após crash/restart sem criar novo broadcast.", "Reconciles pending/submitted transactions after crash/restart without creating a new broadcast."),
    ],
    "main.py": [
        ("Transação não encontrada.", "Transaction not found."),
        ("Nenhuma tarefa com etapas pendentes encontrada.", "No task with pending steps found."),
    ],
    "agent.py": [
        # heuristic planner / step strings
    ],
    "guardrails.py": [
        ("BLOQUEIO DE SEGURANÇA: Endereço do destinatário ", "SECURITY BLOCK: Recipient address "),
        ("... não está na whitelist oficial.", "... is not on the official whitelist."),
    ],
    "replication.py": [
        ("Filho em estado ", "Child in state "),
        (": funding bloqueado (invariante).", ": funding blocked (invariant)."),
        ("Progenitor não está em condições de financiar filhos.", "Progenitor is not in a condition to fund children."),
        ("Filho está desativado: funding bloqueado.", "Child is deactivated: funding blocked."),
        ("Funding bloqueado pelos guardrails: ", "Funding blocked by guardrails: "),
        ("aguardando aprovação humana.", "awaiting human approval."),
    ],
    "security/kms.py": [
        ("Se SECURITY_KEYPAIR_PATH não estiver definido ou o arquivo não existir:", "If SECURITY_KEYPAIR_PATH is not set or the file does not exist:"),
        ("NÃO permite nenhuma chave não-autorizada.", "does NOT allow any unauthorized key."),
    ],
    "security/auth.py": [
        ("não configurado. Defina no .env", "not configured. Set it in .env"),
        ("Operador não autenticado.", "Operator not authenticated."),
    ],
    "economy.py": [
        ("Transação não encontrada.", "Transaction not found."),
    ],
    "agents_store.py": [],
    "api/routes_replication.py": [],
    "api/routes_control.py": [],
    "api/routes_economy.py": [],
    "economic_core/business.py": [],
    "chain/readiness.py": [],
    "llm/mock_provider.py": [],
    "agent_core/auto_executor.py": [],
    "chain/broadcast.py": [],
    "economic_core/credits.py": [],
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
        if old and old in text:
            text = text.replace(old, new)
    if text != orig:
        p.write_text(text, encoding="utf-8")
        print(f"UPDATED {rel}")
    else:
        print(f"NO-CHANGE {rel}")
print("done")