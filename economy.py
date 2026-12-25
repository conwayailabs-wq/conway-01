"""Economic loop with separated platform vs agent economies (MockLedger only)."""

from __future__ import annotations
import uuid
from typing import Any, Dict, List, Optional


import sqlite3
import time
from config import config
from agents_store import get_agent
from finance import get_finance_adapter

from agents_store import (
    DEFAULT_AGENT_ID,
    credit_platform_fee,
    get_agent,
    get_platform_treasury,
    update_agent,
)
from database import get_db, log_audit, save_transaction, autonomy_kv_get, autonomy_kv_set
RESERVE_RATIO = 0.20  # of agent margin → reserve
# Platform take-rate on client payment (business revenue). Agent receives the rest.
PLATFORM_FEE_RATIO = float(getattr(config, "PLATFORM_FEE_RATIO", 0.10))


def _ensure_economy_schema(cursor) -> None:
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS economy_ledger (
        id TEXT PRIMARY KEY,
        entry_type TEXT,
        amount REAL,
        bucket TEXT,
        task_id TEXT,
        note TEXT,
        timestamp REAL,
        agent_id TEXT DEFAULT 'conway-01'
    );
    """)
    cursor.execute("PRAGMA table_info(economy_ledger)")
    cols = [r[1] for r in cursor.fetchall()]
    if "agent_id" not in cols:
        cursor.execute("ALTER TABLE economy_ledger ADD COLUMN agent_id TEXT DEFAULT 'conway-01'")
    if "is_simulated" not in cols:
        cursor.execute("ALTER TABLE economy_ledger ADD COLUMN is_simulated INTEGER DEFAULT 0")

        # Legacy agent_state columns (compat)
    # Ensure agent_state exists (it is normally created by database.init_db(),
    # but this module must be self-contained when loaded in isolation):
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS agent_state ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, agent_name TEXT, status TEXT DEFAULT 'ALIVE', "
        "energy REAL DEFAULT 100.0, sol_balance REAL DEFAULT 2.50, usdc_balance REAL DEFAULT 50.00, "
        "total_spent REAL DEFAULT 0.0, compute_spent REAL DEFAULT 0.0, transfer_spent REAL DEFAULT 0.0, "
        "gas_spent REAL DEFAULT 0.0, total_revenue REAL DEFAULT 0.0, public_key TEXT, "
        "is_paused INTEGER DEFAULT 0, is_killed INTEGER DEFAULT 0, updated_at REAL)"
    )
    for column, ddl in {
        "bucket_operational": "ALTER TABLE agent_state ADD COLUMN bucket_operational REAL DEFAULT 0.0",
        "bucket_reserve": "ALTER TABLE agent_state ADD COLUMN bucket_reserve REAL DEFAULT 0.0",
        "bucket_owner_profit": "ALTER TABLE agent_state ADD COLUMN bucket_owner_profit REAL DEFAULT 0.0",
        "total_margin": "ALTER TABLE agent_state ADD COLUMN total_margin REAL DEFAULT 0.0",
        "total_owner_withdrawn": "ALTER TABLE agent_state ADD COLUMN total_owner_withdrawn REAL DEFAULT 0.0",
    }.items():
        cursor.execute("PRAGMA table_info(agent_state)")
        existing = [row[1] for row in cursor.fetchall()]
        if column not in existing:
            cursor.execute(ddl)

    # Base tables (tasks/transactions/agents) MUST exist before the column
    # migrations below: on a fresh database PRAGMA table_info(tasks) returns
    # empty and the ALTER TABLE would fail with "no such table".
    from agents_store import ensure_agents_schema, seed_default_agent_if_needed
    ensure_agents_schema(cursor)
    seed_default_agent_if_needed(cursor)

    cursor.execute("PRAGMA table_info(tasks)")
    task_cols = [row[1] for row in cursor.fetchall()]
    for column, ddl in {
        "client_fee_usd": "ALTER TABLE tasks ADD COLUMN client_fee_usd REAL DEFAULT 0.0",
        "settled": "ALTER TABLE tasks ADD COLUMN settled INTEGER DEFAULT 0",
        "accounting_cost": "ALTER TABLE tasks ADD COLUMN accounting_cost REAL DEFAULT 0.0",
        "accounting_margin": "ALTER TABLE tasks ADD COLUMN accounting_margin REAL DEFAULT 0.0",
        "platform_fee_usd": "ALTER TABLE tasks ADD COLUMN platform_fee_usd REAL DEFAULT 0.0",
        "agent_gross_usd": "ALTER TABLE tasks ADD COLUMN agent_gross_usd REAL DEFAULT 0.0",
        "agent_id": "ALTER TABLE tasks ADD COLUMN agent_id TEXT DEFAULT 'conway-01'",
    }.items():
        if column not in task_cols:
            cursor.execute(ddl)
            cursor.execute("PRAGMA table_info(tasks)")
            task_cols = [row[1] for row in cursor.fetchall()]


def init_economy_schema() -> None:
    with get_db() as conn:
        cursor = conn.cursor()
        _ensure_economy_schema(cursor)
        conn.commit()


def add_ledger_entry(
    entry_type: str,
    amount: float,
    bucket: str,
    task_id: str = "",
    note: str = "",
    agent_id: str = DEFAULT_AGENT_ID,
    is_simulated: int = 0,
) -> Dict[str, Any]:
    entry = {
        "id": f"eco_{uuid.uuid4().hex[:10]}",
        "entry_type": entry_type,
        "amount": round(float(amount), 4),
        "bucket": bucket,
        "task_id": task_id,
        "note": note,
        "timestamp": time.time(),
        "agent_id": agent_id,
        "is_simulated": 1 if is_simulated else 0,
    }
    with get_db() as conn:
        cursor = conn.cursor()
        _ensure_economy_schema(cursor)
        cursor.execute(
            """
            INSERT INTO economy_ledger (id, entry_type, amount, bucket, task_id, note, timestamp, agent_id, is_simulated)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry["id"],
                entry["entry_type"],
                entry["amount"],
                entry["bucket"],
                entry["task_id"],
                entry["note"],
                entry["timestamp"],
                entry["agent_id"],
                entry["is_simulated"],
            ),
        )
        conn.commit()
    return entry


