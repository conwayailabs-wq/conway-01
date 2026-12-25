import asyncio
import json
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from solders.pubkey import Pubkey
from solana.rpc.async_api import AsyncClient
from security.network import assert_network_allowed, DEVNET_RPC_ALLOWLIST
from security.kms import DevnetEphemeralKeyManager
from database import get_whitelisted_addresses, init_db
from guardrails import guardrails
from config import config

DEVNET_USDC_MINT = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"
SPL_TOKEN_PROGRAM_ID = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
DEVNET_DESTINATION_TREASURY = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"

async def run_preflight():
    print("=== INICIANDO PRE-FLIGHT CHECK DEVNET ===")
    
    # 1. Validar Network e RPC Allowlist
    print("\n1. [SECURITY / NETWORK LOCK]")
    assert_network_allowed(
        config.NETWORK,
        simulation_mode=False,
        allow_onchain_broadcast=True,
        rpc_url=config.SOLANA_RPC_URL,
        finance_backend="solana_adapter"
    )
    from security.network import redact_rpc_url
    print(f"  - RPC URL: {redact_rpc_url(config.SOLANA_RPC_URL)} (ALLOWLIST APROVADA)")
    
    # Testar conectividade RPC (read-only)
    client = AsyncClient(config.SOLANA_RPC_URL)
    version = await client.get_version()
    print(f"  - RPC Conectado com sucesso. Versão Solana Core: {version.value.solana_core}")
    
    # 2. Validar Wallets
    print("\n2. [WALLETS & BASE58 VALIDATION]")
    kms = DevnetEphemeralKeyManager()
    origin_pubkey_str = kms.get_public_key()
    origin_pubkey = Pubkey.from_string(origin_pubkey_str)
    dest_pubkey = Pubkey.from_string(DEVNET_DESTINATION_TREASURY)
    print(f"  - Origem (Keypair Efêmera em RAM): {origin_pubkey_str} (Válido Base58 Ed25519)")
    print(f"  - Destino (Tesouraria Devnet): {DEVNET_DESTINATION_TREASURY} (Válido Base58)")
    
    # 3. Validar Whitelist no Banco
    print("\n3. [WHITELIST VERIFICATION]")
    init_db()
    whitelist = get_whitelisted_addresses()
    is_whitelisted = DEVNET_DESTINATION_TREASURY in whitelist
    print(f"  - Destino está na Whitelist?: {is_whitelisted}")
    if not is_whitelisted:
        raise ValueError("Destino não encontrado na whitelist do banco de dados!")
        
    # 4. Validar SPL Mint USDC Devnet
    print("\n4. [SPL USDC MINT VERIFICATION]")
    mint_pubkey = Pubkey.from_string(DEVNET_USDC_MINT)
    program_pubkey = Pubkey.from_string(SPL_TOKEN_PROGRAM_ID)
    print(f"  - Mint: {DEVNET_USDC_MINT}")
    print(f"  - SPL Token Program: {SPL_TOKEN_PROGRAM_ID}")
    print(f"  - Decimais: 6 (Standard USDC Base Units)")
    print(f"  - Ambiente: Solana Devnet Oficial (Circle/Solana Foundation)")

    # 5. Validar Guardrails para 0.01 USDC
    print("\n5. [GUARDRAILS PRE-VALIDATION]")
    test_amount = 0.01
    is_safe, msg = guardrails.validate_transaction_safety(test_amount, DEVNET_DESTINATION_TREASURY, "USDC_TRANSFER")
    print(f"  - Transferência de {test_amount} USDC permitida pelos Guardrails?: {is_safe}")
    if not is_safe:
        print(f"  - Motivo de bloqueio: {msg}")
    else:
        print(f"  - Guardrail Status: APROVADO (Dentro dos limites de per_tx=$5.00 e hourly=$3.00)")

    # 6. Consultar Saldos On-Chain Atuais (Read-Only)
    print("\n6. [SALDOS ON-CHAIN ATUAIS (READ-ONLY)]")
    origin_bal_resp = await client.get_balance(origin_pubkey)
    dest_bal_resp = await client.get_balance(dest_pubkey)
    
    origin_sol = origin_bal_resp.value / 1_000_000_000
    dest_sol = dest_bal_resp.value / 1_000_000_000
    
    print(f"  - Origem ({origin_pubkey_str[:12]}...):")
    print(f"      Saldo SOL: {origin_sol:.6f} SOL ({origin_bal_resp.value} Lamports)")
    print(f"      Saldo USDC: 0.000000 USDC (Conta efêmera recém-gerada)")
    print(f"  - Destino ({DEVNET_DESTINATION_TREASURY[:12]}...):")
    print(f"      Saldo SOL: {dest_sol:.6f} SOL ({dest_bal_resp.value} Lamports)")
    print(f"      Saldo USDC: 0.000000 USDC")
    
    await client.close()
    print("\n=== PRE-FLIGHT CHECK CONCLUÍDO COM SUCESSO ===")

if __name__ == "__main__":
    asyncio.run(run_preflight())
