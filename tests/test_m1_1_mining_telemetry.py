"""M1.1 Unified Monero Contribution Telemetry (MiningStateSnapshot) tests.

Verifies stale data handling, unavailable RPC, disconnected workers,
missing VPS telemetry, inconsistent source reconciliation across endpoints,
separation of community vs operator payouts, and estimated vs verified hashrate.
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest

from api import routes_city, routes_facts, routes_mining_proof
from database import get_db, init_db
from miner_onboarding import p2pool_telemetry as pt


@pytest.fixture()
def isolated_telemetry(tmp_path, monkeypatch):
    db_file = tmp_path / "m1_1_test.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    init_db()
    monkeypatch.delenv("CONWAY_VPS_P2POOL_HOST", raising=False)
    monkeypatch.delenv("P2POOL_DATA_API_DIR", raising=False)
    monkeypatch.delenv("CONWAY_MONERO_WALLET_RPC_URL", raising=False)
    monkeypatch.setattr(pt, "_VPS_CACHE", {"host": "", "data": None, "raw": "", "ts": 0.0, "last_success_ts": 0.0})
    monkeypatch.setattr(pt, "_SNAPSHOT_CACHE", {"data": None, "ts": 0.0})
    return db_file


def test_01_stale_vps_telemetry_reports_degraded_never_online(isolated_telemetry, monkeypatch):
    now = 1_800_000_000.0
    monkeypatch.setenv("CONWAY_VPS_P2POOL_HOST", "root@138.124.86.95")
    monkeypatch.setattr(
        pt,
        "_probe_local_monerod",
        lambda *a, **k: {"status": "OFFLINE", "synced": False, "height": None, "target_height": None, "sync_pct": None, "source": "unavailable"},
    )
    monkeypatch.setattr(
        pt,
        "_read_vps_stratum",
        lambda host, use_cache=True: {"hashrate_hps": 120.0, "workers_connected": 2, "shares_accepted": 10, "shares_rejected": 0},
    )
    monkeypatch.setattr(pt, "read_vps_worker_contributions", lambda *a, **k: [{"worker_tag": "conway_agent_01", "hashrate_hps": 80.0}])
    # Last success was 300s ago (> max_stale_sec=120s)
    pt._VPS_CACHE["last_success_ts"] = now - 300.0

    snap = pt.build_mining_state_snapshot(use_cache=True, max_stale_sec=120.0, now_ts=now, db_registered_miners=0)
    assert snap["vps_p2pool"]["status"] == "DEGRADED"
    assert snap["vps_p2pool"]["stale"] is True
    assert snap["vps_p2pool"]["age_sec"] == 300.0
    assert snap["overall_status"] == "DEGRADED"
    assert snap["hashrate_verified"] is False
    assert snap["pc1_miner"]["hashrate_classification"] == "ESTIMATED"


def test_02_unavailable_monerod_rpc_and_missing_vps_report_offline_and_not_configured(isolated_telemetry, monkeypatch):
    monkeypatch.setattr(
        pt,
        "_probe_local_monerod",
        lambda *a, **k: {"status": "OFFLINE", "synced": False, "height": None, "target_height": None, "sync_pct": None, "source": "unavailable"},
    )
    monkeypatch.setattr(pt, "_read_local_xmrig_log_stats", lambda *a, **k: None)

    snap = pt.build_mining_state_snapshot(use_cache=False, db_registered_miners=2)
    assert snap["local_monerod"]["status"] == "OFFLINE"
    assert snap["local_monerod"]["synced"] is False
    assert snap["local_monerod"]["height"] is None
    assert snap["vps_p2pool"]["status"] == "NOT_CONFIGURED"
    assert snap["overall_status"] == "OFFLINE"
    assert snap["hashrate_hps"] == 0.0
    assert snap["hashrate_verified"] is False
    assert snap["operator_wallet"]["wallet_rpc_status"] == "NOT_CONFIGURED"
    assert snap["operator_wallet"]["monitoring_available"] is False


def test_03_missing_vps_telemetry_when_configured_reports_offline_never_online(isolated_telemetry, monkeypatch):
    monkeypatch.setenv("CONWAY_VPS_P2POOL_HOST", "root@138.124.86.95")
    monkeypatch.setattr(
        pt,
        "_probe_local_monerod",
        lambda *a, **k: {"status": "OFFLINE", "synced": False, "height": None, "target_height": None, "sync_pct": None, "source": "unavailable"},
    )
    monkeypatch.setattr(pt, "_read_vps_stratum", lambda *a, **k: None)
    monkeypatch.setattr(pt, "read_vps_worker_contributions", lambda *a, **k: [])
    monkeypatch.setattr(pt, "_read_local_xmrig_log_stats", lambda *a, **k: None)

    snap = pt.build_mining_state_snapshot(use_cache=False, db_registered_miners=2)
    assert snap["vps_p2pool"]["host_configured"] is True
    assert snap["vps_p2pool"]["status"] == "OFFLINE"
    assert snap["overall_status"] == "OFFLINE"


def test_04_disconnected_workers_separated_from_db_registered_miners(isolated_telemetry, monkeypatch):
    now = time.time()
    monkeypatch.setenv("CONWAY_VPS_P2POOL_HOST", "root@138.124.86.95")
    monkeypatch.setattr(
        pt,
        "_probe_local_monerod",
        lambda *a, **k: {"status": "ONLINE", "synced": True, "height": 3600000, "target_height": 3600000, "sync_pct": 100.0, "source": "monerod_rpc"},
    )
    monkeypatch.setattr(
        pt,
        "_read_vps_stratum",
        lambda *a, **k: {"hashrate_hps": 0.0, "workers_connected": 0, "shares_accepted": 0, "shares_rejected": 0},
    )
    monkeypatch.setattr(pt, "read_vps_worker_contributions", lambda *a, **k: [])
    pt._VPS_CACHE["last_success_ts"] = now

    snap = pt.build_mining_state_snapshot(use_cache=True, now_ts=now, db_registered_miners=5)
    assert snap["live_workers"]["connected_count"] == 0
    assert snap["live_workers"]["workers"] == []
    assert snap["live_workers"]["db_registered_miners"] == 5
    assert snap["pc1_miner"]["status"] == "OFFLINE"
    assert snap["pc2_miner"]["status"] == "OFFLINE"


def test_05_estimated_xmrig_log_never_marked_verified(isolated_telemetry, monkeypatch):
    monkeypatch.setattr(
        pt,
        "_probe_local_monerod",
        lambda *a, **k: {"status": "OFFLINE", "synced": False, "height": None, "target_height": None, "sync_pct": None, "source": "unavailable"},
    )
    monkeypatch.setattr(
        pt,
        "_read_local_xmrig_log_stats",
        lambda *a, **k: {"hashrate_hps": 51.5, "workers_connected": 1, "shares_accepted": 480, "shares_rejected": 0},
    )

    snap = pt.build_mining_state_snapshot(use_cache=False, db_registered_miners=0)
    assert snap["hashrate_hps"] == 51.5
    assert snap["hashrate_verified"] is False
    assert snap["pc1_miner"]["hashrate_classification"] == "ESTIMATED"
    assert snap["overall_status"] == "DEGRADED"
    assert "xmrig_local_log_estimate" in snap["data_source"]


def test_06_community_payouts_and_simulated_revenues_never_counted_as_operator_revenue(isolated_telemetry):
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS miner_shares_ledger (
                id TEXT PRIMARY KEY,
                miner_id TEXT,
                estimated_xmr REAL,
                estimated_usd REAL,
                timestamp REAL
            )
            """
        )
        conn.execute(
            "INSERT INTO miner_shares_ledger (id, miner_id, estimated_xmr, estimated_usd, timestamp) VALUES ('sh_1', 'comm_1', 1.25, 200.0, ?)",
            (time.time(),),
        )
        conn.execute(
            """
            INSERT INTO realized_revenues (id, invoice_id, signature, amount_base_units, amount_usdc, is_simulated, verification_status)
            VALUES ('sim_1', 'inv_sim', 'sig_sim', 10000000, 10.0, 1, 'PENDING_VERIFICATION')
            """
        )
        conn.commit()

    payouts = pt._query_verified_operator_payouts()
    assert payouts["verified_xmr"] == 0.0
    assert payouts["community_payouts_excluded"] is True


