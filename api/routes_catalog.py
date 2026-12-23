from collections import OrderedDict
import logging
import math
import threading
import time
import uuid
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, Depends, HTTPException, Header, Query, Request, Response
from pydantic import BaseModel
from database import get_db, log_workflow_event, get_workflow_audit_logs
from security.catalog_client_auth import (
    issue_catalog_client_credential,
    require_catalog_client,
    require_catalog_operator,
)

logger = logging.getLogger(__name__)

router = APIRouter()

class WorkRequest(BaseModel):
    client_id: str
    objective: str
    requested_output: str
    agreed_price: float
    agreed_asset: str

class SubmitAcceptanceRequest(BaseModel):
    expiry_seconds: Optional[float] = 86400.0

def _verify_client_isolation(cursor, task_id: str, client_header: Any = None):
    """
    Ensures multi-client isolation. X-Client-ID is mandatory: an omitted or
    mismatched header is rejected (fail-closed). A task with no client_id yet
    (pre-acceptance) is still gated so an anonymous caller cannot probe it.
    """
    task = cursor.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    task_dict = dict(task)
    task_client_id = task_dict.get("client_id")

    if not isinstance(client_header, str) or not client_header:
        raise HTTPException(
            status_code=403,
            detail="Access denied: X-Client-ID header is required (Multi-Client Isolation)",
        )
    if task_client_id and client_header != task_client_id:
        raise HTTPException(
            status_code=403,
            detail="Access denied: Client ID mismatch (Multi-Client Isolation)",
        )

    return task_dict

@router.get("/api/catalog")
def get_catalog():
    return {
        "capabilities": [
            {
                "capability_id": "research",
                "name": "Research & Analysis",
                "description": "Autonomous research, data aggregation, and synthesis.",
                "work_type": "KNOWLEDGE_WORK",
                "status": "ONLINE",
                "delivery_type": "JSON_REPORT",
                "supported_assets": ["USDC", "SOL"],
                "pricing_status": "CONFIGURABLE",
                "economic_measurement_status": "MEASURED_LLM_COSTS_PLUS_EXPLICIT_UNMEASURED_COSTS",
                "security_status": {
                    "broadcast": "BLOCKED",
                    "signing": "BLOCKED",
                    "autonomous_spending": "BLOCKED",
                    "mainnet": "BLOCKED"
                }
            }
        ]
    }

_REG_RATE_LOCK = threading.Lock()
_REG_IP_HISTORY: "OrderedDict[str, List[float]]" = OrderedDict()
_REG_RATE_MAX_IPS = 2048
_REG_RATE_WINDOW_SEC = 3600.0
_REG_RATE_MAX_PER_WINDOW = 10
_TRUSTED_LOOPBACK_PROXIES = frozenset({"127.0.0.1", "::1", "localhost"})


def _extract_reg_client_ip(request: Any) -> Optional[str]:
    if request is None:
        return None
    client = getattr(request, "client", None)
    peer = str(getattr(client, "host", "") or "").strip() if client is not None else ""
    headers = getattr(request, "headers", None) or {}
    if peer in _TRUSTED_LOOPBACK_PROXIES and hasattr(headers, "get"):
        cf_ip = str(headers.get("CF-Connecting-IP") or headers.get("cf-connecting-ip") or "").strip()
        if cf_ip:
            return cf_ip
    return peer or None


def _enforce_register_rate_limit(request: Any) -> None:
    client_ip = _extract_reg_client_ip(request)
    if not client_ip:
        return
    now = time.time()
    cutoff = now - _REG_RATE_WINDOW_SEC
    with _REG_RATE_LOCK:
        history = [ts for ts in _REG_IP_HISTORY.get(client_ip, []) if ts > cutoff]
        if len(history) >= _REG_RATE_MAX_PER_WINDOW:
            _REG_IP_HISTORY[client_ip] = history
            _REG_IP_HISTORY.move_to_end(client_ip)
            raise HTTPException(
                status_code=429,
                detail="Too many client registrations from this IP.",
            )
        history.append(now)
        _REG_IP_HISTORY[client_ip] = history
        _REG_IP_HISTORY.move_to_end(client_ip)
        while len(_REG_IP_HISTORY) > _REG_RATE_MAX_IPS:
            _REG_IP_HISTORY.popitem(last=False)


