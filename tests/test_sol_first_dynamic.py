import pytest
from unittest.mock import patch, MagicMock
from agent_core.profit_remit import check_and_stage
from config import config
from agents_store import update_agent

@pytest.fixture(autouse=True)
def setup_env(monkeypatch):
    monkeypatch.setattr(config, "PROFIT_AUTO_REMIT_ENABLED", True)
    monkeypatch.setattr(config, "SOL_FIRST_STRATEGY_ENABLED", True)
    monkeypatch.setattr(config, "PRIMARY_ACCUMULATION_ASSET", "SOL")
    monkeypatch.setattr(config, "PROFIT_REMIT_THRESHOLD_USDC", 50.0)
    update_agent("conway-01", {"bucket_agent_profit": 100.0})

def test_dynamic_price_valid(monkeypatch):
    adapter_mock = MagicMock()
    adapter_mock.is_real_money = False
    adapter_mock.get_sol_balance.return_value = 1.0
    monkeypatch.setattr("finance.get_finance_adapter", lambda: adapter_mock)
    
    with patch("economic_core.sol_price.get_sol_usd_price_value", return_value=100.0):
        res = check_and_stage()
        # Should pass the SOL-first gate (1.0 * 100.0 >= 50.0)
        # It might fail later in check_and_stage due to CREATOR_PAYOUT_WALLET not being set, but reason won't be "accumulate_sol_first"
        assert res.get("reason") != "accumulate_sol_first"
        assert res.get("reason") != "accumulate_sol_first (price unavailable)"

def test_dynamic_price_missing_fails_closed(monkeypatch):
    adapter_mock = MagicMock()
    adapter_mock.is_real_money = False
    adapter_mock.get_sol_balance.return_value = 1.0
    monkeypatch.setattr("finance.get_finance_adapter", lambda: adapter_mock)
    
    with patch("economic_core.sol_price.get_sol_usd_price_value", side_effect=ValueError("Price unavailable")):
        res = check_and_stage()
        assert res["staged"] is False
        assert "price unavailable" in res["reason"]

def test_dynamic_price_zero_fails_closed(monkeypatch):
    # The sol_price module itself raises ValueError if price is invalid,
    # but let's say it returns 0.0 (though we modified it to not do that).
    adapter_mock = MagicMock()
    adapter_mock.is_real_money = False
    adapter_mock.get_sol_balance.return_value = 1.0
    monkeypatch.setattr("finance.get_finance_adapter", lambda: adapter_mock)
    
    with patch("economic_core.sol_price.get_sol_usd_price_value", return_value=0.0):
        res = check_and_stage()
        assert res["staged"] is False
        assert "accumulate_sol_first" in res["reason"]
