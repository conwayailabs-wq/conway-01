"""Translate remaining Portuguese runtime strings to English (exact replacements)."""
import pathlib

REPLACEMENTS = {
    "agent.py": [
        ('f"Nova tarefa criada: {prompt} ({len(steps_data)} etapas, est. ${total_est:.3f}, fee mock {fee_str})"',
         'f"New task created: {prompt} ({len(steps_data)} steps, est. ${total_est:.3f}, mock fee {fee_str})"'),
        ('"Tarefa {task_id} CONCLUÍDA COM SUCESSO!"', '"Task {task_id} COMPLETED SUCCESSFULLY!"'),
    ],
    "agents_store.py": [
        ('f"Agente {agent_id} ({name}) criado com wallet mock."', 'f"Agent {agent_id} ({name}) created with mock wallet."'),
    ],
    "economy.py": [
        ('"Valor de saque deve ser positivo."', '"Withdrawal amount must be positive."'),
    ],
    "execute_phase21e.py": [
        ('"Fluxo interrompido no STAGE (Phase 6) porque REQUIRE_HUMAN_APPROVAL continua ativo e o bypass programático não foi ativado."',
         '"Flow interrupted at STAGE (Phase 6) because REQUIRE_HUMAN_APPROVAL is still active and programmatic bypass was not enabled."'),
    ],
    "execute_phase21f.py": [
        ('"ABORT: Status não é READY."', '"ABORT: Status is not READY."'),
    ],
    "external_payment_sim.py": [
        ('f"Enviando {AMOUNT} USDC para a tesouraria com MEMO \'{INVOICE_ID}\'..."',
         'f"Sending {AMOUNT} USDC to treasury with MEMO \'{INVOICE_ID}\'..."'),
        ('"PAGAMENTO ENVIADO COM SUCESSO!"', '"PAYMENT SENT SUCCESSFULLY!"'),
    ],
    "find_original.py": [
        ("'Erro na busca: {e}'", "'Search error: {e}'"),
    ],
    "main.py": [
        ('"Falha ao aplicar saque de lucro na tx {req.transaction_id}: {wd_exc}"',
         '"Failed to apply profit withdrawal on tx {req.transaction_id}: {wd_exc}"'),
        ('"Analisar mercado e enviar 2 USDC para o parceiro"', '"Analyze market and send 2 USDC to the partner"'),
    ],
    "replication.py": [
        ('f"Limite de {cap_children} filhos ativos atingido para o progenitor."',
         'f"Active children cap of {cap_children} reached for parent agent."'),
        ('"Valor de funding deve ser positivo."', '"Funding amount must be positive."'),
    ],
    "tools.py": [
        ("f\"[WebScraper] Dados coletados para '{query}': Cotacao USDC/SOL estavel, taxas medias Devnet: 0.000005\"",
         "f\"[WebScraper] Data collected for '{query}': USDC/SOL quote stable, average Devnet fees: 0.000005\""),
    ],
    "agent_core/llm_adapter.py": [
        ("# A key precisa ser consistente com o endpoint. O operador pode ter uma",
         "# The key must be consistent with the endpoint. The operator may have a"),
    ],
    "api/routes_control.py": [
        ('"Agente pausado com sucesso."', '"Agent paused successfully."'),
        ('"Agente retomado com sucesso."', '"Agent resumed successfully."'),
        ('"EMERGÊNCIA: KILL SWITCH ACIONADO PELO OPERADOR HUMANO!"', '"EMERGENCY: KILL SWITCH TRIGGERED BY HUMAN OPERATOR!"'),
    ],
    "audit/hash_chain.py": [
        ('"Nenhum log para verificar."', '"No logs to verify."'),
    ],
    "chain/rpc.py": [
        ('"RPC deve usar HTTPS."', '"RPC must use HTTPS."'),
    ],
    "economic_core/business.py": [
        ('"empresa precisa cortar custos antes de expandir."', '"the company must cut costs before expanding."'),
        ('"budgets reduzidos para {SURVIVAL_BUDGET_FACTOR:.0%} "', '"budgets reduced to {SURVIVAL_BUDGET_FACTOR:.0%} "'),
    ],
    "economic_core/credits.py": [
        ('"Valor de topup deve ser positivo."', '"Topup amount must be positive."'),
        ('"USDC insuficiente para bootstrap"', '"Insufficient USDC for bootstrap"'),
    ],
    "finance/solana_adapter.py": [
        ('"""SolanaAdapter — real-chain SPL Token broadcast para Devnet."""',
         '"""SolanaAdapter — real-chain SPL Token broadcast for Devnet."""'),
        ('"Amount deve ser maior que 0."', '"Amount must be greater than 0."'),
    ],
    "llm/mock_provider.py": [
        ("f\"Coletar dados de contexto para: '{user_prompt}'\"", "f\"Collect context data for: '{user_prompt}'\""),
    ],
}

root = pathlib.Path(".")
total = 0
for rel, pairs in REPLACEMENTS.items():
    p = root / rel
    if not p.exists():
        print(f"MISSING: {rel}")
        continue
    text = p.read_text(encoding="utf-8")
    changed = False
    for old, new in pairs:
        if old in text:
            text = text.replace(old, new)
            changed = True
            total += 1
        # else: already translated or different quoting
    if changed:
        p.write_text(text, encoding="utf-8")
        print(f"OK: {rel}")
    else:
        print(f"no-change: {rel}")
print(f"TOTAL replacements: {total}")
