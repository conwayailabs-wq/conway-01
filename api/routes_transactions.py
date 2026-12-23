from fastapi import APIRouter, HTTPException, Depends
from typing import Dict, Any
from pydantic import BaseModel
from security.auth import require_operator
from database import get_agent_state, update_agent_state, get_db, log_audit, get_transactions
from wallet import agent_wallet
from api.routes_tasks import resume_task_after_approval_impl

router = APIRouter(prefix="/api")

class MultisigApprovalRequest(BaseModel):
    tx_id: str
    operator_id: str
    payload_b64: str
    signature_b64: str
    recipient: str
    amount_usd: float

@router.get("/transactions")
def list_transactions(_auth: None = Depends(require_operator)):
    txs = get_transactions(limit=50)
    pending_approvals = [t for t in txs if t["status"] == "PENDING_APPROVAL"]
    return {
        "transactions": txs,
        "pending_approvals": pending_approvals,
        "count_pending": len(pending_approvals)
    }

@router.post("/transactions/approvals")
def submit_multisig_approval(req: MultisigApprovalRequest, _auth: None = Depends(require_operator)):
    import math
    if not math.isfinite(req.amount_usd) or req.amount_usd <= 0:
        raise HTTPException(status_code=400, detail="amount_usd must be finite and positive.")
    from security.multisig import add_approval
    try:
        return add_approval(
            tx_id=req.tx_id,
            operator_id=req.operator_id,
            payload_b64=req.payload_b64,
            signature_b64=req.signature_b64,
            recipient=req.recipient,
            amount_usd=req.amount_usd,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

@router.get("/transactions/approvals/{tx_id}")
def list_tx_approvals(tx_id: str, _auth: None = Depends(require_operator)):
    from security.multisig import check_approvals, list_approvals
    return {
        "tx_id": tx_id,
        "approvals": list_approvals(tx_id),
        "status": check_approvals(tx_id)[1],
    }

from models import TransactionApprovalRequest

@router.post("/approve-tx")
def approve_transaction(req: TransactionApprovalRequest, _auth: None = Depends(require_operator)):
    state = get_agent_state()
    if state.get("is_killed"):
        raise HTTPException(status_code=400, detail="Agent deactivated. Cannot approve transactions.")
        
    try:
        updated_tx = agent_wallet.execute_approved_transaction(req.transaction_id)

        # Phase R1 (replication): a FUND_CHILD approval debits the parent and
        # must credit the child exactly once. Idempotent (ledger-checked);
        # a credit failure never masks the approval itself — it is audited.
        funding_credit = None
        if (updated_tx.get("tx_type") or "") == "FUND_CHILD":
            try:
                from replication import apply_child_funding, _resolve_child_by_funding_address
                child_id = _resolve_child_by_funding_address(updated_tx.get("recipient") or "")
                if child_id:
                    funding_credit = apply_child_funding({**updated_tx, "child_id": child_id})
                else:
                    log_audit(
                        "CHILD_FUNDING_CREDIT_ERROR",
                        "ERROR",
                        f"FUND_CHILD approved but no child matches the recipient (tx {req.transaction_id}).",
                        details={"tx_id": req.transaction_id, "recipient": updated_tx.get("recipient")},
                    )
            except Exception as fund_exc:
                log_audit(
                    "CHILD_FUNDING_CREDIT_ERROR",
                    "ERROR",
                    f"Failed to credit child after approving tx {req.transaction_id}: {fund_exc}",
                    details={"tx_id": req.transaction_id},
                )

        # GAP 4 (economy): an OWNER_PROFIT_WITHDRAWAL approval must debit the
        # agent's profit bucket exactly once. Block 1 (proven: tx_1e95c8cfee has
        # two identical WITHDRAWAL ledger rows): wallet.execute_approved_transaction
        # ALREADY calls economy.apply_owner_withdrawal after the broadcast, so
        # calling it again here debited the bucket twice. The wallet is the
        # single owner of that debit; this route only reports it.
        withdrawal_applied = None
        if (updated_tx.get("tx_type") or "") == "OWNER_PROFIT_WITHDRAWAL":
            try:
                withdrawal_applied = {
                    "amount": float(updated_tx.get("amount") or 0.0),
                    "agent_id": updated_tx.get("agent_id"),
                }
                log_audit(
                    "OWNER_WITHDRAWAL_APPLIED",
                    "INFO",
                    f"Saque de lucro aplicado: ${updated_tx.get('amount')} do agent {updated_tx.get('agent_id')}.",
                    details={"tx_id": req.transaction_id, "amount": updated_tx.get("amount")},
                )
            except Exception as wd_exc:
                log_audit(
                    "OWNER_WITHDRAWAL_ERROR",
                    "ERROR",
                    f"Failed to apply profit withdrawal on tx {req.transaction_id}: {wd_exc}",
                    details={"tx_id": req.transaction_id},
                )
        
        # Resume agent status if it was waiting for approval
        if state.get("status") == "AWAITING_APPROVAL":
            update_agent_state({"status": "ALIVE"})
            
        log_audit("HUMAN_APPROVAL", "INFO", f"Transaction #{req.transaction_id} APPROVED AND PROCESSED by the operator.", details={"tx_id": req.transaction_id})
        resume = resume_task_after_approval_impl()

        # Phase R-Autonomo: notify the operator on every approval.
        try:
            from alerting import send_alert
            send_alert(
                "APPROVE",
                f"Transaction {req.transaction_id} approved ({updated_tx.get('amount')} {updated_tx.get('tx_type')}).",
                {"tx_id": req.transaction_id, "amount": updated_tx.get("amount"), "tx_type": updated_tx.get("tx_type")},
            )
        except Exception as _e:
            import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

        return {"status": "SUCCESS", "transaction": updated_tx, "resume": resume, "funding_credit": funding_credit, "withdrawal_applied": withdrawal_applied}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/transactions/pending-approval")
def list_pending_approval_transactions(_auth: None = Depends(require_operator)):
    """Read-only list of transactions awaiting human approval. Never exposes keys or secrets."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, tx_type, amount, recipient, token, status, timestamp,
                   approved_by_human, task_step_id, agent_id, idempotency_key, status_onchain
            FROM transactions
            WHERE status IN ('PENDING_APPROVAL', 'READY')
            ORDER BY timestamp DESC
            LIMIT 50
        """)
        rows = cursor.fetchall()
    return {
        "count": len(rows),
        "transactions": [dict(r) for r in rows]
    }

