"""Phase 2D — execution boundary: no autonomous swap is signed without the
mainnet gate AND multisig authority, and an UNKNOWN SOL price is fail-closed."""
from unittest.mock import patch

import pytest

from config import config


@pytest.fixture
def debt_converter_ready(monkeypatch):
    """Drive _run() up to the execution boundary: USDC below floor, SOL above
    the gas reserve, cooldown clear, a (fake) signer present."""
    import agent_core.debt_service_converter as dsc

    monkeypatch.setattr(dsc, "_enabled", lambda: True)
    monkeypatch.setattr(dsc, "_cooldown_ok", lambda: True)
    monkeypatch.setattr(dsc, "_get_usdc_balance", lambda: 0.0)
    monkeypatch.setattr(dsc, "_get_sol_balance", lambda: 1.0)
    monkeypatch.setattr(dsc, "_get_debt_due_usdc", lambda: 1.0)
    monkeypatch.setattr("economic_core.sol_price.get_sol_spend_price", lambda *a, **k: 150.0)
    return dsc


def test_debt_converter_missing_mainnet_gate(debt_converter_ready):
    with patch("security.mainnet_gate.assert_mainnet_ready",
               side_effect=RuntimeError("MAINNET GATE BLOCKED")), \
         patch("finance.jupiter_swap.execute_jupiter_swap_sol_to_usdc") as swap:
        res = debt_converter_ready.run_debt_service_converter_safe(signer=object())
    assert res["converted"] is False
    assert "execution boundary blocked" in res["reason"]
    swap.assert_not_called()


def test_debt_converter_missing_multisig(debt_converter_ready):
    with patch("security.mainnet_gate.assert_mainnet_ready"), \
         patch("security.multisig.require_multisig",
               side_effect=PermissionError("Multisig not satisfied")), \
         patch("finance.jupiter_swap.execute_jupiter_swap_sol_to_usdc") as swap:
        res = debt_converter_ready.run_debt_service_converter_safe(signer=object())
    assert res["converted"] is False
    assert "execution boundary blocked" in res["reason"]
    swap.assert_not_called()


def test_debt_converter_unknown_price_fail_closed(debt_converter_ready, monkeypatch):
    def _no_price(*_a, **_k):
        raise RuntimeError("oracle down")
    monkeypatch.setattr("economic_core.sol_price.get_sol_spend_price", _no_price)
    with patch("finance.jupiter_swap.execute_jupiter_swap_sol_to_usdc") as swap:
        res = debt_converter_ready.run_debt_service_converter_safe(signer=object())
    assert res["converted"] is False
    assert "price unknown" in res["reason"]
    swap.assert_not_called()


def _arb_ready(monkeypatch):
    from finance.solana_adapter import SolanaAdapter

    monkeypatch.setattr(config, "SIMULATION_MODE", False)
    monkeypatch.setattr(config, "ALLOW_ONCHAIN_BROADCAST", True)
    monkeypatch.setattr(config, "ARBITRAGE_MAX_SOL_PER_TRADE", 0.01)
    monkeypatch.setattr(config, "ARBITRAGE_MAX_TRADES_PER_DAY", -1)
    monkeypatch.setattr("finance.solana_adapter.assert_network_allowed",
                        lambda *a, **k: None)
    opportunity = {
        "hops": [{"input_mint": "A", "output_mint": "B"},
                 {"input_mint": "B", "output_mint": "A"}],
        "start_amount_atomic": 1_000_000,  # 0.001 SOL
        "gas_atomic": 5_000,
    }
    return SolanaAdapter(), opportunity


def test_arbitrage_first_hop_unauthorized(monkeypatch):
    adapter, opp = _arb_ready(monkeypatch)
    quotes, swaps = [], []
    with patch("security.mainnet_gate.assert_mainnet_ready"), \
         patch("security.multisig.require_multisig",
               side_effect=PermissionError("Multisig not satisfied")), \
         patch("economic_core.sol_price.get_sol_spend_price", return_value=150.0):
        res = adapter.execute_arbitrage_route(
            opp,
            quote_fn=lambda *a: quotes.append(a),
            swap_executor=lambda q: swaps.append(q),
            balance_probe=lambda: 1.0,
        )
    assert res["status"] == "refused"
    assert "Execution boundary blocked" in res["message"]
    # Refused before any quote or signature.
    assert quotes == [] and swaps == []


def test_arbitrage_unknown_price_fail_closed(monkeypatch):
    adapter, opp = _arb_ready(monkeypatch)
    swaps = []
    with patch("security.mainnet_gate.assert_mainnet_ready"), \
         patch("security.multisig.require_multisig"), \
         patch("economic_core.sol_price.get_sol_spend_price",
               side_effect=RuntimeError("oracle down")):
        res = adapter.execute_arbitrage_route(
            opp,
            quote_fn=lambda *a: None,
            swap_executor=lambda q: swaps.append(q),
            balance_probe=lambda: 1.0,
        )
    assert res["status"] == "refused"
    assert "Execution boundary blocked" in res["message"]
    assert swaps == []
