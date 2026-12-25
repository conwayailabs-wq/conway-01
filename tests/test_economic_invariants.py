import pytest
from unittest.mock import patch, MagicMock
from agent_core.profit_remit import check_and_stage
from agents_store import update_agent, DEFAULT_AGENT_ID, get_agent
from config import config

@pytest.fixture(autouse=True)
def _setup_agent():
    update_agent(DEFAULT_AGENT_ID, {
        "usdc_balance": 0.0,
        "bucket_agent_profit": 0.0,
        "bucket_reserve": 0.0
    })
    yield
    update_agent(DEFAULT_AGENT_ID, {
        "usdc_balance": 0.0,
        "bucket_agent_profit": 0.0,
        "bucket_reserve": 0.0
    })

def _enable(monkeypatch, threshold=5.0, fraction=0.5):
    monkeypatch.setattr(config, "PROFIT_AUTO_REMIT_ENABLED", True)
    monkeypatch.setattr(config, "PROFIT_REMIT_THRESHOLD_USDC", threshold)
    monkeypatch.setattr(config, "PROFIT_REMIT_FRACTION", fraction)
    monkeypatch.setattr(config, "PROFIT_REMIT_MIN_WALLET_USDC", 1.0)
    monkeypatch.setattr(config, "CREATOR_PAYOUT_WALLET", "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM")
    # Ensure SOL-first strategy doesn't falsely block pure USDC profit scenarios
    # Unless we specifically test SOL-first
    monkeypatch.setattr(config, "SOL_FIRST_STRATEGY_ENABLED", False)

def _mock_adapter(monkeypatch, sol_bal=0.0, usdc_bal=0.0, is_real=True):
    adapter = MagicMock()
    adapter.is_real_money = is_real
    adapter.get_sol_balance.return_value = sol_bal
    adapter.get_usdc_balance.return_value = usdc_bal
    import finance
    monkeypatch.setattr(finance, "get_finance_adapter", lambda: adapter)
    import database
    monkeypatch.setattr(database, "log_audit", lambda *args, **kwargs: None)
    import finance.reconciliation_state as rec_st
    monkeypatch.setattr(rec_st, "check_profit_withdrawal", lambda amt=0.0: (True, "", {"status": "RECONCILED", "distributable_profit_usdc": usdc_bal}))
    import economy
    monkeypatch.setattr(economy, "verifiable_profit_ceiling", lambda aid=None: {"real_revenue": 100.0, "real_withdrawn": 0.0, "ceiling": 100.0})

def _mock_pnl(monkeypatch, pnl_usdc=0.0):
    monkeypatch.setattr("economic_core.economist.economist_pnl", lambda days=7: {"pnl_usdc": pnl_usdc})

def test_a_capital_inicial_no_trade(monkeypatch):
    """TESTE A: Capital inicial depositado. Nenhum trade executado."""
    _enable(monkeypatch)
    # Capital inicial = 100 USDC na carteira (funding)
    # Mas bucket_agent_profit = 0 (nenhum trade)
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 100.0, "bucket_agent_profit": 0.0})
    _mock_adapter(monkeypatch, usdc_bal=100.0)
    _mock_pnl(monkeypatch, pnl_usdc=0.0)
    
    res = check_and_stage(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert "below threshold" in res["reason"]

def test_b_funding_externo_sol_no_trade(monkeypatch):
    """TESTE B: Funding externo de SOL. Nenhum lucro realizado."""
    _enable(monkeypatch)
    monkeypatch.setattr(config, "SOL_FIRST_STRATEGY_ENABLED", True)
    # Funding de 100 SOL externamente
    update_agent(DEFAULT_AGENT_ID, {"bucket_agent_profit": 0.0})
    _mock_adapter(monkeypatch, sol_bal=100.0, usdc_bal=0.0)
    _mock_pnl(monkeypatch, pnl_usdc=0.0)
    
    res = check_and_stage(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert "below threshold" in res["reason"]

def test_c_funding_externo_usdc_no_trade(monkeypatch):
    """TESTE C: Funding externo de USDC. Nenhum lucro realizado."""
    _enable(monkeypatch)
    # Funding de 100 USDC externamente
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 100.0, "bucket_agent_profit": 0.0})
    _mock_adapter(monkeypatch, usdc_bal=100.0)
    _mock_pnl(monkeypatch, pnl_usdc=0.0)
    
    res = check_and_stage(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert "below threshold" in res["reason"]

def test_d_trade_gera_lucro(monkeypatch):
    """TESTE D: Trade gera lucro realizado."""
    _enable(monkeypatch, threshold=5.0, fraction=0.5)
    # Lucro realizado de 20 USDC, balanço real de 20 USDC
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 20.0, "bucket_agent_profit": 20.0})
    _mock_adapter(monkeypatch, usdc_bal=20.0)
    _mock_pnl(monkeypatch, pnl_usdc=20.0)
    
    res = check_and_stage(DEFAULT_AGENT_ID)
    assert res["staged"] is True
    assert res["amount"] == 10.0  # 50% de 20

def test_e_trade_gera_prejuizo(monkeypatch):
    """TESTE E: Trade gera prejuízo."""
    _enable(monkeypatch)
    # Prejuízo realizado, bucket contábil não pode ficar < 0 (fica 0), pnl negativo
    update_agent(DEFAULT_AGENT_ID, {"usdc_balance": 10.0, "bucket_agent_profit": 0.0})
    _mock_adapter(monkeypatch, usdc_bal=10.0)
    _mock_pnl(monkeypatch, pnl_usdc=-10.0)
    
    res = check_and_stage(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert "below threshold" in res["reason"]

def test_f_wallet_grande_sol_profit_zero(monkeypatch):
    """TESTE F: Wallet tem grande saldo de SOL, mas bucket_agent_profit = 0."""
    _enable(monkeypatch)
    monkeypatch.setattr(config, "SOL_FIRST_STRATEGY_ENABLED", True)
    update_agent(DEFAULT_AGENT_ID, {"bucket_agent_profit": 0.0})
    _mock_adapter(monkeypatch, sol_bal=1000.0, usdc_bal=10.0)
    _mock_pnl(monkeypatch, pnl_usdc=0.0)
    
    res = check_and_stage(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert "below threshold" in res["reason"]

def test_g_profit_maior_mas_reserva_usdc_insuficiente(monkeypatch):
    """TESTE G: bucket_agent_profit > threshold, porém reserva não é suficiente."""
    _enable(monkeypatch, threshold=5.0, fraction=0.5)
    monkeypatch.setattr(config, "PROFIT_REMIT_MIN_WALLET_USDC", 10.0)
    
    # Lucro contábil de 20 USDC. Fração 0.5 = quer sacar 10 USDC.
    # Se a carteira tem 12 USDC vivos, depois de tirar 10 sobraria 2 USDC.
    # Mas PROFIT_REMIT_MIN_WALLET_USDC é 10.0, então bloqueia!
    update_agent(DEFAULT_AGENT_ID, {"bucket_agent_profit": 20.0})
    _mock_adapter(monkeypatch, usdc_bal=12.0)
    _mock_pnl(monkeypatch, pnl_usdc=20.0)
    
    res = check_and_stage(DEFAULT_AGENT_ID)
    assert res["staged"] is False
    assert "remittance blocked" in res["reason"]
    assert "below min" in res["reason"]
