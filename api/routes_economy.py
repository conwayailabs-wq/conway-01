from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Dict, Any
from database import get_db
from economy import economy_summary, get_ledger, stage_owner_withdrawal
from models import OwnerWithdrawRequest
from security.auth import require_operator
from economic_core.pricing import PricingEngine
from economic_core.status import determine_economic_status
from policy.engine import get_treasury_status

from config import config

router = APIRouter(prefix="/api/economy", tags=["economy"])


class MatchUnallocatedPaymentRequest(BaseModel):
    invoice_id: str = Field(..., min_length=1, max_length=128)


def _require_economy_operator_auth_enabled() -> None:
    """Money-reclassification endpoints never inherit the auth-disabled dev bypass."""
    if not config.REQUIRE_OPERATOR_AUTH:
        raise HTTPException(
            status_code=503,
            detail="Financial rematching blocked while REQUIRE_OPERATOR_AUTH is false.",
        )


@router.post(
    "/unallocated/{signature}/match",
    dependencies=[Depends(_require_economy_operator_auth_enabled), Depends(require_operator)],
)
def rematch_unallocated_payment(signature: str, req: MatchUnallocatedPaymentRequest) -> Dict[str, Any]:
    """Reclassify a validated unallocated USDC payment to its memo-proven invoice."""
    if not signature or len(signature) > 128:
        raise HTTPException(status_code=400, detail="Invalid transaction signature.")
    from economic_core.value_delivery import match_unallocated_payment_to_invoice

    result = match_unallocated_payment_to_invoice(signature, req.invoice_id)
    if result.get("status") != "SUCCESS":
        raise HTTPException(status_code=409, detail=result)
    return result


@router.get("/reconciled")
def get_reconciled_economics(_auth: None = Depends(require_operator)) -> Dict[str, Any]:
    """Block 7: revenue/cost/P&L/capital/reserve/runway per channel, derived ONLY
    from the on-chain reconciliation. UNKNOWN where a price would be needed."""
    from finance.economics_report import economics_report

    try:
        return economics_report()
    except Exception as exc:  # noqa: BLE001 - no reconciliation tables yet
        return {"status": "UNRECONCILED", "reason": f"reconciliation unavailable ({type(exc).__name__})"}

@router.get("/task/{task_id}")
def get_task_economy(task_id: str) -> Dict[str, Any]:
    with get_db() as conn:
        task = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
            
        cost_row = conn.execute("SELECT * FROM task_costs WHERE task_id = ?", (task_id,)).fetchone()
        rev_row = conn.execute("SELECT SUM(amount) as total FROM revenues WHERE task_id = ?", (task_id,)).fetchone()
        exp_row = conn.execute("SELECT SUM(amount) as total FROM expenses WHERE task_id = ?", (task_id,)).fetchone()

    total_cost = None
    if cost_row and cost_row["total_cost_estimate"] is not None:
        total_cost = cost_row["total_cost_estimate"]
        
    revenue = None
    if rev_row and rev_row["total"] is not None:
        revenue = rev_row["total"]

    pricing = PricingEngine.calculate_price(task_id, total_cost)
    economic_status = determine_economic_status(total_cost, revenue)

    return {
        "task_id": task_id,
        "cost": total_cost,
        "price": pricing["price"],
        "margin": pricing["gross_margin"],
        "margin_percentage": pricing["margin_percentage"],
        "revenue": revenue,
        "expenses": exp_row["total"] if exp_row else 0.0,
        "economic_status": economic_status
    }

@router.get("/economist")
def economist_readout() -> Dict[str, Any]:
    """Phase E1 — The Economist readout (read-only).

    Single-truth PnL over the trailing 7 days plus the deterministic daily
    verdict (DAY_TO_EARN vs BALANCED). Never signs, never broadcasts.
    """
    from economic_core.economist import (
        economist_pnl,
        economist_verdict,
        economist_day_close,
        last_day_close,
        open_ar_usdc,
    )

    pnl = economist_pnl(days=7)
    verdict = economist_verdict(force_recompute=True)
    close = economist_day_close()
    return {
        "ok": True,
        "pnl_7d": pnl,
        "verdict": verdict,
        "day_close": close,
        "open_ar_usdc": open_ar_usdc(),
        "note": "Phase E1 — read-only accounting; no signing/broadcast.",
    }


