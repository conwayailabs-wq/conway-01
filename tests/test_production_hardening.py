import os
import tempfile
import time
import json
import uuid
import pytest
from unittest.mock import patch

from database import init_db, get_db, log_workflow_event, get_workflow_audit_logs
from agent import ConwayAutomatonAgent
from payment_service.models import InvoiceStatus, PaymentStatus, ReconciliationStatus, PaymentErrorCode
from payment_service.reconciliation import DEVNET_USDC_MINT, TREASURY_USDC_ADDRESS, USDC_FACTOR, reconcile_payment
from economic_core.runway import generate_financial_snapshot
from api.routes_economy import get_economy_dashboard_v2
from api.routes_catalog import (
    request_research,
    authorize_task,
    execute_task,
    submit_for_acceptance,
    accept_task,
    reject_task,
    cancel_task,
    expire_task,
    deliver_task,
    get_task_details,
    get_task_audit_log,
    WorkRequest,
)
from economic_core.value_delivery import deliver_work_product
from fastapi import HTTPException

# This module uses its own dedicated DB (set in the autouse fixture at test
# execution time — NOT at module import, so earlier test modules' DB-path
# assertions are not affected).
PROD_HARDENING_TEST_DB = os.path.join(tempfile.mkdtemp(), "conway_agent_production_hardening_test.db")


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


