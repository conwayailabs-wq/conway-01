import pytest
import time
from unittest.mock import patch, MagicMock

from config import config
from database import get_db, init_db
from payment_service.listener import (
    process_batch, 
    get_checkpoint, 
    save_checkpoint, 
    LISTENER_CHECKPOINT_ID
)
from payment_service.reconciliation import ReconciliationStatus

@pytest.fixture(autouse=True)
def setup_listener_db():
    init_db()
    with get_db() as conn:
        conn.execute("DELETE FROM listener_checkpoints")
        conn.commit()

def test_checkpoint_persistence():
    assert get_checkpoint() is None
    save_checkpoint("sig123")
    assert get_checkpoint() == "sig123"
    save_checkpoint("sig456")
    assert get_checkpoint() == "sig456"

def test_process_batch_unconfigured_owner(monkeypatch):
    monkeypatch.setattr(config, "TREASURY_OWNER_WALLET", "")
    with patch("payment_service.listener._rpc_get_signatures_for_address") as mock_rpc:
        process_batch()
        mock_rpc.assert_not_called()

def test_process_batch_unconfigured_ata(monkeypatch):
    monkeypatch.setattr(config, "TREASURY_OWNER_WALLET", "AVBa...")
    with patch("payment_service.listener.get_treasury_identity", return_value={"treasury_usdc_ata": None}):
        with patch("payment_service.listener._rpc_get_signatures_for_address") as mock_rpc:
            process_batch()
            mock_rpc.assert_not_called()

@patch("payment_service.listener.reconcile_payment")
@patch("payment_service.listener._rpc_get_signatures_for_address")
def test_chronological_processing(mock_rpc, mock_reconcile, monkeypatch):
    monkeypatch.setattr(config, "TREASURY_OWNER_WALLET", "owner123")
    with patch("payment_service.listener.get_treasury_identity", return_value={"treasury_usdc_ata": "ata123"}):
        # RPC returns newest to oldest
        mock_rpc.return_value = [
            {"signature": "sig3"},
            {"signature": "sig2"},
            {"signature": "sig1"}
        ]
        
        mock_result = MagicMock()
        mock_result.reconciliation_status = ReconciliationStatus.RECONCILED
        mock_reconcile.return_value = mock_result
        
        process_batch()
        
        # Check that it called reconcile_payment in reverse order (oldest first)
        assert mock_reconcile.call_count == 3
        calls = mock_reconcile.call_args_list
        assert calls[0].kwargs["signature"] == "sig1"
        assert calls[1].kwargs["signature"] == "sig2"
        assert calls[2].kwargs["signature"] == "sig3"
        
        # Checkpoint is at the newest successfully processed
        assert get_checkpoint() == "sig3"

@patch("payment_service.listener.reconcile_payment")
@patch("payment_service.listener._rpc_get_signatures_for_address")
def test_rpc_failure_prevents_checkpoint(mock_rpc, mock_reconcile, monkeypatch):
    monkeypatch.setattr(config, "TREASURY_OWNER_WALLET", "owner123")
    with patch("payment_service.listener.get_treasury_identity", return_value={"treasury_usdc_ata": "ata123"}):
        mock_rpc.return_value = [
            {"signature": "sig_ok_1"},
            {"signature": "sig_fail"},
            {"signature": "sig_ok_2"}
        ]
        
        def reconcile_side_effect(invoice_id=None, signature=None):
            if signature == "sig_fail":
                raise ValueError("DB Lock or something bad")
            res = MagicMock()
            res.reconciliation_status = ReconciliationStatus.RECONCILED
            return res
            
        mock_reconcile.side_effect = reconcile_side_effect
        
        with pytest.raises(ValueError):
            process_batch()
        
        # Chronological processing means sig_ok_2 is processed first, then sig_fail
        # Wait, the list is: sig_ok_1, sig_fail, sig_ok_2 (newest to oldest).
        # It gets reversed to: sig_ok_2, sig_fail, sig_ok_1.
        # So it processes sig_ok_2 -> OK. Checkpoint = sig_ok_2.
        # Then sig_fail -> exception -> batch aborts.
        assert get_checkpoint() == "sig_ok_2"

@patch("payment_service.listener._rpc_get_signatures_for_address")
def test_rpc_timeout(mock_rpc, monkeypatch):
    monkeypatch.setattr(config, "TREASURY_OWNER_WALLET", "owner123")
    with patch("payment_service.listener.get_treasury_identity", return_value={"treasury_usdc_ata": "ata123"}):
        mock_rpc.side_effect = RuntimeError("RPC timeout")
        with pytest.raises(RuntimeError):
            process_batch()
        
        assert get_checkpoint() is None

@patch("payment_service.listener.reconcile_payment")
@patch("payment_service.listener._rpc_get_signatures_for_address")
def test_malformed_rpc_skip_and_checkpoint(mock_rpc, mock_reconcile, monkeypatch):
    monkeypatch.setattr(config, "TREASURY_OWNER_WALLET", "owner123")
    with patch("payment_service.listener.get_treasury_identity", return_value={"treasury_usdc_ata": "ata123"}):
        mock_rpc.return_value = [
            {"signature": "sig_bad", "err": "InstructionError"},
            {"signature": "sig_good"}
        ]
        
        res = MagicMock()
        res.reconciliation_status = ReconciliationStatus.RECONCILED
        mock_reconcile.return_value = res
        
        process_batch()
        
        # Reversed: sig_good, then sig_bad
        # sig_good is reconciled.
        # sig_bad has 'err', so it's skipped but checkpoint advanced.
        assert get_checkpoint() == "sig_bad"
        mock_reconcile.assert_called_once_with(invoice_id=None, signature="sig_good")
