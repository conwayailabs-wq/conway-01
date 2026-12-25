import asyncio
import os
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from config import config
from security.network import assert_network_allowed
from finance.solana_adapter import SolanaAdapter

from wallet import SolanaAgentWallet

async def run_mainnet_smoke():
    print("=== MAINNET SMOKE TEST ===")
    
    # 1. Config Check
    print("\n1. [CONFIGURATIONS]")
    print(f"  - NETWORK: {config.NETWORK}")
    print(f"  - MAINNET_AUTOMATON_MODE: {getattr(config, 'MAINNET_AUTOMATON_MODE', False)}")
    print(f"  - MAINNET_SIGNER_URL: {getattr(config, 'MAINNET_SIGNER_URL', None)}")
    print(f"  - MAINNET_SIGNER_ALLOW_HTTP: {os.getenv('MAINNET_SIGNER_ALLOW_HTTP', 'false')}")
    
    # 2. Network verification
    print("\n2. [NETWORK SECURITY VERIFICATION]")
    try:
        assert_network_allowed(
            config.NETWORK,
            simulation_mode=False,
            allow_onchain_broadcast=getattr(config, 'ALLOW_ONCHAIN_BROADCAST', False),
            rpc_url=config.SOLANA_RPC_URL,
            finance_backend="solana_adapter",
            automaton_mode=getattr(config, 'MAINNET_AUTOMATON_MODE', False)
        )
        print("  - Network Policy: PASSED (Automaton Mode active)")
    except Exception as e:
        print(f"  - Network Policy: FAILED -> {e}")
        return

    # 3. Adapter Initialization
    print("\n3. [SOLANA ADAPTER INITIALIZATION]")
    try:
        adapter = SolanaAdapter()
        pubkey = adapter.key_manager.get_public_key()
        print(f"  - Adapter initialized successfully.")
        print(f"  - Signer Public Key: {pubkey}")
    except Exception as e:
        print(f"  - Adapter Initialization: FAILED -> {e}")
        return

    # 4. Check Balance
    print("\n4. [MAINNET RPC CONNECTIVITY]")
    try:
        print("  - Querying mainnet balance for signer (read-only)...")
        agent_wallet = SolanaAgentWallet()
        balances = agent_wallet.get_balances()
        print(f"  - Balances fetched: {balances}")
    except Exception as e:
        print(f"  - RPC Query: FAILED -> {e}")
        return
        
    print("\n=== SMOKE TEST COMPLETE ===")

if __name__ == "__main__":
    asyncio.run(run_mainnet_smoke())