def test_07_inconsistent_sources_reconciled_across_all_4_endpoints(isolated_telemetry, monkeypatch):
    now = time.time()
    monkeypatch.setenv("CONWAY_VPS_P2POOL_HOST", "root@138.124.86.95")
    monkeypatch.setattr(
        pt,
        "_probe_local_monerod",
        lambda *a, **k: {"status": "DEGRADED", "synced": False, "height": 3590000, "target_height": 3600000, "sync_pct": 99.7, "source": "monerod_rpc"},
    )
    monkeypatch.setattr(
        pt,
        "_read_vps_stratum",
        lambda *a, **k: {"hashrate_hps": 185.0, "workers_connected": 2, "shares_accepted": 42, "shares_rejected": 1},
    )
    monkeypatch.setattr(
        pt,
        "read_vps_worker_contributions",
        lambda *a, **k: [
            {"worker_tag": "conway_agent_01", "hashrate_hps": 120.0},
            {"worker_tag": "pc2_celeron_p2pool", "hashrate_hps": 65.0},
        ],
    )
    pt._VPS_CACHE["last_success_ts"] = now

    snap = pt.build_mining_state_snapshot(use_cache=True, now_ts=now, db_registered_miners=2)
    monkeypatch.setattr(pt, "get_mining_state_snapshot", lambda use_cache=True, max_stale_sec=120.0: snap)

    # 1. /facts
    rails = routes_facts._live_rails_status()
    assert rails["monero_p2pool"]["status"] == "ACTIVE"
    assert rails["monero_p2pool"]["hashrate_hps"] == 185.0
    assert rails["monero_p2pool"]["hashrate_verified"] is True

    # 2. /mining
    mining_tel = routes_mining_proof._live_mining_telemetry()
    assert mining_tel["live"]["overall_status"] == "ONLINE"
    assert mining_tel["live"]["hashrate_hps"] == 185.0
    assert mining_tel["live"]["workers_connected"] == 2
    assert mining_tel["snapshot"]["pc1_miner"]["status"] == "ONLINE"
    assert mining_tel["snapshot"]["pc2_miner"]["status"] == "ONLINE"

    # 3. /api/city/public-stats (even if raw collect returns None)
    monkeypatch.setattr(routes_city, "_PUBLIC_STATS_CACHE", {"data": None, "ts": 0.0})
    monkeypatch.setattr(
        routes_city,
        "_fallback_public_stats_inputs",
        lambda: ({"metrics": {}}, {}),
    )
    pub = asyncio.run(routes_city.get_city_public_stats())
    assert pub["mining"]["p2pool_daemon_status"] == "ONLINE"
    assert pub["mining"]["hashrate_hps"] == 185.0
    assert pub["mining"]["workers_connected"] == 2
    assert pub["mining"]["hashrate_verified"] is True
    assert pub["mining"]["snapshot"]["overall_status"] == "ONLINE"


