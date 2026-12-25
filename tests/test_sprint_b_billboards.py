"""Unit tests for Sprint B: 4 Paid Billboards via x402 weekly rent ($2–$5/week).

Follows static/import-only assertion pattern to avoid Python 3.14 SQLite
TestClient deadlock constraint.
"""
import inspect
import math
import pathlib
import pytest

from api.routes_city import (
    CITY_BILLBOARDS,
    _BILLBOARD_MAP,
    BillboardRentRequest,
    BillboardSettleRequest,
    _expire_old_billboards,
    router,
)
import scripts.public_gateway as pg
from agent_core.community_bot import (
    _match_natural_intent,
    _format_billboards_response,
)


def test_city_billboards_constant_structure():
    assert len(CITY_BILLBOARDS) == 4
    expected_ids = {"bb_north", "bb_south", "bb_east", "bb_west"}
    assert set(_BILLBOARD_MAP.keys()) == expected_ids

    for b in CITY_BILLBOARDS:
        assert "id" in b
        assert "label" in b
        assert "wx" in b
        assert "wz" in b
        assert "price_usd" in b
        assert "hex" in b
        assert 2.0 <= b["price_usd"] <= 5.0
        assert b["hex"].startswith("#")


def test_billboard_geometry_safe_clearance():
    # Verify all 4 billboards are located at safe radial distance (~6.5 units)
    for b in CITY_BILLBOARDS:
        dist = math.hypot(b["wx"], b["wz"])
        assert 6.0 <= dist <= 7.0, f"Billboard {b['id']} radial dist {dist} outside [6.0, 7.0]"

    # Verify no two billboards are too close to each other
    for i, b1 in enumerate(CITY_BILLBOARDS):
        for j, b2 in enumerate(CITY_BILLBOARDS):
            if i != j:
                d = math.hypot(b1["wx"] - b2["wx"], b1["wz"] - b2["wz"])
                assert d >= 6.0, f"Billboards {b1['id']} and {b2['id']} collision: dist={d}"


def test_billboard_pydantic_rent_request():
    req = BillboardRentRequest(
        billboard_id="bb_north",
        brand_name="CyberNode DAO",
        brand_url="https://cybernode.io",
        brand_color="#14f195",
        payment_rail="solana-usdc",
    )
    assert req.billboard_id == "bb_north"
    assert req.brand_name == "CyberNode DAO"
    assert req.brand_url == "https://cybernode.io"
    assert req.brand_color == "#14f195"
    assert req.payment_rail == "solana-usdc"


def test_billboard_pydantic_rent_validation():
    # Brand name too short
    with pytest.raises(Exception):
        BillboardRentRequest(billboard_id="bb_north", brand_name="A")

    # Invalid rail
    with pytest.raises(Exception):
        BillboardRentRequest(billboard_id="bb_north", brand_name="Valid", payment_rail="invalid-rail")


def test_billboard_pydantic_settle_request():
    req = BillboardSettleRequest(
        billboard_id="bb_north",
        checkout_id="bb_test123456",
        payment_signature="sig_abc1234567890",
    )
    assert req.billboard_id == "bb_north"
    assert req.checkout_id == "bb_test123456"
    assert req.payment_signature == "sig_abc1234567890"


def test_billboard_routes_registered_in_fastapi():
    paths = {r.path for r in router.routes}
    assert "/api/city/billboards" in paths
    assert "/api/city/billboards/active" in paths
    assert "/api/city/billboards/rent" in paths
    assert "/api/city/billboards/settle" in paths


def test_billboard_routes_methods():
    route_methods = {}
    for r in router.routes:
        if hasattr(r, "path") and hasattr(r, "methods"):
            route_methods[r.path] = r.methods

    assert "GET" in route_methods.get("/api/city/billboards", set())
    assert "GET" in route_methods.get("/api/city/billboards/active", set())
    assert "POST" in route_methods.get("/api/city/billboards/rent", set())
    assert "POST" in route_methods.get("/api/city/billboards/settle", set())


def test_billboard_expiration_helper_signature():
    assert inspect.isfunction(_expire_old_billboards)
    params = list(inspect.signature(_expire_old_billboards).parameters.keys())
    assert "conn" in params


def test_gateway_allowlist_contains_billboard_endpoints():
    assert ("GET", "/api/city/billboards") in pg._ALLOWED_EXACT
    assert ("GET", "/api/city/billboards/active") in pg._ALLOWED_EXACT
    assert ("POST", "/api/city/billboards/rent") in pg._ALLOWED_PAID_EXACT
    assert ("POST", "/api/city/billboards/settle") in pg._ALLOWED_PAID_EXACT


def test_community_bot_matches_billboard_intents():
    assert _match_natural_intent("quero alugar um outdoor") == "/anunciar"
    assert _match_natural_intent("como funciona o billboard") == "/anunciar"
    assert _match_natural_intent("fazer anuncio na cidade") == "/anunciar"
    assert _match_natural_intent("publicidade 3d") == "/anunciar"
    assert _match_natural_intent("advertise in conway city") == "/anunciar"


def test_community_bot_format_billboards_pt():
    pt_text = _format_billboards_response("pt")
    assert "Outdoors Digitais Neon 3D" in pt_text
    assert "Avenida Norte" in pt_text
    assert "Avenida Sul" in pt_text
    assert "$Conway-Sol" in pt_text
    assert "conwayagent.net/city" in pt_text
    assert "POST /api/city/billboards/rent" in pt_text


def test_community_bot_format_billboards_en():
    en_text = _format_billboards_response("en")
    assert "3D Neon Billboards" in en_text
    assert "Avenida Norte" in en_text
    assert "20% discount" in en_text
    assert "conwayagent.net/city" in en_text
    assert "POST /api/city/billboards/rent" in en_text


def test_frontend_city_plots_js_has_billboards():
    js_path = pathlib.Path(__file__).parent.parent / "frontend" / "city" / "city_plots.js"
    assert js_path.is_file()
    content = js_path.read_text(encoding="utf-8")
    assert "export const CITY_BILLBOARDS_COORDS" in content
    assert "export function createCityBillboards" in content
    assert "bb_north" in content
    assert "bb_south" in content
    assert "fetchAndRenderBillboards" in content


def test_frontend_ui_inspector_js_has_select_billboard():
    js_path = pathlib.Path(__file__).parent.parent / "frontend" / "city" / "ui_inspector.js"
    assert js_path.is_file()
    content = js_path.read_text(encoding="utf-8")
    assert "function selectBillboard(b)" in content
    assert "selectBillboard," in content
    assert "/api/city/billboards/rent" in content
    assert "bb-brand-name" in content


def test_frontend_main_js_wires_billboards():
    js_path = pathlib.Path(__file__).parent.parent / "frontend" / "city" / "main.js"
    assert js_path.is_file()
    content = js_path.read_text(encoding="utf-8")
    assert "createCityBillboards" in content
    assert "billboardsCtrl" in content
    assert "billboardsCtrl.getBillboardClickables()" in content
    assert "ui.selectBillboard(ud.data)" in content
