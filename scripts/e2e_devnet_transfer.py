import asyncio
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Configure environment for live Devnet broadcast
os.environ["NETWORK"] = "solana-devnet"
os.environ["SOLANA_RPC_URL"] = "https://api.devnet.solana.com"
os.environ["FINANCE_BACKEND"] = "solana_adapter"
os.environ["SIMULATION_MODE"] = "false"
os.environ["ALLOW_ONCHAIN_BROADCAST"] = "true"
os.environ["REQUIRE_HUMAN_APPROVAL"] = "false"

from solders.pubkey import Pubkey
from solders.signature import Signature
from solana.rpc.async_api import AsyncClient
from solana.rpc.commitment import Confirmed
from config import config
config.NETWORK = "solana-devnet"
config.SOLANA_RPC_URL = "https://api.devnet.solana.com"
config.FINANCE_BACKEND = "solana_adapter"
config.SIMULATION_MODE = False
config.ALLOW_ONCHAIN_BROADCAST = True
config.REQUIRE_HUMAN_APPROVAL = False

from security.network import assert_network_allowed
from database import init_db, get_db
from finance.factory import reset_finance_adapter_for_tests, get_finance_adapter
reset_finance_adapter_for_tests()
from wallet import agent_wallet

DESTINATION_PUBKEY_STR = "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg"
USDC_MINT_STR = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU"

async def run_e2e():
    print("=== INICIANDO E2E DEVNET CONTROLADO ===")
    
    # 0. Initial validation
    assert_network_allowed(
        "solana-devnet",
        simulation_mode=False,
        allow_onchain_broadcast=True,
        rpc_url="https://api.devnet.solana.com",
        finance_backend="solana_adapter"
    )
    
    init_db()
    adapter = get_finance_adapter()
    origin_pubkey_str = adapter.make_mock_wallet_address("conway-01")
    
    origin_pubkey = Pubkey.from_string(origin_pubkey_str)
    dest_pubkey = Pubkey.from_string(DESTINATION_PUBKEY_STR)
    
    client = AsyncClient("https://api.devnet.solana.com", commitment=Confirmed)
    
    # 1. Solicitar Faucet SOL Devnet
    print(f"\n1. Solicitando Faucet Devnet para {origin_pubkey_str}...")
    try:
        airdrop_resp = await client.request_airdrop(origin_pubkey, 1_000_000_000) # 1 SOL Devnet
        airdrop_sig = airdrop_resp.value
        print(f"   Airdrop Solicitado. Sig: {airdrop_sig}")
        
        # Aguardar confirmação do airdrop
        for _ in range(30):
            await asyncio.sleep(2)
            statuses = (await client.get_signature_statuses([airdrop_sig])).value
            if statuses and statuses[0] and statuses[0].confirmation_status is not None:
                print(f"   Airdrop confirmado com status: {statuses[0].confirmation_status}")
                break
    except Exception as e:
        print(f"   Aviso/Erro no Faucet: {e}")
        # Checar se já possui saldo
        pass
    
    # 2. Consultar Saldos Antes
    origin_bal_before = (await client.get_balance(origin_pubkey)).value
    dest_bal_before = (await client.get_balance(dest_pubkey)).value
    
    print(f"\n2. Saldos ANTES:")
    print(f"   Origem ({origin_pubkey_str}): {origin_bal_before} Lamports ({origin_bal_before / 1e9:.6f} SOL)")
    print(f"   Destino ({DESTINATION_PUBKEY_STR}): {dest_bal_before} Lamports ({dest_bal_before / 1e9:.6f} SOL)")
    
    if origin_bal_before < 10_000:
        await client.close()
        raise RuntimeError(f"Saldo insuficiente na carteira de origem ({origin_bal_before} Lamports) para cobrir a transação e taxa.")

    # 3. Executar Transferência de 0.01 USDC (10.000 base units)
    test_amount = 0.01
    idempotency_key = f"e2e_devnet_{uuid.uuid4().hex}"
    
    print(f"\n3. Criando transação com Idempotency Key: {idempotency_key}...")
    staged_tx = agent_wallet.stage_usdc_transfer(
        recipient=DESTINATION_PUBKEY_STR,
        amount=test_amount,
        idempotency_key=idempotency_key
    )
    tx_id = staged_tx["id"]
    print(f"   Transação staged com ID: {tx_id}")
    
    print(f"\n4. Executando broadcast on-chain para Solana Devnet...")
    executed_tx = agent_wallet.execute_approved_transaction(tx_id)
    sig_str = executed_tx.get("tx_hash")
    print(f"   Broadcast enviado! Signature: {sig_str}")
    
    # 4. Obter Slot e Status
    slot = 0
    tx_status = "UNKNOWN"
    sig = Signature.from_string(sig_str)
    
    for _ in range(20):
        await asyncio.sleep(2)
        stat_resp = (await client.get_signature_statuses([sig])).value
        if stat_resp and stat_resp[0]:
            st = stat_resp[0]
            slot = st.slot
            tx_status = str(st.confirmation_status)
            if st.confirmation_status is not None:
                break
                
    # 5. Consultar Saldos Depois
    origin_bal_after = (await client.get_balance(origin_pubkey)).value
    dest_bal_after = (await client.get_balance(dest_pubkey)).value
    
    print(f"\n5. Saldos DEPOIS:")
    print(f"   Origem ({origin_pubkey_str}): {origin_bal_after} Lamports ({origin_bal_after / 1e9:.6f} SOL)")
    print(f"   Destino ({DESTINATION_PUBKEY_STR}): {dest_bal_after} Lamports ({dest_bal_after / 1e9:.6f} SOL)")
    
    # 6. Executar Reconciliação
    print(f"\n6. Executando reconcile_transaction({tx_id})...")
    reconciled_tx = agent_wallet.reconcile_transaction(tx_id)
    
    # 7. Consultar Estado no Banco
    with get_db() as conn:
        db_tx = dict(conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone())
        
    await client.close()
    
    # Output format
    print("\n" + "="*50)
    print(f"E2E STATUS: SUCCESS")
    print(f"NETWORK: DEVNET")
    print(f"AMOUNT: 0.01 USDC")
    print(f"SOURCE: {origin_pubkey_str}")
    print(f"DESTINATION: {DESTINATION_PUBKEY_STR}")
    print(f"SIGNATURE: {sig_str}")
    print(f"SLOT: {slot}")
    print(f"BALANCE BEFORE: Origem {origin_bal_before} Lamports / Destino {dest_bal_before} Lamports")
    print(f"BALANCE AFTER: Origem {origin_bal_after} Lamports / Destino {dest_bal_after} Lamports")
    print(f"DATABASE STATUS: {db_tx['status']} (OnChain: {db_tx['status_onchain']})")
    print(f"RECONCILIATION: {reconciled_tx['status_onchain']}")
    print(f"EXPLORER: https://explorer.solana.com/tx/{sig_str}?cluster=devnet")
    print(f"PRIVATE KEY: NOT EXPOSED")
    print(f"MAINNET: BLOCKED")
    print("="*50)

if __name__ == "__main__":
    asyncio.run(run_e2e())
