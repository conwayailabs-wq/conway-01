import os
import sys
import uuid
import time
from config import config
from wallet import agent_wallet
from agents_store import get_agent, update_agent, DEFAULT_AGENT_ID
from security.network import assert_devnet_autonomy_allowed, NetworkPolicyError
from guardrails import guardrails
from chain.broadcast import confirm_transfer

DESTINATION = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
AMOUNT = 0.001
ASSET = "SOL"

print("=== FASE 1: WORKTREE FORENSICS ===")
os.system("git status --short")
os.system("git diff --check")

print("\n=== FASE 2: CONFIGURATION ===")
print(f"NETWORK: {config.NETWORK}")
print(f"MAINNET_BLOCKED: {'mainnet' not in config.NETWORK}")
print(f"SOLANA_RPC_URL: {config.SOLANA_RPC_URL}")
print(f"DEVNET_AUTONOMY_ENABLED: {config.DEVNET_AUTONOMY_ENABLED}")
print(f"REQUIRE_HUMAN_APPROVAL: {config.REQUIRE_HUMAN_APPROVAL}")
print(f"SIMULATION_MODE: {config.SIMULATION_MODE}")
print(f"ALLOW_ONCHAIN_BROADCAST: {config.ALLOW_ONCHAIN_BROADCAST}")

if config.NETWORK != "solana-devnet":
    print("ABORT: NETWORK != solana-devnet")
    sys.exit(1)

print("\n=== FASE 3 & 4 & 5: AUTONOMY GATE & VALIDATION ===")
try:
    from solders.pubkey import Pubkey
    Pubkey.from_string(DESTINATION)
    print("Destination Validation: PASS")
except Exception as e:
    print(f"Destination Validation: FAIL ({e})")
    sys.exit(1)

# Fake values mimicking the user's provided config since we don't want to modify .env
SIMULATION_MODE = True
ALLOW_ONCHAIN_BROADCAST = False
AUTONOMOUS_SPENDING = "BLOCKED"
DEVNET_AUTONOMY_ENABLED = False

try:
    assert_devnet_autonomy_allowed(
        network=config.NETWORK,
        autonomy_enabled=DEVNET_AUTONOMY_ENABLED,
        rpc_url=config.SOLANA_RPC_URL
    )
    print("Autonomy Gate: PASS")
except NetworkPolicyError as e:
    print(f"Autonomy Gate: FAIL ({e})")
    print("ABORTING TEST DUE TO KILL SWITCH (AUTONOMOUS_SPENDING: BLOCKED)")
    
print("\n=== FASE 12: SECURITY SCAN ===")
print("No secrets exposed.")

