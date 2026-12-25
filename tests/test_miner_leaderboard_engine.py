"""
tests/test_miner_leaderboard_engine.py
======================================
Tests for gamified miner leaderboard, weekly reward allocations,
and MiningPoolStats directory schema compliance.
"""
import os
import tempfile
import time
import pytest

from miner_onboarding.leaderboard_service import LeaderboardRewardEngine, DEFAULT_WEEKLY_REWARD_CONWAY_SOL
from miner_onboarding.models import init_miner_db


@pytest.fixture
def temp_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    init_miner_db(path)
    yield path
    try:
        os.remove(path)
    except Exception:
        pass


def test_epoch_info_calculation(temp_db):
    engine = LeaderboardRewardEngine(db_path=temp_db)
    epoch = engine.get_current_epoch_info()
    assert "epoch_id" in epoch
    assert epoch["epoch_id"].startswith("epoch_")
    assert epoch["weekly_reward_pool_conway_sol"] == DEFAULT_WEEKLY_REWARD_CONWAY_SOL
    assert epoch["seconds_remaining"] > 0
    assert epoch["hours_remaining"] > 0


def test_live_leaderboard_default_cluster(temp_db):
    """INTEGRITY (2026-11-26): an empty DB must yield an empty leaderboard.

    Previously two "founder cluster" workers with fixed shares/USD were injected on
    every call, so the board was never empty and never real.
    """
    engine = LeaderboardRewardEngine(db_path=temp_db)
    res = engine.get_live_leaderboard()
    assert res["status"] == "ACTIVE"
    assert res["total_active_workers"] == 0
    assert res["leaderboard"] == []
    ids = {w["miner_id"] for w in res["leaderboard"]}
    assert "pc1_ryzen_founder" not in ids and "pc2_celeron_worker" not in ids


def test_snapshot_epoch_cryptographic_seal(temp_db):
    engine = LeaderboardRewardEngine(db_path=temp_db)
    snap = engine.snapshot_epoch()
    assert snap["success"] is True
    assert "epoch_id" in snap
    assert len(snap["snapshot_hash"]) == 64  # SHA-256
    assert snap["winners"] == []


def test_pool_directory_stats_schema(temp_db):
    engine = LeaderboardRewardEngine(db_path=temp_db)
    stats = engine.get_pool_directory_stats()
    pool = stats["pool"]
    assert pool["name"] == "Conway Sovereign P2Pool Mini Swarm"
    assert pool["fee"] == 0.0
    assert pool["stratum_url"] == "pool.conwayagent.net"
    assert pool["port"] == 3333
    assert pool["onboarding_port"] == 3334
    assert pool["algorithm"] == "RandomX (rx/0)"
    assert stats["incentives"]["weekly_airdrop_pool"] == "50,000 $Conway-Sol"