@router.post("/api/catalog/clients/register")
def register_catalog_client(response: Response, request: Request = None):
    """Create a fresh client identity; the bearer token is returned once."""
    _enforce_register_rate_limit(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return issue_catalog_client_credential()


@router.post("/api/catalog/clients/{client_id}/credentials")
def provision_catalog_client_credentials(
    client_id: str,
    response: Response,
    _auth: None = Depends(require_catalog_operator),
):
    """Operator-only recovery/rotation for a known client identity."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return issue_catalog_client_credential(client_id)


@router.post("/api/catalog/research/request")
def request_research(
    req: WorkRequest,
    authenticated_client_id: str = Depends(require_catalog_client),
):
    if isinstance(authenticated_client_id, str) and req.client_id != authenticated_client_id:
        raise HTTPException(status_code=403, detail="Request client_id must match the authenticated client.")
    if req.agreed_asset not in ["USDC", "SOL"]:
        raise HTTPException(status_code=400, detail="Only USDC and SOL are supported assets.")
    
    if not math.isfinite(float(req.agreed_price)) or req.agreed_price <= 0:
        raise HTTPException(status_code=400, detail="PRICE_NOT_CONFIGURED: agreed_price must be finite and > 0.")
    
    decimals = 6 if req.agreed_asset == "USDC" else 9
    base_units = int(round(req.agreed_price * (10 ** decimals)))

    task_id = f"task_{uuid.uuid4().hex[:12]}"
    now = time.time()
    
    # Strictly create a PENDING request, do not execute real work here
    with get_db() as conn:
        cursor = conn.cursor()
        
        # client_fee_usd is 0 if SOL since we don't have an oracle, to prevent fabrication
        client_fee = req.agreed_price if req.agreed_asset == "USDC" else 0.0
        
        cursor.execute(
            """
            INSERT INTO tasks (
                id, title, status, created_at, 
                client_fee_usd, agreed_asset, agreed_amount_base_units, client_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id, 
                req.objective, 
                "PENDING", 
                now, 
                client_fee,
                req.agreed_asset,
                base_units,
                req.client_id
            )
        )
        conn.commit()

    log_workflow_event(
        event_type="REQUESTED",
        task_id=task_id,
        client_id=req.client_id,
        new_state="PENDING",
        actor=req.client_id,
        details={
            "objective": req.objective,
            "agreed_price": req.agreed_price,
            "agreed_asset": req.agreed_asset,
            "agreed_amount_base_units": base_units,
        }
    )

    return {
        "status": "PENDING",
        "task_id": task_id,
        "message": "Work request created and pending authorization. No resources have been consumed.",
        "agreed_asset": req.agreed_asset,
        "agreed_amount_base_units": base_units,
        "valuation_status": "UNMEASURED" if req.agreed_asset == "SOL" else "EXACT"
    }

