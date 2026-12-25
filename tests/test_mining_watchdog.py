"""Unit tests for M5 Autonomous Mining Watchdog (all 9 failure conditions + circuit breaker)."""
from __future__ import annotations

from miner_onboarding.mining_watchdog import ALLOWED_ACTIONS, AutonomousMiningWatchdog


def _healthy_snapshot():
    return {
        "pc1_miner": {"status": "ONLINE", "hashrate_hps": 95.0},
        "vps_p2pool": {"host_configured": True, "status": "ONLINE", "age_sec": 12.0},
        "p2pool_sidechain": {"peers_total": 99, "zmq_last_active_s": 2},
        "local_monerod": {"source": "unavailable", "synced": False, "height": None, "target_height": None},
        "shares": {"accepted": 100, "rejected": 0},
    }


def test_01_healthy_returns_noop_and_forbids_wallet_mutation():
    wd = AutonomousMiningWatchdog()
    d = wd.evaluate(_healthy_snapshot(), avail_ram_mb=4000, cpu_temp_c=62.0, now_ts=1000.0)
    assert d["action"] == "NOOP"
    assert d["anomalies"] == []
    assert d["wallet_mutation_allowed"] is False


def test_02_miner_stopped_and_restart_loop_circuit_breaker():
    wd = AutonomousMiningWatchdog()
    snap = _healthy_snapshot()
    snap["pc1_miner"]["status"] = "OFFLINE"

    d1 = wd.evaluate(snap, now_ts=1000.0)
    d2 = wd.evaluate(snap, now_ts=1400.0)
    d3 = wd.evaluate(snap, now_ts=1800.0)
    d4 = wd.evaluate(snap, now_ts=2200.0)

    assert d1["action"] == "RESTART_XMRIG"
    assert d2["action"] == "RESTART_XMRIG"
    assert d3["action"] == "RESTART_XMRIG"
    assert d4["action"] == "HALT_NEEDS_HUMAN"
    assert "RESTART_LOOP" in d4["anomalies"]
    assert d4["escalate_human"] is True


def test_03_zero_hashrate_triggers_after_3_cycles():
    wd = AutonomousMiningWatchdog()
    snap = _healthy_snapshot()
    snap["pc1_miner"]["hashrate_hps"] = 0.0

    assert wd.evaluate(snap, now_ts=1000.0)["action"] == "NOOP"
    assert wd.evaluate(snap, now_ts=1060.0)["action"] == "NOOP"
    d3 = wd.evaluate(snap, now_ts=1120.0)
    assert d3["action"] == "RESTART_XMRIG"
    assert "ZERO_HASHRATE" in d3["anomalies"]


def test_04_stale_jobs_and_high_reject_rate_alert_without_restart_loop():
    wd = AutonomousMiningWatchdog()
    snap = _healthy_snapshot()
    wd.evaluate(snap, now_ts=1000.0)

    snap["p2pool_sidechain"]["zmq_last_active_s"] = 400
    snap["shares"] = {"accepted": 115, "rejected": 10}  # 10/25 = 40% reject rate
    d = wd.evaluate(snap, now_ts=1060.0)
    assert d["action"] == "ALERT_HUMAN"
    assert "STALE_JOBS" in d["anomalies"]
    assert "HIGH_REJECT_RATE" in d["anomalies"]


def test_05_p2pool_disconnected_and_monerod_unsynced_pause_miner():
    wd = AutonomousMiningWatchdog()
    snap = _healthy_snapshot()
    snap["vps_p2pool"]["status"] = "OFFLINE"
    d = wd.evaluate(snap, now_ts=1000.0)
    assert d["action"] == "PAUSE_XMRIG"
    assert "P2POOL_DISCONNECTED" in d["anomalies"]

    wd2 = AutonomousMiningWatchdog()
    snap2 = _healthy_snapshot()
    snap2["local_monerod"] = {"source": "monerod_rpc", "synced": False, "height": 3827000, "target_height": 3828000}
    d2 = wd2.evaluate(snap2, now_ts=1000.0)
    assert d2["action"] == "PAUSE_XMRIG"
    assert "MONEROD_UNSYNCED" in d2["anomalies"]


def test_06_memory_exhaustion_and_excessive_temperature_pause_miner():
    wd = AutonomousMiningWatchdog()
    snap = _healthy_snapshot()
    assert wd.evaluate(snap, avail_ram_mb=1200, now_ts=1000.0)["action"] == "NOOP"
    assert wd.evaluate(snap, avail_ram_mb=1200, now_ts=1060.0)["action"] == "NOOP"
    d_ram = wd.evaluate(snap, avail_ram_mb=1200, now_ts=1120.0)
    assert d_ram["action"] == "PAUSE_XMRIG"
    assert "MEMORY_EXHAUSTION" in d_ram["anomalies"]

    d_temp = wd.evaluate(snap, avail_ram_mb=5000, cpu_temp_c=89.5, now_ts=1200.0)
    assert d_temp["action"] == "PAUSE_XMRIG"
    assert "EXCESSIVE_TEMPERATURE" in d_temp["anomalies"]
    assert d_temp["action"] in ALLOWED_ACTIONS

