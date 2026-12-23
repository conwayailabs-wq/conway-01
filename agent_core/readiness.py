import logging
from config import config
from finance import get_finance_adapter

logger = logging.getLogger("conway.readiness")

def check_readiness() -> str:
    """
    100% read-only diagnostic tool.
    Returns 'READY_FOR_MICRO_TRADE' or 'NO_TRADE'.
    """
    if not getattr(config, "MICRO_CAPITAL_MODE", False):
        logger.info("[READINESS] NO_TRADE: MICRO_CAPITAL_MODE is false.")
        return "NO_TRADE"
        
    try:
        adapter = get_finance_adapter()
        if not getattr(adapter, "is_real_money", False):
            logger.info("[READINESS] NO_TRADE: Finance adapter is not real money.")
            return "NO_TRADE"
            
        if not hasattr(adapter, "get_usdc_balance") or not hasattr(adapter, "get_sol_balance"):
            logger.info("[READINESS] NO_TRADE: Adapter missing balance methods.")
            return "NO_TRADE"
            
        live_usdc = float(adapter.get_usdc_balance() or 0.0)
        live_sol = float(adapter.get_sol_balance() or 0.0)
        
        op_reserve = float(getattr(config, "MIN_OPERATING_RESERVE_USDC", 0.05))
        gas_reserve = float(getattr(config, "GAS_RESERVE_SOL", 0.005))
        
        if live_usdc < op_reserve:
            logger.info(f"[READINESS] NO_TRADE: USDC balance {live_usdc} < operating reserve {op_reserve}.")
            return "NO_TRADE"
            
        if live_sol < gas_reserve:
            logger.info(f"[READINESS] NO_TRADE: SOL balance {live_sol} < gas reserve {gas_reserve}.")
            return "NO_TRADE"
            
        logger.info("[READINESS] READY_FOR_MICRO_TRADE: All limits satisfied.")
        return "READY_FOR_MICRO_TRADE"
    except Exception as e:
        logger.error(f"[READINESS] NO_TRADE: Error during check: {e}")
        return "NO_TRADE"
