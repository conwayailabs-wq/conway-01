"""Unit tests for Conway health panel pure decision logic (scripts/saude_logic.py)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import saude_logic as sl  # noqa: E402


def _all_ok_snapshot() -> dict:
    return {
        "git_clean": {"dirty_tracked": []},
        "backend_fresh": {"process_start_ts": 2000.0, "last_commit_ts": 1000.0},
        "ports": {
            "8000": {"addresses": ["127.0.0.1"]},
            "8788": {"addresses": ["127.0.0.1"]},
            "8443": {"addresses": ["127.0.0.1"]},
            "3333": {"addresses": ["127.0.0.1"]},
        },
        "tasks": {
            "supervisor": {"state": "Running"},
            "watchdog": {"state": "Running"},
        },
        "disk": {"free_pct": 25.0, "free_gb": 120.0},
        "ram": {"free_gb": 4.2},
        "latency_local": {
            "probes": [
                {"endpoint": "/api/health", "code": 200, "ms": 40.0},
                {"endpoint": "/api/stats", "code": 200, "ms": 120.0},
                {"endpoint": "/api/x402/survival", "code": 200, "ms": 95.0},
            ]
        },
        "latency_public": {
            "probes": [
                {"endpoint": "/api/health", "code": 200, "ms": 180.0},
                {"endpoint": "/api/stats", "code": 200, "ms": 310.0},
                {"endpoint": "/api/x402/survival", "code": 200, "ms": 250.0},
            ]
        },
        "survival": {
            "payload": {
                "emancipated": True,
                "total_available_usd": 42.5,
                "liquidity_source": "onchain",
            }
        },
        "storefront": {
            "html": "<html><body><h1>Conway Agent</h1><script>var h='0x2035ab';</script><p>Order 12035</p></body></html>"
        },
        "telegram_health": {
            "health": {"telegram_bot_health": {"state": "FRESH", "age_s": 12.4}}
        },
        "gitleaks": {"exit_code": 0},
        "backup": {"exists": True, "age_hours": 3.5, "latest_name": "conway_agent_latest.db"},
        "vps": {"conway_agent_state": "inactive"},
    }


def test_evaluate_all_pronto_only_when_all_ok():
    res = sl.evaluate_all(_all_ok_snapshot())
    assert res["pronto"] is True
    assert res["exit_code"] == 0
    assert res["summary"] == {"ok": 18, "alerta": 0, "nao_verificado": 0}
    assert all(r["status"] == sl.OK for r in res["rows"])


def test_evaluate_all_nao_verificado_not_pronto_but_exit_zero():
    snap = _all_ok_snapshot()
    snap["vps"] = {"error": "SSH indisponivel"}
    res = sl.evaluate_all(snap)
    assert res["pronto"] is False
    assert res["exit_code"] == 0
    assert res["summary"]["nao_verificado"] == 1


def test_evaluate_all_alerta_sets_nonzero_exit():
    snap = _all_ok_snapshot()
    snap["disk"] = {"free_pct": 5.0, "free_gb": 2.0}
    res = sl.evaluate_all(snap)
    assert res["pronto"] is False
    assert res["exit_code"] == 1
    assert res["summary"]["alerta"] == 1


# ── Individual ALERTA tests ─────────────────────────────────────────────────

def test_git_clean_alerta():
    st, det = sl.decide_git_clean({"dirty_tracked": ["main.py", "api/routes_status.py"]})
    assert st == sl.ALERTA
    assert "main.py" in det


def test_backend_fresh_alerta_when_older_than_commit():
    st, _ = sl.decide_backend_fresh({"process_start_ts": 1000.0, "last_commit_ts": 1600.0})
    assert st == sl.ALERTA


@pytest.mark.parametrize("addr", [[], ["0.0.0.0"], ["::"]])
def test_port_loopback_alerta(addr):
    st, _ = sl.decide_port_loopback(8000, {"addresses": addr})
    assert st == sl.ALERTA


@pytest.mark.parametrize("addr", [["0.0.0.0"], ["::"]])
def test_port_3333_safe_alerta_when_exposed(addr):
    st, _ = sl.decide_port_3333_safe({"addresses": addr})
    assert st == sl.ALERTA


def test_port_3333_safe_ok_closed_or_loopback():
    assert sl.decide_port_3333_safe({"addresses": []})[0] == sl.OK
    assert sl.decide_port_3333_safe({"addresses": ["127.0.0.1"]})[0] == sl.OK


def test_scheduled_task_alerta_when_not_running():
    st, _ = sl.decide_scheduled_task("Supervisor", {"state": "Ready"})
    assert st == sl.ALERTA


def test_disk_free_alerta():
    st, _ = sl.decide_disk_free({"free_pct": 9.9, "free_gb": 18.0})
    assert st == sl.ALERTA


def test_ram_free_alerta():
    st, _ = sl.decide_ram_free({"free_gb": 1.49})
    assert st == sl.ALERTA


def test_latency_alerta_on_http_failure_and_slow():
    st_fail, _ = sl.decide_latency("local", {"probes": [{"endpoint": "/api/health", "code": 502, "ms": 100}]})
    assert st_fail == sl.ALERTA
    st_slow, _ = sl.decide_latency("public", {"probes": [{"endpoint": "/api/stats", "code": 200, "ms": 5001}]})
    assert st_slow == sl.ALERTA


def test_survival_alerta_zero_balance_emancipated_true():
    st, det = sl.decide_survival({
        "payload": {"emancipated": True, "total_available_usd": 0.0, "liquidity_source": "onchain"}
    })
    assert st == sl.ALERTA
    assert "saldo=0" in det


def test_survival_alerta_non_onchain_source():
    st, _ = sl.decide_survival({
        "payload": {"emancipated": True, "total_available_usd": 100.0, "liquidity_source": "mock_ledger"}
    })
    assert st == sl.ALERTA


@pytest.mark.parametrize("bad_snippet", [
    "<p>Pay with Visa today</p>",
    "<p>Supports Apple Pay</p>",
    "<script>const x='cartorio_sync';</script>",
    "<p>Node on :3334</p>",
    "<span>27 SERVICES</span>",
    "<span>ML-DSA-65+ML-KEM-768</span>",
    "<div>Copyright 2035 Conway</div>",
])
def test_storefront_clean_alerta_forbidden_terms(bad_snippet):
    st, _ = sl.decide_storefront_clean({"html": f"<html><body>{bad_snippet}</body></html>"})
    assert st == sl.ALERTA


def test_storefront_clean_ignores_2035_in_hashes_numbers_and_scripts():
    html = (
        "<html><head><script>const x=2035;</script></head>"
        "<body><p>tx=0xabc2035def id=12035 advisory</p></body></html>"
    )
    st, _ = sl.decide_storefront_clean({"html": html})
    assert st == sl.OK


def test_telegram_heartbeat_alerta_missing_or_stale():
    assert sl.decide_telegram_heartbeat({"health": {}})[0] == sl.ALERTA
    assert sl.decide_telegram_heartbeat({"health": {"telegram_bot_health": {"state": "STALE", "age_s": 300}}})[0] == sl.ALERTA
    assert sl.decide_telegram_heartbeat({"health": {"telegram_bot_health": {"state": "NOT_STARTED", "age_s": None}}})[0] == sl.ALERTA


def test_gitleaks_alerta():
    st, _ = sl.decide_gitleaks({"exit_code": 1, "new_count": 2})
    assert st == sl.ALERTA


def test_backup_fresh_alerta_missing_or_old():
    assert sl.decide_backup_fresh({"exists": False})[0] == sl.ALERTA
    assert sl.decide_backup_fresh({"exists": True, "age_hours": 26.1, "latest_name": "old.db"})[0] == sl.ALERTA


def test_vps_no_agent_alerta_when_active():
    st, _ = sl.decide_vps_no_agent({"conway_agent_state": "active"})
    assert st == sl.ALERTA


def test_vps_no_agent_ok_when_all_four_services_inactive():
    st, detail = sl.decide_vps_no_agent({
        "conway_agent_state": "inactive",
        "vps_services": {
            "conway-agent": "inactive",
            "conway-web": "inactive",
            "conway-gateway": "inactive",
            "cloudflared": "inactive",
        },
    })
    assert st == sl.OK
    assert "cloudflared" in detail


def test_vps_no_agent_alerta_when_web_or_cloudflared_active():
    st, detail = sl.decide_vps_no_agent({
        "conway_agent_state": "inactive",
        "vps_services": {
            "conway-agent": "inactive",
            "conway-web": "active",
            "conway-gateway": "inactive",
            "cloudflared": "active",
        },
    })
    assert st == sl.ALERTA
    assert "conway-web" in detail
    assert "cloudflared" in detail


# ── All NAO_VERIFICADO tests ────────────────────────────────────────────────

def test_every_check_returns_nao_verificado_on_error():
    err = {"error": "simulado"}
    assert sl.decide_git_clean(err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_backend_fresh(err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_port_loopback(8000, err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_port_3333_safe(err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_scheduled_task("Supervisor", err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_disk_free(err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_ram_free(err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_latency("local", err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_survival(err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_storefront_clean(err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_telegram_heartbeat(err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_gitleaks(err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_backup_fresh(err)[0] == sl.NAO_VERIFICADO
    assert sl.decide_vps_no_agent(err)[0] == sl.NAO_VERIFICADO

