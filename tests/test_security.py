import os
import sys
import threading

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
from security.network import NetworkPolicyError, assert_network_allowed
from wallet import agent_wallet
from database import get_agent_state, get_db, get_transactions, init_db, update_agent_state


@pytest.fixture(autouse=True)
def setup_security_db():
    init_db()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM transactions")
        cursor.execute("DELETE FROM task_steps")
        cursor.execute("DELETE FROM tasks")
        cursor.execute("DELETE FROM audit_logs")
        conn.commit()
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
        "status": "ALIVE",
    })


@pytest.mark.security_network
def test_mainnet_network_name_is_blocked(monkeypatch):
    monkeypatch.setenv("NETWORK", "solana-mainnet")
    with pytest.raises(NetworkPolicyError):
        assert_network_allowed("solana-mainnet", True, False, "https://api.devnet.solana.com")


@pytest.mark.security_network
def test_mainnet_rpc_is_blocked(monkeypatch):
    monkeypatch.setenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    with pytest.raises(NetworkPolicyError):
        assert_network_allowed("solana-devnet", True, False, "https://api.mainnet-beta.solana.com")


@pytest.mark.security_network
def test_onchain_broadcast_flag_is_refused_even_on_devnet(monkeypatch):
    monkeypatch.setenv("ALLOW_ONCHAIN_BROADCAST", "true")
    with pytest.raises(NetworkPolicyError):
        assert_network_allowed("solana-devnet", False, True, "https://api.devnet.solana.com")


def test_mock_devnet_simulation_is_allowed():
    assert_network_allowed("solana-devnet", True, False, "https://api.devnet.solana.com")


def test_tampered_amount_uses_locked_amount():
    tx = agent_wallet.stage_usdc_transfer("AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg", 1.5)
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE transactions SET amount = 10.0 WHERE id = ?", (tx["id"],))
        conn.commit()

    executed = agent_wallet.execute_approved_transaction(tx["id"])
    assert executed["status"] == "COMPLETED"
    assert executed["amount"] == 1.5
    state = get_agent_state()
    assert state["transfer_spent"] == pytest.approx(1.5)
    assert state["usdc_balance"] == pytest.approx(48.5)


def test_concurrent_approve_does_not_double_debit():
    tx = agent_wallet.stage_usdc_transfer("AVBa5MczpCaLUYhGm5fhv1iW2zz5M2T5c8bBKqMg4sCg", 1.5)
    results = []
    errors = []

    def approve():
        try:
            results.append(agent_wallet.execute_approved_transaction(tx["id"]))
        except Exception as exc:
            errors.append(str(exc))

    threads = [threading.Thread(target=approve), threading.Thread(target=approve)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    completed = [item for item in results if item.get("status") == "COMPLETED"]
    assert len(completed) >= 1
    state = get_agent_state()
    assert state["transfer_spent"] == pytest.approx(1.5)
    assert state["usdc_balance"] == pytest.approx(48.5)
    txs = get_transactions()
    assert sum(1 for item in txs if item["id"] == tx["id"] and item["status"] == "COMPLETED") == 1
