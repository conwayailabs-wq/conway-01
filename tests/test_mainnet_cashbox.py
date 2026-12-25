"""Tests for read-only Mainnet Cashbox ('fazer caixa'): SOL, USDC, liquid/locked SPL, and mined XMR."""

from __future__ import annotations

import sqlite3
import time

from fastapi.testclient import TestClient

from agent_core.core import AgentCore
from finance.mainnet_cashbox import (
    SPL_TOKEN_PROGRAM,
    TOKEN_2022_PROGRAM,
    UNKNOWN,
    compute_mainnet_cashbox,
)
from main import app


def _make_mining_db(path: str) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE miner_shares_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            estimated_xmr REAL NOT NULL,
            estimated_usd REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE p2pool_variance_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actual_p2pool_reward_xmr REAL NOT NULL
        )
        """
    )
    conn.execute("INSERT INTO miner_shares_log (estimated_xmr, estimated_usd) VALUES (0.05, 8.50)")
    conn.execute("INSERT INTO p2pool_variance_log (actual_p2pool_reward_xmr) VALUES (0.048)")
    conn.commit()
    conn.close()


def test_mainnet_cashbox_sums_sol_usdc_liquid_locked_and_mined(tmp_path):
    db_path = str(tmp_path / "mining.db")
    _make_mining_db(db_path)

    usdc_mint = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    liquid_token_mint = "ConwayLiquidMint111111111111111111111111111"
    locked_token_mint = "ConwayLockedMint222222222222222222222222222"

    def fake_rpc(_url: str, method: str, params: list):
        if method == "getBalance":
            return {"value": 1_500_000_000}  # 1.5 SOL
        if method == "getTokenAccountsByOwner":
            prog = params[1]["programId"]
            if prog == SPL_TOKEN_PROGRAM:
                return {
                    "value": [
                        {
                            "pubkey": "AcctUSDC",
                            "account": {
                                "data": {
                                    "parsed": {
                                        "info": {
                                            "mint": usdc_mint,
                                            "state": "initialized",
                                            "tokenAmount": {"uiAmount": 42.5, "decimals": 6},
                                        }
                                    }
                                }
                            },
                        },
                        {
                            "pubkey": "AcctFrozen",
                            "account": {
                                "data": {
                                    "parsed": {
                                        "info": {
                                            "mint": locked_token_mint,
                                            "state": "frozen",
                                            "tokenAmount": {"uiAmount": 1000.0, "decimals": 6},
                                        }
                                    }
                                }
                            },
                        },
                    ]
                }
            if prog == TOKEN_2022_PROGRAM:
                return {
                    "value": [
                        {
                            "pubkey": "AcctLiquid",
                            "account": {
                                "data": {
                                    "parsed": {
                                        "info": {
                                            "mint": liquid_token_mint,
                                            "state": "initialized",
                                            "tokenAmount": {"uiAmount": 500.0, "decimals": 6},
                                        }
                                    }
                                }
                            },
                        }
                    ]
                }
        return {"value": []}

    res = compute_mainnet_cashbox(
        wallet_address="AgentMainnetPubkey1111111111111111111111111",
        rpc_url="https://api.mainnet-beta.solana.com",
        prices_usd={"SOL": 150.0, liquid_token_mint: 0.20, locked_token_mint: 0.20},
        db_path=db_path,
        rpc_caller=fake_rpc,
    )

    assert res["network"] == "solana-mainnet"
    assert res["onchain_status"] == "OK"
    assert res["sol"]["total"] == 1.5
    assert res["usdc"]["balance"] == 42.5
    assert len(res["spl_tokens"]["liquid"]) == 1
    assert len(res["spl_tokens"]["locked"]) == 1
    assert res["spl_tokens"]["locked"][0]["lock_reason"] == "frozen"
    assert res["mining"]["mined_xmr_estimated"] == 0.05
    assert res["mining"]["mined_usd_estimated"] == 8.5

    # Liquid = 42.5 (USDC) + 1.5*150 (225 SOL) + 500*0.20 (100 token) = 367.50
    assert res["totals"]["liquid_cash_usd"] == 367.5
    # Locked = 1000*0.20 = 200.0
    assert res["totals"]["locked_value_usd"] == 200.0
    # Mined = 8.50
    assert res["totals"]["mined_value_usd"] == 8.5
    # Total = 367.5 + 200.0 + 8.5 = 576.0
    assert res["totals"]["total_mainnet_usd"] == 576.0
    assert res["totals"]["pricing_status"] == "COMPLETE"
    assert res["work_readiness"]["ready_to_start_work"] is True


def test_mainnet_cashbox_marks_missing_prices_unknown_and_agent_core_access(tmp_path):
    db_path = str(tmp_path / "empty.db")

    def fake_rpc(_url: str, method: str, params: list):
        if method == "getBalance":
            return {"value": 500_000_000}  # 0.5 SOL, no price passed
        return {"value": []}

    core = AgentCore()
    assert core.has_wallet_access() is False
    res = core.get_mainnet_cashbox(
        wallet_address="AgentMainnetPubkey1111111111111111111111111",
        rpc_url="https://api.mainnet-beta.solana.com",
        prices_usd={},
        db_path=db_path,
        rpc_caller=fake_rpc,
    )
    assert res["sol"]["usd_value"] == UNKNOWN
    assert "SOL" in res["totals"]["missing_prices"]
    assert res["totals"]["pricing_status"] == "PARTIAL_UNKNOWN"


def test_cashbox_endpoint_returns_json(monkeypatch):
    monkeypatch.setattr(
        "finance.mainnet_cashbox.compute_mainnet_cashbox",
        lambda: {"onchain_status": "OK", "totals": {"total_mainnet_usd": 123.45}},
    )
    client = TestClient(app)
    r = client.get("/api/economy/cashbox")
    assert r.status_code == 200
    assert r.json()["totals"]["total_mainnet_usd"] == 123.45


def test_mainnet_cashbox_auto_fetches_sol_price_when_prices_usd_is_none(monkeypatch, tmp_path):
    db_path = str(tmp_path / "empty_auto.db")

    def fake_rpc(_url: str, method: str, _params: list):
        if method == "getBalance":
            return {"value": 1_000_000_000}  # 1.0 SOL
        return {"value": []}

    monkeypatch.setattr("economic_core.sol_price.get_sol_usd_price", lambda: 140.0)

    res = compute_mainnet_cashbox(
        wallet_address="AgentMainnetPubkey1111111111111111111111111",
        rpc_url="https://api.mainnet-beta.solana.com",
        prices_usd=None,
        db_path=db_path,
        rpc_caller=fake_rpc,
    )
    assert res["sol"]["usd_price"] == 140.0
    assert res["sol"]["usd_value"] == 140.0
    assert "SOL" not in res["totals"]["missing_prices"]

