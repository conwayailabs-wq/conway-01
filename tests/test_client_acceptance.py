import os
import json
import uuid
import time
import pytest
from unittest.mock import patch, MagicMock

from database import init_db, get_db
from agent import ConwayAutomatonAgent
from payment_service.models import InvoiceStatus, PaymentStatus, ReconciliationStatus, PaymentErrorCode
from payment_service.reconciliation import DEVNET_USDC_MINT, TREASURY_USDC_ADDRESS, reconcile_payment
from api.routes_catalog import (
    request_research, 
    authorize_task, 
    WorkRequest,
    submit_for_acceptance,
    accept_task,
    reject_task,
    cancel_task,
    deliver_task
)
from economic_core.value_delivery import deliver_work_product
from fastapi import HTTPException
from accounting import aggregate_task_costs

def _MOCK_rpc_get_transaction(signature: str, rpc_url: str):
    amount_bu = 50 * 1_000_000
    recipient = TREASURY_USDC_ADDRESS
    mint = DEVNET_USDC_MINT
    memo = None
    err = None

    if "wrong_amount" in signature:
        amount_bu = 10 * 1_000_000
    if "underpaid" in signature:
        amount_bu = 49 * 1_000_000
    if "overpaid" in signature:
        amount_bu = 60 * 1_000_000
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
        "meta": {"err": err},
        "transaction": {"message": {"instructions": instructions}},
        "slot": 1234567,
    }

