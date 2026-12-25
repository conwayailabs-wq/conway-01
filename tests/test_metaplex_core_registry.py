"""Unit and route-level security tests for the USDC-anchored Metaplex Core Registry."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import api.routes_city as routes_city  # noqa: E402
import chain.metaplex_core_registry as mcr  # noqa: E402
import scripts.public_gateway as gw  # noqa: E402

_TREASURY = "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"
_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


def _setup_temp_db(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE sovereign_agent_passports (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                solana_pubkey TEXT NOT NULL,
                card_id TEXT NOT NULL,
                card_masked_pan TEXT NOT NULL,
                pq_algorithm TEXT NOT NULL,
                pq_public_key_hex TEXT NOT NULL,
                attractor_params TEXT NOT NULL,
                poincare_coords TEXT NOT NULL,
                mrz_line1 TEXT NOT NULL,
                mrz_line2 TEXT NOT NULL,
                cartorio_seal TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE city_plots (
                plot_id TEXT PRIMARY KEY,
                tier TEXT NOT NULL,
                price_usd REAL NOT NULL,
                owner_passport_id TEXT NOT NULL,
                store_name TEXT NOT NULL,
                store_name_lower TEXT NOT NULL UNIQUE,
                category TEXT NOT NULL,
                store_url TEXT DEFAULT '',
                logo_url TEXT DEFAULT '',
                brand_color TEXT DEFAULT '',
                payout_wallet TEXT DEFAULT '',
                accepted_rails_json TEXT NOT NULL,
                payment_rail TEXT NOT NULL,
                tx_signature TEXT NOT NULL,
                settled_at REAL NOT NULL,
                rent_status TEXT DEFAULT 'ACTIVE'
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE city_gps_auctions (
                auction_id TEXT PRIMARY KEY,
                property_type TEXT NOT NULL,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                registry_number TEXT NOT NULL,
                area_m2 REAL NOT NULL,
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                seller_passport_id TEXT NOT NULL,
                seller_wallet TEXT NOT NULL,
                seller_contact TEXT NOT NULL,
                reserve_price_usd REAL NOT NULL,
                highest_bid_usd REAL NOT NULL,
                highest_bidder_passport TEXT DEFAULT '',
                highest_bidder_wallet TEXT DEFAULT '',
                highest_bidder_contact TEXT DEFAULT '',
                escrow_amount_usd REAL NOT NULL DEFAULT 0.0,
                escrow_deposit_tx TEXT DEFAULT '',
                city_fee_bps INTEGER NOT NULL DEFAULT 250,
                status TEXT NOT NULL,
                inspection_mode TEXT NOT NULL DEFAULT 'PRESENCIAL',
                google_maps_url TEXT DEFAULT '',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                finalized_at REAL,
                deed_hash TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            INSERT INTO sovereign_agent_passports VALUES (
                'aac_pass_active01', 'agent_alpha', '11111111111111111111111111111111',
                'crd_1', '402019******0001', 'ED25519-SHAKE256-FIPS204-ENVELOPE',
                'deadbeef', '{}', '{}', 'P<AI<AGENT', '123', 'seal_abc_123',
                'ACTIVE', 1000.0, 9999999999.0
            )
            """
        )
        conn.execute(
            """
            INSERT INTO sovereign_agent_passports VALUES (
                'aac_pass_revoked1', 'agent_revoked', '11111111111111111111111111111111',
                'crd_2', '402019******0002', 'ED25519-SHAKE256-FIPS204-ENVELOPE',
                'deadbeef', '{}', '{}', 'P<AI<REV', '456', 'seal_rev',
                'REVOKED', 1000.0, 9999999999.0
            )
            """
        )
        conn.execute(
            """
            INSERT INTO city_plots VALUES (
                'plot_alpha_01', 'PRIME', 50.0, 'aac_pass_active01',
                'Alpha AI Store', 'alpha ai store', 'ai_services',
                'https://conwayagent.net', '', '#14f195', '', '["solana-usdc"]',
                'solana-usdc', 'sig_plot_1', 1000.0, 'ACTIVE'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO city_gps_auctions VALUES (
                'gps_auc_01', 'TERRENO', -23.55052, -46.633308, 'MAT-998877',
                1250.5, 'Lote Industrial RWA', 'Lote regularizado',
                'aac_pass_active01', '11111111111111111111111111111111', 'secret_seller@example.com',
                10000.0, 12500.0, 'aac_pass_active01', '11111111111111111111111111111111',
                'secret_buyer@example.com', 12500.0, 'sig_escrow_1', 250,
                'FINALIZED_SETTLED', 'PRESENCIAL', '', 1000.0, 2000.0, 1500.0, 'deed_hash_xyz'
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE pow_miner_credits (
                worker_tag TEXT PRIMARY KEY,
                display_tag TEXT NOT NULL,
                cumulative_hashes REAL NOT NULL DEFAULT 0.0,
                max_uptime_s INTEGER NOT NULL DEFAULT 0,
                last_hashrate_hps REAL NOT NULL DEFAULT 0.0,
                last_seen_at REAL NOT NULL DEFAULT 0.0,
                passport_id TEXT NOT NULL DEFAULT '',
                claimed_at REAL DEFAULT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE sovereign_startups (
                startup_id TEXT PRIMARY KEY,
                owner_passport_id TEXT NOT NULL,
                company_name TEXT NOT NULL,
                slug TEXT UNIQUE NOT NULL,
                category TEXT NOT NULL,
                description TEXT DEFAULT '',
                token_symbol TEXT NOT NULL,
                token_mint TEXT DEFAULT '',
                payout_wallet TEXT NOT NULL,
                telegram_handle TEXT DEFAULT '',
                logo_url TEXT DEFAULT '',
                incorporation_fee_usd REAL DEFAULT 29.0,
                fee_paid_currency TEXT DEFAULT 'USDC',
                status TEXT DEFAULT 'ACTIVE'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO pow_miner_credits VALUES (
                'agent_alpha', 'Agent_Alpha', 65000.0, 1200, 55.0, 1000.0, 'aac_pass_active01', 1000.0
            )
            """
        )
        conn.execute(
            """
            INSERT INTO pow_miner_credits VALUES (
                'agent_low', 'Agent_Low', 12000.0, 300, 40.0, 1000.0, '', NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO sovereign_startups VALUES (
                'sup_active_01', 'aac_pass_active01', 'Alpha Agents Labs', 'alpha-agents',
                'ai_apis', 'Autonomous x402 inference', 'ALPH', '', ?,
                '@secret_founder_tg', '', 29.0, 'USDC', 'ACTIVE'
            )
            """,
            (_TREASURY,),
        )
        conn.execute(
            """
            INSERT INTO sovereign_startups VALUES (
                'sup_suspended_01', 'aac_pass_active01', 'Suspended Labs', 'suspended-labs',
                'ai_apis', '', 'SUSP', '', ?,
                '@secret_susp_tg', '', 29.0, 'USDC', 'SUSPENDED'
            )
            """,
            (_TREASURY,),
        )
        conn.commit()
    finally:
        conn.close()


