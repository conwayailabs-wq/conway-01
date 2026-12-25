"""
Configuration Profiles - Pre-configured environment templates.
Eliminates human error with tested templates for each environment.
"""

from datetime import datetime
from typing import Dict, Any, List

# Profile templates
PROFILES = {
    "mock": {
        "NETWORK": "solana-devnet",
        "FINANCE_BACKEND": "mock_ledger",
        "SIMULATION_MODE": True,
        "AUTONOMY_ENABLED": False,
        "ALLOW_ONCHAIN_BROADCAST": False,
    },
    "devnet": {
        "NETWORK": "solana-devnet", 
        "FINANCE_BACKEND": "solana_adapter",
        "SIMULATION_MODE": False,
        "AUTONOMY_ENABLED": True,
        "DEVNET_AUTONOMOUS_EXECUTION": True,
        "ALLOW_ONCHAIN_BROADCAST": True,
        "TRADING_ENGINE_ENABLED": True,
        "TRADING_AUTO_EXECUTE": False,
    },
    "mainnet_safe": {
        "NETWORK": "solana-mainnet",
        "FINANCE_BACKEND": "solana_adapter",
        "SIMULATION_MODE": False,
        "MAINNET_EXPLICITLY_APPROVED": True,
        "MAINNET_AUTOMATON_MODE": False,
        "REQUIRE_HUMAN_APPROVAL": True,
        "AUTONOMY_ENABLED": True,
        "ALLOW_ONCHAIN_BROADCAST": True,
        "TRADING_ENGINE_ENABLED": True,
        "TRADING_AUTO_EXECUTE": False,
        "PER_TX_LIMIT_USD": 5.0,
        "HOURLY_LIMIT_USD": 10.0,
        "DAILY_LIMIT_USD": 20.0,
    },
    "mainnet_autonomous": {
        "NETWORK": "solana-mainnet",
        "FINANCE_BACKEND": "solana_adapter",
        "MAINNET_EXPLICITLY_APPROVED": True,
        "MAINNET_AUTOMATON_MODE": True,
        "REQUIRE_HUMAN_APPROVAL": False,
        "AUTONOMY_ENABLED": True,
        "DEVNET_AUTONOMOUS_EXECUTION": True,
        "ALLOW_ONCHAIN_BROADCAST": True,
        "TRADING_ENGINE_ENABLED": True,
        "TRADING_AUTO_EXECUTE": True,
        "PROFIT_REMIT_AUTONOMOUS": True,
        "GAS_REFILL_ENABLED": True,
        "GAS_REFILL_ALLOW_REAL_SWAP": True,
        "PER_TX_LIMIT_USD": 10.0,
        "HOURLY_LIMIT_USD": 20.0,
        "DAILY_LIMIT_USD": 50.0,
        "MONTHLY_LIMIT_USD": 500.0,
        "RENTAL_ENFORCE": True,
        "RENTAL_DAILY_USDC": 0.01,
        "RENTAL_GRACE_DAYS": 7,
        "CREATOR_GOAL_USDC": 5000.0,
        "CREATOR_GOAL_DAYS": 30,
        "TRADING_SPECULATIVE_BUYS_ENABLED": False,
        "PROFIT_AUTO_REMIT_ENABLED": True,
    }
}

def apply_profile(name: str) -> Dict[str, Any]:
    if name not in PROFILES:
        raise ValueError(f"Profile '{name}' not found")
    return PROFILES[name].copy()

def generate_env_file(name: str, path: str):
    profile = apply_profile(name)
    with open(path, 'w') as f:
        f.write(f"# {name.upper()} Profile\n")
        f.write(f"# Generated: {datetime.now()}\n\n")
        for k, v in profile.items():
            val = "true" if v is True else "false" if v is False else str(v)
            f.write(f"{k}={val}\n")
    print(f"✅ Generated: {path}")

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        generate_env_file(sys.argv[1], f".env.{sys.argv[1]}")