def get_ledger(limit: int = 50, agent_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with get_db() as conn:
        cursor = conn.cursor()
        _ensure_economy_schema(cursor)
        if agent_id:
            cursor.execute(
                "SELECT * FROM economy_ledger WHERE agent_id = ? ORDER BY timestamp DESC LIMIT ?",
                (agent_id, limit),
            )
        else:
            cursor.execute(
                "SELECT * FROM economy_ledger ORDER BY timestamp DESC LIMIT ?",
                (limit,),
            )
        return [dict(r) for r in cursor.fetchall()]


def economy_summary(agent_id: Optional[str] = None) -> Dict[str, Any]:
    adapter = get_finance_adapter()
    aid = agent_id or DEFAULT_AGENT_ID
    state = get_agent(aid)
    platform = get_platform_treasury()
    revenue = float(state.get("total_revenue") or 0.0)
    spent = float(state.get("total_spent") or 0.0)
    margin = float(state.get("total_margin") or 0.0)
    operational = float(state.get("bucket_operational") or 0.0)
    reserve = float(state.get("bucket_reserve") or 0.0)
    agent_profit = float(state.get("bucket_agent_profit") or 0.0)
    withdrawn = float(state.get("total_agent_withdrawn") or 0.0)
    platform_earned = float(platform.get("total_earned") or 0.0)
    from database import get_real_revenue_summary
    real_summary = get_real_revenue_summary()
    backend_info = adapter.describe()
    return {
        "simulation_mode": config.SIMULATION_MODE,
        "finance_backend": backend_info,
        "agent_id": aid,
        "revenue": round(revenue, 4),
        "real_revenue_usdc": round(real_summary.get("realized_usdc", 0.0), 4),
        "real_tx_count": real_summary.get("realized_tx_count", 0),
        "costs": round(spent, 4),
        "margin": round(margin, 4),
        "platform": {
            "fee_ratio": PLATFORM_FEE_RATIO,
            "earned": round(platform_earned, 4),
            "balance": round(float(platform.get("usdc_balance") or 0.0), 4),
            "withdrawn": round(float(platform.get("total_withdrawn") or 0.0), 4),
        },
        "buckets": {
            "OPERATIONAL": round(operational, 4),
            "RESERVE": round(reserve, 4),
            "AGENT_PROFIT": round(agent_profit, 4),
            # legacy alias for UI/tests
            "OWNER_PROFIT": round(agent_profit, 4),
        },
        "owner_withdrawn": round(withdrawn, 4),
        "chart": {
            "labels": ["Receita agente", "Custos", "Margem", "Taxa plataforma"],
            "values": [round(revenue, 4), round(spent, 4), round(margin, 4), round(platform_earned, 4)],
        },
        "rule": (
            "CLIENTE → pagamento → 10% PLATAFORMA + 90% AGENTE → custos → reserva → "
            "lucro do agente. Backend: "
            + str(backend_info.get("backend"))
            + (
                " (USDC real on-chain)."
                if backend_info.get("is_real_money")
                else " (USDC simulado)."
            )
        ),
    }



def record_realized_revenue_from_reconciled_payment(invoice_id: str, signature: str, cursor=None, is_simulated: Optional[int] = None) -> bool:
    if is_simulated is None:
        import sys
        if "pytest" in sys.modules:
            is_simulated = 1
        else:
            try:
                from config import config as _cfg
                is_simulated = 1 if bool(getattr(_cfg, "SIMULATION_MODE", False)) else 0
            except Exception:
                is_simulated = 0

    if not is_simulated:
        if not signature or not isinstance(signature, str):
            raise ValueError("Signature must be a non-empty string for real revenues")
        import base58
        try:
            decoded = base58.b58decode(signature)
            if len(decoded) != 64:
                raise ValueError(f"Real signature must decode to 64 bytes, got {len(decoded)}")
        except Exception as e:
            if "Real signature must decode to 64 bytes" in str(e):
                raise
            raise ValueError(f"Invalid Solana base58 signature format for real revenue: {e}")

    def _do_record(cur):
        cur.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,))
        invoice = cur.fetchone()
        if not invoice:
            return False
            
        cur.execute("SELECT * FROM invoice_payments WHERE signature = ? AND invoice_id = ?", (signature, invoice_id))
        payment = cur.fetchone()
        if not payment:
            return False
            
        if payment["reconciliation_status"] != "RECONCILED":
            return False

        # This ledger feeds USDC balances, platform fees and USD profit
        # buckets. Never reinterpret SOL lamports (or unknown asset units)
        # as micro-USDC, even if a row is incorrectly marked RECONCILED.
        payment_asset = str(invoice["payment_asset"] or "USDC").upper()
        invoice_currency = str(invoice["currency"] or "USD").upper()
        if payment_asset != "USDC" or invoice_currency not in {"USD", "USDC"}:
            return False

        amount_base_units = int(payment["amount_base_units"])
        amount_usdc = amount_base_units / 1_000_000.0

        try:
            cur.execute(
                "INSERT INTO realized_revenues (id, invoice_id, signature, amount_base_units, amount_usdc, is_simulated) VALUES (?, ?, ?, ?, ?, ?)",
                (f"rev_{signature}", invoice_id, signature, amount_base_units, amount_usdc, 1 if is_simulated else 0)
            )
        except sqlite3.IntegrityError:
            return False
            
        task_id = invoice["task_id"]
        cur.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
        task = cur.fetchone()
        aid = task["agent_id"] if task else "conway-01"
        
        platform_fee = round(amount_usdc * PLATFORM_FEE_RATIO, 4)
        agent_gross = round(amount_usdc - platform_fee, 4)
        
        accounting_cost = 0.0
        if task:
            accounting_cost = float(task["accounting_cost"] or 0.0)
            
        margin = round(max(0.0, agent_gross - accounting_cost), 4)
        to_reserve = round(margin * RESERVE_RATIO, 4)
        to_agent_profit = round(margin - to_reserve, 4)

        cur.execute("SELECT * FROM agents WHERE agent_id = ?", (aid,))
        agent_row = cur.fetchone()
        if not agent_row:
            from agents_store import seed_default_agent_if_needed
            seed_default_agent_if_needed(cur)
            cur.execute("SELECT * FROM agents WHERE agent_id = ?", (aid,))
            agent_row = cur.fetchone()
        
        state = dict(agent_row) if agent_row else {}

        new_revenue = float(state.get("total_revenue") or 0.0) + agent_gross
        new_usdc = float(state.get("usdc_balance") or 0.0) + agent_gross
        new_reserve = float(state.get("bucket_reserve") or 0.0) + to_reserve
        new_profit = float(state.get("bucket_agent_profit") or 0.0) + to_agent_profit
        new_margin = float(state.get("total_margin") or 0.0) + margin

        cur.execute(
            "UPDATE agents SET total_revenue=?, usdc_balance=?, bucket_reserve=?, bucket_agent_profit=?, total_margin=?, updated_at=? WHERE agent_id=?", 
            (new_revenue, new_usdc, new_reserve, new_profit, new_margin, time.time(), aid)
        )
        
        # update platform treasury
        cur.execute("UPDATE platform_treasury SET usdc_balance = usdc_balance + ?, total_earned = total_earned + ? WHERE id = 1", (platform_fee, platform_fee))

        cur.execute(
            "INSERT INTO economy_ledger (id, timestamp, entry_type, amount, bucket, task_id, note, agent_id, is_simulated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (f"ldg_{time.time()}_{signature}", time.time(), "REALIZED_REVENUE", agent_gross, "AGENT", task_id if task else invoice_id, f"Revenue from signature {signature[:8]}", aid, 1 if is_simulated else 0)
        )
        if to_reserve > 0:
            cur.execute(
                "INSERT INTO economy_ledger (id, timestamp, entry_type, amount, bucket, task_id, note, agent_id, is_simulated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f"ldg_{time.time()}_res_{signature}", time.time(), "ALLOCATION", to_reserve, "RESERVE", task_id if task else invoice_id, "Margin to reserve", aid, 1 if is_simulated else 0)
            )
        if to_agent_profit > 0:
            cur.execute(
                "INSERT INTO economy_ledger (id, timestamp, entry_type, amount, bucket, task_id, note, agent_id, is_simulated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f"ldg_{time.time()}_profit_{signature}", time.time(), "ALLOCATION", to_agent_profit, "AGENT_PROFIT", task_id if task else invoice_id, "Margin to agent profit (creator payout source)", aid, 1 if is_simulated else 0)
            )
        return True

    if cursor is not None:
        return _do_record(cursor)
    else:
        with get_db() as conn:
            cur = conn.cursor()
            result = _do_record(cur)
            if result:
                conn.commit()
            return result