@router.get("/creator-goal")
def creator_goal_readout() -> Dict[str, Any]:
    """Read-only creator payout goal ($ target within N days).

    Progress is DERIVED from COMPLETED OWNER_PROFIT_WITHDRAWAL transactions in
    the active window (staged / awaiting / rejected / failed excluded), so the
    number can never be self-declared. No signing, no broadcast, no writes
    beyond the arm-once window marker.
    """
    from agent_core.creator_goal import get_creator_goal

    return get_creator_goal()


def _invoice_asset_sql(alias: str = "") -> str:
    """Return a conservative SQL expression for invoice denomination.

    Historical SQLite migrations added payment_asset with a USDC default.
    If the old currency column says SOL while payment_asset says USDC, the two
    fields conflict; report UNKNOWN instead of silently treating lamports as
    micro-USDC.
    """
    if alias not in ("", "i"):
        raise ValueError("unsupported fixed SQL alias")
    prefix = f"{alias}." if alias else ""
    pay_asset = f"UPPER(COALESCE(NULLIF({prefix}payment_asset, ''), 'USDC'))"
    currency = f"UPPER(COALESCE(NULLIF({prefix}currency, ''), 'USD'))"
    return f"""
        CASE
            WHEN {pay_asset} IN ('USDC', 'SOL')
             AND {currency} IN ('USDC', 'SOL')
             AND {pay_asset} <> {currency}
                THEN 'UNKNOWN'
            WHEN {pay_asset} = 'USDC'
             AND {currency} NOT IN ('USD', 'USDC')
                THEN 'UNKNOWN'
            WHEN {pay_asset} = 'SOL'
             AND {currency} NOT IN ('USD', 'SOL')
                THEN 'UNKNOWN'
            WHEN {pay_asset} IN ('USDC', 'SOL')
                THEN {pay_asset}
            WHEN {currency} IN ('USDC', 'SOL')
                THEN 'UNKNOWN'
            ELSE {pay_asset}
        END
    """