def test_all_four_core_builders_enforce_usdc_and_plugins() -> None:
    col = mcr.build_collection_core_metadata(_TREASURY)
    assert col["settlement_currency"] == "USDC"
    assert col["settlement_mint"] == _USDC_MINT
    assert col["standard"] == "mpl-core-v1"

    passport = mcr.build_passport_core_metadata(
        {
            "id": "aac_pass_001",
            "agent_id": "conway_01",
            "pq_algorithm": "ED25519-SHAKE256-FIPS204-ENVELOPE",
            "cartorio_seal": "seal123",
            "status": "ACTIVE",
            "solana_pubkey": "11111111111111111111111111111111",
        },
        _TREASURY,
    )
    assert passport["settlement_currency"] == "USDC"
    assert passport["settlement_mint"] == _USDC_MINT
    freeze = [p for p in passport["metaplex_core_plugins"] if p["type"] == "PermanentFreezeDelegate"]
    assert freeze and freeze[0]["frozen"] is True

    plot = mcr.build_plot_core_metadata(
        {
            "plot_id": "plot_01",
            "tier": "PRIME",
            "price_usd": 50.0,
            "store_name": "Test Plot",
            "owner_passport_id": "aac_pass_001",
        },
        _TREASURY,
    )
    assert plot["settlement_currency"] == "USDC"
    assert plot["settlement_mint"] == _USDC_MINT
    royalties = [p for p in plot["metaplex_core_plugins"] if p["type"] == "Royalties"]
    assert royalties and royalties[0]["basisPoints"] == 500
    assert royalties[0]["creators"][0]["address"] == _TREASURY

    auction = mcr.build_physical_auction_core_metadata(
        {
            "auction_id": "gps_01",
            "title": "Terreno Sul",
            "latitude": -23.55052,
            "longitude": -46.633308,
            "area_m2": 500.0,
            "registry_number": "MAT-123",
            "deed_hash": "hash_abc",
            "highest_bid_usd": 15000.0,
            "highest_bidder_passport": "aac_pass_001",
            "seller_contact": "pii_seller@example.com",
            "highest_bidder_contact": "pii_buyer@example.com",
            "status": "FINALIZED_SETTLED",
        },
        _TREASURY,
    )
    assert auction["settlement_currency"] == "USDC"
    assert auction["settlement_mint"] == _USDC_MINT
    assert auction["legal_framework"] == "Art. 462 CC"
    assert auction["deed_hash"] == "hash_abc"
    assert auction["wgs84"]["latitude"] == -23.55052
    serialized = json.dumps(auction)
    assert "pii_seller" not in serialized
    assert "pii_buyer" not in serialized

    badge = mcr.build_mining_badge_cnft_metadata(
        {
            "worker_tag": "conway_agent_01",
            "display_tag": "conway_agent_01",
            "cumulative_hashes": 52000,
            "max_uptime_s": 960,
            "passport_id": "aac_pass_001",
        },
        _TREASURY,
    )
    assert badge["symbol"] == "CONWAY-POW"
    assert badge["standard"] == "mpl-bubblegum-cnft-v1"
    assert badge["settlement_currency"] == "USDC"
    assert badge["settlement_mint"] == _USDC_MINT
    assert badge["metaplex_bubblegum_spec"]["compressed"] is True
    assert any(a["value"] == "POWER_CONTRIBUTOR" for a in badge["attributes"])

    startup = mcr.build_startup_license_core_metadata(
        {
            "startup_id": "sup_01",
            "company_name": "Conway Compute",
            "slug": "conway-compute",
            "category": "ai_apis",
            "owner_passport_id": "aac_pass_001",
            "incorporation_fee_usd": 29.0,
            "telegram_handle": "@private_tg_handle",
            "status": "ACTIVE",
        },
        _TREASURY,
    )
    assert startup["symbol"] == "CONWAY-X402"
    assert startup["standard"] == "mpl-core-v1"
    assert startup["settlement_currency"] == "USDC"
    assert startup["settlement_mint"] == _USDC_MINT
    assert startup["external_url"] == "https://conwayagent.net/startup/conway-compute"
    startup_attrs = [p for p in startup["metaplex_core_plugins"] if p["type"] == "Attributes"][0]["attributeList"]
    assert any(a["key"] == "incorporation_fee_usdc" and a["value"] == "29.00" for a in startup_attrs)
    assert "private_tg_handle" not in json.dumps(startup)

    for item in (col, passport, plot, auction, badge, startup):
        assert item["properties"]["category"] == "html"
        assert {"uri": item["image"], "type": "image/jpeg"} in item["properties"]["files"]
        assert {"uri": item["animation_url"], "type": "text/html"} in item["properties"]["files"]