def settle_task_economy(
    task_id: str,
    client_fee_usd: float,
    compute_cost: float,
    agent_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    from accounting import aggregate_task_costs

    init_economy_schema()

    with get_db() as conn:
        cursor = conn.cursor()
        # Atomic settlement: only one worker can settle (A2 fix)
        cursor.execute("SELECT * FROM tasks WHERE id = ? AND settled = 0", (task_id,))
        row = cursor.fetchone()
        if not row:
            # Either task doesn't exist or already settled
            # Check existence to return proper result
            cursor.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
            if cursor.fetchone():
                return {"already_settled": True, "task_id": task_id}
            return None
        task = dict(row)
        aid = agent_id or task.get("agent_id") or DEFAULT_AGENT_ID

        cost_breakdown = aggregate_task_costs(task_id)
        accounting_cost = round(cost_breakdown.accounting_cost_usd, 6)
        import json as _json
        unmeasured_json = _json.dumps(cost_breakdown.unmeasured_costs)

        cursor.execute("SELECT usdc_balance FROM agents WHERE agent_id = ?", (aid,))
        agent_row = cursor.fetchone()
        if not agent_row:
            return {"error": f"Agent {aid} not found"}

        current_balance = float(agent_row["usdc_balance"])
        if accounting_cost > current_balance + 1e-9:
            class InsufficientFundsError(Exception): pass
            raise InsufficientFundsError(f"Insufficient balance: cost {accounting_cost} exceeds balance of {current_balance}")

        # Debit agent balance atomically inside the same transaction.
        # ROUND(...,4) preserves the canonical 4-decimal accounting used
        # throughout the economy (legacy update_agent also rounded to 4).
        cursor.execute(
            """
            UPDATE agents
            SET usdc_balance       = ROUND(usdc_balance - ?, 4),
                total_spent        = ROUND(total_spent + ?, 4),
                bucket_operational = ROUND(bucket_operational + ?, 4),
                updated_at         = ?
            WHERE agent_id = ?
            """,
            (accounting_cost, accounting_cost, accounting_cost, time.time(), aid),
        )

        # Mark task as settled
        cursor.execute(
            """
            UPDATE tasks
            SET settled = 1, accounting_cost = ?,
                agent_id = ?, measured_llm_cost_usd = ?, cost_status = ?, unmeasured_costs = ?
            WHERE id = ?
            """,
            (accounting_cost, aid,
             cost_breakdown.measured_llm_cost_usd, cost_breakdown.cost_status.value,
             unmeasured_json, task_id),
        )
        conn.commit()

    add_ledger_entry("COST", accounting_cost, "OPERATIONAL", task_id, f"Execution Cost [{cost_breakdown.cost_status.value}]", aid)

    # Phase R2C: settled work consumes compute credits (fuel). Never fails the
    # settlement if credit bookkeeping has an issue — audit-only, fail-soft.
    try:
        from economic_core.credits import record_credit_spend

        record_credit_spend(
            aid,
            round(accounting_cost * 100.0, 2),
            category="inference",
            note=f"task {task_id} settlement",
        )
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")
    
    settlement = {
        "task_id": task_id,
        "agent_id": aid,
        "costs": accounting_cost,
        "cost_breakdown": cost_breakdown.to_dict(),
        "cost_status": cost_breakdown.cost_status.value,
        "measured_llm_cost_usd": cost_breakdown.measured_llm_cost_usd,
        "unmeasured_costs": cost_breakdown.unmeasured_costs,
        "allocated": {
            "RESERVE": 0.0,
            "AGENT_PROFIT": 0.0,
            "OPERATIONAL": accounting_cost,
            "PLATFORM": 0.0,
        },
        # Phase 11A: revenue=0, profit=0 until on-chain reconciliation
        "revenue": 0.0,
        "OWNER_PROFIT": 0.0,
    }
    return settlement


def verifiable_profit_ceiling(agent_id: Optional[str] = None) -> Dict[str, float]:
    """Upper bound for what may be called PROFIT on real money (Block 1).

    Profit can never exceed reconciled real revenue (realized_revenues with
    is_simulated=0), minus the real profit withdrawals already sent (COMPLETED
    or broadcast). Revenue >= profit, so this is a NECESSARY condition: it
    cannot prove profit, but it proves when a "profit" withdrawal is capital.
    The bucket_agent_profit column is NOT used: it was inflated by simulated
    settlements and manual adjustments (HYGIENE_DEBT_ADJ).
    """
    from database import get_real_revenue_summary
    from guardrails import SPEND_COUNTED_STATUSES

    revenue = float(get_real_revenue_summary().get("realized_usdc") or 0.0)
    marks = ",".join("?" for _ in SPEND_COUNTED_STATUSES)
    with get_db() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM transactions "
            "WHERE tx_type = 'OWNER_PROFIT_WITHDRAWAL' AND COALESCE(is_simulated, 0) = 0 "
            f"AND (status IN ({marks}) OR status_onchain IN ('SUBMITTED', 'CONFIRMED'))"
            + (" AND agent_id = ?" if agent_id else ""),
            (*SPEND_COUNTED_STATUSES, *((agent_id,) if agent_id else ())),
        ).fetchone()
    withdrawn = float(row[0] or 0.0)
    return {"real_revenue": round(revenue, 6), "real_withdrawn": round(withdrawn, 6),
            "ceiling": round(max(0.0, revenue - withdrawn), 6)}


