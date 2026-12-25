"""Unit tests verifying all 8 Wave-1 community gaps & ideas auto-remediated by Conway-01."""
from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path
import sys
import pytest

pytestmark = pytest.mark.usefixtures("bypass_passport_auth")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class _ClosingConn:
    def __init__(self, path: str) -> None:
        self._conn = sqlite3.connect(path)
        self._conn.row_factory = sqlite3.Row

    def __enter__(self) -> sqlite3.Connection:
        return self._conn

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            self._conn.close()


def test_checkout_funnel_and_p2p_receipt_proof_badge(monkeypatch) -> None:
    fd, db_path = tempfile.mkstemp(suffix="_funnel.db")
    os.close(fd)
    try:
        import api.routes_city as rc

        monkeypatch.setattr(rc, "get_db", lambda: _ClosingConn(db_path))

        rc._record_funnel_event("lot_nobre_1", "CREATE_INVOICE", "global-p2p-link", "chk_1")
        rc._record_funnel_event("lot_nobre_1", "VIEW_PAY", "global-p2p-link", "chk_1")
        rc._record_funnel_event("lot_nobre_1", "VERIFY_ATTEMPT", "global-p2p-link", "chk_1")
        rc._record_funnel_event("lot_nobre_1", "SETTLED", "global-p2p-link", "chk_1")
        rc._record_funnel_event("lot_nobre_2", "CREATE_INVOICE", "solana-usdc", "chk_2")

        metrics = rc.get_checkout_funnel_metrics()
        assert metrics["zero_pii"] is True
        assert metrics["stages"]["CREATE_INVOICE"] == 2
        assert metrics["stages"]["VIEW_PAY"] == 1
        assert metrics["stages"]["SETTLED"] == 1
        assert metrics["create_to_settle_pct"] == 50.0
        assert metrics["top_bottleneck"] == "DROP_BEFORE_PAY_PAGE_VIEW"

        proof = rc._compute_checkout_receipt_proof("chk_1", "lot_nobre_1", 1003, "E12345", "YOUPI_OBSERVER_WEBHOOK")
        assert proof["verified"] is True
        assert proof["verification_badge"] == "VERIFIED_ZERO_CUSTODY_P2P_RECEIPT"
        assert len(proof["receipt_proof_hash"]) == 64
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_p2pool_worker_health_and_gateway_routes(monkeypatch) -> None:
    fd, db_path = tempfile.mkstemp(suffix="_workers.db")
    os.close(fd)
    try:
        import time
        import api.routes_city as rc
        import scripts.public_gateway as pg

        now = time.time()
        with _ClosingConn(db_path) as conn:
            conn.execute(
                "CREATE TABLE miners (wallet TEXT PRIMARY KEY, hashrate_hps REAL, last_share_at REAL, shares_count INTEGER)"
            )
            conn.execute("INSERT INTO miners VALUES (?, ?, ?, ?)", ("WalletEco25W_Online", 1850.0, now - 60, 42))
            conn.execute("INSERT INTO miners VALUES (?, ?, ?, ?)", ("WalletStalled_Old", 0.0, now - 5000, 3))

        monkeypatch.setattr(rc, "get_db", lambda: _ClosingConn(db_path))
        wh = rc.get_city_p2pool_worker_health()
        assert wh["ok"] is True
        assert wh["online_workers"] == 1
        assert wh["stalled_workers"] == 1
        assert len(wh["disconnect_alerts"]) == 1
        assert wh["depin_kinetic_boost_multiplier"] == 1.05
        assert wh["non_inflationary_emissions"] is True
        assert pg._allowed("GET", "/api/city/p2pool/worker-health") is True
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_rwa_wgs84_certificate_and_rickroll_stream_blocked(monkeypatch) -> None:
    fd, db_path = tempfile.mkstemp(suffix="_rwa_live.db")
    os.close(fd)
    try:
        import fastapi
        import api.routes_city as rc
        import scripts.public_gateway as pg

        with _ClosingConn(db_path) as conn:
            rc._ensure_live_shop_schema(conn)
            conn.execute(
                "INSERT INTO city_live_streams (stream_id, plot_id, host_passport_id, stream_url, platform, category, status, started_at) VALUES (?,?,?,?,?,?,?,?)",
                ("live_demo_01", "lot_nobre_1", "pass_1", "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube", "tech", "LIVE", 1.0),
            )
            rc._ensure_city_plots_schema(conn)
            conn.execute(
                """
                INSERT INTO city_gps_auctions (
                    auction_id, seller_passport_id, title, latitude, longitude,
                    registry_number, area_m2, reserve_price_usd, seller_wallet, seller_contact,
                    status, deed_hash, google_maps_url, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("gps_auc_99", "pass_1", "Terreno 600m2 SP", -23.55, -46.63, "RGI-9988", 600.0, 500.0, "WalletSP", "@seller_sp", "OPEN", "hash99", "https://maps.google.com/?q=-23.55,-46.63", 1.0, 9999999999.0),
            )

        monkeypatch.setattr(rc, "get_db", lambda: _ClosingConn(db_path))

        active = rc.get_city_live_active()
        assert active["active_count"] == 0

        try:
            rc.post_city_live_start(
                rc.LiveShopStartRequest(
                    plot_id="lot_nobre_1",
                    host_passport_id="aac_pass_test_1",
                    stream_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    category="DIGITAL_GOODS",
                    title="Demo Placeholder Stream",
                    host_payout_wallet="WalletHost111111111111111111111111111",
                )
            )
            raise AssertionError("Placeholder stream should be rejected")
        except fastapi.HTTPException as exc:
            assert exc.status_code == 400

        cert_json = rc.get_gps_auction_certificate("gps_auc_99", format="json")
        assert cert_json["ok"] is True
        assert cert_json["area_m2"] == 600.0
        assert "Art. 462" in cert_json["legal_framework"]
        assert len(cert_json["terra_id_sha256"]) == 64

        cert_html = rc.get_gps_auction_certificate("gps_auc_99", format="html")
        assert "Certidão RWA Geodésica" in cert_html.body.decode("utf-8")
        assert pg._allowed("GET", "/api/city/gps-auctions/gps_auc_99/certificate") is True
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_llms_quickstart_widget_mobile_lod_and_self_healing_synthesizer(monkeypatch) -> None:
    import time as _t
    import database
    import agent_core.cognitive.consolidator as cc

    fd, db_path = tempfile.mkstemp(suffix="_selfheal.db")
    os.close(fd)
    with _ClosingConn(db_path) as c:
        c.execute("CREATE TABLE IF NOT EXISTS autonomy_kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL)")
        c.execute(
            "CREATE TABLE IF NOT EXISTS agent_memory_v3 (id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, tier TEXT NOT NULL, "
            "task_id TEXT, content TEXT NOT NULL, confidence REAL NOT NULL DEFAULT 0.5, created_at REAL NOT NULL, "
            "last_used_at REAL NOT NULL, metadata_json TEXT DEFAULT '{}')"
        )
    monkeypatch.setattr(database, "get_db", lambda: _ClosingConn(db_path))
    monkeypatch.setattr(cc, "get_db", lambda: _ClosingConn(db_path))

    def _kv_get(k: str):
        with _ClosingConn(db_path) as conn:
            row = conn.execute("SELECT value FROM autonomy_kv WHERE key=?", (k,)).fetchone()
            return row[0] if row else None

    def _kv_set(k: str, v: str) -> None:
        with _ClosingConn(db_path) as conn:
            conn.execute("INSERT OR REPLACE INTO autonomy_kv VALUES (?, ?, ?)", (k, str(v), _t.time()))

    monkeypatch.setattr(database, "autonomy_kv_get", _kv_get)
    monkeypatch.setattr(database, "autonomy_kv_set", _kv_set)

    try:
        llms = (ROOT / "frontend" / "llms.txt").read_text(encoding="utf-8")
        assert "M2M x402 1-Roundtrip Quickstart" in llms

        ui_js = (ROOT / "frontend" / "city" / "ui_inspector.js").read_text(encoding="utf-8")
        assert "copyPlotEmbedWidget" in ui_js

        ren_js = (ROOT / "frontend" / "city" / "renderer.js").read_text(encoding="utf-8")
        assert "conway_low_graphics" in ren_js

        from agent_core.cognitive.brain import cognitive_brain

        res = cognitive_brain.run_city_multi_agent_simulation(num_agents=100)
        cs = res["community_synthesis"]
        assert len(cs["resolved_by_conway"]) >= 7
        assert len(cs["missing_gaps"]) >= 3
        assert len(cs["good_ideas"]) >= 3
        assert len(cs["rejected_or_deferred"]) >= 2

        first_tags = {tuple(item.get("contributing_specialists", [])) for item in (cs["missing_gaps"] + cs["good_ideas"])}
        assert len(first_tags) >= 4
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)


def test_live_shop_start_stop_and_p2pool_real_schema(monkeypatch) -> None:
    fd, db_path = tempfile.mkstemp(suffix="_liveshop_real.db")
    os.close(fd)
    try:
        import time as _t
        import api.routes_city as rc
        import database

        now = _t.time()
        with _ClosingConn(db_path) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS miner_machines (miner_id TEXT PRIMARY KEY, created_at REAL)")
            conn.execute("CREATE TABLE IF NOT EXISTS miner_shares_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, miner_id TEXT, timestamp REAL)")
            conn.execute("INSERT INTO miner_machines VALUES ('rig_eco_1', ?)", (now - 100,))
            conn.execute("INSERT INTO miner_shares_ledger (miner_id, timestamp) VALUES ('rig_eco_1', ?)", (now - 30,))
            conn.execute(
                "CREATE TABLE IF NOT EXISTS audit_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, log_type TEXT, level TEXT DEFAULT 'INFO', message TEXT, details_json TEXT, timestamp REAL, previous_hash TEXT DEFAULT '', log_hash TEXT DEFAULT '')"
            )
            rc._ensure_live_shop_schema(conn)

        monkeypatch.setattr(rc, "get_db", lambda: _ClosingConn(db_path))
        monkeypatch.setattr(database, "get_db", lambda: _ClosingConn(db_path))

        wh = rc.compute_p2pool_worker_health_and_boost()
        assert wh["online_workers"] == 1
        assert wh["depin_kinetic_boost_multiplier"] == 1.05

        started = rc.post_city_live_start(
            rc.LiveShopStartRequest(
                plot_id="lot_nobre_1",
                host_passport_id="aac_pass_real_1",
                stream_url="https://www.youtube.com/watch?v=jfKfPfyJRdk",
                category="DIGITAL_GOODS",
                title="Real Live Broadcast",
                host_payout_wallet="WalletReal11111111111111111111111111",
            )
        )
        assert started["ok"] is True
        sid = started["stream_id"]

        stopped = rc.post_city_live_stop(rc.LiveShopStopRequest(stream_id=sid, host_passport_id="aac_pass_real_1"))
        assert stopped["ok"] is True
        assert stopped["status"] == "ENDED"
    finally:
        if os.path.exists(db_path):
            os.remove(db_path)