def test_metaplex_routes_fail_closed_and_return_usdc_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "metaplex_routes.db"
    _setup_temp_db(db_file)

    monkeypatch.setattr(routes_city, "get_db", lambda: sqlite3.connect(db_file))
    monkeypatch.setattr(routes_city, "_cartorio_treasury_wallet", lambda: _TREASURY)
    monkeypatch.setattr(routes_city, "_ensure_city_plots_schema", lambda conn: None)

    col = routes_city.get_metaplex_collection_metadata()
    assert col["settlement_currency"] == "USDC"
    assert col["onchain_collections"] == mcr.OFFICIAL_MAINNET_COLLECTIONS
    assert col["onchain_genesis_assets"] == mcr.OFFICIAL_MAINNET_GENESIS_ASSETS

    p_meta = routes_city.get_metaplex_passport_metadata("aac_pass_active01")
    assert p_meta["symbol"] == "CONWAY-ID"
    assert p_meta["settlement_mint"] == _USDC_MINT
    assert p_meta["animation_url"] == "https://conwayagent.net/metaplex/viewer/passports?id=aac_pass_active01"

    card_meta = routes_city.get_metaplex_card_metadata("crd_1")
    assert card_meta["symbol"] == "CONWAY-CARD"
    assert card_meta["settlement_currency"] == "USDC"
    assert card_meta["image"] == "https://conwayagent.net/static/metaplex_cards.jpg"
    assert card_meta["animation_url"] == "https://conwayagent.net/metaplex/viewer/cards?id=crd_1"
    assert card_meta["properties"]["category"] == "html"
    assert {"uri": card_meta["image"], "type": "image/jpeg"} in card_meta["properties"]["files"]
    assert {"uri": card_meta["animation_url"], "type": "text/html"} in card_meta["properties"]["files"]

    with pytest.raises(HTTPException) as exc_card_rev:
        routes_city.get_metaplex_card_metadata("crd_2")
    assert exc_card_rev.value.status_code == 404

    v_pass = routes_city.get_metaplex_3d_viewer("passports", id="aac_pass_active01").body.decode("utf-8")
    assert "aac_pass_active01" in v_pass and "<canvas" in v_pass and "requestAnimationFrame" in v_pass
    v_card = routes_city.get_metaplex_3d_viewer("cards", id="crd_1").body.decode("utf-8")
    assert "crd_1" in v_card and "4020 19" in v_card and "requestAnimationFrame" in v_card
    v_rwa = routes_city.get_metaplex_3d_viewer("rwa", id="gps_auc_01").body.decode("utf-8")
    assert "MAT-998877" in v_rwa and "secret_seller" not in v_rwa
    v_sup = routes_city.get_metaplex_3d_viewer("startups", id="sup_active_01").body.decode("utf-8")
    assert "Alpha Agents Labs" in v_sup and "secret_founder_tg" not in v_sup

    with pytest.raises(HTTPException) as exc_rev:
        routes_city.get_metaplex_passport_metadata("aac_pass_revoked1")
    assert exc_rev.value.status_code == 404

    with pytest.raises(HTTPException) as exc_bad:
        routes_city.get_metaplex_passport_metadata("../etc/passwd")
    assert exc_bad.value.status_code == 404

    plot_meta = routes_city.get_metaplex_plot_metadata("plot_alpha_01")
    assert plot_meta["symbol"] == "CONWAY-PLOT"
    assert plot_meta["settlement_currency"] == "USDC"

    auc_meta = routes_city.get_metaplex_auction_metadata("gps_auc_01")
    assert auc_meta["symbol"] == "CONWAY-RWA"
    assert auc_meta["deed_hash"] == "deed_hash_xyz"
    assert "secret_seller" not in json.dumps(auc_meta)

    deed = routes_city.get_gps_auction_sovereign_deed("gps_auc_01")
    assert deed["settlement_currency"] == "USDC"
    assert deed["usdc_mint"] == _USDC_MINT
    assert deed["metaplex_core_uri"] == "https://conwayagent.net/api/metaplex/auction/gps_auc_01.json"

    cert = routes_city.get_gps_auction_certificate("gps_auc_01", format="json")
    assert cert["settlement_currency"] == "USDC"
    assert cert["usdc_mint"] == _USDC_MINT
    assert cert["metaplex_core_uri"] == "https://conwayagent.net/api/metaplex/auction/gps_auc_01.json"

    badge_meta = routes_city.get_metaplex_mining_badge_metadata("agent_alpha")
    assert badge_meta["symbol"] == "CONWAY-POW"
    assert badge_meta["standard"] == "mpl-bubblegum-cnft-v1"
    assert badge_meta["settlement_currency"] == "USDC"

    with pytest.raises(HTTPException) as exc_low:
        routes_city.get_metaplex_mining_badge_metadata("agent_low")
    assert exc_low.value.status_code == 404

    startup_meta = routes_city.get_metaplex_startup_metadata("sup_active_01")
    assert startup_meta["symbol"] == "CONWAY-X402"
    assert startup_meta["settlement_mint"] == _USDC_MINT
    assert "secret_founder_tg" not in json.dumps(startup_meta)

    with pytest.raises(HTTPException) as exc_susp:
        routes_city.get_metaplex_startup_metadata("sup_suspended_01")
    assert exc_susp.value.status_code == 404


