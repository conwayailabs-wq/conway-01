"""G4 verification: consistency checks for C4/C5, non-vacuous C9, and C13 INFO with field origins."""
from __future__ import annotations

import json
import sqlite3
from unittest.mock import MagicMock

import scripts.readiness_check as rc


def _setup_base_mocks(tmp_path, monkeypatch, *, html: str, stats_payload: dict, pool_payload: dict, ledger_payload: dict, db_passport_rows: int = 0, mutate_db_on_second_hash: bool = False):
    tmp_db = tmp_path / "g4_ro.db"
    conn = sqlite3.connect(str(tmp_db))
    conn.execute(
        "CREATE TABLE work_orders (id TEXT PRIMARY KEY, request TEXT, status TEXT, price_usd REAL, payment_signature TEXT)"
    )
    conn.execute(
        "INSERT INTO work_orders VALUES ('wo_1', '[Service: token_2022_spec] test', 'DELIVERED', 0.1, 'sig1')"
    )
    conn.execute(
        "CREATE TABLE sovereign_agent_passports (id TEXT PRIMARY KEY, card_id TEXT, pq_algorithm TEXT)"
    )
    for i in range(db_passport_rows):
        conn.execute(
            "INSERT INTO sovereign_agent_passports VALUES (?, 'PENDING_AAC_CARD', 'ML-DSA-65+ML-KEM-768')",
            (f"p_{i}",),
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
            return 200, stats_payload, None
        if url.endswith("/api/pool/stats"):
            return 200, pool_payload, None
        if url.endswith("/api/miner/leaderboard"):
            return 200, {"leaderboard": []}, None
        if url.endswith("/api/x402/work"):
            return 200, {"services": [{"service_id": "token_2022_spec"}]}, None
        if url.endswith("/api/v1/services/catalog"):
            return 200, {"services": [{"service_id": "s1"}]}, None
        if url.endswith("/api/cartorio/ledger"):
            return 200, ledger_payload, None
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

    if mutate_db_on_second_hash:
        calls = {"n": 0}
        real_hash = rc._sha256_file_readonly

        def _hash_with_live_write(path):
            calls["n"] += 1
            if calls["n"] >= 4:
                return "deadbeef" * 8, None
            return real_hash(path)

        monkeypatch.setattr(rc, "_sha256_file_readonly", _hash_with_live_write)


def _base_stats(mining_block: dict, synced: bool = False) -> dict:
    return {
        "survival": {"total_available_usd": 18.50},
        "node": {"synced": synced},
        "mining": mining_block,
        "treasury": {
            "conway_sol_burned": 35_515_177.55,
            "total_supply_burned": 35_515_177.55,
            "itemized_burned": 513_827,
            "jupiter_lock": {"total_locked_tokens": 6_139_148.114267},
        },
    }


def _base_html(hashrate_text: str, shares_text: str = "0 Shares · 0.0 H/s") -> str:
    return (
        '<html><span class="hub-tab-badge">1 SERVICES</span>'
        "<div>RUNWAY: NORMAL ($18.50)</div>"
        '<span id="usinaCardBurned">35,515,177 CONWAY</span>'
        "<div>Remaining: 964.48M &middot; 513,827 Via Historical Buybacks</div>"
        '<strong id="storefrontFooterLocked">6,139,148.11 $Conway-Sol</strong>'
        f'<span id="usinaCardHashrate">{hashrate_text}</span>'
        f'<strong id="usinaBannerShares">{shares_text}</strong>'
        "<button onclick=\"selectService('token_2022_spec', 'a')\"></button></html>"
    )


def test_g4_c4_c5_pass_when_both_api_and_html_report_offline_and_c13_is_info(tmp_path, monkeypatch):
    _setup_base_mocks(
        tmp_path,
        monkeypatch,
        html=_base_html("0.0 H/s"),
        stats_payload=_base_stats({"p2pool_daemon_status": "OFFLINE", "hashrate_hps": 0.0, "measured": False}, synced=False),
        pool_payload={"pool": {"hashrate": 0.0, "miners_count": 0, "status": "STANDBY"}},
        ledger_payload={"records": [{"id": "p1", "card_id": "aac_crd_1", "pq_algorithm": "ED25519-SHAKE256-FIPS204-ENVELOPE"}]},
        mutate_db_on_second_hash=True,
    )
    exit_code = rc.main()
    assert exit_code == 0
    rep = json.loads(next(tmp_path.glob("readiness_*.json")).read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in rep["checks"]}
    assert by_id["C4"]["status"] == "PASS"
    assert by_id["C5"]["status"] == "PASS"
    assert by_id["C13"]["status"] == "INFO"
    assert "sha256(" in by_id["C13"]["found"]
    assert "changed=True" in by_id["C13"]["found"]
    assert rep["summary"]["info"] == 1


def test_g4_c4_fails_when_api_offline_but_html_claims_active_hashrate(tmp_path, monkeypatch):
    _setup_base_mocks(
        tmp_path,
        monkeypatch,
        html=_base_html("568 H/s", "12 Shares · 568 H/s"),
        stats_payload=_base_stats({"p2pool_daemon_status": "OFFLINE", "hashrate_hps": 0.0, "measured": False}, synced=False),
        pool_payload={"pool": {"hashrate": 0.0, "miners_count": 0, "status": "OFFLINE"}},
        ledger_payload={"records": [{"id": "p1", "card_id": "aac_crd_1", "pq_algorithm": "ED25519-SHAKE256-FIPS204-ENVELOPE"}]},
    )
    exit_code = rc.main()
    assert exit_code == 1
    rep = json.loads(next(tmp_path.glob("readiness_*.json")).read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in rep["checks"]}
    assert by_id["C4"]["status"] == "FAIL"
    assert "html_claims_active=True" in by_id["C4"]["found"]


def test_g4_c9_empty_records_fails_when_db_has_passports_and_is_nao_verificado_when_empty(tmp_path, monkeypatch):
    dir1 = tmp_path / "case1"
    dir1.mkdir()
    # Case 1: API returns records=[] while DB has 1 passport -> FAIL (catches G2 false positive)
    _setup_base_mocks(
        dir1,
        monkeypatch,
        html=_base_html("0.0 H/s"),
        stats_payload=_base_stats({"p2pool_daemon_status": "OFFLINE", "hashrate_hps": 0.0, "measured": False}, synced=False),
        pool_payload={"pool": {"hashrate": 0.0, "miners_count": 0, "status": "OFFLINE"}},
        ledger_payload={"records": []},
        db_passport_rows=1,
    )
    exit_code = rc.main()
    assert exit_code == 1
    rep = json.loads(next(dir1.glob("readiness_*.json")).read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in rep["checks"]}
    assert by_id["C9"]["status"] == "FAIL"

    dir2 = tmp_path / "case2"
    dir2.mkdir()
    # Case 2: Both API and DB have 0 passports -> NAO_VERIFICADO (never vacuous PASS)
    _setup_base_mocks(
        dir2,
        monkeypatch,
        html=_base_html("0.0 H/s"),
        stats_payload=_base_stats({"p2pool_daemon_status": "OFFLINE", "hashrate_hps": 0.0, "measured": False}, synced=False),
        pool_payload={"pool": {"hashrate": 0.0, "miners_count": 0, "status": "OFFLINE"}},
        ledger_payload={"records": []},
        db_passport_rows=0,
    )
    exit_code = rc.main()
    assert exit_code == 0
    rep = json.loads(next(dir2.glob("readiness_*.json")).read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in rep["checks"]}
    assert by_id["C9"]["status"] == "NAO_VERIFICADO"

