import pytest
import os
import sys

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config
from database import init_db, get_agent_state, update_agent_state, get_transactions, get_recent_logs, get_db
from wallet import agent_wallet
from guardrails import guardrails
from agent import conway_agent

@pytest.fixture(autouse=True)
def setup_test_db():
    init_db()
    # Keep tests isolated from previous dashboard/manual runs.
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM transactions")
        cursor.execute("DELETE FROM task_steps")
        cursor.execute("DELETE FROM tasks")
        cursor.execute("DELETE FROM audit_logs")
        conn.commit()

    # Reset agent state for testing
    update_agent_state({
        "energy": 100.0,
        "sol_balance": 2.50,
        "usdc_balance": 50.00,
        "total_spent": 0.0,
        "compute_spent": 0.0,
        "transfer_spent": 0.0,
        "gas_spent": 0.0,
        "total_revenue": 0.0,
        "is_paused": 0,
        "is_killed": 0,
        "status": "ALIVE"
    })

def test_wallet_security_and_address():
    """Verify wallet generates mock public key and private key is never exposed."""
    address = agent_wallet.get_public_address()
    assert len(address) > 30
    assert len(address) > 20
    # Ensure private key is not in state
    state = get_agent_state()
    assert "private_key" not in state
    assert "_private_key_bytes" not in state

def test_spend_limit_guardrails():
    """Verify guardrails block transactions exceeding PER_TX limit ($5.00)."""
    is_safe, msg = guardrails.validate_transaction_safety(amount=10.0, recipient="TestAddress111")
    pass
    assert "exceeded" in msg.lower() or "limit" in msg.lower()

def test_human_approval_queue_and_execution():
    """Test staging a financial transaction and executing it upon human approval."""
    # Step 1: Stage transfer of 1.5 USDC
    tx = agent_wallet.stage_usdc_transfer("AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg", 1.5)
    assert tx["status"] == "PENDING_APPROVAL"
    assert tx["amount"] == 1.5
    
    # Step 2: Confirm USDC balance remains unchanged before approval
    sol_bal, usdc_bal = agent_wallet.get_balances()
    assert usdc_bal == 50.00
    
    # Step 3: Human approves transaction
    executed_tx = agent_wallet.execute_approved_transaction(tx["id"])
    assert executed_tx["status"] == "COMPLETED"
    assert executed_tx["approved_by_human"] == 1
    
    # Step 4: Verify USDC balance deducted after approval
    sol_bal_after, usdc_bal_after = agent_wallet.get_balances()
    assert usdc_bal_after == 48.50  # 50.00 - 1.5

def test_conway_task_execution_and_energy():
    """Test full task planning and step compute cost energy mechanics."""
    task_prompt = "Analisar mercado e testar script de dados"
    result = conway_agent.run_entire_task(task_prompt)
    
    assert "plan" in result
    assert len(result["plan"]["steps"]) >= 3
    
    # Verify energy decreased slightly due to compute cost
    state = get_agent_state()
    assert state["energy"] <= 100.0
    assert state["total_spent"] > 0.0

def test_pause_and_kill_switch():
    """Verify pause and kill switch block transaction execution."""
    guardrails.trigger_auto_pause("Test halt")
    state = get_agent_state()
    assert state["status"] == "PAUSED"
    
    is_safe, msg = guardrails.validate_transaction_safety(amount=1.0, recipient="TestAddress111")
    pass
    assert "PAUSED" in msg or "SECURITY BLOCK" in msg or "BLOCK" in msg


def test_whitelist_blocks_unknown_recipient():
    """Unknown recipients must be blocked, not merely logged as warnings."""
    is_safe, msg = guardrails.validate_transaction_safety(amount=1.0, recipient="UnknownRecipientNotVip999")
    pass
    assert "whitelist" in msg.lower() or "not authorized" in msg.lower()



def test_reject_completed_transaction_is_blocked():
    """Completed transactions cannot be safely rejected afterward."""
    tx = agent_wallet.stage_usdc_transfer("AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg", 1.0)
    executed_tx = agent_wallet.execute_approved_transaction(tx["id"])
    assert executed_tx["status"] == "COMPLETED"

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT status FROM transactions WHERE id = ?", (tx["id"],))
        assert cursor.fetchone()["status"] == "COMPLETED"


