import os
import sys
import asyncio
import time
from dotenv import load_dotenv

load_dotenv()

# Apply Phase 21E Overrides temporarily
os.environ["FINANCE_BACKEND"] = "solana"
os.environ["DEVNET_AUTONOMY_ENABLED"] = "true"
os.environ["ALLOW_ONCHAIN_BROADCAST"] = "true"
os.environ["SIMULATION_MODE"] = "false"
# Note: REQUIRE_HUMAN_APPROVAL is explicitly NOT overridden

from config import config
from wallet import agent_wallet
from agents_store import get_agent, update_agent, DEFAULT_AGENT_ID
from security.network import assert_devnet_autonomy_allowed
from finance.factory import get_finance_adapter

DESTINATION = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
AMOUNT = 0.001
ASSET = "SOL"
LAMPORTS = 1_000_000

print("=== FASE 1: CONFIGURATION GATE ===")
if config.NETWORK != "solana-devnet":
    print("ABORT: NETWORK != solana-devnet")
    sys.exit(1)
if config.SOLANA_RPC_URL != "https://api.devnet.solana.com":
    print("ABORT: RPC != Devnet")
    sys.exit(1)
if "mainnet" in config.SOLANA_RPC_URL.lower() or "mainnet" in config.NETWORK.lower():
    print("ABORT: Mainnet detetada")
    sys.exit(1)

print(f"FINANCE_BACKEND: {os.getenv('FINANCE_BACKEND')}")
print(f"DEVNET_AUTONOMY_ENABLED: {config.DEVNET_AUTONOMY_ENABLED}")
print(f"ALLOW_ONCHAIN_BROADCAST: {config.ALLOW_ONCHAIN_BROADCAST}")
print(f"SIMULATION_MODE: {config.SIMULATION_MODE}")
print(f"REQUIRE_HUMAN_APPROVAL: {config.REQUIRE_HUMAN_APPROVAL}")

adapter = get_finance_adapter()
if adapter.kind.value != "solana_adapter":
    print("ABORT: Real backend not instantiated.")
    sys.exit(1)

print("\n=== FASE 2: SOURCE WALLET ===")
pubkey = adapter.key_manager.get_public_key()
print(f"PUBLIC_KEY: {pubkey}")
print(f"NETWORK: {config.NETWORK}")

print("\n=== FASE 3: BALANCE ===")
async def check_balance():
    from solana.rpc.async_api import AsyncClient
    from solders.pubkey import Pubkey
    client = AsyncClient(config.SOLANA_RPC_URL)
    resp = await client.get_balance(Pubkey.from_string(pubkey))
    await client.close()
    return resp.value

balance_lamports = asyncio.run(check_balance())
print(f"BALANCE: {balance_lamports / 1e9} SOL ({balance_lamports} lamports)")
FEE = 5000
if balance_lamports < (LAMPORTS + FEE):
    print("ABORT: INSUFFICIENT_DEVNET_BALANCE")
    sys.exit(1)

print("\n=== FASE 4: DESTINATION ===")
from solders.pubkey import Pubkey
try:
    dest_pubkey = Pubkey.from_string(DESTINATION)
    print("DESTINATION Base58: PASS")
    if str(dest_pubkey) == pubkey:
        print("ABORT: DESTINATION == SOURCE")
        sys.exit(1)
except Exception as e:
    print(f"ABORT: DESTINATION INVALID ({e})")
    sys.exit(1)

print("\n=== FASE 5: GUARDRAILS ===")
# Autonomy Gate check
try:
    assert_devnet_autonomy_allowed(config.NETWORK, config.DEVNET_AUTONOMY_ENABLED, config.SOLANA_RPC_URL)
    print("AUTONOMY GATE: PASS")
except Exception as e:
    print(f"ABORT: AUTONOMY GATE FAIL ({e})")
    sys.exit(1)

print("\n=== FASE 6: STAGE ===")
tx = agent_wallet.stage_sol_transfer(
    amount=AMOUNT,
    recipient=DESTINATION,
    idempotency_key="phase21e_test_1"
)
print(f"STAGED TX: {tx['id']} | STATUS: {tx['status']}")

if tx["status"] == "PENDING_APPROVAL":
    print("ABORT: HUMAN_APPROVAL_REQUIRED")
    print("Fluxo interrompido no STAGE (Phase 6) porque REQUIRE_HUMAN_APPROVAL continua ativo e o bypass programático global não é permitido.")
    sys.exit(0) # Exiting cleanly but abandoning the execution as per rules

# The code below will not execute if PENDING_APPROVAL
print("\n=== FASE 7: EXECUTION ===")
# ...
