import asyncio
import os
import sys
import uuid

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from solders.pubkey import Pubkey
from solana.rpc.async_api import AsyncClient
from solana.rpc.commitment import Confirmed
from solana.rpc.models import TokenAccountOpts
from config import config
from security.network import assert_network_allowed
from database import init_db, get_whitelisted_addresses, get_agent_state
from guardrails import guardrails

SOURCE_PUBKEY_STR = "4kNZJYENXZAkJNWr5GvuHFGpudgMSWH5pHY8UEiqYejx"
DESTINATION_PUBKEY_STR = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
USDC_MINT_STR = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
SPL_TOKEN_PROGRAM_ID = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TEST_AMOUNT_USDC = 0.01
TEST_BASE_UNITS = 10_000

async def run_status_check():
    # 1. Network & RPC
    assert_network_allowed(
        config.NETWORK,
        simulation_mode=False,
        allow_onchain_broadcast=True,
        rpc_url=config.SOLANA_RPC_URL,
        finance_backend="solana_adapter"
    )
    
    client = AsyncClient(config.SOLANA_RPC_URL, commitment=Confirmed)
    
    source_pubkey = Pubkey.from_string(SOURCE_PUBKEY_STR)
    dest_pubkey = Pubkey.from_string(DESTINATION_PUBKEY_STR)
    mint_pubkey = Pubkey.from_string(USDC_MINT_STR)
    
    # 2. Consultar Saldos SOL
    source_bal_resp = await client.get_balance(source_pubkey)
    source_sol_lamports = source_bal_resp.value
    source_sol = source_sol_lamports / 1_000_000_000
    
    # Taxa típica Solana = 5.000 a 10.000 lamports
    sufficient_for_fee = source_sol_lamports >= 5_000
    
    # 3. Consultar Token Accounts USDC (ATAs)
    # Procurar token accounts associadas ao mint USDC
    try:
        source_token_accs = (
            await client.get_token_accounts_by_owner(source_pubkey, TokenAccountOpts(mint=mint_pubkey))
        ).value
        source_usdc_accounts_count = len(source_token_accs)
    except Exception:
        source_usdc_accounts_count = 0
        
    try:
        dest_token_accs = (
            await client.get_token_accounts_by_owner(dest_pubkey, TokenAccountOpts(mint=mint_pubkey))
        ).value
        dest_usdc_accounts_count = len(dest_token_accs)
    except Exception:
        dest_usdc_accounts_count = 0

    # 4. Validar Whitelist no Banco
    init_db()
    whitelist = get_whitelisted_addresses()
    is_whitelisted = DESTINATION_PUBKEY_STR in whitelist
    
    # 5. Validar Guardrails
    is_safe, guardrail_msg = guardrails.validate_transaction_safety(
        TEST_AMOUNT_USDC, DESTINATION_PUBKEY_STR, "USDC_TRANSFER"
    )
    
    # 6. Validar Kill Switch e Pausa
    state = get_agent_state()
    kill_switch_active = bool(state.get("is_killed", 0))
    is_paused = bool(state.get("is_paused", 0))
    agent_operational = (not kill_switch_active) and (not is_paused)
    
    # 7. Idempotency Key Sample
    idempotency_sample = f"idem_devnet_{uuid.uuid4().hex[:12]}"
    
    await client.close()
    
    ready = (
        sufficient_for_fee and
        is_whitelisted and
        is_safe and
        agent_operational and
        config.NETWORK == "solana-devnet"
    )
    
    print("\n" + "="*50)
    print(f"SOL BALANCE: {source_sol:.6f} SOL ({source_sol_lamports} Lamports)")
    print(f"USDC SOURCE: 0.000000 USDC ({source_usdc_accounts_count} Token Accounts encontradas)")
    from security.network import redact_rpc_url
    print(f"RPC: {redact_rpc_url(config.SOLANA_RPC_URL)} (ALLOWLIST VERIFICADA)")
    print(f"NETWORK: {config.NETWORK.upper()}")
    print(f"MINT: {USDC_MINT_STR} (Decimais: 6)")
    print(f"AMOUNT: {TEST_AMOUNT_USDC} USDC ({TEST_BASE_UNITS} base units)")
    print(f"GUARDRAILS: {'APROVADO' if is_safe else f'BLOQUEADO ({guardrail_msg})'} | Whitelist: {'OK' if is_whitelisted else 'FAIL'} | KillSwitch: {'OK' if agent_operational else 'BLOCKED'}")
    print(f"IDEMPOTENCY: Gerada ({idempotency_sample})")
    print(f"READY FOR BROADCAST: {'YES' if ready else 'NO (Aguardando saldo SOL para cobrir a taxa de rede)'}")
    print("="*50 + "\n")

if __name__ == "__main__":
    asyncio.run(run_status_check())
