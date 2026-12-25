import pytest
from unittest.mock import patch, MagicMock

from config import config

from economic_core import trade_execution, trading_engine


def test_trade_execution_jupiter_no_route_handler_nameerror(monkeypatch, tmp_path):
    """Simula JupiterNoRouteError em caminho BUY para verificar NameError no handler."""
    # Prepare a fake proposal
    proposal = {"id": "trd_test", "mint": "FakeMint11111111111111111111111111111111", "amount_usdc": 0.01, "action": "BUY_MEMECOIN", "price_usd": 1.0}

    # Ensure config cap allows
    monkeypatch.setattr(config, "TRADING_MAX_PROPOSE_USDC", 10.0)

    # Patch execute_jupiter_swap_generic to raise JupiterNoRouteError
    import finance.jupiter_swap as js

    class FakeNoRoute(Exception):
        pass

    # Ensure the function exists and will raise
    monkeypatch.setattr(js, 'execute_jupiter_swap_generic', lambda *a, **k: (_ for _ in ()).throw(js.JupiterNoRouteError('no route')))

    # Patch _is_valid_mint to accept the fake mint
    monkeypatch.setattr(trading_engine, '_is_valid_mint', lambda m: True)

    # Call execute_trade_swap and expect it to handle NoRoute but avoid NameError
    from finance import get_finance_adapter
    class DummySigner:
        def get_public_key(self):
            return 'DummyPubKey'

    class DummyAdapter:
        is_real_money = True
        key_manager = DummySigner()

    monkeypatch.setattr('finance.get_finance_adapter', lambda: DummyAdapter())

    # Now execute and ensure it returns gracefully (no NameError inside handler)
    out = trade_execution.execute_trade_swap(proposal, DummySigner())
    assert isinstance(out, dict), f"Expected a dict result, got: {out!r}"


def test_propose_trade_gate0f_logger_name(monkeypatch):
    """Força a entrada no Gate 0f que usa `_logger` (antes de correção isso pode NameError)."""
    # Enable trading engine
    monkeypatch.setattr(config, 'TRADING_ENGINE_ENABLED', True)
    monkeypatch.setattr(trading_engine, '_is_valid_mint', lambda m: True)

    # Patch position monitor to simulate existing position with balance > 0
    def fake_get_cost_basis(mint, agent_id):
        return {"avg_price": 1.0}

    def fake_get_token_balance(mint):
        return 1.0

    monkeypatch.setattr('economic_core.position_monitor.get_cost_basis', fake_get_cost_basis)
    monkeypatch.setattr('economic_core.position_monitor.get_token_balance', fake_get_token_balance)

    # Patch other gates to allow progress until Gate 0f
    monkeypatch.setattr(config, 'TRADING_SPECULATIVE_BUYS_ENABLED', False)
    monkeypatch.setattr(config, 'TRADING_ALLOWED_VERDICTS', 'SAFE')

    # Patch score_token to return valid score
    monkeypatch.setattr(trading_engine, 'score_token', lambda m: {"score_ok": True, "verdict": "SAFE", "risk_score": 1, "price_usd": 1.0})

    # Call propose_trade and ensure no NameError is raised
    try:
        res = trading_engine.propose_trade('FakeMint', 0.01)
    except Exception as e:
        pytest.fail(f'propose_trade raised unexpectedly: {e}')

    # If it reached the open position check, it should have returned proposed=False
    assert res.get('proposed') in (False, True)
