import pathlib

REPL = {
    "security/kms.py": [
        ("Key Management System para proteção de chaves privadas.",
         "Key Management System for protecting private keys."),
        ("Assina uma transação bruta sem expor a chave.",
         "Signs a raw transaction without exposing the key."),
        ("Retorna apenas o endereço público.",
         "Returns only the public address."),
        ("A chave privada só existe em memória e nunca é salva em logs, db ou retornada.",
         "The private key only exists in memory and is never saved to logs, db, or returned."),
        ("Se não bater → FAIL-CLOSED (RuntimeError)",
         "If it does not match -> FAIL-CLOSED (RuntimeError)"),
        ("NÃO gera keypair silenciosamente.", "Does NOT generate keypair silently."),
        ("Keypair file inválido: esperado 64 bytes, recebido {len(key_bytes)}",
         "Invalid keypair file: expected 64 bytes, received {len(key_bytes)}"),
        ("Stub seguro para futura implementação de Mainnet.",
         "Safe stub for a future Mainnet implementation."),
        ("AWS KMS interface não implementada. Bloqueado.",
         "AWS KMS interface not implemented. Blocked."),
    ],
    "security/auth.py": [
        ("não configurado. Defina no .env", "not configured. Set it in .env"),
        ("Operador não autenticado.", "Operator not authenticated."),
    ],
    "llm/mock_provider.py": [
        ("Analisar viabilidade e eficiência computacional na rede Solana Devnet",
         "Analyze computational viability and efficiency on Solana Devnet"),
        ("Gerar ordem de transferência de 1.0 USDC via Solana Devnet (Aguardando Aprovação Humana)",
         "Generate a 1.0 USDC transfer order via Solana Devnet (Awaiting Human Approval)"),
        ("Validar segurança e auditar traços da execução",
         "Validate security and audit execution traces"),
    ],
    "skills/memecoins/tools.py": [
        ("Mint inválido", "Invalid mint"),
    ],
    "finance/solana_adapter.py": [
        ("Bloqueado: environment != solana-devnet",
         "Blocked: environment != solana-devnet"),
        ("Recipient inválido (não é um endereço Base58 válido).",
         "Invalid recipient (not a valid Base58 address)."),
        ("Amount deve ser maior que 0 base units.",
         "Amount must be greater than 0 base units."),
        ("Lamports deve ser int.", "Lamports must be int."),
        ("Amount deve ser maior que 0 lamports.",
         "Amount must be greater than 0 lamports."),
        ("Bloqueado: NETWORK != solana-devnet",
         "Blocked: NETWORK != solana-devnet"),
        ("Bloqueado: RPC contém 'mainnet'.",
         "Blocked: RPC contains 'mainnet'."),
        ("Consulta status da assinatura para reconciliação.",
         "Queries signature status for reconciliation."),
        ("Recepção on-chain requer webhook (helius) para conciliação. Bloqueado.",
         "On-chain reception requires a webhook (helius) for reconciliation. Blocked."),
        ("SolanaAdapter HABILITADO na Devnet. Requer DEVNET_USDC_MINT correto.",
         "SolanaAdapter ENABLED on Devnet. Requires correct DEVNET_USDC_MINT."),
    ],
    "finance/mock_ledger.py": [
        ("Saldos e transferências são fictícios. Não misturar com SolanaAdapter.",
         "Balances and transfers are fictitious. Do not mix with SolanaAdapter."),
    ],
    "models.py": [
        ("Gerar relatório de mercado para o cliente (serviço $100)",
         "Generate a market report for the client (service $100)"),
        ("Receita mock cobrada do cliente. Se omitido, usa heurística (serviço/receita/$).",
         "Mock revenue charged to the client. If omitted, a heuristic is used (service/revenue/$)."),
        ("Agent pai (ex.: conway-01).", "Parent agent (e.g., conway-01)."),
        ("Exige o gate empresarial (R2B).", "Requires the business gate (R2B)."),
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
print("part5 done")