import json
import logging
from config import config
from wallet import SolanaAgentWallet
from database import get_db

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def run_test():
    # Force strictly testing configuration
    config.SIMULATION_MODE = True
    config.ALLOW_ONCHAIN_BROADCAST = False
    config.REQUIRE_HUMAN_APPROVAL = True
    
    assert config.NETWORK == "solana-devnet"
    assert config.AUTONOMOUS_SPENDING == False if hasattr(config, "AUTONOMOUS_SPENDING") else True # it's blocked by default
    
    dest = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDevnet" # Wait, the actual one is 737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb
    dest = "737F41iB15kW4yNjTh4o7KJ9LzB2madmbcKX4iDW2CLb"
    
    wallet = SolanaAgentWallet()
    
    idempotency_key = "phase18e2_test_key_001"
    
    # Executar o staging
    tx = wallet.stage_sol_transfer(
        recipient=dest,
        amount=0.001,
        idempotency_key=idempotency_key
    )
    
    # Confirm it is in the database as PENDING_APPROVAL
    with get_db() as conn:
        cursor = conn.cursor()
        row = cursor.execute("SELECT status FROM transactions WHERE id = ?", (tx["id"],)).fetchone()
        assert row["status"] == "PENDING_APPROVAL"
        
    print(json.dumps({
        "transaction_id": tx["id"],
        "status": tx["status"],
        "recipient": tx["recipient"],
        "amount": tx["amount"],
        "idempotency_key": tx["idempotency_key"][:10] + "..."
    }, indent=2))
    
    # Idempotency test
    try:
        tx2 = wallet.stage_sol_transfer(
            recipient=dest,
            amount=0.001,
            idempotency_key=idempotency_key
        )
        assert tx["id"] == tx2["id"]
        print("Idempotency: PASS (Deduplicated, returned same transaction)")
    except Exception as e:
        print(f"Idempotency: FAILED ({e})")

if __name__ == "__main__":
    run_test()
