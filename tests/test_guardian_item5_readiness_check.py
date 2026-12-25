"""Item 5 verification: unit tests for scripts/readiness_check.py checks and fail-closed logic."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import scripts.readiness_check as rc


def test_html_extractors_parse_storefront_lock_and_services():
    html = (
        '<span class="hub-tab-badge">15 SERVICES</span>'
        '<span id="usinaCardBurned">35,515,177 CONWAY</span>'
        '<div id="usinaCardBurnedSub">Initial 1B &middot; Remaining: 964.48M &middot; 513,827 Via Historical Buybacks</div>'
        '<span id="storefrontFooterLocked">6,139,148.11 $Conway-Sol</span>'
        '<div class="pill">RUNWAY: NORMAL ($18.50)</div>'
        "<button onclick=\"selectService('token_2022_spec', 'x')\">Go</button>"
        "<button onclick=\"selectService('summary', 'y')\">Go</button>"
    )
    assert rc._extract_html_runway_usd(html) == 18.50
    assert rc._extract_html_burn_total(html) == 35515177
    assert rc._extract_html_buyback_total(html) == 513827
    assert rc._extract_html_jupiter_lock_total(html) == 6139148.11
    assert rc._extract_visible_service_keys(html) == ["token_2022_spec", "summary"]
    assert rc._extract_html_service_badge_count(html) == 15


def test_readiness_check_returns_exit_0_when_mocked_endpoints_all_pass(tmp_path, monkeypatch):
    tmp_db = tmp_path / "ro_readiness.db"
    conn = sqlite3.connect(str(tmp_db))
    conn.execute(
        "CREATE TABLE work_orders (id TEXT PRIMARY KEY, request TEXT, status TEXT, price_usd REAL, payment_signature TEXT)"
    )
    conn.execute(
        "INSERT INTO work_orders VALUES ('wo_1', '[Service: token_2022_spec] test', 'DELIVERED', 0.1, 'sig1')"
    )
    conn.execute(
        "INSERT INTO work_orders VALUES ('wo_2', '[Service: summary] test', 'DELIVERED', 0.02, 'sig2')"
    )
    conn.commit()
    conn.close()

    claims = {
        "token": {"mint": "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"},
        "burns": {
            "initial_supply": 1_000_000_000,
            "total_tokens": 35_515_177,
            "total_supply_burned": 35_515_177.55,
            "autonomous_buyback_tokens": 513_827,
        },
        "jupiter_locks": {"announced_total_tokens": 6_139_148.114267},
    }
    html = (
        '<html><span class="hub-tab-badge">2 SERVICES</span>'
        "<div>RUNWAY: NORMAL ($18.50)</div>"
        '<span id="usinaCardBurned">35,515,177 CONWAY</span>'
        "<div>Remaining: 964.48M &middot; 513,827 Via Historical Buybacks</div>"
        '<strong id="storefrontFooterLocked">6,139,148.11 $Conway-Sol</strong>'
        "<button onclick=\"selectService('token_2022_spec', 'a')\"></button>"
        "<button onclick=\"selectService('summary', 'b')\"></button></html>"
    )

    monkeypatch.setattr(rc, "DB_PATH", tmp_db)
    monkeypatch.setattr(rc, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(rc, "_load_public_claims", lambda: (claims, None))
    monkeypatch.setattr(rc, "_read_code_pq_algorithm", lambda: ("ED25519-SHAKE256-FIPS204-ENVELOPE", None))
    monkeypatch.setattr(rc, "_http_get_text", lambda url, timeout=20.0: (200, html, None))
    monkeypatch.setattr(rc.time, "sleep", lambda _s: None)

    def _fake_get_json(url: str, timeout: float = 20.0, headers=None):
        if url.endswith("/api/x402/survival"):
            return 200, {"liquidity_source": "onchain", "tier": "NORMAL", "total_available_usd": 18.50}, None
        if url.endswith("/api/economy/dashboard/v2"):
            return 200, {"available_real_liquidity_usdc": 18.50}, None
        if url.endswith("/api/stats"):
            return 200, {
                "survival": {"total_available_usd": 18.50},
                "node": {"synced": True},
                "mining": {"p2pool_daemon_status": "ONLINE", "hashrate_hps": 1200.0, "measured": True},
                "treasury": {
                    "conway_sol_burned": 35_515_177.55,
                    "total_supply_burned": 35_515_177.55,
                    "itemized_burned": 513_827,
                    "jupiter_lock": {"total_locked_tokens": 6_139_148.114267},
                },
            }, None
        if url.endswith("/api/pool/stats"):
            return 200, {"pool": {"hashrate": 1200.0, "miners_count": 1, "status": "ONLINE"}}, None
        if url.endswith("/api/miner/leaderboard"):
            return 200, {"leaderboard": [{"miner_id": "m1"}]}, None
        if url.endswith("/api/x402/work"):
            return 200, {"services": [{"service_id": "token_2022_spec"}, {"service_id": "summary"}]}, None
        if url.endswith("/api/v1/services/catalog"):
            return 200, {"services": [{"service_id": "s1"}]}, None
        if url.endswith("/api/cartorio/ledger"):
            return 200, {"records": [{"id": "p1", "card_id": "aac_crd_1", "pq_algorithm": "ED25519-SHAKE256-FIPS204-ENVELOPE"}]}, None
        raise AssertionError(f"Unexpected GET URL: {url}")

    monkeypatch.setattr(rc, "_http_get_json", _fake_get_json)

    fake_sess = MagicMock()
    fake_sess.__enter__.return_value = fake_sess
    fake_sess.post.return_value = MagicMock(status_code=410)
    monkeypatch.setattr(rc.requests, "Session", lambda: fake_sess)

    rpc_resp = MagicMock()
    rpc_resp.json.return_value = {"result": {"value": {"uiAmountString": "964484822.45"}}}
    monkeypatch.setattr(rc.requests, "post", lambda *a, **kw: rpc_resp)

    monkeypatch.setattr(
        rc.subprocess,
        "check_output",
        lambda cmd, **kw: "fix/prontidao\n" if "branch" in cmd else ("README.md\n" if "ls-files" in cmd else ""),
    )

    exit_code = rc.main()
    assert exit_code == 0


def test_readiness_check_marks_nao_verificado_on_http_error_and_fails_on_bad_c8(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(rc, "_load_public_claims", lambda: (None, "missing"))
    monkeypatch.setattr(rc, "_http_get_json", lambda *a, **kw: (502, None, "bad gateway"))
    monkeypatch.setattr(rc, "_http_get_text", lambda *a, **kw: (502, None, "bad gateway"))
    monkeypatch.setattr(rc.time, "sleep", lambda _s: None)

    fake_sess = MagicMock()
    fake_sess.__enter__.return_value = fake_sess
    fake_sess.post.return_value = MagicMock(status_code=400)
    monkeypatch.setattr(rc.requests, "Session", lambda: fake_sess)

    monkeypatch.setattr(
        rc.subprocess,
        "check_output",
        lambda *a, **kw: (_ for _ in ()).throw(OSError("git disabled")),
    )

    exit_code = rc.main()
    assert exit_code == 1
    rep_files = list(tmp_path.glob("readiness_*.json"))
    assert len(rep_files) == 1
    data = json.loads(rep_files[0].read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in data["checks"]}
    assert by_id["C1"]["status"] == "NAO_VERIFICADO"
    assert by_id["C8"]["status"] == "FAIL"