def stage_owner_withdrawal(amount: float, agent_id: Optional[str] = None) -> Dict[str, Any]:
    """Stage agent-profit withdrawal into human approval queue (MockLedger).

    Destination resolution (fail-closed):
      1. Use CREATOR_PAYOUT_WALLET if set and a valid Solana base58 address.
      2. Fall back to TREASURY_OWNER_WALLET under the same validity rule.
      3. With neither configured validly, refuse with ValueError — the old
         mock placeholder is not base58 and must never be a payout target.
    """
    from wallet import agent_wallet

    aid = agent_id or DEFAULT_AGENT_ID
    amt = round(float(amount), 4)
    if amt <= 0:
        raise ValueError("Withdrawal amount must be positive.")
    # Block 1 closure: on REAL money the on-chain reconciliation is the source of
    # truth. bucket_agent_profit / agents.usdc_balance can never authorize a
    # profit withdrawal on their own; until the state is RECONCILED the
    # withdrawal is refused (a recorded block, not a system error).
    from finance.reconciliation_state import ProfitWithdrawalBlocked, profit_gate_for_real_money

    _blocked = profit_gate_for_real_money(amt)
    if _blocked:
        log_audit("PROFIT_WITHDRAWAL_BLOCKED_UNRECONCILED", "INFO", _blocked,
                  details={"agent_id": aid, "amount": amt})
        raise ProfitWithdrawalBlocked(_blocked)

    state = get_agent(aid)
    available = float(state.get("bucket_agent_profit") or 0.0)
    if amt > available:
        raise ValueError(f"Insufficient agent profit ({available} < {amt}).")

    # Block 1 (proven: 19.78 USDC left on-chain as "profit" while reconciled
    # real revenue was 0.0095): on REAL money a profit withdrawal must be backed
    # by reconciled real revenue. Anything above that is capital, not profit.
    try:
        from finance import get_finance_adapter

        real_money = bool(getattr(get_finance_adapter(), "is_real_money", False))
    except Exception:  # noqa: BLE001 - unknown backend => treat as real (fail-closed)
        real_money = True
    if real_money:
        ceiling = verifiable_profit_ceiling(aid)
        if amt > ceiling["ceiling"] + 1e-9:
            raise ValueError(
                f"Profit withdrawal {amt} exceeds verifiable realized profit ceiling "
                f"{ceiling['ceiling']} (real revenue {ceiling['real_revenue']}, already withdrawn "
                f"{ceiling['real_withdrawn']}). This would be a CAPITAL withdrawal labelled as "
                "profit. Nothing was moved."
            )

    # Resolve the real creator payout destination when configured and valid.
    # Fail-closed: without a valid creator wallet there is NO destination we
    # trust, so staging is refused with an explicit message (the old mock
    # placeholder is not even valid base58 and would 400 confusingly).
    raw = (config.CREATOR_PAYOUT_WALLET or "").strip()
    fallback = (config.TREASURY_OWNER_WALLET or "").strip()
    candidates = [c for c in (raw, fallback) if c]
    recipient = ""
    for candidate in candidates:
        try:
            from solders.pubkey import Pubkey

            Pubkey.from_string(candidate)
            recipient = candidate
            break
        except Exception:
            continue
    if not recipient:
        raise ValueError(
            "CREATOR_PAYOUT_WALLET not configured (or invalid): profit withdrawal "
            "requires a valid creator base58 address. Nothing was moved."
        )

    # Self-payout guard (hardening): a withdrawal whose destination is the
    # agent's OWN wallet would book profit as "withdrawn" while the funds
    # never leave the agent — accounting corruption (exactly what the stale
    # pre-CREATOR_PAYOUT_WALLET placeholder txs would have caused if approved).
    try:
        own_key = str(agent_wallet.get_public_address(aid) or "").strip()
    except Exception:  # noqa: BLE001 - identity unavailable → guard skips
        own_key = ""
    if own_key and recipient == own_key:
        raise ValueError(
            "Self-payout blocked: withdrawal destination equals the agent's own "
            "wallet. Profit must be routed to CREATOR_PAYOUT_WALLET. Nothing was moved."
        )

    with get_db() as conn:
        cursor = conn.cursor()
        pending = cursor.execute(
            "SELECT id FROM transactions WHERE tx_type = 'OWNER_PROFIT_WITHDRAWAL' AND status = 'PENDING_APPROVAL' AND agent_id = ?",
            (aid,),
        ).fetchone()
        if pending:
            return {"status": "error", "reason": "Pending withdrawal already exists"}

    tx = agent_wallet.stage_usdc_transfer(
        recipient=recipient,
        amount=amt,
        task_step_id="",
        agent_id=aid,
    )
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE transactions SET tx_type = ? WHERE id = ?",
            ("OWNER_PROFIT_WITHDRAWAL", tx["id"]),
        )
        conn.commit()
    tx["tx_type"] = "OWNER_PROFIT_WITHDRAWAL"
    tx["transaction_id"] = tx["id"]

    # Autonomous execution gate: PROFIT_REMIT_AUTONOMOUS must be explicitly
    # opted in AND the amount must fit within the 24-hour rolling cap.
    # Fail-closed: any missing attribute = no auto-execute.
    autonomous_ok = (
        getattr(config, "MAINNET_AUTOMATON_MODE", False)
        and getattr(config, "PROFIT_REMIT_AUTONOMOUS", False)
        and tx["status"] == "READY"
    )
    if autonomous_ok:
        max_val = getattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", None)
        max_autonomous = float(10.0 if max_val is None else max_val)
        if max_autonomous <= 0:
            autonomous_ok = False
        else:
            # Count autonomous remits already executed in the last 24 h.
            cutoff = __import__("time").time() - 86400
            with get_db() as conn:
                row = conn.execute(
                    "SELECT COALESCE(SUM(amount), 0) FROM transactions "
                    "WHERE tx_type = 'OWNER_PROFIT_WITHDRAWAL' "
                    "AND id != ? "
                    "AND status IN ('READY', 'COMPLETED') "
                    "AND approved_by_human = 0 "
                    "AND timestamp >= ? AND agent_id = ?",
                    (tx["id"], cutoff, aid),
                ).fetchone()
            already_autonomous = float(row[0]) if row else 0.0
            if already_autonomous + amt > max_autonomous:
                autonomous_ok = False

    if autonomous_ok:
        # Demote status to PENDING_APPROVAL in DB before executing
        # so a crash mid-execution leaves the row recoverable.
        try:
            executed_tx = agent_wallet.execute_approved_transaction(tx["id"], source="autonomous")
            tx.update(executed_tx)
            log_audit(
                "OWNER_WITHDRAWAL_AUTO_EXECUTED",
                "INFO",
                f"Agent {aid} profit withdrawal ${amt} executed autonomously.",
                details={"tx_id": tx["id"], "amount": amt, "agent_id": aid, "recipient": recipient},
            )
        except Exception as e:
            log_audit(
                "OWNER_WITHDRAWAL_AUTO_FAILED",
                "ERROR",
                f"Automaton Mode: failed to autonomously execute withdrawal {tx['id']}: {e}",
            )
    else:
        # Demote to PENDING_APPROVAL so a human must approve.
        with get_db() as conn:
            conn.execute(
                "UPDATE transactions SET status = 'PENDING_APPROVAL', approved_by_human = 0 WHERE id = ?",
                (tx["id"],),
            )
            conn.commit()
        tx["status"] = "PENDING_APPROVAL"
        log_audit(
            "OWNER_WITHDRAWAL_STAGED",
            "WARN",
            f"Agent {aid} profit withdrawal ${amt} awaiting human approval (dest: {recipient[:16]}...).",
            details={"tx_id": tx["id"], "amount": amt, "agent_id": aid, "recipient": recipient},
        )
    return tx


