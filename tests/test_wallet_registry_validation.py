"""Tests for whitespace/blank validation in wallet registry & routes_wallets."""
import pytest
from fastapi import HTTPException
from api.routes_wallets import (
    WalletRegisterRequest,
    WalletRemoveRequest,
    api_register_wallet,
    api_remove_wallet,
)
from security.wallet_registry import register_wallet, remove_wallet


def test_register_and_remove_wallet_reject_blank_whitespace():
    with pytest.raises(HTTPException) as exc1:
        api_register_wallet(
            WalletRegisterRequest(agent_id="   ", label="main", public_key="11111111111111111111111111111111"),
            _role="operator",
        )
    assert exc1.value.status_code == 400

    with pytest.raises(HTTPException) as exc2:
        api_remove_wallet(
            WalletRemoveRequest(agent_id="agent-1", label="   "),
            _role="operator",
        )
    assert exc2.value.status_code == 400

    with pytest.raises(ValueError):
        remove_wallet("   ", "main")


def test_remove_wallet_strips_whitespace():
    pk_primary = "11111111111111111111111111111111"
    pk_sec = "So11111111111111111111111111111111111111112"
    register_wallet("agent-strip-test", "primary", pk_primary, make_primary=True)
    register_wallet("agent-strip-test", "secondary", pk_sec, make_primary=False)

    res = api_remove_wallet(
        WalletRemoveRequest(agent_id="  agent-strip-test  ", label="  secondary  "),
        _role="operator",
    )
    assert res == {"status": "REMOVED", "agent_id": "agent-strip-test", "label": "secondary"}