@router.post("/api/catalog/tasks/{task_id}/authorize")
def authorize_task(
    task_id: str,
    x_client_id: Optional[str] = Header(None, alias="X-Client-ID"),
    _auth: None = Depends(require_catalog_operator),
):
    from policy.engine import authorize_and_lock_task, get_current_policy

    # Read and validate the task first. Budget reservation and the PENDING ->
    # AUTHORIZED transition are performed together by the policy engine.
    with get_db() as conn:
        cursor = conn.cursor()
        task = _verify_client_isolation(cursor, task_id, x_client_id)
        existing_auth = cursor.execute(
            """SELECT authorization_id, auth_id, budget_locked_bu
               FROM task_authorizations
               WHERE task_id = ? AND budget_locked_bu > 0
                 AND (status = 'AUTHORIZED' OR authorization_status = 'AUTHORIZED')
               ORDER BY created_at DESC LIMIT 1""",
            (task_id,),
        ).fetchone()
        if existing_auth and task["status"] == "AUTHORIZED":
            return {
                "status": "ALREADY_AUTHORIZED",
                "authorization_id": existing_auth["auth_id"] or existing_auth["authorization_id"],
                "task_id": task_id,
                "execution_budget_usd": int(existing_auth["budget_locked_bu"]) / 1_000_000,
            }

        if task["status"] != "PENDING":
            raise HTTPException(
                status_code=400,
                detail=f"Task is not PENDING. Current status: {task['status']}",
            )
        task = dict(task)

    # The operating treasury and task budget are denominated in USDC. A SOL
    # price cannot be compared with a USD budget until a trustworthy valuation
    # is available; do not silently treat the native SOL amount as USD.
    asset = str(task.get("agreed_asset") or "USDC").upper()
    if asset != "USDC":
        raise HTTPException(
            status_code=409,
            detail="Authorization requires a verified USD valuation for the agreed asset.",
        )

    expected_revenue_usd = float(task.get("client_fee_usd") or 0.0)
    if expected_revenue_usd <= 0:
        raise HTTPException(
            status_code=400,
            detail="Cannot authorize a task with zero or unmeasured USD revenue.",
        )

    policy = get_current_policy()
    if not policy:
        raise HTTPException(status_code=500, detail="No active EconomicPolicy found. Fail closed.")
    if int(policy.max_task_budget_base_units) <= 0:
        raise HTTPException(
            status_code=500,
            detail="Policy max_task_budget_base_units is zero. Fail closed.",
        )

    min_margin = float(policy.min_margin_percent)
    if not 0.0 <= min_margin < 1.0:
        raise HTTPException(status_code=503, detail="Economic policy margin is invalid; authorization blocked.")

    # Reserve no more than both the policy cap and the revenue-compatible
    # budget after the required minimum margin.
    revenue_bu = int(round(expected_revenue_usd * 1_000_000))
    margin_budget_bu = int(revenue_bu * (1.0 - min_margin))
    budget_bu = min(int(policy.max_task_budget_base_units), margin_budget_bu)
    if budget_bu <= 0:
        raise HTTPException(status_code=400, detail="Task has no positive budget after the required margin.")

    client_id = task.get("client_id") or x_client_id or "marketplace_client"
    result = authorize_and_lock_task(
        task_id=task_id,
        invoice_id=None,
        estimated_cost_usd=budget_bu / 1_000_000,
        expected_revenue_usd=expected_revenue_usd,
        update_task_status=True,
        client_id=client_id,
    )
    status_value = getattr(result.status, "value", result.status)
    if status_value != "AUTHORIZED":
        raise HTTPException(
            status_code=400,
            detail=f"Task authorization denied ({getattr(result.error_code, 'value', result.error_code)}): {result.reason}",
        )

    auth_id = result.auth_id
    locked_budget_usd = int(result.budget_locked_bu) / 1_000_000
    if result.reason == "Already authorized; existing budget lock retained.":
        return {
            "status": "ALREADY_AUTHORIZED",
            "authorization_id": auth_id,
            "task_id": task_id,
            "execution_budget_usd": locked_budget_usd,
        }

    log_workflow_event(
        event_type="AUTHORIZED",
        task_id=task_id,
        client_id=client_id,
        previous_state="PENDING",
        new_state="AUTHORIZED",
        actor="policy_engine",
        details={
            "authorization_id": auth_id,
            "execution_budget_usd": locked_budget_usd,
            "budget_locked_base_units": int(result.budget_locked_bu),
        },
    )

    return {
        "status": "AUTHORIZED",
        "authorization_id": auth_id,
        "task_id": task_id,
        "execution_budget_usd": locked_budget_usd,
    }

