import os
import sys
import asyncio
from dotenv import load_dotenv

load_dotenv()

print("=== FASE 1: CONFIGURATION ===")
from config import config

print(f"NETWORK: {config.NETWORK}")
print(f"FINANCE_BACKEND: {os.getenv('FINANCE_BACKEND')}")
print(f"SOLANA_RPC_URL: {config.SOLANA_RPC_URL}")
print(f"SECURITY_KEYPAIR_PATH: {os.getenv('SECURITY_KEYPAIR_PATH')}")
print(f"DEVNET_AUTONOMY_ENABLED: {config.DEVNET_AUTONOMY_ENABLED}")
print(f"ALLOW_ONCHAIN_BROADCAST: {config.ALLOW_ONCHAIN_BROADCAST}")
print(f"SIMULATION_MODE: {config.SIMULATION_MODE}")
print(f"REQUIRE_HUMAN_APPROVAL: {config.REQUIRE_HUMAN_APPROVAL}")

print("\n=== FASE 3: WALLET PREFLIGHT ===")
try:
    from security.kms import DevnetEphemeralKeyManager
    km = DevnetEphemeralKeyManager()
    pubkey = km.get_public_key()
    print("WALLET: READY")
    print(f"PUBLIC_KEY: {pubkey}")
    print("KEYPAIR_VALID: true")
except Exception as e:
    print(f"WALLET: NOT_READY ({e})")
    pubkey = None
    print("KEYPAIR_VALID: false")

print("\n=== FASE 4: RPC READ-ONLY ===")
async def fetch_rpc_data():
    if not pubkey:
        print("RPC_CONNECTIVITY: UNKNOWN")
        print("BALANCE_SOL: UNKNOWN")
        print("LATEST_BLOCKHASH_AVAILABLE: UNKNOWN")
        return None
    try:
        from solana.rpc.async_api import AsyncClient
        from solders.pubkey import Pubkey
        client = AsyncClient(config.SOLANA_RPC_URL)
        resp = await client.get_balance(Pubkey.from_string(pubkey))
        balance = resp.value
        blockhash_resp = await client.get_latest_blockhash()
        blockhash = blockhash_resp.value.blockhash
        await client.close()
        
        print("RPC_CONNECTIVITY: PASS")
        print(f"PUBLIC_KEY: {pubkey}")
        print(f"BALANCE_SOL: {balance / 1e9} ({balance} lamports)")
        print(f"LATEST_BLOCKHASH_AVAILABLE: PASS ({blockhash})")
        return balance
    except Exception as e:
        print(f"RPC_CONNECTIVITY: FAIL ({e})")
        return None

balance_lamports = asyncio.run(fetch_rpc_data())

print("\n=== FASE 5: DESTINATION PREFLIGHT ===")
destination = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
try:
    from solders.pubkey import Pubkey
    Pubkey.from_string(destination)
    if pubkey and destination == pubkey:
        print("DESTINATION: FAIL (source == destination)")
    else:
        print("DESTINATION: PASS")
except Exception as e:
    print(f"DESTINATION: FAIL ({e})")

print("\n=== FASE 6: AMOUNT PREFLIGHT ===")
amount = 0.001
lamports = 1_000_000
fee = 5000
if amount <= 0:
    print("AMOUNT: FAIL (amount <= 0)")
elif balance_lamports is not None and balance_lamports < (lamports + fee):
    print("AMOUNT: FAIL (INSUFFICIENT_DEVNET_BALANCE)")
elif balance_lamports is None:
    print("AMOUNT: FAIL (BALANCE_UNKNOWN)")
else:
    print("AMOUNT: PASS")
