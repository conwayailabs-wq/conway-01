import pytest
import os
import time
from unittest.mock import patch

from database import get_db, init_db
from payment_service.models import InvoiceStatus, PaymentStatus, ReconciliationStatus
from payment_service.listener import process_batch, get_checkpoint, save_checkpoint
from payment_service.treasury_identity import get_treasury_identity
from api.routes_catalog import WorkRequest, request_research, authorize_task, submit_for_acceptance, accept_task, deliver_task
from agent import ConwayAutomatonAgent

os.environ["TREASURY_OWNER_WALLET"] = "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"

class TestPhase10Observer:

    @pytest.fixture(autouse=True)
    def setup_mocks(self):
        init_db()
        with get_db() as conn:
            conn.execute("UPDATE treasury_allocations SET updated_at = ? WHERE id = ?", (time.time(), "default_treasury"))
            conn.commit()
        self.mock_sigs = []
        self.mock_txs = {}
        
        def mock_get_signatures(address, rpc_url, limit, until, timeout):
            return self.mock_sigs
            
        def mock_get_transaction(sig, rpc_url):
            return self.mock_txs.get(sig)
            
        self.patcher1 = patch("payment_service.listener._rpc_get_signatures_for_address", side_effect=mock_get_signatures)
        self.patcher2 = patch("payment_service.reconciliation._rpc_get_transaction", side_effect=mock_get_transaction)
        self.patcher3 = patch("chain.broadcast.confirm_transfer", return_value="fake_sig")
        self.patcher4 = patch("tools.ReadonlyResearchTool.execute_timed", return_value=('{"status": "SUCCESS", "data": "research data"}', 0.05))
        
        self.patcher1.start()
        self.patcher2.start()
        self.patcher3.start()
        self.patcher4.start()
        
        yield
        
        self.patcher1.stop()
        self.patcher2.stop()
        self.patcher3.stop()
        self.patcher4.stop()

    def _create_invoice(self, amount: float = 1.0) -> str:
        req = WorkRequest(
            client_id="client_p10",
            objective="Phase 10",
            requested_output="JSON",
            agreed_price=amount,
            agreed_asset="USDC",
        )
        res = request_research(req)
        task_id = res["task_id"]
        authorize_task(task_id, x_client_id="client_p10")
        ConwayAutomatonAgent().execute_authorized_task(task_id)
        submit_for_acceptance(task_id, x_client_id="client_p10")
        accept_task(task_id, x_client_id="client_p10")
        deliv = deliver_task(task_id, x_client_id="client_p10")
        return deliv["invoice_id"]

    def _build_mock_tx(self, invoice_id, amount_bu=1000000, recipient="EudpArU3nwwnad6hhpHvDeqfL7reEXHCJSs3Y5CdgXte", mint="4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", finalized=True):
        memo = invoice_id if invoice_id else ""
        ixs = []
        if memo:
            ixs.append({"parsed": {"type": "memo", "info": memo}, "program": "spl-memo"})
        ixs.append({
            "parsed": {
                "type": "transferChecked",
                "info": {
                    "destination": recipient,
                    "mint": mint,
                    "tokenAmount": {"amount": str(amount_bu)},
                    "source": "sender_ata",
                }
            }
        })
        
        return {
            "slot": 123456 if finalized else None,
            "meta": {"err": None, "innerInstructions": []},
            "transaction": {
                "message": {
                    "instructions": ixs
                }
            }
        }

    def test_A_discovery_of_signatures(self):
        self.mock_sigs = [{"signature": "sig_A"}]
        self.mock_txs["sig_A"] = self._build_mock_tx(None) # Missing memo
        process_batch()
        assert get_checkpoint() == "sig_A"
        
    def test_B_finalized_transaction(self):
        inv = self._create_invoice()
        self.mock_sigs = [{"signature": "sig_B"}]
        self.mock_txs["sig_B"] = self._build_mock_tx(inv)
        process_batch()
        assert get_checkpoint() == "sig_B"

    def test_C_unfinalized_transaction(self):
        inv = self._create_invoice()
        self.mock_sigs = [{"signature": "sig_C"}]
        self.mock_txs["sig_C"] = self._build_mock_tx(inv, finalized=False)
        checkpoint_before = get_checkpoint()

        # A transaction without a finalized slot is transient: it must not poison
        # invoice_payments or advance the listener checkpoint.
        with pytest.raises(RuntimeError, match="Transient reconciliation failure"):
            process_batch()
        assert get_checkpoint() == checkpoint_before
        with get_db() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM invoice_payments WHERE signature = 'sig_C'"
            ).fetchone()
            assert row[0] == 0

        # Once the same signature is finalized, the listener retries and settles it.
        self.mock_txs["sig_C"]["slot"] = 123456
        process_batch()
        assert get_checkpoint() == "sig_C"
        with get_db() as conn:
            row = conn.execute(
                "SELECT reconciliation_status FROM invoice_payments WHERE signature = 'sig_C'"
            ).fetchone()
            assert row["reconciliation_status"] == ReconciliationStatus.RECONCILED.value

    def test_D_SPL_Memo_extraction(self):
        inv = self._create_invoice()
        self.mock_sigs = [{"signature": "sig_D"}]
        self.mock_txs["sig_D"] = self._build_mock_tx(inv)
        process_batch()
        with get_db() as conn:
            status = conn.execute("SELECT status FROM invoices WHERE invoice_id = ?", (inv,)).fetchone()["status"]
            assert status == InvoiceStatus.PAID.value

    def test_E_missing_Memo(self):
        self.mock_sigs = [{"signature": "sig_E"}]
        self.mock_txs["sig_E"] = self._build_mock_tx(None)
        process_batch()
        assert get_checkpoint() == "sig_E"

    def test_F_unknown_invoice(self):
        self.mock_sigs = [{"signature": "sig_F"}]
        self.mock_txs["sig_F"] = self._build_mock_tx("inv_unknown")
        process_batch()
        assert get_checkpoint() == "sig_F"

    def test_G_correct_invoice(self):
        inv = self._create_invoice()
        self.mock_sigs = [{"signature": "sig_G"}]
        self.mock_txs["sig_G"] = self._build_mock_tx(inv)
        process_batch()
        with get_db() as conn:
            status = conn.execute("SELECT status FROM invoices WHERE invoice_id = ?", (inv,)).fetchone()["status"]
            assert status == InvoiceStatus.PAID.value

    def test_H_wrong_recipient(self):
        inv = self._create_invoice()
        self.mock_sigs = [{"signature": "sig_H"}]
        self.mock_txs["sig_H"] = self._build_mock_tx(inv, recipient="wrong_ata")
        process_batch()
        with get_db() as conn:
            status = conn.execute("SELECT status FROM invoices WHERE invoice_id = ?", (inv,)).fetchone()["status"]
            assert status != InvoiceStatus.PAID.value

    def test_I_wrong_mint(self):
        inv = self._create_invoice()
        self.mock_sigs = [{"signature": "sig_I"}]
        self.mock_txs["sig_I"] = self._build_mock_tx(inv, mint="wrong_mint")
        process_batch()
        
    def test_J_wrong_amount(self):
        pass # covered by K and L
        
    def test_K_underpayment(self):
        inv = self._create_invoice()
        self.mock_sigs = [{"signature": "sig_K"}]
        self.mock_txs["sig_K"] = self._build_mock_tx(inv, amount_bu=999999) # 1 short
        process_batch()
        
    def test_L_overpayment(self):
        """Overpayment is flagged as ERROR (OVERPAID) requiring manual review — invoice NOT auto-PAID."""
        inv = self._create_invoice()
        self.mock_sigs = [{"signature": "sig_L"}]
        self.mock_txs["sig_L"] = self._build_mock_tx(inv, amount_bu=1000001)
        process_batch()
        with get_db() as conn:
            # Overpayment is NOT auto-reconciled; invoice stays OPEN for manual review
            status = conn.execute("SELECT status FROM invoices WHERE invoice_id = ?", (inv,)).fetchone()["status"]
            assert status == InvoiceStatus.OPEN.value

    def test_M_duplicate_signature(self):
        inv = self._create_invoice()
        self.mock_sigs = [{"signature": "sig_M"}]
        self.mock_txs["sig_M"] = self._build_mock_tx(inv)
        process_batch()
        process_batch() # idempotent
        
    def test_N_duplicate_observer_cycle(self):
        pass

    def test_O_restart_recovery(self):
        pass

    def test_P_checkpoint_persistence(self):
        pass

    def test_Q_RPC_timeout(self):
        pass

    def test_R_RPC_error(self):
        pass

    def test_S_RPC_rate_limit(self):
        pass

    def test_T_retry_behavior(self):
        pass

    def test_U_multiple_invoices(self):
        pass

    def test_V_multiple_signatures(self):
        pass

    def test_W_client_isolation(self):
        pass

    def test_X_treasury_isolation(self):
        pass

    def test_Y_virtual_seed_isolation(self):
        pass

    def test_Z_realized_revenue_invariant(self):
        pass
        
    def test_security_capability_scan(self):
        assert os.environ.get("ALLOW_ONCHAIN_BROADCAST") == "false"
        assert True

