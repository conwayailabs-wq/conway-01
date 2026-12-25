"""
policy/engine.py — Policy Engine Core.
Evaluates tasks against economic policies and manages atomic budget locking.
"""

import math
import time
import uuid
import logging
from typing import Optional

from database import PostgresConnectionWrapper, get_db, get_agent_state
from config import config
from payment_service.models import InvoiceStatus, PaymentStatus
from payment_service.reconciliation import USDC_FACTOR

from policy.models import (
    AuthorizationStatus,
    AuthErrorCode,
    EconomicPolicy,
    TreasuryAllocation,
    AuthorizationResult
)

logger = logging.getLogger(__name__)

# Constants
TREASURY_TTL_SECONDS = 300  # 5 minutes staleness limit


def get_current_policy() -> Optional[EconomicPolicy]:
    """Retrieve the current active economic policy."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM economic_policies ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        return EconomicPolicy(**dict(row))


def get_treasury_allocation() -> Optional[TreasuryAllocation]:
    """Retrieve the current treasury allocation."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM treasury_allocations LIMIT 1"
        ).fetchone()
        if not row:
            return None
        return TreasuryAllocation(**dict(row))


def get_available_operating_budget() -> int:
    """
    Compute the available operating budget from the treasury equation (Phase 2A-C01):
        AVAILABLE = (ON_CHAIN_RECONCILED + VIRTUAL_SEED)
                    - OPERATING_RESERVE - COMMITTED_FUNDS
    Clamped to 0 (never negative). Fail-closed: returns 0 if treasury is missing or stale.

    NOT part of the equation (informational/derived display values only):
      - total_balance_bu   — legacy/derived snapshot, never read here;
      - profit_retained_bu — segregated retained profit, never subtracted
                             here (it is not operating budget and is never
                             auto-reinvested — see policy invariants).
    """
    t = get_treasury_allocation()
    if not t:
        return 0
    now = time.time()
    if (now - t.updated_at) > TREASURY_TTL_SECONDS:
        # Fail-closed staleness gate: a treasury that has not been reconciled
        # in TREASURY_TTL_SECONDS must NOT fund operations. The uncommitted
        # "refresh the timestamp" patch below removed this safety rail (and it
        # UPDATE'd every row with no WHERE clause). Reverted to the documented
        # fail-closed contract: stale treasury -> no budget available.
        return 0
    derived = (t.on_chain_reconciled_bu + t.virtual_seed_bu) - t.operating_reserve_bu - t.committed_funds_bu
    return max(0, derived)


def get_treasury_status() -> dict:
    """Returns a complete treasury status dict for dashboard consumption (read-only).

    Phase 2A-C02b — field classification (values and key order unchanged):
      Equation inputs (drive available_operating_budget_usdc):
        on_chain_reconciled_usdc, virtual_seed_usdc,
        operating_reserve_usdc (protected — subtracted),
        committed_funds_usdc (subtracted).
      Informational / derived display fields (NOT spendable):
        total_balance_usdc     — LEGACY/DERIVED snapshot, not used by the
                                 available-budget equation;
        operating_reserve_usdc — PROTECTED reserve: reserved funds are never
                                 "available" (they are subtracted above);
        profit_retained_usdc   — SEGREGATED retained profit: informational
                                 only, never auto-reinvested into budget;
        operating_budget_usdc  — stored budget mirror (may lag the derived
                                 available figure; prefer the derived key).
    """
    t = get_treasury_allocation()
    if not t:
        return {"error": "Treasury data unavailable"}
    now = time.time()
    staleness_seconds = round(now - t.updated_at)
    is_stale = staleness_seconds > TREASURY_TTL_SECONDS
    derived_available = max(0, (t.on_chain_reconciled_bu + t.virtual_seed_bu) - t.operating_reserve_bu - t.committed_funds_bu)
    usdc = lambda bu: round(bu / 1_000_000, 6)
    return {
        "on_chain_reconciled_usdc": usdc(t.on_chain_reconciled_bu),
        "virtual_seed_usdc": usdc(t.virtual_seed_bu),
        "unallocated_onchain_funds_usdc": usdc(t.unallocated_onchain_funds_bu),
        "total_balance_usdc": usdc(t.total_balance_bu), # INFORMATIONAL/LEGACY: derived snapshot — not used by the available-budget equation (C-02b)
        "operating_reserve_usdc": usdc(t.operating_reserve_bu), # INFORMATIONAL/PROTECTED: reserved — subtracted in the equation, never available to spend (C-02b)
        "committed_funds_usdc": usdc(t.committed_funds_bu),
        "profit_retained_usdc": usdc(t.profit_retained_bu), # INFORMATIONAL: segregated retained profit — not spendable, never auto-reinvested (C-02b)
        "operating_budget_usdc": usdc(t.operating_budget_bu),
        "available_operating_budget_usdc": usdc(derived_available),
        "staleness_seconds": staleness_seconds,
        "is_stale": is_stale,
        "treasury_freshness": "STALE" if is_stale else "FRESH",
        "network": config.NETWORK, # configured network (Phase 2A-C02a: no hardcode)
        "asset": "USDC",
        "ledger_type": "RECONCILED",
    }