@router.get("/dashboard/v2")
def get_economy_dashboard_v2() -> Dict[str, Any]:
    from economic_core.runway import generate_financial_snapshot
    from payment_service.reconciliation import USDC_FACTOR
    
    # 1. Get Financial Snapshot (Runway, Liquidity, Health)
    snapshot = generate_financial_snapshot()
    
    # 2. Get Realized Revenue (reconciled payments)
    # 3. Get Accounts Receivable (OPEN invoices)
    invoice_asset_sql = _invoice_asset_sql()
    invoice_asset_sql_i = _invoice_asset_sql("i")
    with get_db() as conn:
        # Join payments to invoice asset metadata before dividing base units:
        # a SOL payment is lamports, never micro-USDC.
        rev_row = conn.execute(
            f"""
            SELECT COALESCE(SUM(p.amount_base_units), 0) AS total
            FROM invoice_payments p
            JOIN invoices i ON i.invoice_id = p.invoice_id
            WHERE p.reconciliation_status = 'RECONCILED'
              AND {invoice_asset_sql_i} = 'USDC'
            """  # nosec B608 - static internal SQL CASE expression
        ).fetchone()
        realized_revenue_usdc = (rev_row["total"] or 0) / USDC_FACTOR

        ar_rows = conn.execute(
            f"""
            SELECT
                {invoice_asset_sql} AS asset,
                COALESCE(SUM(amount), 0.0) AS total_amount,
                COALESCE(SUM(expected_amount_base_units), 0) AS total_base_units,
                COUNT(*) AS invoice_count,
                COUNT(expected_amount_base_units) AS exact_base_units_count
            FROM invoices
            WHERE status = 'OPEN'
            GROUP BY {invoice_asset_sql}
            """  # nosec B608 - static internal SQL CASE expression
        ).fetchall()
        accounts_receivable_by_asset = {
            str(row["asset"]): {
                "amount": float(row["total_amount"] or 0.0),
                # Missing base-unit records mean unknown, not zero.
                "amount_base_units": (
                    int(row["total_base_units"] or 0)
                    if int(row["exact_base_units_count"]) == int(row["invoice_count"])
                    else None
                ),
            }
            for row in ar_rows
        }
        accounts_receivable_usdc = accounts_receivable_by_asset.get("USDC", {}).get("amount", 0.0)

        realized_rows = conn.execute(
            f"""
            SELECT
                {invoice_asset_sql_i} AS asset,
                COALESCE(SUM(p.amount_base_units), 0) AS total_base_units
            FROM invoice_payments p
            JOIN invoices i ON i.invoice_id = p.invoice_id
            WHERE p.reconciliation_status = 'RECONCILED'
            GROUP BY {invoice_asset_sql_i}
            """  # nosec B608 - static internal SQL CASE expression
        ).fetchall()
        realized_revenue_base_units_by_asset = {
            str(row["asset"]): int(row["total_base_units"] or 0)
            for row in realized_rows
        }

        # Calculate costs (planning + execution) for tasks that are completed
        # Aggregate task-level and step-level costs independently. Joining
        # task planning_cost_usd to multiple steps first would count each
        # task's planning cost once per step.
        cost_row = conn.execute(
            """
            SELECT
                (
                    SELECT COALESCE(SUM(planning_cost_usd), 0.0)
                    FROM tasks
                    WHERE status IN ('COMPLETED', 'DELIVERED')
                ) + (
                    SELECT COALESCE(SUM(ts.llm_cost_usd), 0.0)
                    FROM task_steps ts
                    JOIN tasks t ON t.id = ts.task_id
                    WHERE t.status IN ('COMPLETED', 'DELIVERED')
                ) AS total_cost
            """
        ).fetchone()
        measured_costs_usdc = cost_row["total_cost"] or 0.0
        
        # Get virtual seed strictly separated
        tsy = conn.execute("SELECT virtual_seed_bu FROM treasury_allocations WHERE id = 'default_treasury'").fetchone()
        virtual_seed_usdc = (tsy["virtual_seed_bu"] or 0) / USDC_FACTOR

    # Calculate profit from real revenue minus measured costs
    measured_profit_usdc = realized_revenue_usdc - measured_costs_usdc

    # Extract available liquidity in USDC from the snapshot (if any)
    available_real_liquidity_usdc = 0.0
    for liq in snapshot.liquidity:
        if liq.asset == "USDC_BASE_UNITS":
            # The available amount is already in base units, but we need to format it or use it as is
            available_real_liquidity_usdc = liq.available_amount / USDC_FACTOR

    return {
        "financial_health": snapshot.financial_health.value,
        "runway_status": snapshot.runway_status.value,
        "runway_days_measured": snapshot.runway_days_measured,
        "unmeasured_cost_categories": snapshot.unmeasured_cost_categories,
        "available_real_liquidity_usdc": available_real_liquidity_usdc,
        "accounts_receivable_usdc": accounts_receivable_usdc,
        "accounts_receivable_by_asset": accounts_receivable_by_asset,
        "realized_revenue_usdc": realized_revenue_usdc,
        "realized_revenue_base_units_by_asset": realized_revenue_base_units_by_asset,
        "measured_costs_usdc": measured_costs_usdc,
        "measured_profit_usdc": measured_profit_usdc,
        "virtual_seed_usdc": virtual_seed_usdc,
        "liquidity_assets": [l.to_dict() for l in snapshot.liquidity],
        "security": {
            "phase": "Phase 7C E2E VALIDATED",
            "broadcast": "ACTIVE" if bool(getattr(config, "ALLOW_ONCHAIN_BROADCAST", False)) else "BLOCKED",
            "signing": "ACTIVE" if bool(getattr(config, "MAINNET_AUTOMATON_MODE", False)) else "BLOCKED",
            "autonomous_spending": "ACTIVE" if bool(getattr(config, "DEVNET_AUTONOMOUS_EXECUTION", False)) else "BLOCKED",
            "mainnet": "ACTIVE" if bool(getattr(config, "MAINNET_AUTOMATON_MODE", False)) else "BLOCKED"
        }
    }