@router.post("/api/catalog/tasks/{task_id}/execute")
def execute_task(
    task_id: str,
    x_client_id: Optional[str] = Header(None, alias="X-Client-ID"),
    _auth: None = Depends(require_catalog_operator),  # privileged action; fail closed
):
    from agent import ConwayAutomatonAgent
    
    with get_db() as conn:
        cursor = conn.cursor()
        task = _verify_client_isolation(cursor, task_id, x_client_id)
        if task["status"] != "AUTHORIZED":
            raise HTTPException(status_code=400, detail="Only AUTHORIZED tasks may execute.")
            
    client_id = task.get("client_id") or (x_client_id if isinstance(x_client_id, str) else "marketplace_client")
    log_workflow_event(
        event_type="EXECUTION_STARTED",
        task_id=task_id,
        client_id=client_id,
        previous_state="AUTHORIZED",
        new_state="EXECUTING",
        actor="conway_agent"
    )

    agent = ConwayAutomatonAgent()
    res = agent.execute_authorized_task(task_id)
    if res.get("status") == "FAILED":
        log_workflow_event(
            event_type="EXECUTION_FAILED",
            task_id=task_id,
            client_id=client_id,
            previous_state="EXECUTING",
            new_state="FAILED",
            actor="conway_agent",
            details={"reason": res.get("reason")}
        )
        raise HTTPException(status_code=500, detail=res.get("reason", "Unknown execution error"))
    
    log_workflow_event(
        event_type="EXECUTION_COMPLETED",
        task_id=task_id,
        client_id=client_id,
        previous_state="EXECUTING",
        new_state="COMPLETED",
        actor="conway_agent",
        details={"work_product_id": res.get("work_product_id")}
    )
    # Hand the finished work straight to the client (status change only: no
    # invoice, no money). A failure leaves it PENDING for the manual route.
    try:
        res["acceptance"] = submit_for_acceptance(task_id, x_client_id=task.get("client_id") or client_id)
    except HTTPException as exc:
        logger.warning("[catalog] auto-submit for acceptance failed for %s: %s", task_id, exc.detail)
        res["acceptance"] = {"status": "FAILED", "reason": str(exc.detail)}

    return res

@router.post("/api/catalog/tasks/{task_id}/submit_for_acceptance", dependencies=[Depends(require_catalog_client)])
def submit_for_acceptance(
    task_id: str, 
    expiry_seconds: Optional[float] = 86400.0,
    x_client_id: Optional[str] = Header(None, alias="X-Client-ID")
):
    now = time.time()
    expires_at = (now + expiry_seconds) if expiry_seconds is not None else None

    with get_db() as conn:
        cursor = conn.cursor()
        task = _verify_client_isolation(cursor, task_id, x_client_id)
        client_id = task.get("client_id") or (x_client_id if isinstance(x_client_id, str) else "marketplace_client")

        wp = cursor.execute("SELECT id, status, acceptance_status FROM work_products WHERE task_id = ?", (task_id,)).fetchone()
        if not wp:
            raise HTTPException(status_code=404, detail="Work product not found")
        if wp["status"] != "COMPLETED":
            raise HTTPException(status_code=400, detail="Only COMPLETED work can be submitted for acceptance.")
        if wp["acceptance_status"] not in ["PENDING", "AWAITING_CLIENT_ACCEPTANCE"]:
            raise HTTPException(status_code=400, detail=f"Cannot submit. Current acceptance status: {wp['acceptance_status']}")
            
        cursor.execute(
            "UPDATE work_products SET acceptance_status = 'AWAITING_CLIENT_ACCEPTANCE', acceptance_expires_at = ? WHERE task_id = ?", 
            (expires_at, task_id)
        )
        conn.commit()

    log_workflow_event(
        event_type="SUBMITTED_FOR_ACCEPTANCE",
        task_id=task_id,
        client_id=client_id,
        previous_state=wp["acceptance_status"],
        new_state="AWAITING_CLIENT_ACCEPTANCE",
        actor="system",
        details={"acceptance_expires_at": expires_at}
    )

    return {
        "status": "SUCCESS", 
        "acceptance_status": "AWAITING_CLIENT_ACCEPTANCE", 
        "task_id": task_id,
        "acceptance_expires_at": expires_at
    }