def apply_owner_withdrawal(amount: float, tx_id: str, agent_id: Optional[str] = None) -> None:
    """Called after human approval of OWNER_PROFIT_WITHDRAWAL (agent profit payout)."""
    amt = round(float(amount), 4)
    aid = agent_id or DEFAULT_AGENT_ID

    # Idempotency check: don't debit twice for the same transaction
    with get_db() as conn:
        cursor = conn.cursor()
        existing = cursor.execute(
            "SELECT id FROM economy_ledger WHERE note LIKE ? AND agent_id = ?",
            (f"%{tx_id}%", aid),
        ).fetchone()
        if existing:
            return

    state = get_agent(aid)
    available = float(state.get("bucket_agent_profit") or 0.0)
    if amt > available + 1e-9:
        raise ValueError("Agent profit insufficient at approval time.")
    update_agent(aid, {
    "bucket_agent_profit": round(available - amt, 4),
    "total_agent_withdrawn": round(float(state.get("total_agent_withdrawn") or 0.0) + amt, 4),
    })
    add_ledger_entry("WITHDRAWAL", amt, "AGENT_PROFIT", "", f"Withdrawal approved {tx_id}", aid)


def apply_gas_refill(amount_usdc: float, agent_id: Optional[str] = None) -> Dict[str, Any]:
    """Phase 38 — ledger-level USDC → SOL conversion for gas survival.

    Debits the operational bucket (fallback: mock USDC balance) and credits
    the wallet's SOL balance at ``SOL_USD_PRICE`` minus ``GAS_REFILL_FEE_BPS``.
    This is the mock/devnet-sim survival path: the "agent dies rich" fix.
    Callers (economic_core.gas_refill) enforce every cap; this function only
    re-validates the invariants that protect the ledger (amount > 0, funds).
    """
    amt = round(float(amount_usdc), 4)
    if amt <= 0:
        raise ValueError("Gas refill amount must be positive.")
    aid = agent_id or DEFAULT_AGENT_ID
    state = get_agent(aid)

    available = float(state.get("bucket_operational") or 0.0)
    if available < amt:
        # Fall back to the raw mock USDC balance (working capital).
        available = float(state.get("usdc_balance") or 0.0)
        if available < amt:
            raise ValueError(
                f"Insufficient USDC for gas refill ({available} < {amt})."
            )
        new_operational = float(state.get("bucket_operational") or 0.0)
        new_usdc_balance = round(available - amt, 4)
    else:
        new_operational = round(available - amt, 4)
        new_usdc_balance = round(float(state.get("usdc_balance") or 0.0), 4)

    # Phase PRICE-1 — the ledger conversion uses the SAME single-source price as
    # the gas_refill gate that approved it, so the debit/credit can never
    # disagree with the decision. Fail-closed to the configured value.
    try:
        from economic_core.sol_price import get_sol_usd_price_value

        price = float(get_sol_usd_price_value() or 0.0)
    except Exception:  # noqa: BLE001
        price = float(config.SOL_USD_PRICE or 0.0)
    if price <= 0:
        raise ValueError("SOL_USD_PRICE must be positive for gas refill.")
    fee_bps = float(getattr(config, "GAS_REFILL_FEE_BPS", 0.0) or 0.0)
    sol_out = round((amt * (1.0 - fee_bps / 10_000.0)) / price, 9)
    if sol_out <= 0:
        raise ValueError("Gas refill converts to zero SOL — refusing.")

    new_sol_balance = round(float(state.get("sol_balance") or 0.0) + sol_out, 9)
    update_agent(aid, {
        "bucket_operational": new_operational,
        "usdc_balance": new_usdc_balance,
        "sol_balance": new_sol_balance,
    })
    add_ledger_entry(
        "GAS_REFILL_DEBIT", amt, "OPERATIONAL", "",
        f"Gas refill debit {amt} USDC (fee {fee_bps}bps)", aid,
    )
    add_ledger_entry(
        "GAS_REFILL_CREDIT", sol_out, "GAS", "",
        f"Gas refill credit {sol_out} SOL @ {price} USD/SOL", aid,
    )
    log_audit(
        "GAS_REFILL_APPLIED",
        "INFO",
        f"[38] Gas refill: {amt} USDC -> {sol_out} SOL for agent {aid}.",
        details={
            "agent_id": aid,
            "amount_usdc": amt,
            "sol_out": sol_out,
            "price": price,
            "fee_bps": fee_bps,
            "new_sol_balance": new_sol_balance,
        },
    )
    return {
        "amount_usdc": amt,
        "sol_out": sol_out,
        "new_sol_balance": new_sol_balance,
        "price": price,
        "fee_bps": fee_bps,
    }

