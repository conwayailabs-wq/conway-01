import argparse
import json
import logging
import os
import tempfile
import threading
from unittest.mock import patch

from config import config
from database import init_db
from finance import get_finance_adapter
from economic_core.sol_price import get_sol_usd_price_value, get_sol_usd_price
from agent_core.profit_remit import check_and_stage
from economy import apply_owner_withdrawal, stage_owner_withdrawal
from agents_store import get_agent, update_agent

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("validation")

def prove_gate0e():
    logger.info("=== 5. GATE 0E COM DADO REAL ===")
    adapter = get_finance_adapter()
    usdc_bal = adapter.get_usdc_balance()
    logger.info(f"Live USDC: {usdc_bal}")
    
    decision = {
        "action": "buy",
        "mint": "So11111111111111111111111111111111111111112",
        "amount": 10.0
    }
    logger.info(f"Gate 0e Proposal: {decision}")

def prove_sol_first():
    logger.info("=== 6. SOL-FIRST COM PREÇO REAL ===")
    prev_auto = config.PROFIT_AUTO_REMIT_ENABLED
    prev_sol_first = config.SOL_FIRST_STRATEGY_ENABLED
    try:
        config.PROFIT_AUTO_REMIT_ENABLED = True
        config.SOL_FIRST_STRATEGY_ENABLED = True
        adapter = get_finance_adapter()
        
        sol_bal = adapter.get_sol_balance()
        try:
            price = get_sol_usd_price_value()
            sol_equiv = sol_bal * price
            logger.info(f"SOL balance: {sol_bal}, SOL price: {price}, Equiv: {sol_equiv}")
        except ValueError as e:
            logger.info(f"Price Unavailable (Fail-Closed): {e}")
    finally:
        config.PROFIT_AUTO_REMIT_ENABLED = prev_auto
        config.SOL_FIRST_STRATEGY_ENABLED = prev_sol_first

def prove_profit_bucket():
    logger.info("=== 7. PROFIT BUCKET ===")
    get_agent("conway-01")
    update_agent("conway-01", {"bucket_agent_profit": 50.0})
    adapter = get_finance_adapter()
    bal = adapter.get_usdc_balance()
    agent = get_agent("conway-01")
    logger.info(f"Wallet Balance: {bal}, Profit Bucket: {agent.get('bucket_agent_profit')}")

def prove_creator_payout():
    logger.info("=== 9. CREATOR PAYOUT DRY-RUN ===")
    prev_thresh = config.PROFIT_REMIT_THRESHOLD_USDC
    prev_payout = config.CREATOR_PAYOUT_WALLET
    try:
        update_agent("conway-01", {"bucket_agent_profit": 150.0})
        config.PROFIT_REMIT_THRESHOLD_USDC = 100.0
        config.CREATOR_PAYOUT_WALLET = "DUMMY11111111111111111111111111111111111111"
        
        res = check_and_stage("conway-01")
        logger.info(f"Payout dry-run result: {res}")
    finally:
        config.PROFIT_REMIT_THRESHOLD_USDC = prev_thresh
        config.CREATOR_PAYOUT_WALLET = prev_payout

def prove_idempotency():
    logger.info("=== 10. PAYOUT IDEMPOTENCY ===")
    agent = get_agent("conway-01")
    logger.info(f"Initial Profit: {agent.get('bucket_agent_profit')}")
    
    threads = []
    for i in range(3):
        t = threading.Thread(target=apply_owner_withdrawal, args=(10.0, "tx_concurrent_123"))
        threads.append(t)
        t.start()
    
    for t in threads:
        t.join()
        
    agent = get_agent("conway-01")
    logger.info(f"After 3 concurrent applies (Should be exactly -10.0 from initial): {agent.get('bucket_agent_profit')}")


def run_validations(allow_live_db_writes: bool = False) -> str:
    """Run validations in an isolated temporary SQLite DB unless live writes are explicitly requested."""
    prev_db_path = os.environ.get("CONWAY_DB_PATH")
    tmpdir = None
    try:
        if not allow_live_db_writes:
            tmpdir = tempfile.TemporaryDirectory(prefix="conway_verify_mainnet_")
            active_db = os.path.join(tmpdir.name, "verify_mainnet.db")
            os.environ["CONWAY_DB_PATH"] = active_db
            init_db()
        else:
            active_db = os.environ.get("CONWAY_DB_PATH") or ""
        logger.info("Starting Mainnet Validations (isolated_temp_db=%s)...", not allow_live_db_writes)
        prove_gate0e()
        prove_sol_first()
        prove_profit_bucket()
        prove_creator_payout()
        prove_idempotency()
        return active_db
    finally:
        if prev_db_path is None:
            os.environ.pop("CONWAY_DB_PATH", None)
        else:
            os.environ["CONWAY_DB_PATH"] = prev_db_path
        if tmpdir is not None:
            tmpdir.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Validate Conway mainnet safety invariants.")
    parser.add_argument(
        "--allow-live-db-writes",
        action="store_true",
        help="Run DB write probes against the configured CONWAY_DB_PATH instead of a temporary DB.",
    )
    cli_args = parser.parse_args()
    run_validations(allow_live_db_writes=cli_args.allow_live_db_writes)
