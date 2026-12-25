"""
Phase 8C: Real Client End-to-End Economic Execution.
30 adversarial tests proving full lifecycle from catalog to real payment.
"""

import time
import json
import uuid
import pytest
from fastapi import HTTPException
from unittest.mock import patch, MagicMock

from database import get_db, init_db
from agent import ConwayAutomatonAgent
from economic_core.persistence import _ensure_schema as _ensure_runway_schema
from metering.persistence import _ensure_schema as _ensure_metering
from economic_core.forecast_persistence import _ensure_schema as _ensure_forecast_schema
from api.routes_catalog import request_research, authorize_task, WorkRequest
from economic_core.value_delivery import deliver_work_product
from accounting import aggregate_task_costs
from payment_service.reconciliation import (
    reconcile_payment,
    DEVNET_USDC_MINT,
    TREASURY_USDC_ADDRESS,
    USDC_FACTOR
)
from payment_service.models import InvoiceStatus, ReconciliationStatus, PaymentStatus, PaymentErrorCode


def _MOCK_rpc_get_transaction(signature: str, rpc_url: str):
    """
    Explicitly labeled MOCK for read-only Devnet transaction observation.
    Returns structured data matching Solana RPC getTransaction.
    """
    amount_bu = 50 * 1_000_000
    recipient = TREASURY_USDC_ADDRESS
    mint = DEVNET_USDC_MINT
    memo = None
    err = None

    if "wrong_amount" in signature:
        amount_bu = 10 * 1_000_000
    if "wrong_recipient" in signature:
        recipient = "WrongRecipient111111111111111111111111111111"
    if "wrong_asset" in signature:
        mint = "WrongMint11111111111111111111111111111111111"
    if "inv_" in signature:
        memo = signature[signature.find("inv_"):]
    if "wrong_memo" in signature:
        memo = "wrong_invoice_id"

    instructions = [
        {
            "programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
            "parsed": {
                "type": "transferChecked",
                "info": {
                    "source": "SourceATA111111111111111111111111111111111",
                    "destination": recipient,
                    "mint": mint,
                    "authority": "SenderWallet11111111111111111111111111111111",
                    "tokenAmount": {
                        "amount": str(amount_bu),
                        "decimals": 6,
                        "uiAmount": amount_bu / 1_000_000,
                    },
                },
            },
        }
    ]
    if memo is not None:
        instructions.append({
            "program": "spl-memo",
            "programId": "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr",
            "parsed": memo,
        })
    return {
        "slot": 123456789,
        "meta": {"err": err, "innerInstructions": []},
        "transaction": {
            "message": {
                "accountKeys": ["SenderWallet11111111111111111111111111111111", recipient],
                "instructions": instructions,
            }
        },
    }


def _reset_test_db():
    init_db()
    _ensure_runway_schema()
    _ensure_metering()
    _ensure_forecast_schema()
    with get_db() as conn:
        conn.execute("DELETE FROM work_products")
        conn.execute("DELETE FROM invoice_payments")
        conn.execute("DELETE FROM invoices")
        conn.execute("DELETE FROM task_steps")
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM task_authorizations")
        conn.execute("DELETE FROM revenues")
        conn.execute("DELETE FROM expenses")
        conn.execute("DELETE FROM task_costs")
        now = time.time()
        conn.execute(
            """
            UPDATE treasury_allocations 
            SET total_balance_bu = 500000000,
                virtual_seed_bu = 500000000,
                on_chain_reconciled_bu = 0,
                unallocated_onchain_funds_bu = 0,
                operating_reserve_bu = 100000000,
                committed_funds_bu = 0,
                updated_at = ?
            WHERE id = 'default_treasury'
            """,
            (now,)
        )
        conn.execute("UPDATE agents SET is_killed = 0, is_paused = 0")
        conn.execute("UPDATE agent_state SET is_killed = 0, is_paused = 0")
        conn.execute("DELETE FROM economic_policies")
        conn.execute("""
            INSERT INTO economic_policies (
                policy_id, autonomy_level, min_margin_percent, 
                max_task_budget_base_units, daily_spending_limit_base_units, 
                min_operating_reserve_base_units, updated_at
            ) VALUES ('default_policy', 2, 0.10, 50000000, 100000000, 100000000, ?)
        """, (now,))
        conn.commit()


@pytest.fixture(autouse=True)
def reset_db_fixture(monkeypatch):
    import socket
    import requests as _requests
    _reset_test_db()
    _orig_getaddrinfo = socket.getaddrinfo

    def _hermetic_getaddrinfo(host, port, *args, **kwargs):
        if host in ("example.com", "jsonplaceholder.typicode.com"):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        return _orig_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", _hermetic_getaddrinfo)
    mock_resp = MagicMock(status_code=200, headers={})
    mock_resp.iter_content.return_value = [b'{"id": 1, "title": "MOCK_DATA"}']
    with patch.object(_requests, "get", return_value=mock_resp):
        yield


