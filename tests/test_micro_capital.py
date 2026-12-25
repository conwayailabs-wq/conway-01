import pytest
from unittest.mock import patch, MagicMock
from economy import record_realized_revenue_from_reconciled_payment
from economic_core.trade_execution import execute_trade_swap
from config import config

def test_invalid_signature_rejected():
    with pytest.raises(ValueError, match="non-empty string"):
        record_realized_revenue_from_reconciled_payment("inv_1", "", is_simulated=0)

def test_valid_base58_signature_format():
    # sig_manual_1 is not base58 / length 64
    with pytest.raises(ValueError, match="Invalid Solana base58 signature format|Real signature must decode to 64 bytes"):
        record_realized_revenue_from_reconciled_payment("inv_1", "sig_manual_1", is_simulated=0)

    with pytest.raises(ValueError, match="Invalid Solana base58 signature format"):
        record_realized_revenue_from_reconciled_payment("inv_1", "lixo!@#$", is_simulated=0)

def test_simulated_revenue_not_counted_in_validation():
    # If is_simulated=1, it should NOT throw ValueError on bad sigs
    # Note: it will return False because there's no DB cursor provided in this simple call,
    # but it shouldn't raise the ValueError.
    try:
        record_realized_revenue_from_reconciled_payment("inv_1", "sig_manual_1", is_simulated=1)
    except ValueError:
        pytest.fail("ValueError raised when is_simulated=1")

@patch("finance.get_finance_adapter")
def test_trade_rejected_when_usdc_insufficient(mock_get_adapter, monkeypatch):
    monkeypatch.setattr(config, "MICRO_CAPITAL_MODE", True)
    monkeypatch.setattr(config, "MIN_OPERATING_RESERVE_USDC", 0.05)
    monkeypatch.setattr(config, "GAS_RESERVE_SOL", 0.005)
    
    mock_adapter = MagicMock()
    mock_adapter.is_real_money = True
    # Available = 0.08 - 0.05 = 0.03
    mock_adapter.get_usdc_balance.return_value = 0.08
    mock_adapter.get_sol_balance.return_value = 0.10
    mock_get_adapter.return_value = mock_adapter
    
    proposal = {"id": "prop_1", "action": "BUY_MEMECOIN", "amount_usdc": 0.05, "mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"}
    
    res = execute_trade_swap(proposal, MagicMock())
    assert res["ok"] is False
    assert "micro-capital hard reject (insufficient USDC)" in res["reason"]

@patch("finance.get_finance_adapter")
def test_trade_rejected_when_sol_gas_insufficient(mock_get_adapter, monkeypatch):
    monkeypatch.setattr(config, "MICRO_CAPITAL_MODE", True)
    monkeypatch.setattr(config, "MIN_OPERATING_RESERVE_USDC", 0.05)
    monkeypatch.setattr(config, "GAS_RESERVE_SOL", 0.01)
    
    mock_adapter = MagicMock()
    mock_adapter.is_real_money = True
    # Available USDC = 10 - 0.05 = 9.95 (ok for 0.05 trade)
    mock_adapter.get_usdc_balance.return_value = 10.0
    # SOL = 0.005 < 0.01 gas reserve
    mock_adapter.get_sol_balance.return_value = 0.005
    mock_get_adapter.return_value = mock_adapter
    
    proposal = {"id": "prop_2", "action": "BUY_MEMECOIN", "amount_usdc": 0.05, "mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"}
    
    res = execute_trade_swap(proposal, MagicMock())
    assert res["ok"] is False
    assert "micro-capital hard reject (insufficient SOL gas reserve)" in res["reason"]

@patch("finance.get_finance_adapter")
def test_sell_not_rejected_by_usdc_reserve(mock_get_adapter, monkeypatch):
    monkeypatch.setattr(config, "MICRO_CAPITAL_MODE", True)
    monkeypatch.setattr(config, "MIN_OPERATING_RESERVE_USDC", 0.05)
    monkeypatch.setattr(config, "GAS_RESERVE_SOL", 0.005)
    
    mock_adapter = MagicMock()
    mock_adapter.is_real_money = True
    # Available USDC = 0 (we have 0, reserve is 0.05)
    mock_adapter.get_usdc_balance.return_value = 0.0
    mock_adapter.get_sol_balance.return_value = 0.10
    mock_get_adapter.return_value = mock_adapter
    
    proposal = {"id": "prop_3", "action": "SELL_TOKEN", "amount_usdc": 0.05, "mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"}
    
    # We expect it to pass micro-capital and hit the next thing (like gate blocked or cap check)
    res = execute_trade_swap(proposal, MagicMock())
    # Should not fail on micro-capital USDC logic since it's a SELL
    assert "insufficient USDC" not in res.get("reason", "")