@router.post("/api/catalog/tasks/{task_id}/accept", dependencies=[Depends(require_catalog_client)])
def accept_task(task_id: str, x_client_id: Optional[str] = Header(None, alias="X-Client-ID")):
    now = time.time()
    with get_db() as conn:
        cursor = conn.cursor()
        task = _verify_client_isolation(cursor, task_id, x_client_id)
        client_id = task.get("client_id") or (x_client_id if isinstance(x_client_id, str) else "marketplace_client")

        wp = cursor.execute("SELECT id, acceptance_status, acceptance_expires_at FROM work_products WHERE task_id = ?", (task_id,)).fetchone()
        if not wp:
            raise HTTPException(status_code=404, detail="Work product not found")

        # Check expiration first
        if wp["acceptance_expires_at"] is not None and now > wp["acceptance_expires_at"]:
            cursor.execute("UPDATE work_products SET acceptance_status = 'EXPIRED' WHERE task_id = ?", (task_id,))
            conn.commit()
            log_workflow_event(
                event_type="EXPIRED",
                task_id=task_id,
                client_id=client_id,
                previous_state=wp["acceptance_status"],
                new_state="EXPIRED",
                actor="timer",
                details={"reason": "Acceptance window expired before client decision"}
            )
            raise HTTPException(status_code=400, detail="Cannot accept. Work product acceptance window has EXPIRED.")

        if wp["acceptance_status"] == "ACCEPTED":
            accepted_before = True
        else:
            accepted_before = False

        if accepted_before:
            pass
        elif wp["acceptance_status"] == "EXPIRED":
            raise HTTPException(status_code=400, detail="Cannot accept. Work product is EXPIRED.")
        elif wp["acceptance_status"] in ["REJECTED", "CANCELLED"]:
            raise HTTPException(status_code=400, detail=f"Cannot accept. Current status: {wp['acceptance_status']}")
        elif wp["acceptance_status"] != "AWAITING_CLIENT_ACCEPTANCE":
            raise HTTPException(status_code=400, detail=f"Cannot accept. Current status: {wp['acceptance_status']}")
        else:
            cursor.execute("UPDATE work_products SET acceptance_status = 'ACCEPTED' WHERE task_id = ?", (task_id,))
            conn.commit()

    if not accepted_before:
        log_workflow_event(
            event_type="ACCEPTED",
            task_id=task_id,
            client_id=client_id,
            previous_state=wp["acceptance_status"],
            new_state="ACCEPTED",
            actor=client_id or "client"
        )

    res = {"status": "SUCCESS", "acceptance_status": "ACCEPTED", "task_id": task_id,
           "delivery": _auto_deliver(task_id, task)}
    if accepted_before:
        res["already_accepted"] = True
    return res


def _auto_deliver(task_id: str, task: Dict[str, Any]) -> Dict[str, Any]:
    """Deliver + invoice as soon as the client accepts (no LLM, no separate
    /deliver call). Price and client come from the stored task exactly as in
    deliver_task. Idempotent; a failure never undoes the acceptance — the
    client can still call /deliver."""
    from economic_core.value_delivery import deliver_work_product

    try:
        with get_db() as conn:
            auth = conn.execute("SELECT client_id FROM task_authorizations WHERE task_id = ?",
                                (task_id,)).fetchone()
        client_id = task.get("client_id") or (auth["client_id"] if auth else "marketplace_client")
        return deliver_work_product(task_id, client_id=client_id,
                                    agreed_price_usd=task.get("client_fee_usd") or 0.0)
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning("[catalog] auto-delivery failed for %s: %s", task_id, exc)
        return {"status": "FAILED", "reason": f"AUTO_DELIVERY_ERROR: {type(exc).__name__}"}

