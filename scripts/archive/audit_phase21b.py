import os
import sys
from dotenv import load_dotenv

load_dotenv()

from config import config

print("=== FASE 1: CONFIGURATION ===")
print(f"NETWORK: {config.NETWORK}")
print(f"SOLANA_RPC_URL: {config.SOLANA_RPC_URL}")
print(f"SIMULATION_MODE: {config.SIMULATION_MODE}")
print(f"ALLOW_ONCHAIN_BROADCAST: {config.ALLOW_ONCHAIN_BROADCAST}")
print(f"DEVNET_AUTONOMY_ENABLED: {config.DEVNET_AUTONOMY_ENABLED}")
print(f"REQUIRE_HUMAN_APPROVAL: {config.REQUIRE_HUMAN_APPROVAL}")
print(f"LIMITS: SOL {config.DEVNET_AUTONOMY_LIMITS_SOL}")

print("\n=== FASE 2: BACKEND ===")
backend = config.FINANCE_BACKEND
print(f"FINANCE_BACKEND: {backend}")
if backend != "solana":
    print("REAL_DEVNET_BACKEND: NOT_READY")
    
print("\n=== FASE 3 & 4: WALLET & BALANCE ===")
pk = os.getenv("SOLANA_PRIVATE_KEY")
if not pk:
    print("WALLET: FAIL (No private key)")
    print("PUBLIC_KEY: FAIL")
    print("BALANCE: UNKNOWN")
else:
    # We would derive the pubkey, but there is no PK so we won't try.
    pass

print("\n=== FASE 5: DESTINATION ===")
try:
    from solders.pubkey import Pubkey
    Pubkey.from_string("737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb")
    print("DESTINATION: PASS")
except Exception as e:
    print(f"DESTINATION: FAIL ({e})")

print("\n=== FASE 6: AUTONOMIA ===")
print(f"DEVNET_AUTONOMY: {'ENABLED' if config.DEVNET_AUTONOMY_ENABLED else 'DISABLED'}")
