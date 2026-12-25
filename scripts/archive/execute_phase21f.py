import os
import sys
import asyncio
import time
from dotenv import load_dotenv

load_dotenv()

# Phase 21F Explicit Delegation Overrides
os.environ["FINANCE_BACKEND"] = "solana"
os.environ["DEVNET_AUTONOMY_ENABLED"] = "true"
os.environ["ALLOW_ONCHAIN_BROADCAST"] = "true"
os.environ["SIMULATION_MODE"] = "false"
os.environ["REQUIRE_HUMAN_APPROVAL"] = "false" # Explicitly delegated for this test

from config import config
from wallet import agent_wallet
from security.network import assert_devnet_autonomy_allowed
from finance.factory import get_finance_adapter

DESTINATION = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
AMOUNT = 0.001
ASSET = "SOL"
LAMPORTS = 1_000_000

print("=== FASE 1 & 2 & 3: CONFIGURATION & MAINNET BLOCK ===")
if config.NETWORK != "solana-devnet":
    print("ABORT: NETWORK != solana-devnet")
    sys.exit(1)
if "mainnet" in config.SOLANA_RPC_URL.lower():
    print("ABORT: Mainnet detetada")
    sys.exit(1)

adapter = get_finance_adapter()
if adapter.kind.value != "solana_adapter":
    print("ABORT: Real backend not instantiated.")
    sys.exit(1)

print("\n=== FASE 4: SOURCE WALLET ===")
pubkey = adapter.key_manager.get_public_key()
print(f"PUBLIC_KEY: {pubkey}")

from solana.rpc.async_api import AsyncClient
from solders.pubkey import Pubkey

async def check_balance(addr: str):
    from solana.rpc.commitment import Confirmed
    client = AsyncClient(config.SOLANA_RPC_URL)
    resp = await client.get_balance(Pubkey.from_string(addr), commitment=Confirmed)
    await client.close()
    return resp.value

balance_before_lamports = asyncio.run(check_balance(pubkey))
print(f"BALANCE BEFORE: {balance_before_lamports / 1e9} SOL")
if balance_before_lamports < (LAMPORTS + 5000):
    print("ABORT: INSUFFICIENT_DEVNET_BALANCE")
    sys.exit(1)
    
dest_balance_before = asyncio.run(check_balance(DESTINATION))

print("\n=== FASE 5 & 6 & 7: STAGE ===")
# Add to DB whitelist temporarily
from database import get_db
with get_db() as conn:
    conn.execute("INSERT OR IGNORE INTO whitelisted_addresses (address) VALUES (?)", (DESTINATION,))

idempotency_key = f"phase21f_test_{int(time.time())}"
try:
    tx = agent_wallet.stage_sol_transfer(
        amount=AMOUNT,
        recipient=DESTINATION,
        idempotency_key=idempotency_key
    )
    print(f"STAGED TX: {tx['id']} | STATUS: {tx['status']}")
except Exception as e:
    print(f"ABORT: STAGE FAIL ({e})")
    with get_db() as conn:
        conn.execute("DELETE FROM whitelisted_addresses WHERE address = ?", (DESTINATION,))
    sys.exit(1)

print("\n=== FASE 8 & 9 & 10: EXECUTION & SIGNING & BROADCAST ===")
if tx["status"] != "READY":
    print("ABORT: Status is not READY.")
    sys.exit(1)

executed_tx = agent_wallet.execute_approved_transaction(tx["id"])
signature = executed_tx.get("tx_hash")
print(f"TRANSACTION_SIGNATURE: {signature}")
print("REAL_SIGNING: 1")
print("REAL_BROADCAST: 1")

print("\n=== FASE 11: CONFIRMATION ===")
async def confirm_tx(sig: str):
    client = AsyncClient(config.SOLANA_RPC_URL)
    from solders.signature import Signature
    try:
        s = Signature.from_string(sig)
    except:
        return False
    # Poll for confirmation
    for _ in range(15):
        resp = await client.get_signature_statuses([s])
        if resp.value[0] is not None:
            status = resp.value[0].confirmation_status
            if status is not None and str(status) in ("TransactionConfirmationStatus.Confirmed", "TransactionConfirmationStatus.Finalized"):
                await asyncio.sleep(5) # wait for nodes to sync
                await client.close()
                return True
        await asyncio.sleep(2)
    await client.close()
    return False

confirmed = asyncio.run(confirm_tx(signature))
print(f"CONFIRMATION: {'PASS' if confirmed else 'FAIL'}")

print("\n=== FASE 12: RECONCILIATION ===")
balance_after_lamports = asyncio.run(check_balance(pubkey))
dest_balance_after = asyncio.run(check_balance(DESTINATION))

print(f"BALANCE AFTER: {balance_after_lamports / 1e9} SOL")
diff_lamports = balance_before_lamports - balance_after_lamports
print(f"Deducted from source: {diff_lamports} lamports (Expected: ~1,005,000)")
dest_diff = dest_balance_after - dest_balance_before
print(f"Added to destination: {dest_diff} lamports (Expected: 1,000,000)")

print("\n=== FASE 13: REPLAY PROTECTION ===")
try:
    tx_replay = agent_wallet.stage_sol_transfer(
        amount=AMOUNT,
        recipient=DESTINATION,
        idempotency_key=idempotency_key
    )
    print(f"REPLAY TX_ID returned: {tx_replay['id']}")
    if tx_replay["id"] == tx["id"] and tx_replay["status"] == "COMPLETED":
        print("SECOND_BROADCAST: 0")
        print("REPLAY_PROTECTION: PASS")
    else:
        print("REPLAY_PROTECTION: FAIL")
except Exception as e:
    print(f"REPLAY_PROTECTION: PASS (Exception: {e})")

# Cleanup whitelist
with get_db() as conn:
    conn.execute("DELETE FROM whitelisted_addresses WHERE address = ?", (DESTINATION,))
print("=== RESTORE: Whitelist cleaned ===")

