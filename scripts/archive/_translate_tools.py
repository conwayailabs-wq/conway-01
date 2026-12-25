import pathlib

pairs = [
    ('"Executa analises estatisticas, metricas financeiras ou IA."',
     '"Runs statistical analyses, financial metrics, or AI."'),
    ('target = args.get("target", "dados da tarefa")',
     'target = args.get("target", "task data")'),
    ('result = f"[DataAnalysis] Analise concluida para {target}: Eficiencia computacional 98.4%, custo estimado de gas minimizado na rede Solana."',
     'result = f"[DataAnalysis] Analysis completed for {target}: computational efficiency 98.4%, estimated gas cost minimized on the Solana network."'),
    ('"Executa scripts de codigo e valida resultados."',
     '"Runs code scripts and validates results."'),
    ("result = f\"[CodeExecutor] Script '{script}' executado com SUCESSO (Exit Code: 0, 0 erros encontrados).\"",
     "result = f\"[CodeExecutor] Script '{script}' executed successfully (Exit Code: 0, 0 errors found).\""),
    ('"Prepara uma transferencia de USDC na Solana Devnet."',
     '"Prepares a USDC transfer on Solana Devnet."'),
    ('log_audit("SECURITY_BLOCKED", "ERROR", f"Transferencia bloqueada pelas travas de seguranca: {msg}")',
     'log_audit("SECURITY_BLOCKED", "ERROR", f"Transfer blocked by the safety guards: {msg}")'),
    ('return f"[SolanaUSDCTransfer ERROR] Transferencia BLOQUEADA: {msg}", self.estimated_cost',
     'return f"[SolanaUSDCTransfer ERROR] Transfer BLOCKED: {msg}", self.estimated_cost'),
    ("f\"[SolanaUSDCTransfer STAGED] Transacao #{tx['id']} criada: {amount} USDC -> {recipient[:14]}...\\n\"",
     "f\"[SolanaUSDCTransfer STAGED] Transaction #{tx['id']} created: {amount} USDC -> {recipient[:14]}...\\n\""),
    ('f"STATUS: PENDING_APPROVAL. Requer aprovacao do operador humano no Dashboard antes da emissao on-chain."',
     'f"STATUS: PENDING_APPROVAL. Requires human operator approval in the Dashboard before on-chain emission."'),
]

f = pathlib.Path("tools.py")
c = f.read_text(encoding="utf-8", errors="replace")
orig = c
for old, new in pairs:
    if old in c:
        c = c.replace(old, new)
        print("OK:", old[:60])
    else:
        print("MISS:", old[:60])
if c != orig:
    f.write_text(c, encoding="utf-8")
print("done")