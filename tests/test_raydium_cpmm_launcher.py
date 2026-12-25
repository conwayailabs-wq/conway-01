"""Tests for Raydium CPMM launcher, flywheel allocator, and fail-closed guards."""
import json
from types import SimpleNamespace

import pytest

import agent_core.raydium_launcher as rl


def test_plan_mining_flywheel_allocation_split_and_batch_gate():
    small = rl.plan_mining_flywheel_allocation(1.62)
    assert small["eligible_for_execution"] is False
    assert small["burn_conway_sol_usd"] == 0.486

    batch = rl.plan_mining_flywheel_allocation(100.0)
    assert batch["eligible_for_execution"] is True
    assert batch["burn_conway_sol_usd"] == 30.0
    assert batch["pool_a_usdc_sol"] == {"total_usd": 35.0, "usdc_usd": 17.5, "sol_usd": 17.5}
    assert batch["pool_b_usdc_conway_sol"] == {
        "total_usd": 35.0,
        "usdc_usd": 17.5,
        "conway_sol_usd": 17.5,
    }


def test_plan_mining_flywheel_rejects_invalid_percentages():
    with pytest.raises(rl.RaydiumLauncherError, match="sum to 1.0"):
        rl.plan_mining_flywheel_allocation(50.0, burn_pct=0.5, pool_a_pct=0.5, pool_b_pct=0.1)
    with pytest.raises(rl.RaydiumLauncherError, match="finite and >= 0"):
        rl.plan_mining_flywheel_allocation(-1.0)


def test_validate_cpmm_params_enforces_program_and_slippage_caps():
    rl.validate_cpmm_params(
        program_id=rl.RAYDIUM_CPMM_MAINNET_PROGRAM,
        cluster="mainnet",
        slippage_bps=50,
        token_a_amount=1000,
        token_b_amount=2000,
    )

    with pytest.raises(rl.RaydiumLauncherError, match="Untrusted Raydium CPMM program_id"):
        rl.validate_cpmm_params(
            program_id="11111111111111111111111111111111",
            cluster="mainnet",
            slippage_bps=50,
            token_a_amount=1000,
            token_b_amount=2000,
        )

    with pytest.raises(rl.RaydiumLauncherError, match="violates strict Raydium cap"):
        rl.validate_cpmm_params(
            program_id=rl.RAYDIUM_CPMM_DEVNET_PROGRAM,
            cluster="devnet",
            slippage_bps=51,
            token_a_amount=1000,
            token_b_amount=2000,
        )

    with pytest.raises(rl.RaydiumLauncherError, match="finite and > 0"):
        rl.validate_cpmm_params(
            program_id=rl.RAYDIUM_CPMM_DEVNET_PROGRAM,
            cluster="devnet",
            slippage_bps=50,
            token_a_amount=0,
            token_b_amount=2000,
        )


def test_build_cpmm_deposit_unsigned_tx_parses_sidecar_and_fails_closed(monkeypatch):
    def _fake_ok(*_args, **_kwargs):
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({
                "status": "unsigned",
                "cluster": "devnet",
                "program_id": rl.RAYDIUM_CPMM_DEVNET_PROGRAM,
                "pool": "Pool111111111111111111111111111111111111111",
                "slippage_bps": 50,
                "transaction_base64": "AQIDBA==",
            }),
            stderr="",
        )

    monkeypatch.setattr(rl.subprocess, "run", _fake_ok)
    res = rl.build_cpmm_deposit_unsigned_tx(
        pool_address="Pool111111111111111111111111111111111111111",
        owner_pubkey="Owner11111111111111111111111111111111111111",
        token_a_amount_atomic=1_000_000,
        token_b_amount_atomic=500_000,
        cluster="devnet",
    )
    assert res["status"] == "unsigned"
    assert res["transaction_base64"] == "AQIDBA=="

    def _fake_fail(*_args, **_kwargs):
        return SimpleNamespace(returncode=78, stdout="", stderr="SDK missing")

    monkeypatch.setattr(rl.subprocess, "run", _fake_fail)
    with pytest.raises(rl.RaydiumLauncherError, match="sidecar failed"):
        rl.build_cpmm_deposit_unsigned_tx(
            pool_address="Pool111111111111111111111111111111111111111",
            owner_pubkey="Owner11111111111111111111111111111111111111",
            token_a_amount_atomic=1_000_000,
            token_b_amount_atomic=500_000,
            cluster="devnet",
        )


def test_execute_raydium_pool_launch_gates(monkeypatch):
    monkeypatch.setattr(rl, "check_sol_balance", lambda _agent_id: 0.01)
    low = rl.execute_raydium_pool_launch("Mint111", 10.0, 0.1, "conway-01")
    assert low["success"] is False and low["reason"] == "insufficient_sol"

    monkeypatch.setattr(rl, "check_sol_balance", lambda _agent_id: 1.0)
    monkeypatch.setattr(rl.config, "ALLOW_ONCHAIN_BROADCAST", False)
    disabled = rl.execute_raydium_pool_launch("Mint111", 10.0, 0.1, "conway-01")
    assert disabled["success"] is False and disabled["reason"] == "broadcast_disabled"

    monkeypatch.setattr(rl.config, "ALLOW_ONCHAIN_BROADCAST", True)
    monkeypatch.setattr(rl, "log_audit", lambda *a, **kw: None)
    with pytest.raises(rl.RaydiumLauncherError, match="pool_address and owner_pubkey"):
        rl.execute_raydium_pool_launch("Mint111", 10.0, 0.1, "conway-01")