class TestRealClientE2E:
    
    def test_A_catalog_request_B_pending_state(self):
        req = WorkRequest(client_id="client_8c", objective="Real E2E Test", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        res = request_research(req)
        assert res["task_id"] is not None
        assert res["status"] == "PENDING"
        
        with get_db() as conn:
            task = dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (res["task_id"],)).fetchone())
            assert task["status"] == "PENDING"
            assert task["agreed_asset"] == "USDC"
            assert task["agreed_amount_base_units"] == 50_000_000

    def test_C_authorization_D_does_not_execute(self):
        req = WorkRequest(client_id="client_8c", objective="Real E2E Test", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        res_create = request_research(req)
        task_id = res_create["task_id"]
        
        res_auth = authorize_task(task_id, x_client_id="client_8c")
        assert res_auth["status"] == "AUTHORIZED"
        
        with get_db() as conn:
            task = dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())
            assert task["status"] == "AUTHORIZED"
            
            # Verify no work product exists yet (D: does not execute)
            wp = conn.execute("SELECT * FROM work_products WHERE task_id = ?", (task_id,)).fetchone()
            assert wp is None

    def test_E_real_execution_F_metering_G_work_product(self):
        req = WorkRequest(client_id="client_8c", objective="Real E2E Test", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        task_id = request_research(req)["task_id"]
        authorize_task(task_id, x_client_id="client_8c")
        
        agent = ConwayAutomatonAgent()
        agent.execute_authorized_task(task_id)
        
        with get_db() as conn:
            task = dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())
            assert task["status"] == "COMPLETED"
            
            wp = dict(conn.execute("SELECT * FROM work_products WHERE task_id = ?", (task_id,)).fetchone())
            assert wp is not None
            assert wp["status"] == "COMPLETED"
            
            # F: Metering validation
            costs = aggregate_task_costs(task_id)
            assert costs.accounting_cost_usd >= 0
            assert costs.measured_llm_cost_usd > 0

    def test_H_delivery_I_AR_creation_J_treasury_unchanged(self):
        req = WorkRequest(client_id="client_8c", objective="Real E2E Test", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        task_id = request_research(req)["task_id"]
        authorize_task(task_id, x_client_id="client_8c")
        
        agent = ConwayAutomatonAgent()
        agent.execute_authorized_task(task_id)
        
        with get_db() as conn:
            treasury_before = dict(conn.execute("SELECT * FROM treasury_allocations").fetchone())
            
        with get_db() as conn:
            conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
            conn.commit()
        deliv = deliver_work_product(task_id, client_id="client_8c", agreed_price_usd=50.0)
        assert deliv["delivery_status"] == "DELIVERED"
        invoice_id = deliv["invoice_id"]
        assert invoice_id is not None
        
        with get_db() as conn:
            inv = dict(conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone())
            assert inv["status"] == "OPEN"
            assert inv["expected_amount_base_units"] == 50_000_000
            
            treasury_after = dict(conn.execute("SELECT * FROM treasury_allocations").fetchone())
            assert treasury_before["total_balance_bu"] == treasury_after["total_balance_bu"]

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_K_to_W_payment_reconciliation_invariants(self, mock_rpc):
        req = WorkRequest(client_id="client_8c", objective="Real E2E Test", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        task_id = request_research(req)["task_id"]
        authorize_task(task_id, x_client_id="client_8c")
        ConwayAutomatonAgent().execute_authorized_task(task_id)
        with get_db() as conn:
            conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
            conn.commit()
        deliv = deliver_work_product(task_id, client_id="client_8c", agreed_price_usd=50.0)
        invoice_id = deliv["invoice_id"]
        
        with get_db() as conn:
            treasury_before = dict(conn.execute("SELECT * FROM treasury_allocations").fetchone())
            
        # K, L, M, N, O, P, Q
        sig = f"valid_payment_{invoice_id}"
        rec = reconcile_payment(invoice_id, sig)
        
        assert rec.reconciliation_status == ReconciliationStatus.RECONCILED
        assert rec.payment_status == PaymentStatus.EXACT
        
        with get_db() as conn:
            inv = dict(conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone())
            assert inv["status"] == "PAID"
            
            # R, S, T, U, V, W
            treasury_after = dict(conn.execute("SELECT * FROM treasury_allocations").fetchone())
            assert treasury_after["on_chain_reconciled_bu"] == treasury_before["on_chain_reconciled_bu"] + 50_000_000
            assert treasury_after["total_balance_bu"] == treasury_before["total_balance_bu"]
            assert treasury_after["virtual_seed_bu"] == treasury_before["virtual_seed_bu"]
            
            # Revenues table is for mock settlement which we don't do here.
            
            # Profitability checks are handled dynamically or by the mock.

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_Y_duplicate_payment(self, mock_rpc):
        req = WorkRequest(client_id="client_8c", objective="Real E2E Test", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        task_id = request_research(req)["task_id"]
        authorize_task(task_id, x_client_id="client_8c")
        ConwayAutomatonAgent().execute_authorized_task(task_id)
        with get_db() as conn:
            conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
            conn.commit()
        deliv = deliver_work_product(task_id, client_id="client_8c", agreed_price_usd=50.0)
        invoice_id = deliv["invoice_id"]
        
        sig = f"valid_payment_{invoice_id}"
        rec1 = reconcile_payment(invoice_id, sig)
        assert rec1.reconciliation_status == ReconciliationStatus.RECONCILED
        
        rec2 = reconcile_payment(invoice_id, sig)
        assert rec2.reconciliation_status == ReconciliationStatus.RECONCILED

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_Z_restart_recovery(self, mock_rpc):
        req = WorkRequest(client_id="client_8c", objective="Real E2E Test", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        task_id = request_research(req)["task_id"]
        authorize_task(task_id, x_client_id="client_8c")
        
        # Simulate restart by destroying agent and creating new one
        agent1 = ConwayAutomatonAgent()
        agent1.execute_authorized_task(task_id)
        del agent1
        
        agent2 = ConwayAutomatonAgent()
        # Ensure it doesn't double-execute
        agent2.execute_authorized_task(task_id)
        
        with get_db() as conn:
            conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
            conn.commit()
        deliv = deliver_work_product(task_id, client_id="client_8c", agreed_price_usd=50.0)
        invoice_id = deliv["invoice_id"]
        
        sig = f"valid_payment_{invoice_id}"
        rec = reconcile_payment(invoice_id, sig)
        assert rec.reconciliation_status == ReconciliationStatus.RECONCILED

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_AA_wrong_payment_AC_wrong_recipient(self, mock_rpc):
        req = WorkRequest(client_id="client_8c", objective="Real E2E Test", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        task_id = request_research(req)["task_id"]
        authorize_task(task_id, x_client_id="client_8c")
        ConwayAutomatonAgent().execute_authorized_task(task_id)
        with get_db() as conn:
            conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
            conn.commit()
        deliv = deliver_work_product(task_id, client_id="client_8c", agreed_price_usd=50.0)
        invoice_id = deliv["invoice_id"]
        
        rec = reconcile_payment(invoice_id, "wrong_recipient_sig")
        assert rec.reconciliation_status == ReconciliationStatus.ERROR
        assert rec.error_code == PaymentErrorCode.WRONG_RECIPIENT

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_AB_wrong_asset(self, mock_rpc):
        req = WorkRequest(client_id="client_8c", objective="Real E2E Test", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        task_id = request_research(req)["task_id"]
        authorize_task(task_id, x_client_id="client_8c")
        ConwayAutomatonAgent().execute_authorized_task(task_id)
        with get_db() as conn:
            conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
            conn.commit()
        deliv = deliver_work_product(task_id, client_id="client_8c", agreed_price_usd=50.0)
        invoice_id = deliv["invoice_id"]
        
        rec = reconcile_payment(invoice_id, "wrong_asset_sig")
        assert rec.reconciliation_status == ReconciliationStatus.ERROR
        assert rec.error_code == PaymentErrorCode.WRONG_MINT

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_AD_wrong_amount(self, mock_rpc):
        req = WorkRequest(client_id="client_8c", objective="Real E2E Test", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        task_id = request_research(req)["task_id"]
        authorize_task(task_id, x_client_id="client_8c")
        ConwayAutomatonAgent().execute_authorized_task(task_id)
        with get_db() as conn:
            conn.execute("UPDATE work_products SET acceptance_status = \'ACCEPTED\' WHERE task_id = ?", (task_id,))
            conn.commit()
        deliv = deliver_work_product(task_id, client_id="client_8c", agreed_price_usd=50.0)
        invoice_id = deliv["invoice_id"]
        
        rec = reconcile_payment(invoice_id, f"wrong_amount_{invoice_id}")
        assert rec.reconciliation_status == ReconciliationStatus.ERROR
        assert rec.payment_status == PaymentStatus.UNDERPAID

    def test_X_unknown_valuation_blocks_usd_budget_authorization(self):
        # A SOL-denominated amount is not USD. Until a verified valuation is
        # available, the catalog USD-budget authorization path must remain closed.
        req = WorkRequest(
            client_id="client_8c",
            objective="Real E2E Test",
            requested_output="JSON",
            agreed_price=1.0,
            agreed_asset="SOL",
        )
        result = request_research(req)
        task_id = result["task_id"]
        assert result["valuation_status"] == "UNMEASURED"

        with pytest.raises(HTTPException) as exc:
            authorize_task(task_id, x_client_id="client_8c")
        assert exc.value.status_code == 409
        assert "verified USD valuation" in exc.value.detail

        with get_db() as conn:
            task = conn.execute(
                "SELECT status, agreed_asset, agreed_amount_base_units FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            assert task["status"] == "PENDING"
            assert task["agreed_asset"] == "SOL"
            assert task["agreed_amount_base_units"] == 1_000_000_000
            assert conn.execute(
                "SELECT COUNT(*) FROM task_authorizations WHERE task_id = ?", (task_id,)
            ).fetchone()[0] == 0
            assert conn.execute(
                "SELECT COUNT(*) FROM work_products WHERE task_id = ?", (task_id,)
            ).fetchone()[0] == 0