def test_08_m1_2_batch_p2pool_extended_sources_and_reconciliation_lag(isolated_telemetry, monkeypatch):
    now = time.time()
    monkeypatch.setenv("CONWAY_VPS_P2POOL_HOST", "root@138.124.86.95")
    monkeypatch.delenv("XMRIG_HTTP_URL", raising=False)
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS xmr_watchonly_state (
                id TEXT PRIMARY KEY,
                last_reconciled_height INTEGER NOT NULL DEFAULT 0,
                last_sync_ts REAL NOT NULL DEFAULT 0.0
            )
            """
        )
        conn.execute(
            "INSERT OR REPLACE INTO xmr_watchonly_state (id, last_reconciled_height, last_sync_ts) VALUES ('operator_wallet', 3825182, ?)",
            (now - 300000,),
        )
        conn.commit()

    batch_out = (
        "===STRATUM===\n"
        + json.dumps({"hashrate_15m": 64.0, "connections": 1, "shares_found": 0, "shares_failed": 0, "last_share_found_time": 0, "current_effort": 12.854, "workers": ["10.0.0.1:1234,5595,1900,62,conway_agent_01"]})
        + "\n===POOL===\n"
        + json.dumps({"pool_statistics": {"hashRate": 31204329, "miners": 1504, "sidechainDifficulty": 312043295, "sidechainHeight": 15544479, "pplnsWindowSize": 2160, "totalBlocksFound": 48}})
        + "\n===P2P===\n"
        + json.dumps({"connections": 99, "incoming_connections": 89, "zmq_last_active": 1})
        + "\n===NETWORK===\n"
        + json.dumps({"height": 3828034, "difficulty": 736080128850, "reward": 624408040000})
    )
    import types
    monkeypatch.setattr(pt.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=batch_out, stderr=""))
    monkeypatch.setattr(
        pt,
        "_probe_local_monerod",
        lambda *a, **k: {"status": "OFFLINE", "synced": False, "height": None, "target_height": None, "sync_pct": None, "source": "unavailable"},
    )

    snap = pt.build_mining_state_snapshot(use_cache=False, now_ts=now, db_registered_miners=2)
    assert snap["schema_version"] == "m1.2"
    assert snap["p2pool_sidechain"]["name"] == "P2Pool Mini"
    assert snap["p2pool_sidechain"]["sidechain_difficulty"] == 312043295
    assert snap["p2pool_sidechain"]["peers_total"] == 99
    assert snap["p2pool_sidechain"]["peers_in"] == 89
    assert snap["p2pool_sidechain"]["peers_out"] == 10
    assert snap["p2pool_sidechain"]["zmq_last_active_s"] == 1
    assert snap["monero_network"]["height"] == 3828034
    assert snap["pc1_miner"]["mode"] == "UNKNOWN"  # never hardcoded "light" without XMRig HTTP
    assert snap["reconciliation"]["lag_blocks"] == 2852
    assert snap["reconciliation"]["stale"] is True
    assert snap["source_health"]["confidence"] == "HIGH"


def test_09_m1_2_xmrig_http_rejects_non_loopback_and_infers_sidechains(monkeypatch):
    monkeypatch.setenv("XMRIG_HTTP_URL", "http://198.51.100.10:18088")
    res = pt._read_local_xmrig_http_stats()
    assert res["configured"] is False
    assert res["status"] == "OFFLINE"

    assert pt._infer_sidechain_name({"pool_statistics": {"sidechainDifficulty": 4399576840, "pplnsWindowSize": 333}}) == "P2Pool Main"
    assert pt._infer_sidechain_name({"pool_statistics": {"sidechainDifficulty": 312056669, "pplnsWindowSize": 2160}}) == "P2Pool Mini"
    assert pt._infer_sidechain_name({"pool_statistics": {"sidechainDifficulty": 144328462, "pplnsWindowSize": 2160}}) == "P2Pool Nano"
    assert pt._infer_sidechain_name(None) == "UNKNOWN"