class TestProductionHardening:
    @pytest.fixture(autouse=True)
    def setup_db(self):
        # Isolate this module on its own DB (set at fixture/test-execution time,
        # so it does not affect other test modules' CONWAY_DB_PATH assertions).
        os.environ["CONWAY_DB_PATH"] = PROD_HARDENING_TEST_DB
        init_db()
        with get_db() as conn:
            conn.execute("DELETE FROM workflow_audit_log")
            conn.execute("DELETE FROM invoice_payments")
            conn.execute("DELETE FROM invoices")
            conn.execute("DELETE FROM task_resource_usage")
            conn.execute("DELETE FROM work_products")
            conn.execute("DELETE FROM task_authorizations")
            conn.execute("DELETE FROM task_costs")
            conn.execute("DELETE FROM tasks")
            # Fully reset treasury so each test starts from a canonical state:
            # 500 USDC virtual seed, 100 USDC reserve, 400 USDC operating budget.
            conn.execute(
                """
                UPDATE treasury_allocations SET
                    on_chain_reconciled_bu = 0,
                    total_balance_bu = 500000000,
                    virtual_seed_bu = 500000000,
                    operating_reserve_bu = 100000000,
                    operating_budget_bu = 400000000,
                    committed_funds_bu = 0,
                    profit_retained_bu = 0,
                    updated_at = ?
                """,
                (time.time(),),
            )
            conn.commit()

    def _setup_completed_task(self, client_id="client_8e", agreed_price=50.0, agreed_asset="USDC"):
        req = WorkRequest(client_id=client_id, objective="Hardening Test", requested_output="JSON", agreed_price=agreed_price, agreed_asset=agreed_asset)
        res = request_research(req)
        task_id = res["task_id"]
        authorize_task(task_id, x_client_id=client_id)
        ConwayAutomatonAgent().execute_authorized_task(task_id)
        return task_id

    # --- A & B: Liquidity Diagnosis & Negative Liquidity Preservation ---
    def test_A_current_liquidity_diagnosis(self):
        dashboard = get_economy_dashboard_v2()
        assert dashboard["available_real_liquidity_usdc"] == -100.0
        assert dashboard["virtual_seed_usdc"] == 500.0
        assert dashboard["financial_health"] == "CRITICAL"

    def test_B_negative_liquidity_preservation(self):
        snap = generate_financial_snapshot()
        for liq in snap.liquidity:
            if liq.asset == "USDC_BASE_UNITS":
                assert liq.available_amount == -100_000_000.0
                assert liq.reserved_amount == 100_000_000.0
                assert liq.total_amount == 0.0

    # --- C: Virtual Seed Isolation ---
    def test_C_virtual_seed_isolation(self):
        with get_db() as conn:
            conn.execute("UPDATE treasury_allocations SET virtual_seed_bu = 999999999")
            conn.commit()
        dashboard = get_economy_dashboard_v2()
        assert dashboard["available_real_liquidity_usdc"] == -100.0
        assert dashboard["virtual_seed_usdc"] == 999.999999

    # --- D & E: Unknown Costs & Runway State ---
    def test_D_unknown_costs_preservation(self):
        task_id = self._setup_completed_task()
        from accounting import aggregate_task_costs
        costs = aggregate_task_costs(task_id)
        assert len(costs.unmeasured_costs) > 0
        assert any("infrastructure:" in c.lower() for c in costs.unmeasured_costs)

    def test_E_runway_unknown_state(self):
        dashboard = get_economy_dashboard_v2()
        assert dashboard["runway_status"] in ["MEASURED", "PARTIALLY_MEASURED", "UNMEASURED"]
        assert dashboard["financial_health"] == "CRITICAL"

    # --- F, G, H: AR, Revenue, Treasury, Profit Separation ---
    def test_F_AR_separation(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        accept_task(task_id, x_client_id="client_8e")
        res = deliver_task(task_id, x_client_id="client_8e")
        dashboard = get_economy_dashboard_v2()
        assert dashboard["accounts_receivable_usdc"] == 50.0
        assert dashboard["realized_revenue_usdc"] == 0.0
        # The $45 authorization reservation is deducted from the real pool
        # along with the $100 protected reserve (0 - 100 - 45 = -145).
        assert dashboard["available_real_liquidity_usdc"] == -145.0

    def test_G_revenue_profit_separation(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        accept_task(task_id, x_client_id="client_8e")
        deliver_task(task_id, x_client_id="client_8e")
        dashboard = get_economy_dashboard_v2()
        assert dashboard["realized_revenue_usdc"] == 0.0
        assert dashboard["measured_profit_usdc"] < 0

    def test_H_treasury_profit_separation(self):
        dashboard = get_economy_dashboard_v2()
        assert dashboard["measured_profit_usdc"] != dashboard["available_real_liquidity_usdc"]

    # --- I, J, K, L, M: Acceptance Expiration ---
    def test_I_acceptance_expiration_mechanism(self):
        task_id = self._setup_completed_task()
        # Submit with negative expiry so it is already expired
        submit_for_acceptance(task_id, expiry_seconds=-10.0, x_client_id="client_8e")
        with pytest.raises(HTTPException) as exc:
            accept_task(task_id, x_client_id="client_8e")
        assert exc.value.status_code == 400
        assert "EXPIRED" in str(exc.value.detail)

    def test_J_expired_cannot_accept(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        expire_task(task_id, x_client_id="client_8e")
        with pytest.raises(HTTPException) as exc:
            accept_task(task_id, x_client_id="client_8e")
        assert exc.value.status_code == 400
        assert "EXPIRED" in str(exc.value.detail)

    def test_K_expired_cannot_deliver(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        expire_task(task_id, x_client_id="client_8e")
        with pytest.raises(HTTPException) as exc:
            deliver_task(task_id, x_client_id="client_8e")
        assert exc.value.status_code == 400

    def test_L_expired_cannot_invoice(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        expire_task(task_id, x_client_id="client_8e")
        with get_db() as conn:
            inv = conn.execute("SELECT * FROM invoices WHERE task_id = ?", (task_id,)).fetchone()
            assert inv is None

    def test_M_expiration_survives_restart(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        expire_task(task_id, x_client_id="client_8e")
        # Verify persistence in SQLite
        with get_db() as conn:
            wp = conn.execute("SELECT acceptance_status FROM work_products WHERE task_id = ?", (task_id,)).fetchone()
            assert wp["acceptance_status"] == "EXPIRED"

    # --- N, O, P, Q, R: Multi-Client Isolation ---
    def test_N_client_A_isolation(self):
        task_a = self._setup_completed_task(client_id="client_A")
        details = get_task_details(task_a, x_client_id="client_A")
        assert details["task"]["id"] == task_a

    def test_O_client_B_isolation(self):
        task_b = self._setup_completed_task(client_id="client_B")
        details = get_task_details(task_b, x_client_id="client_B")
        assert details["task"]["id"] == task_b

    def test_P_cross_client_authorization_blocked(self):
        req = WorkRequest(client_id="client_A", objective="Isolation Auth", requested_output="JSON", agreed_price=50.0, agreed_asset="USDC")
        task_id = request_research(req)["task_id"]
        with pytest.raises(HTTPException) as exc:
            authorize_task(task_id, x_client_id="client_B")
        assert exc.value.status_code == 403

    def test_Q_cross_client_acceptance_blocked(self):
        task_a = self._setup_completed_task(client_id="client_A")
        submit_for_acceptance(task_a, x_client_id="client_A")
        with pytest.raises(HTTPException) as exc:
            accept_task(task_a, x_client_id="client_B")
        assert exc.value.status_code == 403

    def test_R_cross_client_delivery_blocked(self):
        task_a = self._setup_completed_task(client_id="client_A")
        submit_for_acceptance(task_a, x_client_id="client_A")
        accept_task(task_a, x_client_id="client_A")
        with pytest.raises(HTTPException) as exc:
            deliver_task(task_a, x_client_id="client_B")
        assert exc.value.status_code == 403

    # --- S & T: Audit Log Creation & Immutability ---
    def test_S_audit_log_creation(self):
        task_id = self._setup_completed_task(client_id="client_audit")
        submit_for_acceptance(task_id, x_client_id="client_audit")
        accept_task(task_id, x_client_id="client_audit")
        deliver_task(task_id, x_client_id="client_audit")
        logs = get_workflow_audit_logs(task_id)
        event_types = [l["event_type"] for l in logs]
        assert "REQUESTED" in event_types
        assert "AUTHORIZED" in event_types
        assert "EXECUTION_STARTED" in event_types
        assert "EXECUTION_COMPLETED" in event_types
        assert "SUBMITTED_FOR_ACCEPTANCE" in event_types
        assert "ACCEPTED" in event_types
        assert "DELIVERED" in event_types
        assert "INVOICE_CREATED" in event_types

    def test_T_audit_log_immutability(self):
        task_id = self._setup_completed_task(client_id="client_audit")
        logs_before = get_workflow_audit_logs(task_id)
        count_before = len(logs_before)
        submit_for_acceptance(task_id, x_client_id="client_audit")
        logs_after = get_workflow_audit_logs(task_id)
        assert len(logs_after) == count_before + 1
        # Previous entries unchanged
        for i in range(count_before):
            assert logs_before[i]["id"] == logs_after[i]["id"]

    # --- U, V, W, X: Idempotency & Duplicate Protection ---
    def test_U_duplicate_acceptance(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        res1 = accept_task(task_id, x_client_id="client_8e")
        res2 = accept_task(task_id, x_client_id="client_8e")
        assert res1["acceptance_status"] == "ACCEPTED"
        assert res2["acceptance_status"] == "ACCEPTED"
        assert res2.get("already_accepted") is True

    def test_V_duplicate_delivery(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        accept_task(task_id, x_client_id="client_8e")
        res1 = deliver_task(task_id, x_client_id="client_8e")
        res2 = deliver_task(task_id, x_client_id="client_8e")
        assert res1["delivery_status"] == "DELIVERED"
        assert res2["status"] == "ALREADY_DELIVERED"

    def test_W_duplicate_invoice(self):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        accept_task(task_id, x_client_id="client_8e")
        deliver_task(task_id, x_client_id="client_8e")
        deliver_task(task_id, x_client_id="client_8e")
        with get_db() as conn:
            invoices = conn.execute("SELECT * FROM invoices WHERE task_id = ?", (task_id,)).fetchall()
            assert len(invoices) == 1

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_X_duplicate_payment(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        accept_task(task_id, x_client_id="client_8e")
        res = deliver_task(task_id, x_client_id="client_8e")
        inv_id = res["invoice_id"]
        rec1 = reconcile_payment(inv_id, f"valid_payment_{inv_id}")
        rec2 = reconcile_payment(inv_id, f"valid_payment_{inv_id}")
        assert rec1.reconciliation_status == ReconciliationStatus.RECONCILED
        assert rec2.reconciliation_status == ReconciliationStatus.RECONCILED
        with get_db() as conn:
            payments = conn.execute("SELECT * FROM invoice_payments WHERE signature = ?", (f"valid_payment_{inv_id}",)).fetchall()
            assert len(payments) == 1

    # --- Y, Z, AA, AB: Payment Validation Invariants ---
    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_Y_wrong_payment(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        accept_task(task_id, x_client_id="client_8e")
        res = deliver_task(task_id, x_client_id="client_8e")
        rec = reconcile_payment(res["invoice_id"], f"wrong_memo_{res['invoice_id']}")
        assert rec.reconciliation_status == ReconciliationStatus.UNALLOCATED

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_Z_wrong_asset(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        accept_task(task_id, x_client_id="client_8e")
        res = deliver_task(task_id, x_client_id="client_8e")
        rec = reconcile_payment(res["invoice_id"], f"wrong_asset_{res['invoice_id']}")
        assert rec.reconciliation_status == ReconciliationStatus.ERROR

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_AA_wrong_recipient(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        accept_task(task_id, x_client_id="client_8e")
        res = deliver_task(task_id, x_client_id="client_8e")
        rec = reconcile_payment(res["invoice_id"], f"wrong_recipient_{res['invoice_id']}")
        assert rec.reconciliation_status == ReconciliationStatus.ERROR

    @patch("payment_service.reconciliation._rpc_get_transaction", side_effect=_MOCK_rpc_get_transaction)
    def test_AB_wrong_amount(self, mock_rpc):
        task_id = self._setup_completed_task()
        submit_for_acceptance(task_id, x_client_id="client_8e")
        accept_task(task_id, x_client_id="client_8e")
        res = deliver_task(task_id, x_client_id="client_8e")
        rec = reconcile_payment(res["invoice_id"], f"underpaid_{res['invoice_id']}")
        assert rec.payment_status == PaymentStatus.UNDERPAID
        assert rec.reconciliation_status == ReconciliationStatus.ERROR

    # --- AC, AD, AE: Multi-Asset & Security ---
    def test_AC_SOL_lamports(self):
        req = WorkRequest(client_id="client_sol", objective="SOL Lamports Test", requested_output="JSON", agreed_price=1.5, agreed_asset="SOL")
        res = request_research(req)
        assert res["agreed_amount_base_units"] == 1_500_000_000
        assert res["agreed_asset"] == "SOL"

    def test_AD_USDC_micro_units(self):
        req = WorkRequest(client_id="client_usdc", objective="USDC BU Test", requested_output="JSON", agreed_price=25.0, agreed_asset="USDC")
        res = request_research(req)
        assert res["agreed_amount_base_units"] == 25_000_000
        assert res["agreed_asset"] == "USDC"

    def test_AE_SOL_valuation_UNMEASURED(self):
        req = WorkRequest(client_id="client_sol", objective="SOL Valuation Test", requested_output="JSON", agreed_price=2.0, agreed_asset="SOL")
        res = request_research(req)
        assert res["valuation_status"] == "UNMEASURED"
        with get_db() as conn:
            task = conn.execute("SELECT client_fee_usd FROM tasks WHERE id = ?", (res["task_id"],)).fetchone()
            assert task["client_fee_usd"] == 0.0

    def test_AF_security_scan(self):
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
        signing = False
        spending = False

        for root, dirs, files in os.walk(project_root):
            dirs[:] = [d for d in dirs if d not in {"venv", ".venv", "node_modules", "__pycache__", ".git", ".hypothesis", ".pytest_cache", "scratch", "temp_automaton", "archive", "backup_12b5", "solana-release"}]
            for file in files:
                if file.endswith(".py") and not file.startswith("test_"):
                    path = os.path.join(root, file)
                    with open(path, "r", encoding="utf-8") as f:
                        content = f.read()
                        for m in call_re.finditer(content):
                            if os.path.basename(path) in allowed_call_files:
                                continue
                            if m.group(1) == "broadcast" and content[max(0, m.start() - 4):m.start()] == "self":
                                continue
                            broadcasting = True
                        if "Keypair.from_secret_key" in content and "tests" not in root:
                            signing = True
                        if "send_and_confirm_transaction" in content:
                            spending = True

        assert broadcasting is False
        assert signing is False
        assert spending is False

    def test_catalog_authorization_locks_budget_once(self):
        req = WorkRequest(
            client_id="client_budget",
            objective="Atomic budget authorization",
            requested_output="JSON",
            agreed_price=25.0,
            agreed_asset="USDC",
        )
        task_id = request_research(req)["task_id"]
        with get_db() as conn:
            before = conn.execute(
                "SELECT committed_funds_bu FROM treasury_allocations LIMIT 1"
            ).fetchone()["committed_funds_bu"]

        first = authorize_task(task_id, x_client_id="client_budget")
        assert first["status"] == "AUTHORIZED"
        with get_db() as conn:
            after_first = conn.execute(
                "SELECT committed_funds_bu FROM treasury_allocations LIMIT 1"
            ).fetchone()["committed_funds_bu"]
            auths = conn.execute(
                """SELECT * FROM task_authorizations
                   WHERE task_id = ? AND budget_locked_bu > 0
                     AND (status = 'AUTHORIZED' OR authorization_status = 'AUTHORIZED')""",
                (task_id,),
            ).fetchall()
            task = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()

        assert after_first > before
        assert len(auths) == 1
        assert task["status"] == "AUTHORIZED"

        second = authorize_task(task_id, x_client_id="client_budget")
        assert second["status"] == "ALREADY_AUTHORIZED"
        with get_db() as conn:
            after_second = conn.execute(
                "SELECT committed_funds_bu FROM treasury_allocations LIMIT 1"
            ).fetchone()["committed_funds_bu"]
        assert after_second == after_first