@router.get("/dashboard")
def get_economy_dashboard() -> Dict[str, Any]:
    def fmt(val):
        return round(val, 6) if val is not None else "N/A"

    # ── Phase 2: Revenue / Cost accounting ──────────────────────────────────
    with get_db() as conn:
        rev_row = conn.execute("SELECT SUM(amount) as total, COUNT(*) as cnt FROM revenues").fetchone()
        exp_row = conn.execute("SELECT SUM(amount) as total FROM expenses").fetchone()
        cost_row = conn.execute(
            "SELECT SUM(total_cost_estimate) as total, COUNT(*) as cnt FROM task_costs WHERE total_cost_estimate IS NOT NULL"
        ).fetchone()
        # ── Phase 3: Invoice / Payment counts ───────────────────────────────
        inv_paid_row = conn.execute(
            "SELECT COUNT(*) as cnt FROM invoices WHERE status = 'PAID'"
        ).fetchone()
        inv_open_row = conn.execute(
            "SELECT COUNT(*) as cnt FROM invoices WHERE status = 'OPEN'"
        ).fetchone()
        reconciled_row = conn.execute(
            "SELECT COUNT(*) as cnt FROM invoice_payments WHERE reconciliation_status = 'RECONCILED'"
        ).fetchone()
        # ── Phase 4: Task authorization counts ──────────────────────────────
        auth_row = conn.execute(
            "SELECT COUNT(*) as cnt FROM task_authorizations WHERE status = 'AUTHORIZED'"
        ).fetchone()
        running_row = conn.execute(
            "SELECT COUNT(*) as cnt FROM tasks WHERE status IN ('IN_PROGRESS', 'RUNNING')"
        ).fetchone()

    total_revenue = rev_row["total"] if rev_row and rev_row["total"] is not None else None
    total_expenses = exp_row["total"] if exp_row and exp_row["total"] is not None else None
    total_task_costs = cost_row["total"] if cost_row and cost_row["total"] is not None else None
    task_count_rev = rev_row["cnt"] if rev_row else 0
    task_count_cost = cost_row["cnt"] if cost_row else 0

    gross_margin = None
    realized_margin_pct = "N/A"
    if total_revenue is not None and total_task_costs is not None:
        gross_margin = total_revenue - total_task_costs
        if total_revenue > 0:
            realized_margin_pct = f"{round((gross_margin / total_revenue) * 100, 2)}%"

    avg_cost = (total_task_costs / task_count_cost) if task_count_cost > 0 and total_task_costs is not None else None
    avg_revenue = (total_revenue / task_count_rev) if task_count_rev > 0 and total_revenue is not None else None

    profitability = "N/A"
    if total_revenue is not None and total_expenses is not None:
        if total_revenue > total_expenses:
            profitability = "PROFITABLE"
        elif total_revenue < total_expenses:
            profitability = "LOSS"
        else:
            profitability = "BREAK_EVEN"

    # ── Phase 4: Treasury (virtual ledger) ──────────────────────────────────
    treasury = get_treasury_status()

    return {
        # Phase 2 — Revenue / Cost
        "Revenue_USDC": fmt(total_revenue),
        "Actual_Costs_USDC": fmt(total_task_costs),
        "Expenses_USDC": fmt(total_expenses),
        "Realized_Profit_USDC": fmt(gross_margin),
        "Realized_Margin": realized_margin_pct,
        "Avg_Cost_Per_Task_USDC": fmt(avg_cost),
        "Avg_Revenue_Per_Task_USDC": fmt(avg_revenue),
        "Profitability": profitability,
        # Phase 3 — Invoice / Payment
        "Paid_Invoices": inv_paid_row["cnt"] if inv_paid_row else "N/A",
        "Open_Invoices": inv_open_row["cnt"] if inv_open_row else "N/A",
        "Reconciled_Payments": reconciled_row["cnt"] if reconciled_row else "N/A",
        # Phase 4 — Treasury Virtual Ledger
        "Treasury_Total_USDC": treasury.get("total_balance_usdc", "N/A"),
        "Treasury_Reserve_USDC": treasury.get("operating_reserve_usdc", "N/A"),
        "Treasury_Committed_USDC": treasury.get("committed_funds_usdc", "N/A"),
        "Treasury_Retained_Profit_USDC": treasury.get("profit_retained_usdc", "N/A"),
        "Treasury_Operating_Budget_USDC": treasury.get("operating_budget_usdc", "N/A"),
        "Treasury_Available_Budget_USDC": treasury.get("available_operating_budget_usdc", "N/A"),
        "Treasury_Freshness": treasury.get("treasury_freshness", "N/A"),
        "Treasury_Staleness_Seconds": treasury.get("staleness_seconds", "N/A"),
        "Treasury_Ledger_Type": treasury.get("ledger_type", "N/A"),
        "Treasury_Network": treasury.get("network", "N/A"),
        "Treasury_Asset": treasury.get("asset", "N/A"),
        # Phase 4 — Task Authorization
        "Economically_Authorized_Tasks": auth_row["cnt"] if auth_row else "N/A",
        "Running_Tasks": running_row["cnt"] if running_row else "N/A",
        # Security declaration
        "Payment_Method": "Solana USDC only",
        "Fiat_Gateway": "NONE",
        "Stripe": "DISABLED",
        "Autonomy_Level": 2,
        "Auto_Reinvest_Profit": False,
        # Backward compatibility for old dashboard keys
        "Revenue": fmt(total_revenue),
        "Expenses": fmt(total_expenses),
        "Task Costs": fmt(total_task_costs),
        "Gross Margin": fmt(gross_margin),
        "Average Cost / Task": fmt(avg_cost),
        "Average Revenue / Task": fmt(avg_revenue),
        "Profitability": profitability,
        "Treasury Balance": treasury.get("total_balance_usdc", "N/A"),
        "Runway": "N/A",
    }

