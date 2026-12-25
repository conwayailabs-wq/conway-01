import pytest
import sqlite3
import time
from economy import settle_task_economy
from database import get_db, init_db

def test_eco01_insufficient_funds_rollback():
    init_db()
    with get_db() as conn:
        cursor = conn.cursor()
        # Ensure agent conway-eco01 exists with 2.0 balance
        cursor.execute(
            "INSERT OR REPLACE INTO agents (agent_id, name, status, usdc_balance, total_spent) VALUES (?, ?, 'ALIVE', ?, ?)",
            ("conway-eco01", "Conway Eco Test", 2.0, 0.0)
        )
        
        # Create a pending task
        task_id = "task_eco01_test"
        cursor.execute(
            "INSERT OR REPLACE INTO tasks (id, status, agent_id, settled) VALUES (?, 'COMPLETED', ?, 0)",
            (task_id, "conway-eco01")
        )
        
        # Insert measured LLM cost of 5.0 (which is > 2.0)
        # Note: settle_task_economy uses aggregate_task_costs which sums up llm_cost_usd from task_steps
        cursor.execute("DELETE FROM task_steps WHERE task_id = ?", (task_id,))
        cursor.execute(
            "INSERT INTO task_steps (id, task_id, status, llm_cost_usd) VALUES (?, ?, 'COMPLETED', ?)",
            ("step_eco01_1", task_id, 5.0)
        )
        conn.commit()

    # Attempt to settle: cost is 5.0, balance is 2.0 -> Should raise InsufficientFundsError
    # We catch Exception since InsufficientFundsError is defined inside the function
    with pytest.raises(Exception) as exc_info:
        settle_task_economy(task_id, 0.0, 0.0, agent_id="conway-eco01")
    
    assert "Insufficient balance" in str(exc_info.value)
    
    # Verify rollback invariants
    with get_db() as conn:
        cursor = conn.cursor()
        
        # 1. Task should NOT be settled
        cursor.execute("SELECT settled FROM tasks WHERE id = ?", (task_id,))
        assert cursor.fetchone()["settled"] == 0
        
        # 2. Balance should NOT be modified
        cursor.execute("SELECT usdc_balance, total_spent FROM agents WHERE agent_id = ?", ("conway-eco01",))
        agent = cursor.fetchone()
        assert agent["usdc_balance"] == 2.0
        assert agent["total_spent"] == 0.0
        
        # 3. Ledger should NOT contain the cost
        cursor.execute("SELECT COUNT(*) as count FROM economy_ledger WHERE task_id = ? AND entry_type = 'COST'", (task_id,))
        assert cursor.fetchone()["count"] == 0
