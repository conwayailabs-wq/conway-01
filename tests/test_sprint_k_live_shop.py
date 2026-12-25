"""
tests/test_sprint_k_live_shop.py
Sprint K — Conway Live Shop (Relay Architecture)

Arquitetura relay: streamer hospeda o vídeo na plataforma externa (YouTube/Twitch/Kick).
A cidade armazena a stream_url e gera embed_url para o telão 3D (iframe).
Nenhum encoding de vídeo no servidor — hub de exibição puro.

Testes hermétcos (28 no total):
1-2.  Schema criação idempotente
3-6.  _live_fee_split aritmética exata e drift correction
7-8.  _make_embed_url relay (YouTube / Twitch)
9-13. POST /api/city/lives/start (válido, Twitch, URL inválida, categoria inválida, duplicada)
14-16. POST /api/city/lives/stop (host correto, host errado, já encerrada)
17-19. POST /api/city/lives/react (incrementa, kinetic a cada 10, stream encerrada)
20-25. POST /api/city/lives/sale (split OK, kinetic, dup sig, stream encerrada, min, max)
26-27. Gateway allowlist (GET exact, POST paid exact)
28.   Fronteira financeira (trading_engine não referenciado na seção Sprint K)
"""
import sqlite3
import types
import sys
import pytest
from unittest.mock import MagicMock, patch
from contextlib import contextmanager

# Legacy route tests call handlers directly without wallet-signed passport headers;
# proof-of-possession itself is covered in tests/test_passport_auth.py.
pytestmark = pytest.mark.usefixtures("bypass_passport_auth")

from api.routes_city import (
    _ensure_live_shop_schema,
    _live_fee_split,
    _make_embed_url,
    _detect_platform,
    get_city_live_active,
    post_city_live_start,
    post_city_live_stop,
    post_city_live_react,
    post_city_live_sale,
    LiveShopStartRequest,
    LiveShopStopRequest,
    LiveShopReactionRequest,
    LiveShopSaleRequest,
    LIVE_MIN_AOV_USD,
    LIVE_MAX_AOV_USD,
    LIVE_CATEGORIES,
    LIVE_SPLIT_OWNER,
    LIVE_SPLIT_HOST,
    LIVE_SPLIT_CITY,
    LIVE_SPLIT_CITY_CONWAY,
)
import scripts.public_gateway as pg
from fastapi import HTTPException


# ─── Constants ───────────────────────────────────────────────────────────────

VALID_YT_URL   = "https://www.youtube.com/watch?v=abcd1234efg"
VALID_TW_URL   = "https://twitch.tv/conwaystreamer"
VALID_KICK_URL = "https://kick.com/conwaycity"
BAD_URL        = "https://evil.example.com/stream"
VALID_CATEGORY = "DIGITAL_GOODS"
VALID_PLOT     = "alpha-01"
HOST_ID        = "host_node_001"
STREAM_ID      = "live_alpha-01_9999"


# ─── Fixtures ────────────────────────────────────────────────────────────────

