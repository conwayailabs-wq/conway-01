"""
policy/sweeper.py — Sweeper Daemon for orphaned commitments.
Recovers committed funds from tasks that crashed or stalled during execution.
"""
import time
import logging
from database import get_db

logger = logging.getLogger(__name__)

# TTL for a task to complete or heartbeat before being considered dead.
# Set to 15 minutes for safety.
ORPHAN_TTL_SECONDS = 900 


def recover_orphaned_commitments():
    """
    Finds tasks that were economically authorized but have stalled (no update in TTL).
    Rolls back their unused committed funds to the operating budget.
    """
    now = time.time()
    cutoff_time = now - ORPHAN_TTL_SECONDS
    
    with get_db() as conn:
        cursor = conn.cursor()
        
        # We find tasks that are in status 'RUNNING' or 'PENDING' 
        # (meaning they haven't reached 'COMPLETED', 'FAILED', or 'FAILED_BUDGET_OVERRUN')
        # AND have a locked authorization
        cursor.execute("""
            SELECT t.id, t.status, t.created_at, a.auth_id, a.budget_locked_bu 
            FROM tasks t
            JOIN task_authorizations a ON t.id = a.task_id
            WHERE t.status IN ('PENDING', 'RUNNING', 'IN_PROGRESS')
              AND a.status = 'AUTHORIZED'
              AND t.created_at < ?
        """, (cutoff_time,))
        
        orphans = [dict(row) for row in cursor.fetchall()]
        
        for orphan in orphans:
            try:
                # Atomic recovery transaction
                cursor.execute("BEGIN EXCLUSIVE TRANSACTION")
                
                # Fetch current treasury
                cursor.execute("SELECT * FROM treasury_allocations LIMIT 1")
                t_row = cursor.fetchone()
                if not t_row:
                    conn.rollback()
                    continue
                
                # In Phase 4, tasks table tracks total_actual_cost dynamically
                cursor.execute("SELECT total_actual_cost FROM tasks WHERE id = ?", (orphan["id"],))
                c_row = cursor.fetchone()
                actual_cost_usd = c_row["total_actual_cost"] if c_row and c_row["total_actual_cost"] else 0.0
                
                from payment_service.reconciliation import USDC_FACTOR
                actual_cost_bu = int(round(actual_cost_usd * USDC_FACTOR))
                locked_bu = orphan["budget_locked_bu"]
                
                unused_bu = locked_bu - actual_cost_bu
                if unused_bu < 0:
                    unused_bu = 0  # Should not happen if cost overrun guard works, but just in case
                
                # Return unused budget to operating budget, reduce committed
                new_budget = t_row["operating_budget_bu"] + unused_bu
                new_committed = t_row["committed_funds_bu"] - locked_bu # Remove entire lock, as cost is realized
                
                # (The realized actual cost theoretically reduces the overall treasury if paid, 
                # but we are just managing the internal ledger here).
                # Actually, in Phase 4 design: 
                # Retained profit is calculated at completion. For an aborted task, 
                # realized revenue (if any) minus actual cost goes to profit.
                # To simplify recovery, we just release the unused commit.
                
                cursor.execute("""
                    UPDATE treasury_allocations 
                    SET operating_budget_bu = ?, 
                        committed_funds_bu = ?,
                        updated_at = ?
                    WHERE id = ?
                """, (new_budget, new_committed, now, t_row["id"]))
                
                # Mark task as aborted
                cursor.execute("UPDATE tasks SET status = 'FAILED_ABORTED', completed_at = ? WHERE id = ?", (now, orphan["id"]))
                
                # Update authorization to indicate it was rolled back
                cursor.execute("UPDATE task_authorizations SET status = 'ROLLED_BACK', reason = 'Orphaned task swept', budget_locked_bu = 0 WHERE auth_id = ?", (orphan["auth_id"],))
                
                conn.commit()
                logger.info(f"Swept orphaned task {orphan['id']}. Returned {unused_bu} base units to budget.")
                
            except Exception as e:
                conn.rollback()
                logger.error(f"Error sweeping orphaned task {orphan['id']}: {e}")