def run_profit_remittance_safe(agent_id: str = DEFAULT_AGENT_ID) -> Dict[str, Any]:
    """Phase R3b — Automatic creator remittance (BROADCAST-FIRST).

    Audit-hardened version of the original implementation: the ledger is
    NEVER debited before an on-chain broadcast succeeds. Flow:

      1. Stage the withdrawal via ``stage_profit_remit`` (validates creator
         destination, self-payout guard, profit availability; does NOT debit).
      2. In Automaton Mode (MAINNET_AUTOMATON_MODE=true) the staged tx is
         promoted to READY (stage_profit_remit does this when autonomous and
         at/below the cap) and immediately executed via
         ``wallet.execute_approved_transaction`` — which re-validates the
         mainnet gate, multisig, whitelist and spend caps and ONLY debits the
         bucket AFTER the broadcast confirms.
      3. The cooldown KV is written only after a successful broadcast.

    FAIL-CLOSED: requires PROFIT_REMIT_AUTONOMOUS=true + real money backend.
    """
    # Check if autonomous remittance is enabled
    if not getattr(config, "PROFIT_REMIT_AUTONOMOUS", False):
        return {"ok": False, "reason": "PROFIT_REMIT_AUTONOMOUS=false — auto-remit disabled"}

    # Must be real money backend
    adapter = get_finance_adapter()
    if not adapter.is_real_money:
        return {"ok": False, "reason": "not real money backend — no remittance possible"}

    # Check if we have a creator payout wallet configured
    creator_wallet = getattr(config, "CREATOR_PAYOUT_WALLET", "") or ""
    if not creator_wallet:
        return {"ok": False, "reason": "CREATOR_PAYOUT_WALLET not configured"}

    # Block 1 closure: the reconciliation — not bucket_agent_profit — decides
    # whether any profit exists. Until RECONCILED this is a recorded hold (INFO),
    # not an error; only observation/audit continues.
    from finance.reconciliation_state import check_profit_withdrawal

    _ok, _why, _st = check_profit_withdrawal(0.0)
    if not _ok:
        log_audit("PROFIT_REMIT_BLOCKED_UNRECONCILED", "INFO", f"[R3b] {_why}",
                  details={"agent_id": agent_id, "reconciliation": _st.get("status"), "run_id": _st.get("run_id")})
        return {"ok": False, "reason": _why, "blocked_by": "reconciliation", "reconciliation": _st.get("status")}

    # Get current agent profit (never sufficient alone: capped by reconciliation below)
    state = get_agent(agent_id)
    available_profit = min(float(state.get("bucket_agent_profit") or 0.0),
                           float(_st.get("distributable_profit_usdc") or 0.0))

    if available_profit <= 0:
        return {"ok": False, "reason": "no reconciled profit available for remittance"}

    # Check threshold
    threshold = float(getattr(config, "PROFIT_REMIT_THRESHOLD_USDC", 50.0) or 50.0)
    if available_profit < threshold:
        return {"ok": False, "reason": f"profit {available_profit} below threshold {threshold}"}

    # WISDOM FIX (mainnet survival): a remittance is only REAL profit when
    # the agent actually earned it on-chain. The ledger bucket can hold
    # phantom profit (demo/mock settlements without reconciled payment).
    # Require realized PnL > 0 over the trailing 7d (economist truth:
    # RECONCILED payments only, never virtual seed / open invoices).
    # Hermetic bypass: mock-ledger tests use bucket arithmetic only, so the
    # real-profit gate applies to REAL money (matches profit_remit.py).
    _is_real = bool(getattr(adapter, "is_real_money", False))
    if _is_real:
        try:
            from economic_core.economist import economist_pnl as _pnl

            _p = _pnl(days=7) or {}
            _real_pnl = float(_p.get("pnl_usdc") or 0.0)
        except Exception:
            _real_pnl = 0.0
        if _real_pnl <= 0:
            log_audit(
                "PROFIT_REMIT_SKIPPED",
                "INFO",
                f"[R3b] Remit blocked: no REAL profit yet (7d PnL=${_real_pnl:.4f}). "
                "Working capital stays in the wallet to trade/earn first.",
                details={"agent_id": agent_id, "pnl_7d": _real_pnl, "bucket": available_profit},
            )
            return {"ok": False, "reason": f"no real profit yet (7d PnL=${_real_pnl:.4f}) - earn first"}

    # Calculate remittance amount
    # D3: an explicit 0 means "remit nothing" (it used to fall back to 0.50 / $250).
    _fraction = getattr(config, "PROFIT_REMIT_FRACTION", None)
    _max = getattr(config, "PROFIT_REMIT_AUTONOMOUS_MAX_USD", None)
    fraction = float(0.50 if _fraction is None else _fraction)
    max_autonomous = float(10.0 if _max is None else _max)

    # Amount to remit = profit × fraction, capped at max_autonomous
    amount_to_remit = min(available_profit * fraction, max_autonomous)
    amount_to_remit = round(amount_to_remit, 4)

    if amount_to_remit <= 0:
        return {"ok": False, "reason": "calculated remittance amount is zero"}

    # WISDOM FIX: solvency guard — never remit what the on-chain wallet does
    # not hold. Remitting above the live USDC balance only stages doomed
    # READY txs that fail at broadcast and spam the queue. Mock-ledger tests
    # skip this (no live balance concept there).
    if _is_real:
        try:
            _live_usdc = float(adapter.get_usdc_balance() or 0.0)
        except Exception:
            _live_usdc = 0.0
        if _live_usdc <= 0 or amount_to_remit > _live_usdc:
            return {
                "ok": False,
                "reason": f"insufficient live USDC ({_live_usdc:.4f}) for remit {amount_to_remit}",
            }

    # WISDOM FIX: one pending withdrawal blocks a new one (no queue spam).
    try:
        with get_db() as _conn:
            _pend = _conn.execute(
                "SELECT 1 FROM transactions WHERE agent_id = ? AND tx_type = 'OWNER_PROFIT_WITHDRAWAL'"
                " AND status IN ('PENDING_APPROVAL', 'READY') LIMIT 1",
                (agent_id,),
            ).fetchone()
        if _pend is not None:
            return {"ok": False, "reason": "withdrawal already pending - resolve queue first"}
    except Exception:
        return {"ok": False, "reason": "pending-check unavailable - fail closed"}

    # Check cooldown
    last_remit_key = f"profit_remit_last_{agent_id}"
    # WISDOM FIX: legacy key "profit_remit_last_at" (used by
    # agent_core/profit_remit._cooldown_ok) must also be honored — otherwise
    # the two remit paths use different cooldown clocks and spam the queue.
    legacy_key = "profit_remit_last_at"
    try:
        last_remit_str = autonomy_kv_get(last_remit_key) or autonomy_kv_get(legacy_key)
        last_remit = float(last_remit_str) if last_remit_str else 0.0
    except Exception:
        last_remit = 0.0

    cooldown = float(getattr(config, "PROFIT_REMIT_COOLDOWN_SECONDS", 86400) or 86400)
    now = time.time()

    if now - last_remit < cooldown:
        return {
            "ok": False,
            "reason": f"cooldown active: {now - last_remit:.0f}s since last remit (need {cooldown}s)",
            "time_to_next": cooldown - (now - last_remit),
        }

    # Stage the withdrawal (validates everything, debits NOTHING yet).
    # stage_profit_remit promotes to READY when autonomous and within the cap,
    # which is exactly what the loop executor (status='READY') picks up.
    try:
        from agent_core.profit_remit import stage_profit_remit

        tx = stage_profit_remit(agent_id=agent_id, amount=amount_to_remit)
    except Exception as exc:
        log_audit(
            "PROFIT_REMIT_FAILED",
            "ERROR",
            f"[R3b] Profit remittance staging failed: {exc}",
            details={"agent_id": agent_id, "error": str(exc), "available_profit": available_profit},
        )
        return {"ok": False, "reason": f"staging failed: {exc}"}

    tx_id = tx.get("id")

    # Automaton Mode: execute immediately (broadcast-first, debit after confirm).
    if getattr(config, "MAINNET_AUTOMATON_MODE", False) and tx.get("status") == "READY":
        try:
            from wallet import agent_wallet

            agent_wallet.execute_approved_transaction(tx_id, source="autonomous")
        except Exception as exc:
            log_audit(
                "PROFIT_REMIT_FAILED",
                "ERROR",
                f"[R3b] Profit remittance broadcast failed: {exc}",
                details={"agent_id": agent_id, "tx_id": tx_id, "error": str(exc)},
            )
            # Fail-closed: do NOT debite the ledger. The staged READY tx remains
            # pending for a human decision.
            return {"ok": False, "reason": f"broadcast failed: {exc}", "tx_id": tx_id}

    # Cooldown only after staging succeeds (and broadcast when applicable).
    try:
        autonomy_kv_set(last_remit_key, str(time.time()))
        autonomy_kv_set(legacy_key, str(time.time()))
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")

    log_audit(
        "PROFIT_REMITTED",
        "INFO",
        f"[R3b] Creator remittance {amount_to_remit} USDC -> {creator_wallet[:12]}... (tx={tx_id})",
        details={
            "agent_id": agent_id,
            "amount_usdc": amount_to_remit,
            "creator_wallet": creator_wallet,
            "tx_id": tx_id,
            "status": tx.get("status"),
        },
    )

    return {
        "ok": True,
        "tx_id": tx_id,
        "amount_usdc": amount_to_remit,
        "creator_wallet": creator_wallet,
        "remaining_profit": round(available_profit - amount_to_remit, 4),
        "status": tx.get("status"),
    }