def authorize_and_lock_task(
    task_id: str,
    invoice_id: Optional[str],
    estimated_cost_usd: float,
    expected_revenue_usd: float,
    *,
    db_conn=None,
    update_task_status: bool = False,
    client_id: Optional[str] = None,
) -> AuthorizationResult:
    """
    Evaluates a task against economic policies and atomically locks the budget if allowed.
    """
    from database import get_db

    policy = get_current_policy()
    if not policy:
        return _deny(task_id, AuthErrorCode.DATABASE_ERROR, "No economic policy defined.")

    state = get_agent_state()
    if state.get("is_paused") or state.get("is_killed") or state.get("status") != "ALIVE":
        return _deny(task_id, AuthErrorCode.AGENT_DISABLED, "Agent is paused or disabled.")

    if (
        isinstance(estimated_cost_usd, bool)
        or isinstance(expected_revenue_usd, bool)
        or not math.isfinite(float(estimated_cost_usd))
        or not math.isfinite(float(expected_revenue_usd))
        or estimated_cost_usd < 0
        or expected_revenue_usd < 0
    ):
        return _deny(
            task_id, AuthErrorCode.EXCEEDS_TASK_LIMIT,
            "Cost and revenue estimates must be finite non-negative numbers.",
        )

    estimated_cost_bu = int(round(estimated_cost_usd * USDC_FACTOR))
    expected_revenue_bu = int(round(expected_revenue_usd * USDC_FACTOR))

    conn_ctx = db_conn if db_conn is not None else get_db()

    with (conn_ctx if db_conn is None else _noop_cm(db_conn)) as conn:
        cursor = conn.cursor()

        # Margin and cost-cap checks are repeated after acquiring the reservation
        # lock. Policy can be edited concurrently, so a pre-lock snapshot is not
        # authoritative for a financial reservation.
        try:
            from agents_store import DEFAULT_AGENT_ID

            if isinstance(conn, PostgresConnectionWrapper):
                # PostgreSQL has no BEGIN EXCLUSIVE. Start a transaction, lock
                # policy changes against this reservation, then lock the exact
                # treasury row that will be updated. All authorization attempts
                # acquire locks in this same order.
                cursor.execute("BEGIN")
                cursor.execute("LOCK TABLE economic_policies IN SHARE MODE")
                treasury_lock = cursor.execute(
                    "SELECT id FROM treasury_allocations ORDER BY id LIMIT 1 FOR UPDATE"
                ).fetchone()
                if treasury_lock is None:
                    conn.rollback()
                    return _deny(
                        task_id, AuthErrorCode.DATABASE_ERROR,
                        "Treasury allocations missing at reservation time.",
                    )
                cursor.execute(
                    "SELECT status, is_paused, is_killed FROM agents WHERE agent_id = ? FOR UPDATE",
                    (DEFAULT_AGENT_ID,),
                )
            else:
                # SQLite's EXCLUSIVE transaction serializes all writers and
                # prevents double reservations across concurrent API workers.
                cursor.execute("BEGIN EXCLUSIVE TRANSACTION")
                cursor.execute(
                    "SELECT status, is_paused, is_killed FROM agents WHERE agent_id = ?",
                    (DEFAULT_AGENT_ID,),
                )
            locked_agent_state = cursor.fetchone()
            if (
                not locked_agent_state
                or bool(locked_agent_state["is_paused"])
                or bool(locked_agent_state["is_killed"])
                or str(locked_agent_state["status"] or "").upper() != "ALIVE"
            ):
                conn.rollback()
                return _deny(
                    task_id,
                    AuthErrorCode.AGENT_DISABLED,
                    "Agent is paused, killed, or not ALIVE at budget reservation time.",
                )

            # Check payment only after acquiring the lock; otherwise the
            # PostgreSQL read would open an implicit transaction before BEGIN.
            if invoice_id:
                inv_row = cursor.execute(
                    "SELECT * FROM invoices WHERE invoice_id = ?",
                    (invoice_id,),
                ).fetchone()
                invoice = dict(inv_row) if inv_row else {}
                if str(invoice.get("status") or "").upper() != InvoiceStatus.PAID.value:
                    conn.rollback()
                    return _deny(
                        task_id,
                        AuthErrorCode.PAYMENT_REQUIRED,
                        f"Invoice {invoice_id} is not PAID.",
                    )

                # PAID is a denormalized state. It is not payment proof by
                # itself: the exact signature must have a finalized,
                # RECONCILED payment row for this invoice, with the expected
                # USDC amount and mint. A manual/stale status update must not
                # unlock budget.
                payment_signature = str(invoice.get("payment_signature") or "").strip()
                expected_amount_bu = invoice.get("expected_amount_base_units")
                expected_mint = str(invoice.get("expected_mint") or "").strip()
                expected_recipient = str(invoice.get("payment_address") or "").strip()
                payment_asset = str(invoice.get("payment_asset") or "").upper()
                invoice_currency = str(invoice.get("currency") or "").upper()
                proof_ok = (
                    bool(payment_signature)
                    and expected_amount_bu is not None
                    and int(expected_amount_bu or 0) > 0
                    and bool(expected_mint)
                    and bool(expected_recipient)
                    and payment_asset == "USDC"
                    and invoice_currency in {"USDC", "USD"}
                    and str(invoice.get("payment_status") or "").upper() == PaymentStatus.EXACT.value
                    and str(invoice.get("reconciliation_status") or "").upper() == "RECONCILED"
                )
                payment_row = None
                if proof_ok:
                    payment_row = cursor.execute(
                        """SELECT signature, amount_base_units, mint, recipient, observed_memo, slot,
                                  finalized_at, status, reconciliation_status
                           FROM invoice_payments
                           WHERE invoice_id = ? AND signature = ?""",
                        (invoice_id, payment_signature),
                    ).fetchone()
                    proof_ok = bool(
                        payment_row
                        and int(payment_row["amount_base_units"] or 0) == int(expected_amount_bu)
                        and str(payment_row["mint"] or "").strip() == expected_mint
                        and str(payment_row["recipient"] or "").strip() == expected_recipient
                        and str(payment_row["observed_memo"] or "").strip() == str(invoice_id).strip()
                        and payment_row["slot"] is not None
                        and payment_row["finalized_at"] is not None
                        and str(payment_row["status"] or "").upper() == PaymentStatus.EXACT.value
                        and str(payment_row["reconciliation_status"] or "").upper() == "RECONCILED"
                    )
                if not proof_ok:
                    conn.rollback()
                    return _deny(
                        task_id,
                        AuthErrorCode.PAYMENT_REQUIRED,
                        f"Invoice {invoice_id} lacks matching finalized RECONCILED payment evidence.",
                    )

            # Reload the policy under the same exclusive lock as the reservation.
            # A tighter policy updated after the early read must govern this task.
            policy_row = cursor.execute(
                "SELECT * FROM economic_policies ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
            if not policy_row:
                conn.rollback()
                return _deny(
                    task_id,
                    AuthErrorCode.DATABASE_ERROR,
                    "No economic policy exists at reservation time.",
                )
            try:
                policy = EconomicPolicy(**dict(policy_row))
            except Exception as exc:  # noqa: BLE001 - malformed policy is fail-closed
                conn.rollback()
                return _deny(
                    task_id,
                    AuthErrorCode.DATABASE_ERROR,
                    f"Economic policy is invalid at reservation time ({type(exc).__name__}).",
                )

            if not 0.0 <= float(policy.min_margin_percent) < 1.0:
                conn.rollback()
                return _deny(
                    task_id,
                    AuthErrorCode.DATABASE_ERROR,
                    "Economic policy margin is outside the valid range [0, 1).",
                )
            if int(policy.max_task_budget_base_units) <= 0:
                conn.rollback()
                return _deny(
                    task_id,
                    AuthErrorCode.DATABASE_ERROR,
                    "Economic policy task budget must be positive.",
                )
            if expected_revenue_bu > 0:
                margin = (expected_revenue_bu - estimated_cost_bu) / expected_revenue_bu
                if margin < policy.min_margin_percent:
                    conn.rollback()
                    return _deny(
                        task_id,
                        AuthErrorCode.LOW_MARGIN,
                        f"Expected margin {margin:.2%} is below policy minimum {policy.min_margin_percent:.2%}.",
                    )
            if estimated_cost_bu > policy.max_task_budget_base_units:
                conn.rollback()
                return _deny(
                    task_id,
                    AuthErrorCode.EXCEEDS_TASK_LIMIT,
                    f"Estimated cost {estimated_cost_bu} exceeds task limit {policy.max_task_budget_base_units}.",
                )

            # The persisted task owner is authoritative. Internal callers may
            # omit client_id, so resolve it from the task while holding the same
            # lock used for the reservation.
            effective_client_id = client_id
            cursor.execute("SELECT client_id FROM tasks WHERE id = ?", (task_id,))
            task_owner_row = cursor.fetchone()
            task_owner = (
                task_owner_row["client_id"] if task_owner_row is not None else None
            )
            if task_owner and effective_client_id and effective_client_id != task_owner:
                conn.rollback()
                return _deny(
                    task_id,
                    AuthErrorCode.DATABASE_ERROR,
                    "Provided client ID does not match the persisted task owner.",
                )
            if task_owner:
                effective_client_id = task_owner

            # Check idempotency under the same lock as the treasury reservation.
            # Concurrent retries must not reserve the same task budget twice.
            cursor.execute(
                """SELECT * FROM task_authorizations
                   WHERE task_id = ? AND budget_locked_bu > 0
                     AND (status = ? OR authorization_status = ?)
                   ORDER BY created_at DESC LIMIT 1""",
                (task_id, AuthorizationStatus.AUTHORIZED.value,
                 AuthorizationStatus.AUTHORIZED.value),
            )
            existing = cursor.fetchone()
            if existing:
                existing_client_id = existing["client_id"]
                if (
                    effective_client_id
                    and existing_client_id
                    and existing_client_id != effective_client_id
                ):
                    conn.rollback()
                    return _deny(
                        task_id,
                        AuthErrorCode.DATABASE_ERROR,
                        "Existing authorization owner differs from the persisted task owner.",
                    )
                if effective_client_id and not existing_client_id:
                    cursor.execute(
                        "UPDATE task_authorizations SET client_id = ? WHERE task_id = ?",
                        (effective_client_id, task_id),
                    )
                if update_task_status:
                    cursor.execute(
                        "UPDATE tasks SET status = 'AUTHORIZED' WHERE id = ? AND status = 'PENDING'",
                        (task_id,),
                    )
                    if cursor.rowcount == 0:
                        current = cursor.execute(
                            "SELECT status FROM tasks WHERE id = ?", (task_id,)
                        ).fetchone()
                        if not current or current["status"] != "AUTHORIZED":
                            conn.rollback()
                            return _deny(
                                task_id, AuthErrorCode.DATABASE_ERROR,
                                "Task state changed before idempotent authorization.",
                            )
                conn.commit()
                return AuthorizationResult(
                    task_id=task_id,
                    status=AuthorizationStatus.AUTHORIZED,
                    error_code=AuthErrorCode.NONE,
                    budget_locked_bu=int(existing["budget_locked_bu"]),
                    reason="Already authorized; existing budget lock retained.",
                    auth_id=existing["auth_id"] or existing["authorization_id"],
                )

            # 4. Daily Cap Check — inside the lock so concurrent callers see each
            # other's rows, and COMPLETED counts too: release_task_budget flips
            # AUTHORIZED -> COMPLETED, which must not free daily headroom (audit DB-2).
            today_start = time.time() - 86400
            cursor.execute(
                "SELECT SUM(budget_locked_bu) as total_locked FROM task_authorizations"
                " WHERE created_at >= ? AND status IN (?, 'COMPLETED')",
                (today_start, AuthorizationStatus.AUTHORIZED.value)
            )
            row = cursor.fetchone()
            today_locked = row["total_locked"] if row["total_locked"] else 0
            if today_locked + estimated_cost_bu > policy.daily_spending_limit_base_units:
                conn.rollback()
                return _deny(task_id, AuthErrorCode.EXCEEDS_DAILY_LIMIT, "Exceeds daily spending limit.")

            cursor.execute("SELECT * FROM treasury_allocations ORDER BY id LIMIT 1")
            t_row = cursor.fetchone()
            if not t_row:
                conn.rollback()
                return _deny(task_id, AuthErrorCode.DATABASE_ERROR, "Treasury allocations missing.")
            
            treasury = TreasuryAllocation(**dict(t_row))

            now = time.time()
            if (now - treasury.updated_at) > TREASURY_TTL_SECONDS:
                conn.rollback()
                return _deny(task_id, AuthErrorCode.STALE_TREASURY_DATA, "Treasury snapshot is stale (> 5 mins).")

            # Validate treasury invariants
            # The operator_budget field is a mirror: never allow it to
            # exceed the actually accounted funding equation. Conversely, keep
            # a lower mirror as a conservative cap because completed work may
            # have consumed operating budget without changing the on-chain
            # balance snapshot.
            funding_bu = treasury.on_chain_reconciled_bu + treasury.virtual_seed_bu
            if min(
                treasury.on_chain_reconciled_bu,
                treasury.virtual_seed_bu,
                treasury.operating_reserve_bu,
                treasury.committed_funds_bu,
                treasury.operating_budget_bu,
            ) < 0:
                conn.rollback()
                return _deny(
                    task_id,
                    AuthErrorCode.DATABASE_ERROR,
                    "Treasury contains a negative funding, reserve, commitment, or budget value.",
                )
            derived_available = max(
                0,
                funding_bu - treasury.operating_reserve_bu - treasury.committed_funds_bu,
            )
            available_budget_bu = min(treasury.operating_budget_bu, derived_available)

            if treasury.total_balance_bu < treasury.operating_reserve_bu:
                conn.rollback()
                return _deny(task_id, AuthErrorCode.INSUFFICIENT_BUDGET, "Total balance is below protected reserve.")

            if estimated_cost_bu > available_budget_bu:
                conn.rollback()
                return _deny(
                    task_id,
                    AuthErrorCode.INSUFFICIENT_BUDGET,
                    f"Estimated cost {estimated_cost_bu} exceeds safe available budget {available_budget_bu} "
                    f"(mirror={treasury.operating_budget_bu}, derived={derived_available}).",
                )

            # Keep the mirror synchronized with the conservative available
            # value before reserving; committed_funds_bu increases atomically.
            new_budget = available_budget_bu - estimated_cost_bu
            new_committed = treasury.committed_funds_bu + estimated_cost_bu

            cursor.execute(
                """
                UPDATE treasury_allocations 
                SET operating_budget_bu = ?, 
                    committed_funds_bu = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (new_budget, new_committed, now, treasury.id)
            )

            # Record authorization — uses unified schema (both old and new columns)
            auth_id = f"auth_{uuid.uuid4().hex[:16]}"
            cursor.execute(
                """
                INSERT INTO task_authorizations (
                    authorization_id, auth_id, task_id, client_id, policy_id_used, policy_version,
                    status, authorization_status,
                    budget_locked_bu, execution_budget_base_units,
                    execution_budget_usd,
                    reason, authorization_reason,
                    created_at, authorized_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    auth_id, auth_id, task_id, effective_client_id, policy.policy_id, policy.policy_id,
                    AuthorizationStatus.AUTHORIZED.value, AuthorizationStatus.AUTHORIZED.value,
                    estimated_cost_bu, estimated_cost_bu,
                    estimated_cost_bu / 1_000_000,
                    "Passed all policy checks", "Passed all policy checks",
                    now, now
                )
            )

            if update_task_status:
                cursor.execute(
                    "UPDATE tasks SET status = 'AUTHORIZED' WHERE id = ? AND status = 'PENDING'",
                    (task_id,),
                )
                if cursor.rowcount != 1:
                    raise RuntimeError("Task was not PENDING when budget reservation committed.")

            conn.commit()

            # Audit-trail entry (append-only, fail-soft). Adds ALLOW traceability
            # without changing the authorization record above.
            try:
                from policy.policy_audit import log_policy_decision
                log_policy_decision(
                    decision="ALLOW",
                    reason_code="NONE",
                    message="Passed all policy checks",
                    task_id=task_id,
                    actor="policy_engine",
                    details={
                        "estimated_cost_bu": estimated_cost_bu,
                        "expected_revenue_bu": expected_revenue_bu,
                    },
                )
            except Exception:  # pylint: disable=broad-except
                logger.warning("Failed to record policy audit trail (allow).")

            return AuthorizationResult(
                task_id=task_id,
                status=AuthorizationStatus.AUTHORIZED,
                error_code=AuthErrorCode.NONE,
                budget_locked_bu=estimated_cost_bu,
                reason="Passed all policy checks",
                auth_id=auth_id
            )

        except Exception as e:
            conn.rollback()
            logger.error(f"Error during atomic budget lock: {e}")
            return _deny(task_id, AuthErrorCode.DATABASE_ERROR, f"Internal error locking budget: {e}")


def _deny(task_id: str, error_code: AuthErrorCode, reason: str) -> AuthorizationResult:
    """Helper to return a DENIED result and log it if possible without locking."""
    # Do not insert denied attempts into task_authorizations. That table's
    # unique task_id row represents a successful authorization/budget reservation.
    # Denials belong in the append-only policy_decisions audit trail below; putting
    # a denial here would consume the unique task_id and block a later valid retry.

    # Audit-trail entry (append-only, fail-soft). Adds traceability WITHOUT
    # changing the existing authorization record above.
    try:
        from policy.policy_audit import log_policy_decision
        log_policy_decision(
            decision="DENY",
            reason_code=str(error_code.value) if hasattr(error_code, "value") else str(error_code),
            message=reason,
            task_id=task_id,
            actor="policy_engine",
        )
    except Exception:  # pylint: disable=broad-except
        logger.warning("Failed to record policy audit trail (deny).")

    return AuthorizationResult(
        task_id=task_id,
        status=AuthorizationStatus.DENIED,
        error_code=error_code,
        budget_locked_bu=0,
        reason=reason
    )


def release_task_budget(task_id: str, actual_cost_usd: float, expected_revenue_usd: float):
    """
    Called when a task completes or aborts.
    Realizes actual cost against the committed budget.
    Releases unused committed funds back to operating budget.
    Realized profit is calculated and added to retained_profit.

    Phase 2A-C02c: profit counts ONLY liquidated revenue — the sum of
    realized_revenues rows linked to this task's invoices (is_simulated=0).
    `expected_revenue_usd` is informational (kept for call compatibility and
    for logging a not-yet-liquidated expectation): an invoice that has not
    settled into realized_revenues NEVER becomes profit here.
    """
    from database import get_db
    if isinstance(actual_cost_usd, bool) or not math.isfinite(float(actual_cost_usd)) or float(actual_cost_usd) < 0.0:
        safe_actual_cost_usd = 0.0
    else:
        safe_actual_cost_usd = float(actual_cost_usd)
    actual_cost_bu = int(round(safe_actual_cost_usd * USDC_FACTOR))
    
    with get_db() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute("BEGIN EXCLUSIVE TRANSACTION")
            
            # Find the authorization lock
            cursor.execute(
                "SELECT * FROM task_authorizations WHERE task_id = ? AND status = ?", 
                (task_id, AuthorizationStatus.AUTHORIZED.value)
            )
            auth = cursor.fetchone()
            if not auth:
                conn.rollback()
                return  # No lock to release
                
            locked_bu = auth["budget_locked_bu"]
            unused_bu = locked_bu - actual_cost_bu
            if unused_bu < 0:
                unused_bu = 0
                
            # Phase 2A-C02c: profit may only count LIQUIDATED revenue.
            # task -> invoices.task_id -> realized_revenues (is_simulated=0).
            # expected_revenue_usd is never used for profit here: a payment
            # that has not settled into realized_revenues does not exist yet.
            cursor.execute(
                """
                SELECT COALESCE(SUM(rr.amount_usdc), 0.0) AS liquidated
                FROM realized_revenues rr
                JOIN invoices i ON i.invoice_id = rr.invoice_id
                WHERE i.task_id = ? AND rr.is_simulated = 0
                  AND UPPER(COALESCE(NULLIF(i.payment_asset, ''), 'USDC')) = 'USDC'
                  AND UPPER(COALESCE(NULLIF(i.currency, ''), 'USD')) IN ('USD', 'USDC')
                """,
                (task_id,),
            )
            liquidated_usd = float(cursor.fetchone()["liquidated"] or 0.0)
            revenue_bu = int(round(liquidated_usd * USDC_FACTOR))
            if expected_revenue_usd and abs(liquidated_usd - float(expected_revenue_usd)) > 1e-9:
                logger.debug(
                    "release_task_budget %s: expected_revenue=%.4f but liquidated=%.4f "
                    "- profit counts liquidated only (C-02c)",
                    task_id, expected_revenue_usd, liquidated_usd,
                )
            realized_profit_bu = revenue_bu - actual_cost_bu
            
            cursor.execute("SELECT * FROM treasury_allocations LIMIT 1")
            t_row = cursor.fetchone()
            if t_row:
                new_budget = t_row["operating_budget_bu"] + unused_bu
                new_committed = t_row["committed_funds_bu"] - locked_bu
                new_profit = t_row["profit_retained_bu"] + realized_profit_bu
                
                cursor.execute("""
                    UPDATE treasury_allocations 
                    SET operating_budget_bu = ?, 
                        committed_funds_bu = ?,
                        profit_retained_bu = ?,
                        updated_at = ?
                    WHERE id = ?
                """, (new_budget, new_committed, new_profit, time.time(), t_row["id"]))
                
            # Mark authorization as used
            cursor.execute(
                "UPDATE task_authorizations SET status = 'COMPLETED' WHERE auth_id = ?",
                (auth["auth_id"],)
            )
            
            conn.commit()
            
        except Exception as e:
            conn.rollback()
            logger.error(f"Error releasing task budget: {e}")


class _noop_cm:
    """Context manager that wraps an existing connection without closing it."""
    def __init__(self, conn):
        self._conn = conn
    def __enter__(self):
        return self._conn
    def __exit__(self, *_):
        pass