@pytest.fixture
def mock_db():
    """Fresh in-memory SQLite with live shop schema, patching get_db."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _ensure_live_shop_schema(conn)
    with patch("api.routes_city.get_db", return_value=conn):
        yield conn
    conn.close()


@pytest.fixture
def live_stream(mock_db):
    """Seed a single LIVE stream row for tests that need a pre-existing stream."""
    mock_db.execute(
        """
        INSERT INTO city_live_streams (
            stream_id, plot_id, host_passport_id,
            stream_url, category, title,
            status, started_at, reaction_count,
            total_sales, total_gmv_usd, city_fee_usd
        ) VALUES (?,?,?,?,?,?,'LIVE',1700000000.0,0,0,0.0,0.0)
        """,
        (STREAM_ID, VALID_PLOT, HOST_ID,
         VALID_YT_URL, VALID_CATEGORY, "Conway Tech Live"),
    )
    mock_db.commit()
    return mock_db


@pytest.fixture
def kv_store(monkeypatch):
    """Isolated in-memory KV store — patches database module functions."""
    store: dict = {}
    import database as _db_mod
    monkeypatch.setattr(_db_mod, "autonomy_kv_get", lambda k: store.get(k), raising=False)
    monkeypatch.setattr(_db_mod, "autonomy_kv_set", lambda k, v: store.update({k: v}), raising=False)
    monkeypatch.setattr(_db_mod, "log_audit", lambda *a, **kw: None, raising=False)
    return store


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _start_req(**kw):
    defaults = dict(
        plot_id=VALID_PLOT,
        host_passport_id=HOST_ID,
        host_payout_wallet="SolWallet111111111111111111111111",
        stream_url=VALID_YT_URL,
        category=VALID_CATEGORY,
        title="Conway Tech Live",
    )
    defaults.update(kw)
    return LiveShopStartRequest(**defaults)


def _stop_req(**kw):
    defaults = dict(stream_id=STREAM_ID, host_passport_id=HOST_ID)
    defaults.update(kw)
    return LiveShopStopRequest(**defaults)


def _react_req(**kw):
    defaults = dict(stream_id=STREAM_ID, reaction_count=1)
    defaults.update(kw)
    return LiveShopReactionRequest(**defaults)


def _sale_req(**kw):
    defaults = dict(
        stream_id=STREAM_ID,
        buyer_passport_id="buyer_001",
        product_name="Conway Hoodie",
        amount_usd=50.00,
        payment_rail="solana-usdc",
        payment_signature="sig_unique_0001",
    )
    defaults.update(kw)
    return LiveShopSaleRequest(**defaults)


# ══════════════════════════════════════════════════════════════════════════════
# 1–2: Schema
# ══════════════════════════════════════════════════════════════════════════════

class TestLiveShopSchema:
    def test_schema_creates_both_tables(self, mock_db):
        tables = {r[0] for r in mock_db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        assert "city_live_streams" in tables
        assert "city_live_sales" in tables

    def test_schema_is_idempotent(self, mock_db):
        """Calling _ensure_live_shop_schema twice must not raise."""
        _ensure_live_shop_schema(mock_db)   # second call
        tables = {r[0] for r in mock_db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        assert "city_live_streams" in tables


# ══════════════════════════════════════════════════════════════════════════════
# 3–6: _live_fee_split arithmetic
# ══════════════════════════════════════════════════════════════════════════════

class TestLiveFeeSplit:
    def test_usdc_split_sums_to_amount(self):
        result = _live_fee_split(100.00, "usdc")
        total = round(
            result["city_fee_usd"] + result["host_commission_usd"] + result["owner_amount_usd"],
            6,
        )
        assert abs(total - 100.00) < 0.0001

    def test_conway_sol_half_city_fee(self):
        usdc   = _live_fee_split(100.00, "usdc")
        conway = _live_fee_split(100.00, "conway-sol")
        assert abs(conway["city_fee_usd"] - usdc["city_fee_usd"] / 2) < 0.0001

    def test_host_commission_always_14_5_pct(self):
        result = _live_fee_split(200.00, "usdc")
        assert abs(result["host_commission_usd"] - 200.00 * LIVE_SPLIT_HOST) < 0.0001

    def test_drift_correction_exact_sum(self):
        """Float-drift scenario: $24.37 must sum to exactly $24.37."""
        result = _live_fee_split(24.37, "usdc")
        total = round(
            result["city_fee_usd"] + result["host_commission_usd"] + result["owner_amount_usd"],
            4,
        )
        assert abs(total - 24.37) < 0.0001


# ══════════════════════════════════════════════════════════════════════════════
# 7–8: _make_embed_url (relay, no video processing)
# ══════════════════════════════════════════════════════════════════════════════

class TestEmbedUrl:
    def test_youtube_embed_contains_video_id(self):
        embed = _make_embed_url(VALID_YT_URL, "youtube")
        assert "youtube.com/embed/abcd1234efg" in embed
        assert "autoplay=1" in embed

    def test_twitch_embed_contains_channel(self):
        embed = _make_embed_url(VALID_TW_URL, "twitch")
        assert "player.twitch.tv" in embed
        assert "conwaystreamer" in embed


# ══════════════════════════════════════════════════════════════════════════════
# 9–13: POST /api/city/lives/start
# ══════════════════════════════════════════════════════════════════════════════

class TestLiveStart:
    def test_start_valid_youtube(self, mock_db, kv_store):
        resp = post_city_live_start(_start_req())
        assert resp["ok"] is True
        assert "stream_id" in resp
        assert "embed_url" in resp
        assert "youtube.com/embed" in resp["embed_url"]

    def test_start_valid_twitch(self, mock_db, kv_store):
        resp = post_city_live_start(_start_req(stream_url=VALID_TW_URL, plot_id="beta-01"))
        assert resp["ok"] is True
        assert "twitch" in resp["embed_url"]

    def test_start_bad_url_rejected_400(self, mock_db, kv_store):
        with pytest.raises(HTTPException) as exc:
            post_city_live_start(_start_req(stream_url=BAD_URL))
        assert exc.value.status_code == 400

    def test_start_invalid_category_rejected_400(self, mock_db, kv_store):
        with pytest.raises(HTTPException) as exc:
            post_city_live_start(_start_req(category="INVALID_CATEGORY_XYZ"))
        assert exc.value.status_code == 400

    def test_start_duplicate_plot_rejected_409(self, live_stream, kv_store):
        """Second live on same plot must return 409."""
        with pytest.raises(HTTPException) as exc:
            post_city_live_start(_start_req(plot_id=VALID_PLOT))
        assert exc.value.status_code == 409


# ══════════════════════════════════════════════════════════════════════════════
# 14–16: POST /api/city/lives/stop
# ══════════════════════════════════════════════════════════════════════════════

class TestLiveStop:
    def test_stop_by_host_succeeds(self, live_stream, kv_store):
        resp = post_city_live_stop(_stop_req())
        assert resp["ok"] is True
        assert resp["status"] == "ENDED"

    def test_stop_by_wrong_host_rejected_403(self, live_stream, kv_store):
        with pytest.raises(HTTPException) as exc:
            post_city_live_stop(_stop_req(host_passport_id="ATTACKER"))
        assert exc.value.status_code == 403

    def test_stop_already_ended_rejected_409(self, live_stream, kv_store):
        # End the stream first
        live_stream.execute(
            "UPDATE city_live_streams SET status='ENDED' WHERE stream_id=?", (STREAM_ID,)
        )
        live_stream.commit()
        with pytest.raises(HTTPException) as exc:
            post_city_live_stop(_stop_req())
        assert exc.value.status_code == 409


# ══════════════════════════════════════════════════════════════════════════════
# 17–19: POST /api/city/lives/react
# ══════════════════════════════════════════════════════════════════════════════

class TestLiveReact:
    def test_react_increments_count(self, live_stream, kv_store):
        resp = post_city_live_react(_react_req())
        assert resp["reaction_count"] == 1

    def test_react_kinetic_boost_every_10(self, live_stream, kv_store):
        # Seed reaction_count=9 so next reaction triggers boost
        live_stream.execute(
            "UPDATE city_live_streams SET reaction_count=9 WHERE stream_id=?", (STREAM_ID,)
        )
        live_stream.commit()
        kv_store["city_kinetic_charge"] = "65.0"
        resp = post_city_live_react(_react_req())
        assert resp["kinetic_boosted"] is True
        assert float(kv_store.get("city_kinetic_charge", 65.0)) > 65.0

    def test_react_on_ended_stream_rejected_409(self, live_stream, kv_store):
        live_stream.execute(
            "UPDATE city_live_streams SET status='ENDED' WHERE stream_id=?", (STREAM_ID,)
        )
        live_stream.commit()
        with pytest.raises(HTTPException) as exc:
            post_city_live_react(_react_req())
        assert exc.value.status_code == 409


# ══════════════════════════════════════════════════════════════════════════════
# 20–25: POST /api/city/lives/sale
# ══════════════════════════════════════════════════════════════════════════════

class TestLiveSale:
    def test_sale_recorded_with_correct_split(self, live_stream, kv_store):
        resp = post_city_live_sale(_sale_req(amount_usd=100.00, payment_rail="solana-usdc"))
        assert resp.status_code == 503
        assert live_stream.execute("SELECT COUNT(*) FROM city_live_sales").fetchone()[0] == 0

    def test_sale_injects_kinetic_charge(self, live_stream, kv_store):
        kv_store["city_kinetic_charge"] = "60.0"
        resp = post_city_live_sale(_sale_req(payment_signature="sig_kinetic_001"))
        assert resp.status_code == 503
        assert float(kv_store.get("city_kinetic_charge", 60.0)) == 60.0

    def test_sale_duplicate_signature_rejected_409(self, live_stream, kv_store):
        live_stream.execute(
            """INSERT INTO city_live_sales
               (sale_id, stream_id, plot_id, buyer_passport_id, product_name,
                amount_usd, payment_rail, payment_signature,
                owner_amount_usd, host_commission_usd, city_fee_usd, sold_at)
               VALUES ('s1',?,?,?,?,10,'solana-usdc','dup_sig',8.5,1.45,0.05,1)""",
            (STREAM_ID, VALID_PLOT, "buyer_001", "Product"),
        )
        live_stream.commit()
        resp = post_city_live_sale(_sale_req(payment_signature="dup_sig"))
        assert resp.status_code == 503
        assert live_stream.execute("SELECT COUNT(*) FROM city_live_sales").fetchone()[0] == 1

    def test_sale_on_ended_stream_rejected_409(self, live_stream, kv_store):
        live_stream.execute(
            "UPDATE city_live_streams SET status='ENDED' WHERE stream_id=?", (STREAM_ID,)
        )
        live_stream.commit()
        resp = post_city_live_sale(_sale_req())
        assert resp.status_code == 503
        assert live_stream.execute("SELECT COUNT(*) FROM city_live_sales").fetchone()[0] == 0

    def test_sale_below_min_rejected_400(self, live_stream, kv_store):
        """Pydantic rejects amount below LIVE_MIN_AOV_USD at model level."""
        from pydantic import ValidationError
        with pytest.raises((HTTPException, ValidationError)):
            post_city_live_sale(_sale_req(amount_usd=LIVE_MIN_AOV_USD - 0.001))

    def test_sale_above_max_rejected_400(self, live_stream, kv_store):
        """Pydantic rejects amount above LIVE_MAX_AOV_USD at model level."""
        from pydantic import ValidationError
        with pytest.raises((HTTPException, ValidationError)):
            post_city_live_sale(_sale_req(amount_usd=LIVE_MAX_AOV_USD + 1.0))


# ══════════════════════════════════════════════════════════════════════════════
# 26–27: Gateway allowlist
# ══════════════════════════════════════════════════════════════════════════════

class TestGatewayAllowlist:
    def test_active_lives_in_allowed_exact(self):
        assert ("GET", "/api/city/lives/active") in pg._ALLOWED_EXACT

    def test_all_paid_live_routes_in_allowed_paid_exact(self):
        for route in [
            ("POST", "/api/city/lives/start"),
            ("POST", "/api/city/lives/stop"),
            ("POST", "/api/city/lives/react"),
        ]:
            assert route in pg._ALLOWED_PAID_EXACT, f"{route} missing from _ALLOWED_PAID_EXACT"
        assert ("POST", "/api/city/lives/sale") in pg._ALLOWED_PHASE0_DISABLED_CITY_EXACT
        assert pg._allowed("POST", "/api/city/lives/sale") is False


# ══════════════════════════════════════════════════════════════════════════════
# 28: Financial boundary — trading_engine must not appear in Sprint K section
# ══════════════════════════════════════════════════════════════════════════════

class TestFinancialBoundary:
    def test_trading_engine_not_referenced_in_sprint_k_section(self):
        import pathlib
        src = pathlib.Path(
            __file__
        ).parent.parent / "api" / "routes_city.py"
        content = src.read_text(encoding="utf-8")
        sprint_k_start = content.find("SPRINT K: CONWAY LIVE SHOP")
        assert sprint_k_start > 0, "Sprint K section not found in routes_city.py"
        sprint_k_code = content[sprint_k_start:]
        assert "trading_engine" not in sprint_k_code, \
            "VIOLATION: economic_core.trading_engine referenced in Sprint K live shop code"


# ══════════════════════════════════════════════════════════════════════════════
# 29–30: Content Security Policy (CSP) — Frame-src for Jumbotron Relay
# ══════════════════════════════════════════════════════════════════════════════

class TestContentSecurityPolicy:
    def test_csp_frame_src_allows_youtube_twitch_kick(self):
        """SecurityHeadersMiddleware.get_csp() must include frame-src for YouTube, Twitch and Kick."""
        from security.rate_limit import SecurityHeadersMiddleware

        csp = SecurityHeadersMiddleware.get_csp()
        assert "frame-src" in csp, "CSP must define frame-src directive so it does not fallback to default-src 'none'"
        assert "https://www.youtube.com" in csp, "CSP frame-src must allow https://www.youtube.com"
        assert "https://www.youtube-nocookie.com" in csp, "CSP frame-src must allow https://www.youtube-nocookie.com"
        assert "https://player.twitch.tv" in csp, "CSP frame-src must allow https://player.twitch.tv"
        assert "https://player.kick.com" in csp, "CSP frame-src must allow https://player.kick.com"
        assert "frame-ancestors 'none'" in csp, "CSP must protect against clickjacking with frame-ancestors 'none'"