@router.post("/reject-tx")
def reject_transaction(req: TransactionApprovalRequest, _auth: None = Depends(require_operator)):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM transactions WHERE id = ?", (req.transaction_id,))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Transaction not found.")

        tx = dict(row)
        if tx["status"] == "COMPLETED":
            raise HTTPException(status_code=400, detail="Transaction already executed cannot be rejected.")
        # Block 1: a row that was already broadcast (status_onchain SUBMITTED/
        # CONFIRMED) must never be relabelled REJECTED, whatever `status` says —
        # that is how 3 confirmed on-chain withdrawals ended up REJECTED.
        if (tx.get("status_onchain") or "").upper() in ("SUBMITTED", "CONFIRMED"):
            raise HTTPException(
                status_code=409,
                detail="Transaction was already broadcast on-chain; it cannot be rejected. Reconcile instead.",
            )
        if tx["status"] == "REJECTED":
            return {"status": "REJECTED", "transaction_id": req.transaction_id}

        cursor.execute("UPDATE transactions SET status = 'REJECTED' WHERE id = ?", (req.transaction_id,))
        if tx.get("task_step_id"):
            cursor.execute(
                "UPDATE task_steps SET status = 'FAILED', output = ? WHERE id = ?",
                (f"[SolanaUSDCTransfer REJECTED] Transaction {req.transaction_id} rejected by the human operator.", tx["task_step_id"])
            )
            cursor.execute(
                "UPDATE tasks SET status = 'FAILED' WHERE id = (SELECT task_id FROM task_steps WHERE id = ?)",
                (tx["task_step_id"],)
            )
        conn.commit()
        
    log_audit("HUMAN_REJECTION", "WARN", f"Transaction #{req.transaction_id} REJECTED by the human operator.", details={"tx_id": req.transaction_id})
    return {"status": "REJECTED", "transaction_id": req.transaction_id}