@router.post("/api/catalog/tasks/{task_id}/reject", dependencies=[Depends(require_catalog_client)])
def reject_task(task_id: str, x_client_id: Optional[str] = Header(None, alias="X-Client-ID")):
    now = time.time()
    with get_db() as conn:
        cursor = conn.cursor()
        task = _verify_client_isolation(cursor, task_id, x_client_id)
        client_id = task.get("client_id") or (x_client_id if isinstance(x_client_id, str) else "marketplace_client")

        wp = cursor.execute("SELECT id, acceptance_status, acceptance_expires_at FROM work_products WHERE task_id = ?", (task_id,)).fetchone()
        if not wp:
            raise HTTPException(status_code=404, detail="Work product not found")

        # Check expiration
        if wp["acceptance_expires_at"] is not None and now > wp["acceptance_expires_at"]:
            cursor.execute("UPDATE work_products SET acceptance_status = 'EXPIRED' WHERE task_id = ?", (task_id,))
            conn.commit()
            log_workflow_event(
                event_type="EXPIRED",
                task_id=task_id,
                client_id=client_id,
                previous_state=wp["acceptance_status"],
                new_state="EXPIRED",
                actor="timer"
            )
            raise HTTPException(status_code=400, detail="Cannot reject. Work product has EXPIRED.")

        if wp["acceptance_status"] == "REJECTED":
            return {"status": "SUCCESS", "acceptance_status": "REJECTED", "task_id": task_id, "already_rejected": True}

        if wp["acceptance_status"] != "AWAITING_CLIENT_ACCEPTANCE":
            raise HTTPException(status_code=400, detail=f"Cannot reject. Current status: {wp['acceptance_status']}")
            
        cursor.execute("UPDATE work_products SET acceptance_status = 'REJECTED' WHERE task_id = ?", (task_id,))
        conn.commit()

    log_workflow_event(
        event_type="REJECTED",
        task_id=task_id,
        client_id=client_id,
        previous_state=wp["acceptance_status"],
        new_state="REJECTED",
        actor=client_id or "client"
    )

    return {"status": "SUCCESS", "acceptance_status": "REJECTED", "task_id": task_id}

@router.post("/api/catalog/tasks/{task_id}/cancel", dependencies=[Depends(require_catalog_client)])
def cancel_task(task_id: str, x_client_id: Optional[str] = Header(None, alias="X-Client-ID")):
    now = time.time()
    with get_db() as conn:
        cursor = conn.cursor()
        task = _verify_client_isolation(cursor, task_id, x_client_id)
        client_id = task.get("client_id") or (x_client_id if isinstance(x_client_id, str) else "marketplace_client")

        wp = cursor.execute("SELECT id, acceptance_status, acceptance_expires_at FROM work_products WHERE task_id = ?", (task_id,)).fetchone()
        if not wp:
            raise HTTPException(status_code=404, detail="Work product not found")

        # Check expiration
        if wp["acceptance_expires_at"] is not None and now > wp["acceptance_expires_at"]:
            cursor.execute("UPDATE work_products SET acceptance_status = 'EXPIRED' WHERE task_id = ?", (task_id,))
            conn.commit()
            log_workflow_event(
                event_type="EXPIRED",
                task_id=task_id,
                client_id=client_id,
                previous_state=wp["acceptance_status"],
                new_state="EXPIRED",
                actor="timer"
            )
            raise HTTPException(status_code=400, detail="Cannot cancel. Work product has EXPIRED.")

        if wp["acceptance_status"] == "CANCELLED":
            return {"status": "SUCCESS", "acceptance_status": "CANCELLED", "task_id": task_id, "already_cancelled": True}

        if wp["acceptance_status"] != "AWAITING_CLIENT_ACCEPTANCE":
            raise HTTPException(status_code=400, detail=f"Cannot cancel. Current status: {wp['acceptance_status']}")
            
        cursor.execute("UPDATE work_products SET acceptance_status = 'CANCELLED' WHERE task_id = ?", (task_id,))
        conn.commit()

    log_workflow_event(
        event_type="CANCELLED",
        task_id=task_id,
        client_id=client_id,
        previous_state=wp["acceptance_status"],
        new_state="CANCELLED",
        actor=client_id or "client"
    )

    return {"status": "SUCCESS", "acceptance_status": "CANCELLED", "task_id": task_id}

