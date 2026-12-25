import os, sys
os.environ["NETWORK"] = "solana-devnet"
os.environ["SOLANA_RPC_URL"] = "https://api.devnet.solana.com"
os.environ["FINANCE_BACKEND"] = "solana"
os.environ["SIMULATION_MODE"] = "false"
os.environ["ALLOW_ONCHAIN_BROADCAST"] = "true"

from config import config
config.NETWORK = "solana-devnet"
config.SOLANA_RPC_URL = "https://api.devnet.solana.com"
config.FINANCE_BACKEND = "solana"
config.SIMULATION_MODE = False
config.ALLOW_ONCHAIN_BROADCAST = True

from database import get_db, init_db
init_db()

# Reset the FAILED tx so the idempotency key + tx are re-usable
with get_db() as conn:
    conn.execute(
        "UPDATE transactions SET status='PENDING_APPROVAL', status_onchain='PENDING' WHERE id='tx_1560c84e59' AND status='FAILED'"
    )
    conn.commit()
    row = conn.execute("SELECT id, status, status_onchain FROM transactions WHERE id='tx_1560c84e59'").fetchone()
    print("Reset tx:", dict(row))
