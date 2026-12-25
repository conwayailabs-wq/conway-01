import pathlib

REPL = {
    "agent.py": [
        ('"enviar", "transferir", "send", "transfer"', '"send", "transfer"'),
        ("Alerta de Sobrevivência Conway: Energia ou saldo zerado! Agente precisando de recarga.",
         "Conway Survival Alert: Energy or balance at zero! Agent needs recharge."),
        ("1. WebScraperTool: Coleta dados e informações. Estimated cost: 0.01",
         "1. WebScraperTool: Collects data and information. Estimated cost: 0.01"),
        ("2. DataAnalysisTool: Executa análises. Estimated cost: 0.02",
         "2. DataAnalysisTool: Runs analyses. Estimated cost: 0.02"),
        ("3. CodeExecutorTool: Executa código. Estimated cost: 0.03",
         "3. CodeExecutorTool: Runs code. Estimated cost: 0.03"),
        ("4. SolanaUSDCTransferTool: Transfere USDC. Estimated cost: amount + 0.005",
         "4. SolanaUSDCTransferTool: Transfers USDC. Estimated cost: amount + 0.005"),
        ("Agente pausado ou desativado. Execução interrompida.",
         "Agent paused or deactivated. Execution interrupted."),
        ("Execução interrompida por excesso de custo (Hard Stop).",
         "Execution interrupted by cost overrun (Hard Stop)."),
        ("Erro: Ferramenta '{tool_name}' não encontrada.",
         "Error: Tool '{tool_name}' not found."),
        ("Erro na execução da etapa: {str(e)}",
         "Error executing step: {str(e)}"),
        ("Policy Engine negou autorização para {task_id}",
         "Policy Engine denied authorization for {task_id}"),
    ],
    "wallet.py": [
        ("Amount deve ser numérico.", "Amount must be numeric."),
        ("Amount inválido (NaN ou Inf).", "Invalid amount (NaN or Inf)."),
        ("Precisão inválida. USDC tem máximo de 6 casas decimais.",
         "Invalid precision. USDC allows at most 6 decimal places."),
        ("Recipient inválido. Deve ser um endereço Base58 válido da Solana.",
         "Invalid recipient. Must be a valid Solana Base58 address."),
        ("Conflito de idempotência: mesma chave com parâmetros diferentes.",
         "Idempotency conflict: same key with different parameters."),
        ("Transaction bloqueada na aprovação: ",
         "Transaction blocked during approval: "),
        ("Transaction já processada (não está em PENDING).",
         "Transaction already processed (not in PENDING state)."),
        ("# Agora realiza o broadcast fora da transação de BD",
         "# Perform the broadcast outside the DB transaction"),
        ("# Após sucesso no broadcast, marca como COMPLETED/CONFIRMED",
         "# After successful broadcast, mark as COMPLETED/CONFIRMED"),
        ("# Sem assinatura conhecida após queda em SUBMITTED:",
         "# No known signature after crash in SUBMITTED:"),
        ("# Entra em estado de reconciliação indeterminada exigindo intervenção segura.",
         "# Enters indeterminate reconciliation state requiring safe intervention."),
    ],
    "main.py": [
        ("Agente está pausado ou desativado. Retome o agente para enviar tarefas.",
         "Agent is paused or deactivated. Resume the agent to submit tasks."),
        ("Agente desativado. Impossível aprovar transações.",
         "Agent deactivated. Cannot approve transactions."),
        ("FUND_CHILD aprovado mas nenhum filho corresponde ao destinatário",
         "FUND_CHILD approved but no child matches the recipient"),
        ("Falha ao creditar filho após aprovação da tx",
         "Failed to credit child after approving tx"),
        ("Transação #{req.transaction_id} APROVADA E PROCESSADA pelo operador.",
         "Transaction #{req.transaction_id} APPROVED AND PROCESSED by the operator."),
        ("Transação {req.transaction_id} aprovada (",
         "Transaction {req.transaction_id} approved ("),
        ("Transação já executada não pode ser rejeitada.",
         "Transaction already executed cannot be rejected."),
        ("[SolanaUSDCTransfer REJECTED] Transação {req.transaction_id} rejeitada pelo operador humano.",
         "[SolanaUSDCTransfer REJECTED] Transaction {req.transaction_id} rejected by the human operator."),
        ("Transação #{req.transaction_id} REJEITADA pelo operador humano.",
         "Transaction #{req.transaction_id} REJECTED by the human operator."),
        ("Demo criada. Aprove manualmente a transação no dashboard para continuar.",
         "Demo created. Approve the transaction manually in the dashboard to continue."),
        ("Tarefa {task_id} auto-retomada após aprovação.",
         "Task {task_id} auto-resumed after approval."),
        ("Nenhuma tarefa com etapas pendentes encontrada.",
         "No task with pending steps found."),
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
print("part2 done")