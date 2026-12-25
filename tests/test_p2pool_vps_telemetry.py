"""Unit tests for read-only local + community VPS P2Pool Mini telemetry."""

from __future__ import annotations

import json
import re
import types
from pathlib import Path

import pytest

import miner_onboarding.p2pool_telemetry as pt


@pytest.fixture(autouse=True)
def _reset_vps_cache(monkeypatch):
    # Isolate from any xmrig running on the dev machine (logs/xmrig_supervisor.log).
    monkeypatch.setattr(pt, "_read_local_xmrig_log_stats", lambda *a, **k: None)
    pt._VPS_CACHE["host"] = ""
    pt._VPS_CACHE["data"] = None
    pt._VPS_CACHE["ts"] = 0.0
    yield
    pt._VPS_CACHE["host"] = ""
    pt._VPS_CACHE["data"] = None
    pt._VPS_CACHE["ts"] = 0.0


def test_parse_p2pool_stratum_json_strips_workers_and_ips():
    raw = json.dumps(
        {
            "hashrate_15m": 412.66,
            "hashrate_1h": 380.0,
            "hashrate_24h": 210.0,
            "connections": 3,
            "shares_found": 5,
            "shares_failed": 1,
            "workers": ["192.168.1.50:51234,30000,412,rig01"],
        }
    )
    parsed = pt.parse_p2pool_stratum_json(raw)
    assert parsed == {
        "hashrate_hps": 412.7, "hashrate_window": "15m", "hashrate_15m_hps": 412.7, "hashrate_1h_hps": 380.0, "hashrate_24h_hps": 210.0,
        "workers_connected": 3,
        "shares_accepted": 5,
        "shares_rejected": 1,
    }
    assert "192.168" not in json.dumps(parsed)
    assert "workers" not in parsed


def test_host_validation_rejects_injection_and_flags():
    assert pt.is_valid_vps_host("root@138.124.86.95") is True
    assert pt.is_valid_vps_host("p2pool-vps.conwayagent.net") is True

    for bad in (
        "",
        "   ",
        "-oProxyCommand=calc",
        "root@138.124.86.95;id",
        "root@138.124.86.95 && rm -rf /",
        "root@138.124.86.95`id`",
        "root @138.124.86.95",
    ):
        assert pt.is_valid_vps_host(bad) is False


def test_combined_local_and_vps_with_ttl_cache(tmp_path, monkeypatch):
    local_dir = tmp_path / "p2pool_api" / "local"
    local_dir.mkdir(parents=True)
    (local_dir / "stratum").write_text(
        json.dumps({"hashrate_15m": 25.4, "connections": 1, "shares_found": 2, "shares_failed": 0}),
        encoding="utf-8",
    )

    ssh_calls = []

    def fake_run(cmd, **kwargs):
        ssh_calls.append(cmd)
        return types.SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "hashrate_15m": 310.2,
                    "connections": 4,
                    "shares_found": 7,
                    "shares_failed": 1,
                    "workers": ["203.0.113.99:4444,10000,310,community_rig"],
                }
            ),
            stderr="",
        )

    monkeypatch.setenv("P2POOL_DATA_API_DIR", str(tmp_path / "p2pool_api"))
    monkeypatch.setenv("CONWAY_VPS_P2POOL_HOST", "root@138.124.86.95")
    monkeypatch.setattr(pt.subprocess, "run", fake_run)

    first = pt.read_combined_p2pool_stratum_stats(use_cache=True)
    second = pt.read_combined_p2pool_stratum_stats(use_cache=True)

    assert len(ssh_calls) == 1
    assert first == second
    assert first["measured"] is True
    assert first["hashrate_hps"] == 335.6
    assert first["workers_connected"] == 5
    assert first["shares_accepted"] == 9
    assert first["shares_rejected"] == 1
    assert first["sources"] == ["local", "vps"]


def test_zero_subprocess_when_env_unset(monkeypatch):
    monkeypatch.delenv("P2POOL_DATA_API_DIR", raising=False)
    monkeypatch.delenv("CONWAY_VPS_P2POOL_HOST", raising=False)

    def fail_run(*args, **kwargs):
        raise AssertionError("subprocess.run must not be called when CONWAY_VPS_P2POOL_HOST is unset")

    monkeypatch.setattr(pt.subprocess, "run", fail_run)
    res = pt.read_combined_p2pool_stratum_stats(use_cache=True)
    assert res == {
        "measured": False,
        "hashrate_hps": 0.0,
        "workers_connected": 0,
        "shares_accepted": 0,
        "shares_rejected": 0,
        "sources": [],
    }


def test_launchers_propagate_vps_p2pool_host_env():
    scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
    for name in ("reiniciar_servidor.ps1", "conway_supervisor.ps1"):
        text = (scripts_dir / name).read_text(encoding="utf-8")
        export_idx = text.find("$env:CONWAY_VPS_P2POOL_HOST =")
        start_idx = text.find("run_server.py", export_idx) if export_idx != -1 else -1
        assert export_idx != -1, f"{name} must export $env:CONWAY_VPS_P2POOL_HOST"
        assert start_idx != -1, f"{name} must export CONWAY_VPS_P2POOL_HOST before launching run_server.py"

        non_loopback_ips = [
            ip
            for ip in re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text)
            if ip not in {"127.0.0.1", "0.0.0.0"}
        ]
        assert non_loopback_ips == [], f"Unexpected hardcoded non-loopback IP(s) in {name}: {non_loopback_ips}"


def test_vps_ssh_failure_cooldown_prevents_repeated_stalls(monkeypatch):
    ssh_calls = []

    def fail_timeout(cmd, **kwargs):
        ssh_calls.append(cmd)
        raise TimeoutError("simulated ssh timeout")

    monkeypatch.setenv("CONWAY_VPS_P2POOL_HOST", "root@138.124.86.95")
    monkeypatch.setattr(pt.subprocess, "run", fail_timeout)

    first = pt.read_combined_p2pool_stratum_stats(use_cache=True)
    second = pt.read_combined_p2pool_stratum_stats(use_cache=True)

    assert len(ssh_calls) == 1
    assert first["measured"] is False
    assert second["measured"] is False