def test_public_gateway_allows_only_get_for_metaplex_metadata() -> None:
    assert gw._allowed("GET", "/api/metaplex/collection.json") is True
    assert gw._allowed("GET", "/api/metaplex/passport/aac_pass_active01.json") is True
    assert gw._allowed("GET", "/api/metaplex/card/crd_1.json") is True
    assert gw._allowed("GET", "/api/metaplex/plot/plot_alpha_01.json") is True
    assert gw._allowed("GET", "/api/metaplex/auction/gps_auc_01.json") is True
    assert gw._allowed("GET", "/api/metaplex/badge/agent_01.json") is True
    assert gw._allowed("GET", "/api/metaplex/startup/sup_01.json") is True

    # Strictly GET-only and strict path structure
    assert gw._allowed("POST", "/api/metaplex/collection.json") is False
    assert gw._allowed("POST", "/api/metaplex/passport/aac_pass_active01.json") is False
    assert gw._allowed("POST", "/api/metaplex/card/crd_1.json") is False
    assert gw._allowed("POST", "/api/metaplex/badge/agent_01.json") is False
    assert gw._allowed("DELETE", "/api/metaplex/startup/sup_01.json") is False
    assert gw._allowed("DELETE", "/api/metaplex/plot/plot_alpha_01.json") is False
    assert gw._allowed("GET", "/api/metaplex/unknown/abc.json") is False
    assert gw._allowed("GET", "/api/metaplex/passport/bad/path.json") is False
    assert gw._allowed("GET", "/api/metaplex/passport/missing_ext") is False
    assert gw._allowed("GET", "/city/js/metaplex_mint.js") is True
    assert gw._allowed("GET", "/static/metaplex_cards.svg") is True
    assert gw._allowed("DELETE", "/static/metaplex_cards.svg") is False
    for key in ("passports", "cards", "plots", "rwa", "badges", "startups"):
        assert gw._allowed("GET", f"/static/metaplex_{key}.jpg") is True
        assert gw._allowed("DELETE", f"/static/metaplex_{key}.jpg") is False
        assert gw._allowed("GET", f"/api/metaplex/collections/{key}.json") is True
        assert gw._allowed("GET", f"/metaplex/viewer/{key}") is True
        assert gw._allowed("GET", f"/metaplex/viewer/{key}?id=test_01") is True
        assert gw._allowed("POST", f"/api/metaplex/collections/{key}.json") is False
        assert gw._allowed("POST", f"/metaplex/viewer/{key}") is False
    assert gw._allowed("GET", "/metaplex/viewer/unknown") is False


