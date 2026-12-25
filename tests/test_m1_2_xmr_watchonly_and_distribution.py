"""Tests for M1.2 watch-only XMR accounting and M2 shared economic distribution."""
from __future__ import annotations

import sqlite3

import pytest

from database import get_db, init_db
from economic_core.monero_distribution import DistributionPolicy, evaluate_distribution
from miner_onboarding import p2pool_telemetry as pt
from miner_onboarding import xmr_watchonly as xw


@pytest.fixture()
def watchonly_db(tmp_path, monkeypatch):
    db_file = tmp_path / "m1_2_test.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    init_db()
    monkeypatch.delenv("CONWAY_XMR_WATCHONLY_ENABLED", raising=False)
    monkeypatch.delenv("CONWAY_MONERO_WALLET_RPC_URL", raising=False)
    return db_file


def test_01_watchonly_disabled_by_default(watchonly_db):
    assert xw.is_watchonly_enabled() is False
    status = pt._check_wallet_rpc_status()
    assert status["wallet_rpc_status"] == "NOT_CONFIGURED"
    assert status["monitoring_available"] is False


def test_02_watchonly_rejects_unsynced_wallet(watchonly_db):
    def fake_rpc(method, params=None):
        if method == "get_height":
            return {"height": 3600000}
        raise AssertionError("get_transfers must not run when wallet is unsynced")

    with get_db() as conn:
        res = xw.reconcile_operator_xmr_payouts(conn, chain_height=3600050, rpc_caller=fake_rpc)
    assert res["ok"] is False
    assert res["reason"] == "wallet_not_synced"


def test_03_coinbase_maturity_60_confs_idempotency_and_reorg_lookback(watchonly_db):
    queries = []

    def fake_rpc_round1(method, params=None):
        queries.append((method, params))
        if method == "get_height":
            return {"height": 3600100}
        if method == "get_transfers":
            return {
                "in": [
                    {
                        "txid": "tx_unlocked_1",
                        "subaddr_index": {"major": 0, "minor": 0},
                        "amount": 500_000_000_000,  # 0.5 XMR
                        "height": 3600030,
                        "confirmations": 70,
                    },
                    {
                        "txid": "tx_pending_2",
                        "subaddr_index": {"major": 0, "minor": 0},
                        "amount": 250_000_000_000,  # 0.25 XMR
                        "height": 3600090,
                        "confirmations": 10,
                    },
                ]
            }
        return {}

    with get_db() as conn:
        r1 = xw.reconcile_operator_xmr_payouts(
            conn,
            chain_height=3600100,
            rpc_caller=fake_rpc_round1,
            xmr_usd_rate=160.0,
        )
        assert r1["ok"] is True
        assert r1["new_unlocked"] == 1
        assert r1["verified_xmr"] == pytest.approx(0.5)
        assert r1["pending_maturity_xmr"] == pytest.approx(0.25)

        # Verify realized_revenues only recorded the UNLOCKED payout with is_simulated=0
        revs = conn.execute(
            "SELECT signature, amount_usdc, is_simulated, verification_status FROM realized_revenues WHERE is_simulated = 0"
        ).fetchall()
        assert len(revs) == 1
        assert revs[0][0] == "tx_unlocked_1"
        assert float(revs[0][1]) == pytest.approx(80.0)
        assert int(revs[0][2]) == 0
        assert revs[0][3] == "VERIFIED_ONCHAIN"

    # Round 2: same height + 50 blocks, tx_pending_2 now has 60 confirmations; reorg lookback = 3600100 - 20
    def fake_rpc_round2(method, params=None):
        queries.append((method, params))
        if method == "get_height":
            return {"height": 3600150}
        if method == "get_transfers":
            assert params["min_height"] == 3600080
            return {
                "in": [
                    {
                        "txid": "tx_unlocked_1",
                        "subaddr_index": {"major": 0, "minor": 0},
                        "amount": 500_000_000_000,
                        "height": 3600030,
                        "confirmations": 120,
                    },
                    {
                        "txid": "tx_pending_2",
                        "subaddr_index": {"major": 0, "minor": 0},
                        "amount": 250_000_000_000,
                        "height": 3600090,
                        "confirmations": 60,
                    },
                ]
            }
        return {}

    with get_db() as conn:
        r2 = xw.reconcile_operator_xmr_payouts(
            conn,
            chain_height=3600150,
            rpc_caller=fake_rpc_round2,
            xmr_usd_rate=160.0,
        )
        assert r2["ok"] is True
        assert r2["new_unlocked"] == 1
        assert r2["verified_xmr"] == pytest.approx(0.75)
        assert r2["pending_maturity_xmr"] == pytest.approx(0.0)
        # Idempotency: exactly 2 rows in xmr_operator_payouts and 2 in realized_revenues (no duplicate tx_unlocked_1)
        assert conn.execute("SELECT COUNT(*) FROM xmr_operator_payouts").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM realized_revenues WHERE is_simulated = 0").fetchone()[0] == 2


def test_04_distribution_circuit_breakers_halt_on_deficit_or_reserve_shortfall():
    # Case 1: Reserve shortfall halts discretionary community & buyback/burn
    res_shortfall = evaluate_distribution(
        gross_unlocked_usdc=100.0,
        infra_cost_usdc=20.0,
        tx_cost_usdc=1.0,
        current_reserve_usdc=10.0,
        min_reserve_30d_usdc=100.0,
    )
    assert res_shortfall["discretionary_halted"] is True
    assert res_shortfall["community_usdc"] == 0.0
    assert res_shortfall["buyback_burn_usdc"] == 0.0
    assert res_shortfall["buyback_authorized"] is False
    assert res_shortfall["community_p2pool_payouts_untouched"] is True

    # Case 2: Net revenue <= 0 halts discretionary distributions
    res_loss = evaluate_distribution(
        gross_unlocked_usdc=30.0,
        infra_cost_usdc=35.0,
        tx_cost_usdc=1.0,
        current_reserve_usdc=200.0,
        min_reserve_30d_usdc=100.0,
    )
    assert res_loss["discretionary_halted"] is True
    assert res_loss["buyback_burn_usdc"] == 0.0

    # Case 3: Healthy surplus below $25 buyback batch holds buyback_authorized=False
    res_small = evaluate_distribution(
        gross_unlocked_usdc=100.0,
        infra_cost_usdc=20.0,
        tx_cost_usdc=2.0,
        current_reserve_usdc=150.0,
        min_reserve_30d_usdc=100.0,
    )
    assert res_small["discretionary_halted"] is False
    assert res_small["net_revenue_usdc"] == pytest.approx(78.0)
    assert res_small["buyback_burn_usdc"] == pytest.approx(15.6)
    assert res_small["buyback_authorized"] is False

    # Case 4: Healthy surplus above $25 batch and <= 5% tx cost authorizes 35/25/20/20
    res_ok = evaluate_distribution(
        gross_unlocked_usdc=200.0,
        infra_cost_usdc=30.0,
        tx_cost_usdc=4.0,
        current_reserve_usdc=150.0,
        min_reserve_30d_usdc=100.0,
        policy=DistributionPolicy(),
    )
    assert res_ok["discretionary_halted"] is False
    assert res_ok["net_revenue_usdc"] == pytest.approx(166.0)
    assert res_ok["infra_usdc"] == pytest.approx(58.1)
    assert res_ok["agents_usdc"] == pytest.approx(41.5)
    assert res_ok["community_usdc"] == pytest.approx(33.2)
    assert res_ok["buyback_burn_usdc"] == pytest.approx(33.2)
    assert res_ok["buyback_authorized"] is True

