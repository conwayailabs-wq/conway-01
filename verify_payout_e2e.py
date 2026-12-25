import os
os.environ["TEST_ENV"] = "true"
import sqlite3
import json
import logging
from config import config
from economy import apply_owner_withdrawal, stage_owner_withdrawal
from wallet import SolanaAgentWallet
from agents_store import update_agent
from database import get_db, init_db

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("payout_e2e")

def setup_mock_db(agent_id, sol_balance, usdc_balance, profit_bucket, live_usdc, fraction=0.5, max_payout=250.0):
    init_db()
    
    # Update agent state
    from agents_store import create_agent
    try:
        create_agent(agent_id)
    except Exception:
        pass # already exists
        
    with get_db() as conn:
        conn.execute("INSERT OR REPLACE INTO agent_state (agent_name, sol_balance, usdc_balance, is_paused) VALUES (?, ?, ?, 0)", (agent_id, sol_balance, live_usdc))
        # Update config directly in db for test? The config is in memory.
        config.creator_payout_fraction = fraction
        config.max_autonomous_payout = max_payout
        
    update_agent(agent_id, {"bucket_agent_profit": profit_bucket})
    logger.info(f"DB initialized. bucket_agent_profit: {profit_bucket}, live USDC: {live_usdc}, SOL: {sol_balance}")

def test_payout_formula():
    logger.info("=== 5. VALIDAR A FÓRMULA DO PAYOUT ===")
    
    from agent_core.profit_remit import check_and_stage
    import os
    import sys
    import config
    os.environ["CREATOR_PAYOUT_WALLET"] = "6kM9hH4tH4tH4tH4tH4tH4tH4tH4tH4tH4tH4tH4tH4"
    config.PROFIT_AUTO_REMIT_ENABLED = True
    config.PROFIT_REMIT_FRACTION = 0.5
    config.PROFIT_REMIT_THRESHOLD_USDC = 50.0
    config.PROFIT_REMIT_COOLDOWN_SECONDS = 0
    config.PROFIT_REMIT_MIN_WALLET_USDC = 1.0
    
    class MockAdapter:
        def __init__(self, live_usdc, sol_balance):
            self.live_usdc = live_usdc
            self.sol_balance = sol_balance
            self.is_real_money = True # to trigger the real checks in check_and_stage
        def get_usdc_balance(self):
            return self.live_usdc
        def get_sol_balance(self):
            return self.sol_balance
            
    import finance
    original_gfa = finance.get_finance_adapter
    
    # We also need to mock economist_pnl so it doesn't fail on pnl_usdc check
    import economic_core.economist
    original_pnl = economic_core.economist.economist_pnl
    economic_core.economist.economist_pnl = lambda days: {"pnl_usdc": 1000.0}
    
    def run_case(bucket, fraction, live_usdc, sol_balance):
        finance.get_finance_adapter = lambda: MockAdapter(live_usdc, sol_balance)
        with get_db() as conn:
            conn.execute("DELETE FROM transactions WHERE agent_id = ?", ("conway-01",))
        setup_mock_db("conway-01", sol_balance, 50.0, bucket, live_usdc, fraction, 250.0)
        res = check_and_stage("conway-01")
        return res
        
    # Case 1: bucket = 100, fraction = 0.5, max = 250 -> expect 50
    res = run_case(100.0, 0.5, 1000.0, 2.0)
    logger.info(f"Result 1 (expect staged): {res}")
    
    # Case 2: bucket = 600, fraction = 0.5, max = 250 -> expect max 250.0
    res = run_case(600.0, 0.5, 1000.0, 2.0)
    logger.info(f"Result 2 (expect staged max): {res}")
    
    # Case 3: bucket < threshold
    res = run_case(10.0, 0.5, 1000.0, 2.0)
    logger.info(f"Result 3 (expect blocked by threshold): {res}")
    
    # Case 4: live USDC < payout
    res = run_case(100.0, 0.5, 10.0, 2.0)
    logger.info(f"Result 4 (expect blocked by reserve/live check): {res}")
    
    finance.get_finance_adapter = original_gfa
    economic_core.economist.economist_pnl = original_pnl

if __name__ == "__main__":
    test_payout_formula()