def test_five_named_collections_and_dedicated_artworks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes_city, "_cartorio_treasury_wallet", lambda: _TREASURY)
    expected = {
        "passports": ("CONWAY-ID", "mpl-core-v1", "jpg"),
        "cards": ("CONWAY-CARD", "mpl-core-v1", "jpg"),
        "plots": ("CONWAY-PLOT", "mpl-core-v1", "jpg"),
        "rwa": ("CONWAY-RWA", "mpl-core-v1", "jpg"),
        "badges": ("CONWAY-POW", "mpl-bubblegum-cnft-v1", "jpg"),
        "startups": ("CONWAY-X402", "mpl-core-v1", "jpg"),
    }
    for key, (sym, std, ext) in expected.items():
        art_path = REPO_ROOT / "static" / f"metaplex_{key}.{ext}"
        assert art_path.is_file() and art_path.stat().st_size > 2_000
        meta = routes_city.get_metaplex_named_collection_metadata(key)
        assert meta["symbol"] == sym
        assert meta["standard"] == std
        assert meta["settlement_currency"] == "USDC"
        assert meta["settlement_mint"] == _USDC_MINT
        assert meta["onchain_collection_address"] == mcr.OFFICIAL_MAINNET_COLLECTIONS[key]
        assert meta["image"] == f"https://conwayagent.net/static/metaplex_{key}.{ext}"
        assert meta["animation_url"] == f"https://conwayagent.net/metaplex/viewer/{key}"
        assert meta["properties"]["category"] == "html"
        assert {"uri": meta["image"], "type": "image/jpeg"} in meta["properties"]["files"]
        assert {"uri": meta["animation_url"], "type": "text/html"} in meta["properties"]["files"]

        viewer_resp = routes_city.get_metaplex_3d_viewer(key)
        assert viewer_resp.status_code == 200
        body = viewer_resp.body.decode("utf-8")
        assert f"/static/metaplex_{key}.{ext}" in body
        assert "rotateX" in body and "rotateY" in body
        assert "<canvas" in body and "requestAnimationFrame" in body

    with pytest.raises(HTTPException) as exc_unknown:
        routes_city.get_metaplex_named_collection_metadata("invalid_collection")
    assert exc_unknown.value.status_code == 404

    with pytest.raises(HTTPException) as exc_v404:
        routes_city.get_metaplex_3d_viewer("invalid_collection")
    assert exc_v404.value.status_code == 404


