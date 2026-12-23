from fastapi import APIRouter, Depends, Header, HTTPException
import hmac

from config import config
from database import get_agent_state, get_db, log_audit, update_agent_state
from security.network import is_mainnet
from security.roles import require_admin, require_operator

router = APIRouter(dependencies=[Depends(require_operator)])


@router.post("/api/pause")
def pause_agent():
    update_agent_state({"is_paused": 1, "status": "PAUSED"})
    log_audit("USER_ACTION", "WARN", "Operador clicou em PAUSAR AGENTE.", details={"action": "PAUSE"})
    return {"status": "PAUSED", "message": "Agent paused successfully."}


@router.post("/api/resume")
def resume_agent():
    state = get_agent_state()
    if state.get("is_killed"):
        raise HTTPException(status_code=400, detail="Cannot resume an agent DEACTIVATED by the Kill Switch.")
    update_agent_state({"is_paused": 0, "status": "ALIVE"})
    log_audit("USER_ACTION", "INFO", "Operator clicked RESUME AGENT.", details={"action": "RESUME"})
    return {"status": "ALIVE", "message": "Agent resumed successfully."}


@router.post("/api/kill")
def kill_agent(_admin: None = Depends(require_admin)):
    update_agent_state({"is_killed": 1, "is_paused": 1, "status": "KILLED"})
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE tasks SET status = 'CANCELLED_BY_KILL_SWITCH' WHERE status IN ('RUNNING', 'PENDING', 'QUEUED')"
        )
        work_tbl = cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='work_orders'"
        ).fetchone()
        if work_tbl:
            cur.execute(
                "UPDATE work_orders SET status = 'CANCELLED_BY_KILL_SWITCH' WHERE status IN ('RUNNING', 'QUEUED', 'ACCEPTED')"
            )
        conn.commit()
    log_audit("SECURITY_KILL_SWITCH", "ERROR", "EMERGENCY: KILL SWITCH TRIGGERED BY HUMAN OPERATOR!", details={"action": "KILL_SWITCH"})
    from alerting import send_alert

    send_alert("KILL", "KILL SWITCH acionado — o agente foi desativado permanentemente.")
    return {"status": "KILLED", "message": "Agent permanently deactivated until a clean restart."}


@router.post("/api/autonomy/wake")
def autonomy_wake():
    """Operator action: schedule an immediate autonomy cycle via a wake event/job."""
    from agent_core.force_wake import trigger_force_wake

    identifier = trigger_force_wake("operator dashboard force wake", "operator")

    log_audit(
        "AUTONOMY_WAKE",
        "INFO",
        f"[35] Operator forced a wake event/job (identifier={identifier}).",
        details={"identifier": identifier, "source": "operator"},
    )
    return {"status": "WAKE_SCHEDULED", "event_id": identifier, "message": f"Wake event {identifier} scheduled successfully."}


@router.post("/api/reset")
def reset_agent(x_reset_token: str = Header(default=""), _admin: None = Depends(require_admin)):
    """Resets agent state and demo history. Requires DEV_RESET_TOKEN when configured or when operator auth is on."""
    if getattr(config, "MAINNET_AUTOMATON_MODE", False) or is_mainnet(
        getattr(config, "NETWORK", "") or getattr(config, "SOLANA_NETWORK", ""),
        getattr(config, "SOLANA_RPC_URL", ""),
    ):
        raise HTTPException(
            status_code=403,
            detail="Destructive reset is permanently disabled on Mainnet.",
        )
    if config.REQUIRE_OPERATOR_AUTH or str(config.DEV_RESET_TOKEN or "").strip():
        expected_reset = str(config.DEV_RESET_TOKEN or "")
        if not expected_reset.strip():
            raise HTTPException(status_code=503, detail="DEV_RESET_TOKEN not configured. Reset refused.")
        # Constant-time comparison — same hardening as security.auth.
        if not hmac.compare_digest(
            str(x_reset_token or "").encode("utf-8", errors="ignore"),
            expected_reset.encode("utf-8", errors="ignore"),
        ):
            raise HTTPException(status_code=403, detail="Reset token invalid or missing.")

    from economy import init_economy_schema
    init_economy_schema()

    update_agent_state({
        "status": "ALIVE",
        "energy": 100.0,
        "sol_balance": 2.5,
        "usdc_balance": 50.0,
        "total_spent": 0.0,
        "compute_spent": 0.0,
        "transfer_spent": 0.0,
        "gas_spent": 0.0,
        "total_revenue": 0.0,
        "total_margin": 0.0,
        "bucket_operational": 0.0,
        "bucket_reserve": 0.0,
        "bucket_owner_profit": 0.0,
        "total_owner_withdrawn": 0.0,
        "is_paused": 0,
        "is_killed": 0,
    })
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM transactions")
        cursor.execute("DELETE FROM task_steps")
        cursor.execute("DELETE FROM tasks")
        cursor.execute("DELETE FROM audit_logs")
        cursor.execute("DELETE FROM economy_ledger")
        conn.commit()

    log_audit("AGENT_RESET", "WARN", "Agent state and demo history reset to defaults by the operator.", details={"action": "RESET"})
    from alerting import send_alert

    send_alert("RESET", "Manual reset executed — agent history cleared.", {"action": "RESET"})
    return {"status": "SUCCESS", "message": "Agent and demo history reset successfully."}
