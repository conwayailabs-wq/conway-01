import time
from fastapi import APIRouter, Depends, Header, HTTPException
from config import config
from security.network import is_mainnet
from security.roles import require_operator, require_admin
from database import get_db, get_transactions
from agent import conway_agent
from api.routes_control import reset_agent
from models import WhitelistAddressRequest

router = APIRouter(prefix="/api")

@router.post("/demo/run")
def run_standard_demo(x_reset_token: str = Header(default=""), _auth: None = Depends(require_admin)):
    """Reset local demo state and start the standard 2 USDC workflow. Does not approve transactions.

    Destructive (wipes agent state + history): requires ADMIN, not just operator.
    """
    if getattr(config, "MAINNET_AUTOMATON_MODE", False) or is_mainnet(
        getattr(config, "NETWORK", "") or getattr(config, "SOLANA_NETWORK", ""),
        getattr(config, "SOLANA_RPC_URL", ""),
    ):
        raise HTTPException(
            status_code=403,
            detail="Destructive demo run is permanently disabled on Mainnet.",
        )
    reset_agent(x_reset_token=x_reset_token)
    result = conway_agent.run_entire_task("Analyze market and send 2 USDC to the partner", is_simulated=True)
    txs = get_transactions(limit=10)
    pending = [t for t in txs if t["status"] == "PENDING_APPROVAL"]
    # Ensure all demo transactions and the task are explicitly flagged as simulated
    task_id = result.get("task_id") if isinstance(result, dict) else None
    with get_db() as conn:
        cursor = conn.cursor()
        if task_id:
            cursor.execute("UPDATE tasks SET is_simulated = 1 WHERE id = ?", (task_id,))
        for t in pending:
            cursor.execute("UPDATE transactions SET is_simulated = 1 WHERE id = ?", (t["id"],))
        conn.commit()
    return {
        "status": "AWAITING_HUMAN_APPROVAL" if pending else "NO_APPROVAL_PENDING",
        "message": "Demo created (simulated). Approve the transaction manually in the dashboard to continue.",
        "task": result,
        "pending_approvals": pending,
        "simulated": True,
    }

@router.get("/whitelist")
def get_whitelist():
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM whitelisted_addresses")
        return [dict(r) for r in cursor.fetchall()]

@router.post("/whitelist")
def add_whitelist(req: WhitelistAddressRequest, _auth: None = Depends(require_operator)):
    addr = (req.address or "").strip()
    label = (req.label or "").strip()
    if not addr or not label:
        raise HTTPException(status_code=400, detail="address and label are required.")
    try:
        from solders.pubkey import Pubkey
        Pubkey.from_string(addr)
    except Exception:
        raise HTTPException(status_code=400, detail="address must be a valid Solana Base58 pubkey.")
    from database import DEVNET_SEED_RECIPIENTS
    if addr in DEVNET_SEED_RECIPIENTS and is_mainnet(
        getattr(config, "NETWORK", "") or getattr(config, "SOLANA_NETWORK", ""),
        getattr(config, "SOLANA_RPC_URL", ""),
    ):
        raise HTTPException(status_code=400, detail="Devnet seed recipient cannot be whitelisted on Mainnet.")
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("INSERT OR REPLACE INTO whitelisted_addresses (address, label, added_at) VALUES (?, ?, ?)",
                       (addr, label, time.time()))
        conn.commit()
    return {"status": "SUCCESS", "address": addr}