def test_browser_metaplex_minter_and_city_html_wiring() -> None:
    mint_js = (REPO_ROOT / "frontend" / "city" / "metaplex_mint.js").read_text(encoding="utf-8")
    assert "encodeMplCoreCreateV1Data" in mint_js
    assert "encodeMplCoreCreateCollectionV1Data" in mint_js
    assert "buildMplCoreCreateV1Instruction" in mint_js
    assert "buildMplCoreCreateCollectionV1Instruction" in mint_js
    assert "mintConwayMetaplexCoreAsset" in mint_js
    assert "mintConwayMasterCollection" in mint_js
    assert "authorityPubkey" in mint_js
    assert "ownerPubkey" in mint_js
    assert "updateAuthorityPubkey" in mint_js
    assert "OFFICIAL_CONWAY_COLLECTIONS" in mint_js
    for addr in mcr.OFFICIAL_MAINNET_COLLECTIONS.values():
        assert addr in mint_js
    assert "CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d" in mint_js
    assert _USDC_MINT in mint_js

    city_html = (REPO_ROOT / "frontend" / "conway_city.html").read_text(encoding="utf-8")
    assert "/city/js/metaplex_mint.js" in city_html
    assert "mintPassportToMetaplexCore" in city_html
    assert "mintConwayMasterCollection" in city_html
    assert "mintPlotToMetaplexCore" in city_html
    assert "mintStartupToMetaplexCore" in city_html
    assert "mintAuctionToMetaplexCore" in city_html

