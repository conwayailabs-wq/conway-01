"""Tests for agent_core/onchain_telemetry.py.

Validates that the autonomous agent correctly tracks token supply,
calculates on-chain burns, falls back gracefully, and maintains persistent KV state.
"""

from unittest.mock import patch
import pytest

from agent_core.onchain_telemetry import (
    fetch_token_supply_from_rpc,
    get_live_treasury_metrics,
    INITIAL_SUPPLY,
    TOKEN_MINT,
)


def test_fetch_token_supply_from_rpc_success():
    mock_response = {
        "jsonrpc": "2.0",
        "result": {
            "value": {
                "uiAmount": 964484822.45,
                "amount": "964484822450000",
                "decimals": 6,
            }
        },
        "id": 1,
    }

    with patch("urllib.request.urlopen") as mock_urlopen:
        mock_urlopen.return_value.__enter__.return_value.read.return_value = (
            str(mock_response).replace("'", '"').encode("utf-8")
        )
        supply = fetch_token_supply_from_rpc("https://mock-rpc.solana.com")
        assert supply == 964484822.45


def test_fetch_token_supply_from_rpc_failure_returns_none():
    with patch("urllib.request.urlopen", side_effect=Exception("Network timeout")):
        supply = fetch_token_supply_from_rpc("https://mock-rpc.solana.com")
        assert supply is None


def test_get_live_treasury_metrics_fallback():
    # Force RPC failure to test autonomous fallback
    with patch("agent_core.onchain_telemetry.fetch_token_supply_from_rpc", return_value=None):
        metrics = get_live_treasury_metrics(fallback_burn=35515177, fallback_buyback=513827)
        assert metrics["conway_sol_burned"] >= 35515177
        assert metrics["token_ca"] == TOKEN_MINT
        assert metrics["initial_supply"] == int(INITIAL_SUPPLY)
        assert metrics["self_updating"] is True
        assert metrics["current_supply"] <= INITIAL_SUPPLY

