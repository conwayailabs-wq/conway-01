import pathlib

# Update test assertions that match the (now English) production messages.
EDITS = {
    "tests/test_agent.py": [
        ('assert "BLOQUEADA" in last["output"]',
         'assert "BLOCKED" in last["output"]'),
        ('assert "PAUSADO" in msg or "BLOQUEIO" in msg',
         'assert "PAUSED" in msg or "SECURITY BLOCK" in msg or "BLOCK" in msg'),
    ],
    "tests/test_network_lock.py": [
        ('match="MAINNET BLOQUEADA"', 'match="MAINNET BLOCKED"'),
        ('match="MAINNET BLOQUEADA|RPC de Mainnet bloqueado"',
         'match="MAINNET BLOCKED|Mainnet RPC blocked"'),
        ('match="não autorizado para Devnet"', 'match="not allowed for Devnet"'),
    ],
    "tests/test_phase19b_human_approval_ui_forensics.py": [
        ('assert "não encontrada" in resp.json().get("detail", "").lower() or "not found" in resp.json().get("detail", "").lower()',
         'assert "not found" in resp.json().get("detail", "").lower()'),
    ],
    "tests/test_phase20_devnet_autonomy.py": [
        ('match="não autorizado"', 'match="not authorized"'),
    ],
    "tests/test_phase21c_devnet_real_backend_preparation.py": [
        ('match="MAINNET BLOQUEADA"', 'match="MAINNET BLOCKED"'),
        ('match="Mainnet bloqueado|MAINNET BLOQUEADA"',
         'match="Mainnet blocked|MAINNET BLOCKED"'),
    ],
    "tests/test_phase21d_devnet_wallet_preflight.py": [
        ('match="Mainnet bloqueado|MAINNET BLOQUEADA"',
         'match="Mainnet blocked|MAINNET BLOCKED"'),
        ('match="RPC não autorizada|Mainnet bloqueado|MAINNET BLOQUEADA"',
         'match="RPC not authorized|Mainnet blocked|MAINNET BLOCKED"'),
        ('match="RPC Endpoint desconhecido|RPC não autorizada|Mainnet bloqueado|MAINNET BLOQUEADA"',
         'match="Unknown RPC endpoint|RPC not authorized|Mainnet blocked|MAINNET BLOCKED"'),
        ('match="Mainnet bloqueado|MAINNET BLOQUEADA|A Autonomia só é permitida n',
         'match="Mainnet blocked|MAINNET BLOCKED|Autonomy is only allowed on the DEVNET network"'),
    ],
    "tests/test_phase21f_explicit_devnet_autonomy.py": [
        ('assert "Kill Switch" in msg or "DESATIVADO" in msg or "BLOQUEIO" in msg',
         'assert "Kill Switch" in msg or "DEACTIVATED" in msg or "SECURITY BLOCK" in msg or "BLOCK" in msg'),
        ('assert "whitelist" in msg.lower() or "não autorizado" in msg.lower()',
         'assert "whitelist" in msg.lower() or "not authorized" in msg.lower()'),
    ],
    "tests/test_phase18c_security_gate.py": [
        ('assert \'raise SolanaAdapterError("Bloqueado: RPC contém \'mainnet\'.")\' in confirm_func',
         'assert \'raise SolanaAdapterError("Blocked: RPC contains \'mainnet\'.")\' in confirm_func'),
    ],
    "tests/test_phase18e1_controlled_devnet_preflight.py": [
        ('assert "Recipient inválido" in sol_builder',
         'assert "Invalid recipient" in sol_builder'),
    ],
    "tests/test_api.py": [
        ('assert "pausado" in detail or "bloqueada" in detail',
         'assert "paused" in detail or "blocked" in detail'),
    ],
}

for rel, pairs in EDITS.items():
    p = pathlib.Path(rel)
    if not p.exists():
        print(f"MISSING {rel}")
        continue
    c = p.read_text(encoding="utf-8", errors="replace")
    orig = c
    for old, new in pairs:
        if old in c:
            c = c.replace(old, new)
            print(f"OK {rel}: {old[:50]}")
        else:
            print(f"MISS {rel}: {old[:50]}")
    if c != orig:
        p.write_text(c, encoding="utf-8")
print("done")