@router.get("/treasury")
def get_treasury_dashboard() -> Dict[str, Any]:
    """Read-only treasury status endpoint. No actions permitted."""
    return get_treasury_status()

@router.get("/policy")
def get_current_policy_status() -> Dict[str, Any]:
    """Read-only view of the current active economic policy."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM economic_policies ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
        if not row:
            return {"error": "No policy defined"}
        p = dict(row)
        usdc = lambda bu: round(bu / 1_000_000, 6)
        return {
            "policy_id": p["policy_id"],
            "autonomy_level": p["autonomy_level"],
            "min_margin_percent": p["min_margin_percent"],
            "max_task_budget_usdc": usdc(p["max_task_budget_base_units"]),
            "daily_spending_limit_usdc": usdc(p["daily_spending_limit_base_units"]),
            "min_operating_reserve_usdc": usdc(p["min_operating_reserve_base_units"]),
            "auto_reinvest_profit": False,
            "fiat_gateway": "NONE",
            "payment_network": config.NETWORK,
            "payment_asset": "USDC",
        }

@router.get("/authorization/{task_id}")
def get_task_authorization(task_id: str) -> Dict[str, Any]:
    """Read-only view of the policy engine decision for a task."""
    if not task_id or len(task_id) > 128:
        raise HTTPException(status_code=400, detail="Invalid task_id")
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM task_authorizations WHERE task_id = ? ORDER BY created_at DESC LIMIT 5",
            (task_id,)
        ).fetchall()
        if not rows:
            raise HTTPException(status_code=404, detail="No authorization record found for this task.")
        return {"task_id": task_id, "authorizations": [dict(r) for r in rows]}

@router.get("/summary")
def get_legacy_economy_summary(
    agent_id: str = Query(None, max_length=128),
) -> Dict[str, Any]:
    return economy_summary(agent_id)

@router.get("/ledger")
def get_legacy_ledger(
    limit: int = Query(50, ge=1, le=500),
    agent_id: str = Query(None, max_length=128),
) -> Dict[str, Any]:
    return {"entries": get_ledger(limit, agent_id)}


@router.post("/withdraw")
def create_owner_withdrawal(
    req: OwnerWithdrawRequest,
    _auth: None = Depends(require_operator),
) -> Dict[str, Any]:
    """Stage a profit withdrawal for the creator. Enters the human approval queue.

    Fail-closed:
      - Requires operator auth.
      - Amount must be <= available bucket_agent_profit.
      - Destination resolves to CREATOR_PAYOUT_WALLET / TREASURY_OWNER_WALLET
        (valid base58 required); refuses when neither is configured.
    """
    try:
        tx = stage_owner_withdrawal(amount=req.amount)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "status": "AWAITING_HUMAN_APPROVAL",
        "message": "Profit withdrawal created. Mandatory human approval before any emission.",
        "transaction": {
            "id": tx.get("id"),
            "amount": tx.get("amount"),
            "recipient": tx.get("recipient"),
            "tx_type": tx.get("tx_type"),
            "status": tx.get("status"),
        },
    }


@router.get("/cashbox")
def get_mainnet_cashbox_endpoint() -> Dict[str, Any]:
    """Read-only Mainnet Cashbox ('fazer caixa'): SOL, USDC, liquid/locked SPL tokens, and mined XMR/USD."""
    from finance.mainnet_cashbox import compute_mainnet_cashbox

    return compute_mainnet_cashbox()