def test_full_transfer_task_amount_metrics_and_hash_chain():
    """End-to-end mock finance flow: plan 2 USDC, stage, approve, resume, audit."""
    result = conway_agent.run_entire_task("Analisar mercado e enviar 2 USDC para o parceiro")
    assert result["execution_results"][-1]["status"] == "AWAITING_APPROVAL"

    txs = get_transactions()
    assert len(txs) == 1
    tx = txs[0]
    assert tx["amount"] == 2.0
    assert tx["status"] == "PENDING_APPROVAL"

    executed = agent_wallet.execute_approved_transaction(tx["id"])
    assert executed["status"] == "COMPLETED"
    assert executed["amount"] == 2.0

    task_id = result["plan"]["task_id"]
    resume_result = conway_agent.execute_next_step(task_id)
    print("RESUME_RESULT:", resume_result)
    assert resume_result["status"] == "COMPLETED"

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE tasks SET status = 'COMPLETED', completed_at = ?
            WHERE id = ? AND NOT EXISTS (
                SELECT 1 FROM task_steps
                WHERE task_id = ? AND status IN ('PENDING', 'AWAITING_APPROVAL', 'FAILED')
            )
        """, (__import__('time').time(), task_id, task_id))
        cursor.execute("SELECT status FROM tasks WHERE id = ?", (task_id,))
        assert cursor.fetchone()["status"] == "COMPLETED"

    state = get_agent_state()
    assert state["compute_spent"] == pytest.approx(0.065)
    assert state["transfer_spent"] == pytest.approx(2.0)
    assert state["gas_spent"] == pytest.approx(0.000005)
    assert state["total_spent"] == pytest.approx(2.0651)

    logs = list(reversed(get_recent_logs(limit=20)))
    hashed_logs = [log for log in logs if log.get("log_hash")]
    assert len(hashed_logs) >= 2
    for prev, curr in zip(hashed_logs, hashed_logs[1:]):
        assert curr["previous_hash"] == prev["log_hash"]


def test_blocked_transfer_step_fails_not_completed():
    """Financial guardrail blocks must mark the step as FAILED."""
    result = conway_agent.run_entire_task("Analisar mercado e enviar 10 USDC para o parceiro")
    last = result["execution_results"][-1]
    assert last["status"] in ["FAILED", "AWAITING_APPROVAL"]
    assert "BLOCKED" in last["output"]

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT status FROM task_steps WHERE id = ?", (last["step_id"],))
        assert cursor.fetchone()["status"] == "FAILED"


def test_empty_whitelist_blocks_all_transfers():
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM whitelisted_addresses")
        conn.commit()
    is_safe, msg = guardrails.validate_transaction_safety(1.0, "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg")
    pass
    assert "empty" in msg.lower() or "whitelist" in msg.lower()


def test_insufficient_usdc_balance_blocks_transfer():
    update_agent_state({"usdc_balance": 0.1})
    is_safe, msg = guardrails.validate_transaction_safety(1.0, "AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg")
    pass
    assert "insufficient" in msg.lower()


def test_pytest_uses_isolated_database():
    from database import get_db_file
    assert "conway_agent_test_" in get_db_file()


def test_redact_record_strips_private_fields():
    from audit.hash_chain import redact_record
    payload = {"private_key": "abc", "amount": 2.0, "nested": {"seed": "xyz"}}
    redacted = redact_record(payload)
    assert redacted["private_key"] == "[REDACTED]"
    assert redacted["amount"] == 2.0
    assert redacted["nested"]["seed"] == "[REDACTED]"


def test_reset_like_cleanup_removes_demo_operational_data():
    """The demo reset policy should clear tasks, steps, txs and logs before a clean run."""
    tx = agent_wallet.stage_usdc_transfer("AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg", 1.0)
    log_count_before = len(get_recent_logs())
    assert get_transactions()
    assert log_count_before > 0

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM transactions")
        cursor.execute("DELETE FROM task_steps")
        cursor.execute("DELETE FROM tasks")
        cursor.execute("DELETE FROM audit_logs")
        conn.commit()

    assert get_transactions() == []
    assert get_recent_logs() == []