@router.post("/api/catalog/tasks/{task_id}/expire", dependencies=[Depends(require_catalog_client)])
def expire_task(task_id: str, x_client_id: Optional[str] = Header(None, alias="X-Client-ID")):
    with get_db() as conn:
        cursor = conn.cursor()
        task = _verify_client_isolation(cursor, task_id, x_client_id)
        client_id = task.get("client_id") or x_client_id

        wp = cursor.execute("SELECT id, acceptance_status FROM work_products WHERE task_id = ?", (task_id,)).fetchone()
        if not wp:
            raise HTTPException(status_code=404, detail="Work product not found")

        if wp["acceptance_status"] == "ACCEPTED":
            raise HTTPException(status_code=400, detail="ACCEPTED work cannot become EXPIRED.")

        if wp["acceptance_status"] == "EXPIRED":
            return {"status": "SUCCESS", "acceptance_status": "EXPIRED", "task_id": task_id, "already_expired": True}

        if wp["acceptance_status"] not in ["AWAITING_CLIENT_ACCEPTANCE", "PENDING"]:
            raise HTTPException(status_code=400, detail=f"Cannot expire work in status {wp['acceptance_status']}")

        cursor.execute("UPDATE work_products SET acceptance_status = 'EXPIRED' WHERE task_id = ?", (task_id,))
        conn.commit()

    log_workflow_event(
        event_type="EXPIRED",
        task_id=task_id,
        client_id=client_id,
        previous_state=wp["acceptance_status"],
        new_state="EXPIRED",
        actor="system_timeout"
    )

    return {"status": "SUCCESS", "acceptance_status": "EXPIRED", "task_id": task_id}

@router.post("/api/catalog/tasks/{task_id}/deliver", dependencies=[Depends(require_catalog_client)])
def deliver_task(task_id: str, x_client_id: Optional[str] = Header(None, alias="X-Client-ID")):
    from economic_core.value_delivery import deliver_work_product
    
    with get_db() as conn:
        cursor = conn.cursor()
        task = _verify_client_isolation(cursor, task_id, x_client_id)
            
        wp = cursor.execute("SELECT id, status, delivery_status, acceptance_status FROM work_products WHERE task_id = ?", (task_id,)).fetchone()
        if not wp:
            raise HTTPException(status_code=404, detail="Work product not found")
        if wp["status"] != "COMPLETED":
            raise HTTPException(status_code=400, detail="Only COMPLETED work may be delivered.")
        if wp["acceptance_status"] == "EXPIRED":
            raise HTTPException(status_code=400, detail="Cannot deliver EXPIRED work product.")
        if wp["acceptance_status"] != "ACCEPTED":
            raise HTTPException(status_code=400, detail=f"Only ACCEPTED work may be delivered. Current status: {wp['acceptance_status']}")
        if wp["delivery_status"] == "DELIVERED":
            # accept_task delivers automatically; keep the invoice reachable here.
            inv = cursor.execute("SELECT invoice_id FROM invoices WHERE task_id = ?", (task_id,)).fetchone()
            return {"status": "ALREADY_DELIVERED", "delivery_status": "DELIVERED",
                    "work_product_id": wp["id"], "invoice_id": inv["invoice_id"] if inv else None}
            
        auth = cursor.execute("SELECT * FROM task_authorizations WHERE task_id = ?", (task_id,)).fetchone()
        client_id = task.get("client_id") or (auth["client_id"] if auth else "marketplace_client")
            
    res = deliver_work_product(task_id, client_id=client_id, agreed_price_usd=task["client_fee_usd"])
    if res.get("status") == "FAILED":
        raise HTTPException(status_code=500, detail=res.get("reason", "Delivery failed"))
        
    return res

@router.get("/api/catalog/tasks/{task_id}", dependencies=[Depends(require_catalog_client)])
def get_task_details(task_id: str, x_client_id: Optional[str] = Header(None, alias="X-Client-ID")):
    with get_db() as conn:
        cursor = conn.cursor()
        task = _verify_client_isolation(cursor, task_id, x_client_id)
        wp = cursor.execute("SELECT * FROM work_products WHERE task_id = ?", (task_id,)).fetchone()
        inv = cursor.execute("SELECT * FROM invoices WHERE task_id = ?", (task_id,)).fetchone()
        
    return {
        "task": task,
        "work_product": dict(wp) if wp else None,
        "invoice": dict(inv) if inv else None
    }

@router.get("/api/catalog/tasks/{task_id}/audit_log", dependencies=[Depends(require_catalog_client)])
def get_task_audit_log(task_id: str, x_client_id: Optional[str] = Header(None, alias="X-Client-ID")):
    with get_db() as conn:
        cursor = conn.cursor()
        _verify_client_isolation(cursor, task_id, x_client_id)
        
    return {"task_id": task_id, "events": get_workflow_audit_logs(task_id)}