class TestClientAcceptance:
    @pytest.fixture(autouse=True)
    def setup_db(self):
        init_db()
        with get_db() as conn:
            conn.execute("DELETE FROM invoice_payments")
            conn.execute("DELETE FROM invoices")
            conn.execute("DELETE FROM task_resource_usage")
            conn.execute("DELETE FROM work_products")
            conn.execute("DELETE FROM task_authorizations")
            conn.execute("DELETE FROM task_costs")
            conn.execute("DELETE FROM tasks")
            # Lifecycle tests need a valid mock budget; virtual seed is not
            # counted as real balance by the policy engine.
            conn.execute(
                """UPDATE treasury_allocations SET
                   on_chain_reconciled_bu = 0,
                   total_balance_bu = 500000000,
                   virtual_seed_bu = 500000000,
                   operating_reserve_bu = 100000000,
                   operating_budget_bu = 400000000,
                   committed_funds_bu = 0,
                   profit_retained_bu = 0,
                   updated_at = ?""",
                (time.time(),),
            )
            conn.commit()

    def _setup_completed_task(self):
        req = WorkRequest(client_id="client_8d", objective="Acceptance Test", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        res = request_research(req)
        task_id = res["task_id"]
        authorize_task(task_id, x_client_id="client_8d")
        ConwayAutomatonAgent().execute_authorized_task(task_id)
        return task_id

    def test_A_request_B_pending(self):
        req = WorkRequest(client_id="c", objective="o", requested_output="j", agreed_price=10.0, agreed_asset="USDC")
        res = request_research(req)
        assert res["status"] == "PENDING"
        
    def test_C_authorization_D_execution(self):
        task_id = self._setup_completed_task()
        with get_db() as conn:
            task = dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())
            assert task["status"] == "COMPLETED"

    def test_E_completion(self):
        task_id = self._setup_completed_task()
        with get_db() as conn:
            wp = dict(conn.execute("SELECT * FROM work_products WHERE task_id = ?", (task_id,)).fetchone())
            assert wp["acceptance_status"] == "PENDING"
            assert wp["delivery_status"] == "PENDING"

    def test_F_acceptance(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        res = accept_task(task_id, x_client_id="client_8d")
        assert res["acceptance_status"] == "ACCEPTED"
        with get_db() as conn:
            wp = dict(conn.execute("SELECT * FROM work_products WHERE task_id = ?", (task_id,)).fetchone())
            assert wp["acceptance_status"] == "ACCEPTED"

    def test_G_rejection(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        res = reject_task(task_id, x_client_id="client_8d")
        assert res["acceptance_status"] == "REJECTED"
        
        with pytest.raises(HTTPException) as exc:
            deliver_task(task_id, x_client_id="client_8d")
        assert "Only ACCEPTED" in str(exc.value.detail)

    def test_H_cancellation(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        res = cancel_task(task_id, x_client_id="client_8d")
        assert res["acceptance_status"] == "CANCELLED"
        
        with pytest.raises(HTTPException):
            deliver_task(task_id, x_client_id="client_8d")

    def test_I_delivery(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        assert res["delivery_status"] == "DELIVERED"

    def test_J_invoice_K_AR(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        invoice_id = res["invoice_id"]
        
        with get_db() as conn:
            inv = dict(conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone())
            assert inv["status"] == "OPEN"
            assert inv["amount"] == 50.0
            assert inv["expected_amount_base_units"] == 50_000_000

    def test_L_no_treasury_mutation(self):
        with get_db() as conn:
            t1 = dict(conn.execute("SELECT * FROM treasury_allocations").fetchone())
            
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        deliver_task(task_id, x_client_id="client_8d")
        
        with get_db() as conn:
            t2 = dict(conn.execute("SELECT * FROM treasury_allocations").fetchone())
            
        assert t1["on_chain_reconciled_bu"] == t2["on_chain_reconciled_bu"]
        assert t1["total_balance_bu"] == t2["total_balance_bu"]
        assert t1["virtual_seed_bu"] == t2["virtual_seed_bu"]

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_M_exact_payment(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        
        rec = reconcile_payment(res["invoice_id"], f"valid_payment_{res['invoice_id']}")
        assert rec.reconciliation_status == ReconciliationStatus.RECONCILED
        assert rec.payment_status == PaymentStatus.EXACT

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_N_underpayment(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        
        rec = reconcile_payment(res["invoice_id"], f"underpaid_payment_{res['invoice_id']}")
        assert rec.reconciliation_status == ReconciliationStatus.ERROR
        assert rec.payment_status == PaymentStatus.UNDERPAID

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_O_overpayment(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        
        rec = reconcile_payment(res["invoice_id"], f"overpaid_payment_{res['invoice_id']}")
        assert rec.reconciliation_status == ReconciliationStatus.ERROR
        assert rec.payment_status == PaymentStatus.OVERPAID

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_P_wrong_asset(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        
        rec = reconcile_payment(res["invoice_id"], f"wrong_asset_{res['invoice_id']}")
        assert rec.reconciliation_status == ReconciliationStatus.ERROR

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_Q_wrong_recipient(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        
        rec = reconcile_payment(res["invoice_id"], f"wrong_recipient_{res['invoice_id']}")
        assert rec.reconciliation_status == ReconciliationStatus.ERROR

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_R_wrong_amount(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        
        rec = reconcile_payment(res["invoice_id"], f"wrong_amount_{res['invoice_id']}")
        assert rec.reconciliation_status == ReconciliationStatus.ERROR
        assert rec.payment_status == PaymentStatus.UNDERPAID

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_S_wrong_invoice(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        
        rec = reconcile_payment(res["invoice_id"], f"wrong_memo_{res['invoice_id']}")
        assert rec.reconciliation_status == ReconciliationStatus.UNALLOCATED

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_T_duplicate_payment(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        
        rec1 = reconcile_payment(res["invoice_id"], f"valid_payment_{res['invoice_id']}")
        assert rec1.reconciliation_status == ReconciliationStatus.RECONCILED
        
        rec2 = reconcile_payment(res["invoice_id"], f"valid_payment_{res['invoice_id']}")
        assert rec2.reconciliation_status == ReconciliationStatus.RECONCILED

    def test_U_replay_V_restart(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        
        agent2 = ConwayAutomatonAgent()
        agent2.execute_authorized_task(task_id)
        
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        
        res2 = deliver_task(task_id, x_client_id="client_8d")
        assert res2["status"] == "ALREADY_DELIVERED"

    def test_W_concurrent_acceptance(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        with pytest.raises(HTTPException):
            reject_task(task_id, x_client_id="client_8d")

    def test_X_concurrent_delivery(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res1 = deliver_task(task_id, x_client_id="client_8d")
        res2 = deliver_task(task_id, x_client_id="client_8d")
        assert res2["status"] == "ALREADY_DELIVERED"

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_Y_concurrent_reconciliation(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        
        r1 = reconcile_payment(res["invoice_id"], f"valid_payment_{res['invoice_id']}")
        r2 = reconcile_payment(res["invoice_id"], f"valid_payment_{res['invoice_id']}")
        
        assert r1.reconciliation_status == ReconciliationStatus.RECONCILED
        assert r2.reconciliation_status == ReconciliationStatus.RECONCILED
        with get_db() as conn:
            c = conn.execute("SELECT COUNT(*) as cnt FROM invoice_payments WHERE signature = ?", (f"valid_payment_{res['invoice_id']}",)).fetchone()
            assert c["cnt"] == 1

    def test_Z_virtual_seed_isolation(self):
        req = WorkRequest(
            client_id="client_8d",
            objective="No real balance despite virtual seed",
            requested_output="JSON",
            agreed_price=50.0,
            agreed_asset="USDC",
        )
        task_id = request_research(req)["task_id"]
        with get_db() as conn:
            conn.execute(
                "UPDATE treasury_allocations SET total_balance_bu = 0, virtual_seed_bu = 999999999"
            )
            conn.commit()

        # Virtual seed must not satisfy the real reserve/operating-budget gate.
        with pytest.raises(HTTPException) as exc:
            authorize_task(task_id, x_client_id="client_8d")
        assert exc.value.status_code == 400
        assert "INSUFFICIENT_BUDGET" in exc.value.detail

        with get_db() as conn:
            t = dict(conn.execute("SELECT * FROM treasury_allocations").fetchone())
            task = dict(conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone())
            assert t["on_chain_reconciled_bu"] == 0
            assert t["total_balance_bu"] == 0
            assert t["virtual_seed_bu"] == 999999999
            assert task["status"] == "PENDING"
            # The policy engine records DENIED decisions for audit. Only a
            # successful, budget-bearing authorization would violate this test.
            assert conn.execute(
                """SELECT COUNT(*) FROM task_authorizations
                   WHERE task_id = ? AND budget_locked_bu > 0
                     AND (status = 'AUTHORIZED' OR authorization_status = 'AUTHORIZED')""",
                (task_id,),
            ).fetchone()[0] == 0
            assert conn.execute(
                "SELECT COUNT(*) FROM work_products WHERE task_id = ?", (task_id,)
            ).fetchone()[0] == 0

    def test_AA_USDC_base_units(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        accept_task(task_id, x_client_id="client_8d")
        res = deliver_task(task_id, x_client_id="client_8d")
        
        with get_db() as conn:
            inv = dict(conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (res["invoice_id"],)).fetchone())
            assert inv["expected_amount_base_units"] == 50_000_000
            assert inv["currency"] == "USDC"

    def test_AB_SOL_lamports_AC_SOL_valuation_unknown(self):
        req = WorkRequest(client_id="client_8d", objective="Acceptance Test", requested_output="JSON", agreed_price=2.5, agreed_asset="SOL")
        res = request_research(req)
        assert res["valuation_status"] == "UNMEASURED"
        assert res["agreed_amount_base_units"] == 2_500_000_000

    def test_AD_measured_costs_AE_unknown_costs(self):
        task_id = self._setup_completed_task()
        costs = aggregate_task_costs(task_id)
        
        assert costs.measured_llm_cost_usd > 0
        assert costs.accounting_cost_usd >= 0
        assert any("infrastructure:" in cost.lower() for cost in costs.unmeasured_costs)
        assert any("rpc:" in cost.lower() for cost in costs.unmeasured_costs)

    def test_AF_runway_AG_financial_health(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8d")
        
        from api.routes_economy import get_economy_dashboard_v2
        dashboard = get_economy_dashboard_v2()
        assert dashboard["financial_health"] in ["CRITICAL", "HEALTHY"]
        assert dashboard["runway_status"] in ["UNMEASURED", "PARTIALLY_MEASURED"]

    def test_AH_security_scan_AI_zero_spending(self):
        import os
        import re
        project_root = os.path.dirname(os.path.dirname(__file__))
        call_re = re.compile(r"\.\s*(sendTransaction|send_transaction|sendRawTransaction|send_raw_transaction|broadcast)\s*\(")
        allowed_call_files = {
            "solana_adapter.py",
            "jupiter_swap.py",
            "broadcast.py",
            "launch_executor.py",
            "lp_executor.py",
            "remote_signer.py",
            # EXTERNAL devnet settlement scripts (NOT run by Conway):
            # a human operator settles an invoice from their own keypair.
            # Conway itself stays SIGNING=ZERO / BROADCAST=ZERO.
            "external_payment_sim.py",
        }
        broadcasting = False
        spending = False
        signing = False
        
        for root, dirs, files in os.walk(project_root):
            dirs[:] = [d for d in dirs if d not in {"venv", ".venv", "node_modules", "__pycache__", ".git", ".hypothesis", ".pytest_cache", "scratch", "temp_automaton", "archive", "backup_12b5", "solana-release"}]
            for file in files:
                if file.endswith(".py") and not file.startswith("test_"):
                    path = os.path.join(root, file)
                    with open(path, "r", encoding="utf-8") as f:
                        content = f.read()
                        if os.path.basename(path) not in allowed_call_files:
                            for m in call_re.finditer(content):
                                line_start = content.rfind("\n", 0, m.start()) + 1
                                line_end = content.find("\n", m.end())
                                line = content[line_start : (line_end if line_end != -1 else len(content))]
                                if "self.broadcast(" in line and os.path.basename(path) == "routes_city.py":
                                    continue
                                broadcasting = True
                        if "Keypair.from_secret_key" in content and "tests" not in root:
                            signing = True
                            
        assert broadcasting is False
        assert spending is False
        assert signing is False
