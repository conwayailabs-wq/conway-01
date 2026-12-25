"""Unit and route-level security tests for Conway Pay Pass (CONWAY-PAY)."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import api.routes_city as routes_city  # noqa: E402
import chain.conway_pay_pass as cpp  # noqa: E402
import scripts.public_gateway as gw  # noqa: E402

_TREASURY = "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"
_USER_WALLET = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


def test_artwork_exists_and_metadata_enforces_usdc_and_html_files() -> None:
    art_path = REPO_ROOT / "static" / "conway_pay_pass.jpg"
    face_path = REPO_ROOT / "static" / "conway_pay_pass_face.jpg"
    back_path = REPO_ROOT / "static" / "conway_pay_pass_back.jpg"
    glb_path = REPO_ROOT / "static" / "conway_pay_pass_3d.glb"
    assert art_path.is_file() and art_path.stat().st_size > 20_000
    assert face_path.is_file() and face_path.stat().st_size > 20_000
    assert back_path.is_file() and back_path.stat().st_size > 10_000
    assert glb_path.is_file() and glb_path.stat().st_size > 20_000
    assert glb_path.read_bytes()[:4] == b"glTF"

    col = cpp.build_pay_pass_collection_metadata(_TREASURY)
    assert col["symbol"] == "CONWAY-PAY"
    assert col["settlement_currency"] == "USDC"
    assert col["settlement_mint"] == _USDC_MINT
    assert col["image"] == "https://conwayagent.net/static/conway_pay_pass.jpg"
    assert col["animation_url"] == "https://conwayagent.net/static/conway_pay_pass_3d.glb"
    assert col["properties"]["category"] == "vr"
    assert {"uri": col["image"], "type": "image/jpeg"} in col["properties"]["files"]
    assert {"uri": col["animation_url"], "type": "model/gltf-binary"} in col["properties"]["files"]
    assert {"uri": "https://conwayagent.net/pay-pass", "type": "text/html"} in col["properties"]["files"]

    card_meta = cpp.build_pay_pass_card_metadata(
        {
            "vault_id": "cpay_123456abcdef",
            "holder_label": "Viagem Europa",
            "owner_wallet": _USER_WALLET,
            "spend_limit_usdc": 250.0,
            "status": "ACTIVE",
        },
        _TREASURY,
    )
    assert card_meta["symbol"] == "CONWAY-PAY"
    assert card_meta["anti_clone"] == "ED25519_WALLET_CONFIRMED"
    assert card_meta["reloadable"] is True
    assert card_meta["settlement_currency"] == "USDC"
    assert card_meta["settlement_mint"] == _USDC_MINT
    assert card_meta["animation_url"] == "https://conwayagent.net/static/conway_pay_pass_3d.glb"
    assert card_meta["external_url"] == "https://conwayagent.net/pay-pass/cpay_123456abcdef"
    assert card_meta["properties"]["category"] == "vr"
    assert {"uri": card_meta["image"], "type": "image/jpeg"} in card_meta["properties"]["files"]
    assert {"uri": card_meta["animation_url"], "type": "model/gltf-binary"} in card_meta["properties"]["files"]
    assert {"uri": card_meta["external_url"], "type": "text/html"} in card_meta["properties"]["files"]


def test_register_pay_pass_validation_and_zero_nft_jargon_in_ui(tmp_path: Path) -> None:
    db_file = tmp_path / "pay_pass.db"
    conn = sqlite3.connect(db_file)
    try:
        res = cpp.register_pay_pass(conn, "Cartao Viagem", _USER_WALLET, spend_limit_usdc=200.0)
        assert res["vault_id"].startswith("cpay_")
        assert res["settlement_currency"] == "USDC"
        assert res["usdc_mint"] == _USDC_MINT
        assert f"solana:{_USER_WALLET}?spl-token={_USDC_MINT}" in res["reload_solana_pay_uri"]

        fetched = cpp.get_pay_pass(conn, res["vault_id"])
        assert fetched is not None and fetched["owner_wallet"] == _USER_WALLET

        portal_html = cpp.render_pay_pass_portal_html()
        card_html = cpp.render_pay_pass_3d_html(fetched)
        assert "nft" not in portal_html.lower()
        assert "nft" not in card_html.lower()
        assert "Conway Pay Pass" in portal_html
        assert "CONWAY PAY PASS" in card_html
        assert "qrcode.min.js" in portal_html and "qrcode.min.js" in card_html
        assert 'id="posQr"' in portal_html
        assert 'id="reloadQr"' in card_html and 'id="payQr"' in card_html
        assert "/api/rpc/usdc-balance" in card_html
        assert _USER_WALLET in card_html

        # XSS escaping check via raw label injection attempt
        xss_html = cpp.render_pay_pass_3d_html(
            {"vault_id": "cpay_xss001", "holder_label": "<script>alert(1)</script>", "owner_wallet": _USER_WALLET}
        )
        assert "<script>alert(1)</script>" not in xss_html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in xss_html

        with pytest.raises(ValueError):
            cpp.register_pay_pass(conn, "Valid Name", "bad_wallet")
        with pytest.raises(ValueError):
            cpp.register_pay_pass(conn, "<script>", _USER_WALLET)
        with pytest.raises(ValueError):
            cpp.register_pay_pass(conn, "Valid Name", _USER_WALLET, spend_limit_usdc=float("nan"))
        with pytest.raises(ValueError):
            cpp.register_pay_pass(conn, "Valid Name", _USER_WALLET, spend_limit_usdc=0.5)
    finally:
        conn.close()


def test_routes_and_gateway_allowlist_for_conway_pay_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "pay_pass_routes.db"
    monkeypatch.setattr(routes_city, "get_db", lambda: sqlite3.connect(db_file))
    monkeypatch.setattr(routes_city, "_cartorio_treasury_wallet", lambda: _TREASURY)
    routes_city._PAY_PASS_REGISTER_IP_HISTORY.clear()

    req = SimpleNamespace(client=SimpleNamespace(host="198.51.100.42"))
    import base64
    import time
    from solders.keypair import Keypair

    _reg_kp = Keypair()
    _reg_wallet = str(_reg_kp.pubkey())
    _reg_ts = int(time.time())
    _reg_sig = base64.b64encode(bytes(_reg_kp.sign_message(
        cpp.register_proof_message(_reg_wallet, "Cartao Global 01", 150.0, _reg_ts)
    ))).decode()
    payload = routes_city.PayPassRegisterRequest(
        holder_label="Cartao Global 01",
        owner_wallet=_reg_wallet,
        spend_limit_usdc=150.0,
        ts=_reg_ts,
        signature=_reg_sig,
    )
    created = routes_city.register_conway_pay_pass_route(payload, req)
    vid = created["vault_id"]

    portal_resp = routes_city.serve_conway_pay_pass_portal()
    assert portal_resp.status_code == 200
    assert "nft" not in portal_resp.body.decode("utf-8").lower()

    card_resp = routes_city.serve_conway_pay_pass_3d_card(vid)
    assert card_resp.status_code == 200
    assert vid in card_resp.body.decode("utf-8")

    col_json = routes_city.get_conway_pay_pass_collection_metadata()
    assert col_json["symbol"] == "CONWAY-PAY"

    card_json = routes_city.get_conway_pay_pass_card_metadata(vid)
    assert card_json["symbol"] == "CONWAY-PAY"
    assert card_json["settlement_mint"] == _USDC_MINT

    with pytest.raises(HTTPException) as exc404:
        routes_city.serve_conway_pay_pass_3d_card("../etc/passwd")
    assert exc404.value.status_code == 404

    with pytest.raises(HTTPException) as exc_missing:
        routes_city.get_conway_pay_pass_card_metadata("cpay_does_not_exist")
    assert exc_missing.value.status_code == 404

    # Gateway allowlist security checks
    assert gw._allowed("GET", "/pay-pass") is True
    assert gw._allowed("GET", f"/pay-pass/{vid}") is True
    assert gw._allowed("GET", "/api/pay-pass/collection.json") is True
    assert gw._allowed("GET", "/api/pay-pass/mall") is True
    assert gw._allowed("GET", f"/api/pay-pass/card/{vid}.json") is True
    assert gw._allowed("GET", "/static/conway_pay_pass.jpg") is True
    assert gw._allowed("GET", "/static/conway_pay_pass_face.jpg") is True
    assert gw._allowed("GET", "/static/conway_pay_pass_back.jpg") is True
    assert gw._allowed("GET", "/static/conway_pay_pass_3d.glb") is True
    assert gw._allowed("POST", "/api/pay-pass/cards/register") is True

    assert gw._allowed("DELETE", f"/pay-pass/{vid}") is False
    assert gw._allowed("DELETE", "/static/conway_pay_pass.jpg") is False
    assert gw._allowed("GET", "/pay-pass/../secrets") is False
    assert gw._allowed("GET", "/api/pay-pass/card/bad/path.json") is False


def test_global_brands_spend_catalog_and_bitrefill_ref(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CONWAY_BITREFILL_REF", raising=False)
    assert cpp.build_brand_spend_url("uber") == "https://www.bitrefill.com/uber?ref=mwh99cfc"
    assert cpp.build_brand_spend_url("/esim") == "https://www.bitrefill.com/esim?ref=mwh99cfc"
    assert cpp.build_brand_spend_url("airbnb-gift-card") == "https://www.bitrefill.com/airbnb-gift-card?ref=mwh99cfc"
    assert cpp.build_brand_spend_url("playstation-store-gift-card") == "https://www.bitrefill.com/playstation-store-gift-card?ref=mwh99cfc"
    assert cpp.build_brand_spend_url("br/en/gift-cards/ifood-brazil") == "https://www.bitrefill.com/br/en/gift-cards/ifood-brazil?ref=mwh99cfc"
    assert cpp.build_brand_spend_url("") == "https://www.bitrefill.com/invite/mwh99cfc"
    assert "/buy/" not in cpp.build_brand_spend_url("airbnb-gift-card")

    mall = routes_city.get_conway_pay_pass_mall_catalog(country="ALL")
    assert mall["country"] == "ALL"
    assert mall["protocol_issuance_fee_usdc"] == 0.0
    assert mall["usdc_mint"] == _USDC_MINT
    assert isinstance(mall["in_city_stores"], list)
    names = {item["name"] for item in mall["real_world_goods"]}
    assert {"Global eSIM", "PlayStation (GTA 6)", "Xbox", "Steam", "NordVPN", "Uber", "Amazon", "Airbnb", "iFood"}.issubset(names)
    by_name = {item["name"]: item["url"] for item in mall["real_world_goods"]}
    for regional_brand in ("PlayStation (GTA 6)", "NordVPN", "Uber", "Netflix"):
        assert by_name[regional_brand] == "https://www.bitrefill.com/invite/mwh99cfc"
    for item in mall["real_world_goods"]:
        assert "/buy/" not in item["url"]

    # Country-aware filtering & fail-closed normalization
    mall_pt = routes_city.get_conway_pay_pass_mall_catalog(country="pt")
    assert mall_pt["country"] == "PT"
    pt_names = {item["name"] for item in mall_pt["real_world_goods"]}
    assert "iFood" not in pt_names
    assert "Global eSIM" in pt_names
    assert cpp.normalize_mall_country("bad<script>") == "ALL"
    assert gw._allowed("GET", "/api/pay-pass/mall?country=PT") is True

    provider_names = {p["name"] for p in mall_pt["direct_usdc_providers"]}
    assert {
        "Cryptorefills",
        "Travala",
        "NordVPN Direct",
        "Evolution Host (FiveM / GTA RP)",
        "Propy (Real Estate & Title)",
        "Newegg (Hardware & Tech)",
    }.issubset(provider_names)
    for p in mall_pt["direct_usdc_providers"]:
        assert p["url"].startswith("https://")

    monkeypatch.setenv("CONWAY_BITREFILL_REF", "conway_partner_01")
    assert cpp.build_brand_spend_url("uber") == "https://www.bitrefill.com/uber?ref=conway_partner_01"
    assert cpp.build_brand_spend_url("/esim") == "https://www.bitrefill.com/esim?ref=conway_partner_01"
    assert cpp.build_brand_spend_url("") == "https://www.bitrefill.com/invite/conway_partner_01"

    card_html = cpp.render_pay_pass_3d_html(
        {"vault_id": "cpay_brand01", "holder_label": "Global Travel", "owner_wallet": _USER_WALLET}
    )
    assert "nft" not in card_html.lower()
    assert "Spend USDC at Global Brands" in card_html
    assert "SPEND_LIMIT" in card_html
    for brand in ("Global eSIM", "PlayStation (GTA 6)", "NordVPN", "Uber", "Amazon", "iFood", "Netflix", "Airbnb"):
        assert brand in card_html
    assert "ref=conway_partner_01" in card_html

    # Reject unsafe/injected ref env values and path traversal attempts
    monkeypatch.setenv("CONWAY_BITREFILL_REF", "bad<script>ref")
    assert cpp._get_bitrefill_ref() == ""
    assert "?ref=" not in cpp.build_brand_spend_url("amazon")
    assert ".." not in cpp.build_brand_spend_url("../../etc/passwd?evil=1")


def test_in_city_checkout_fulfillment_unlocks_only_after_onchain_verify(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "fulfillment.db"
    monkeypatch.setattr(routes_city, "get_db", lambda: sqlite3.connect(db_file))
    monkeypatch.setattr(routes_city, "_cartorio_treasury_wallet", lambda: _TREASURY)
    routes_city._STARTUP_CHECKOUT_IP_HISTORY.clear()

    with sqlite3.connect(db_file) as conn:
        routes_city._ensure_city_plots_schema(conn)
        routes_city._ensure_startup_checkout_schema(conn)
        conn.execute(
            """
            INSERT INTO sovereign_startups (
                startup_id, owner_passport_id, company_name, slug, category,
                description, token_symbol, payout_wallet, telegram_handle,
                incorporation_fee_usd, fee_paid_currency, status, verified_deed_hash,
                total_sales_usd, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 29.0, 'USDC', 'ACTIVE', 'hash123', 0.0, 1.0)
            """,
            ("sup_rwa01", "pass_founder01", "Conway Real Estate & Goods", "conway-rwa", "Real Estate", "RWA & Goods", "CONWAY", _TREASURY, "@conway_rwa"),
        )
        conn.commit()

    import time
    from types import SimpleNamespace
    from solders.keypair import Keypair
    from security.passport_auth import auth_message

    monkeypatch.delenv("CONWAY_REQUIRE_PQ_PASSPORT_AUTH", raising=False)
    founder_kp = Keypair()
    with sqlite3.connect(db_file) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS sovereign_agent_passports ("
            "id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, solana_pubkey TEXT NOT NULL, card_id TEXT, "
            "card_masked_pan TEXT, pq_algorithm TEXT NOT NULL, pq_public_key_hex TEXT NOT NULL, "
            "attractor_params TEXT NOT NULL, poincare_coords TEXT NOT NULL, mrz_line1 TEXT NOT NULL, "
            "mrz_line2 TEXT NOT NULL, cartorio_seal TEXT NOT NULL, status TEXT DEFAULT 'ACTIVE', "
            "created_at REAL NOT NULL, expires_at REAL NOT NULL)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO sovereign_agent_passports (id, agent_id, solana_pubkey, pq_algorithm, "
            "pq_public_key_hex, attractor_params, poincare_coords, mrz_line1, mrz_line2, cartorio_seal, "
            "status, created_at, expires_at) VALUES (?, ?, ?, '', '', '{}', '{}', 'x', 'x', 'x', 'ACTIVE', ?, ?)",
            ("pass_founder01", "agent_test", str(founder_kp.pubkey()), 1.0, 9e12),
        )
        conn.commit()
    _ts = int(time.time())
    _sig = founder_kp.sign_message(auth_message("startup_add_product", "pass_founder01", _ts))
    founder_req = SimpleNamespace(headers={"X-Passport-Timestamp": str(_ts), "X-Passport-Signature": str(_sig)})

    added = routes_city.add_startup_product(
        routes_city.StartupProductAddRequest(
            founder_passport_id="pass_founder01",
            startup_id="sup_rwa01",
            title="MacBook / Hardware Pickup",
            description="Physical hardware unit",
            price_usd=25.0,
            currency="USDC",
            delivery_type="PHYSICAL",
            delivery_payload="SECRET_CLAIM_CODE_9988_PICKUP_LISBON",
        ),
        request=founder_req,
    )
    pid = added["product_id"]
    assert "delivery_payload" not in added

    # Public details & Mall must NEVER expose delivery_payload before payment
    details = routes_city.get_sovereign_startup_details("conway-rwa")
    assert len(details["products"]) == 1
    assert "delivery_payload" not in details["products"][0]
    mall = routes_city.get_conway_pay_pass_mall_catalog("ALL")
    assert any(s["product_id"] == pid for s in mall["in_city_stores"])
    for s in mall["in_city_stores"]:
        assert "delivery_payload" not in s

    chk = routes_city.create_startup_x402_checkout(
        routes_city.StartupCheckoutX402Request(
            startup_id="sup_rwa01",
            product_id=pid,
            buyer_wallet=_USER_WALLET,
            payment_rail="solana-usdc",
        )
    )

    # Unverified on-chain payment -> fail-closed 402
    monkeypatch.setattr(routes_city, "verify_receipt", lambda sig, amt, seller, memo: False)
    with pytest.raises(HTTPException) as exc402:
        routes_city.verify_startup_x402_checkout(
            routes_city.StartupCheckoutVerifyRequest(
                checkout_id=chk["checkout_id"],
                payment_signature="A" * 80,
            )
        )
    assert exc402.value.status_code == 402

    # Verified on-chain payment -> settles and unlocks fulfillment payload inline
    monkeypatch.setattr(routes_city, "verify_receipt", lambda sig, amt, seller, memo: True)
    settled = routes_city.verify_startup_x402_checkout(
        routes_city.StartupCheckoutVerifyRequest(
            checkout_id=chk["checkout_id"],
            payment_signature="B" * 80,
        )
    )
    assert settled["status"] == "SETTLED"
    assert settled["fulfillment"]["unlocked"] is True
    assert settled["fulfillment"]["delivery_type"] == "PHYSICAL"
    assert settled["fulfillment"]["delivery_payload"] == "SECRET_CLAIM_CODE_9988_PICKUP_LISBON"
    assert settled["fulfillment"]["seller_contact"] == "@conway_rwa"


def test_gta6_billboard_video_asset_and_gateway_allowlist() -> None:
    from security.rate_limit import SecurityHeadersMiddleware

    vid_path = REPO_ROOT / "static" / "city_billboard_gta6.mp4"
    assert vid_path.is_file()
    size = vid_path.stat().st_size
    assert 100_000 < size < 1_048_576
    head = vid_path.read_bytes()[:12]
    assert head[4:8] == b"ftyp"
    assert gw._allowed("GET", "/static/city_billboard_gta6.mp4") is True
    assert gw._allowed("HEAD", "/static/city_billboard_gta6.mp4") is True
    assert gw._allowed("DELETE", "/static/city_billboard_gta6.mp4") is False
    assert "media-src 'self';" in SecurityHeadersMiddleware.get_csp()

