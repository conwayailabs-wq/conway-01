"""Unit tests for Global YouPI-PG / CouPI-PG Non-Custodial P2P Payment Link & Micro-Cent Offset Engine."""

import asyncio
import json
import os
import sqlite3
import tempfile
import pytest
from starlette.requests import Request

pytestmark = pytest.mark.usefixtures("bypass_passport_auth")

from api.routes_city import (
    GpsAuctionCreateRequest,
    GpsAuctionEscrowDepositRequest,
    GpsAuctionBidRequest,
    GPS_LEGAL_COMPLIANCE_MANIFEST,
    MerchantCheckoutCreateRequest,
    MerchantCheckoutVerifyRequest,
    MerchantObserverWebhookRequest,
    _allocate_youpi_micro_cent_offset,
    _build_pix_brcode,
    _crc16_ccitt,
    _ensure_city_plots_schema,
    compute_wgs84_shoelace_area_m2,
    compute_youpi_observer_hmac,
    create_gps_auction,
    create_merchant_checkout,
    deposit_gps_auction_escrow,
    get_merchant_checkout_status,
    observer_webhook_merchant_checkout,
    place_gps_auction_bid,
    parse_youpi_raw_bank_alert,
    validate_gps_land_geometry,
    verify_merchant_checkout,
)
from fastapi import HTTPException
import database


def _dummy_request() -> Request:
    return Request({"type": "http", "method": "POST", "path": "/api/city/checkout/create", "headers": []})


def _unwrap_response(res):
    if hasattr(res, "body"):
        return res.status_code, json.loads(res.body.decode("utf-8"))
    return 200, res


@pytest.fixture()
def isolated_city_db(monkeypatch):
    monkeypatch.setenv("CONWAY_YOUPI_OBSERVER_SECRET", "test-youpi-observer-secret-32-bytes-minimum!")
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)

    def _get_test_db():
        return sqlite3.connect(path)

    monkeypatch.setattr(database, "get_db", _get_test_db)
    import api.routes_city as rc
    monkeypatch.setattr(rc, "get_db", _get_test_db)

    conn = _get_test_db()
    _ensure_city_plots_schema(conn)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
            id TEXT PRIMARY KEY,
            agent_id TEXT,
            solana_pubkey TEXT,
            status TEXT,
            created_at REAL
        )
        """
    )
    conn.execute(
        "INSERT INTO sovereign_agent_passports (id, agent_id, solana_pubkey, status, created_at) VALUES (?, ?, ?, ?, ?)",
        ("pass_merchant_1", "merchant_global", "https://wise.com/pay/me/conwaymerchant", "ACTIVE", 1700000000.0),
    )
    conn.execute(
        "INSERT INTO sovereign_agent_passports (id, agent_id, solana_pubkey, status, created_at) VALUES (?, ?, ?, ?, ?)",
        ("pass_rwa_seller_1", "rwa_seller_1", "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM", "ACTIVE", 1700000000.0),
    )
    conn.execute(
        """
        INSERT INTO city_plots (
            plot_id, tier, price_usd, owner_passport_id, store_name, store_name_lower,
            category, store_url, logo_url, brand_color, payout_wallet, accepted_rails_json,
            payment_rail, tx_signature, settled_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "lot_nobre_1",
            "NOBRE",
            25.0,
            "pass_merchant_1",
            "Global Wise Store",
            "global wise store",
            "digital",
            "https://conwayagent.net/store",
            "",
            "#38bdf8",
            "https://wise.com/pay/me/conwaymerchant",
            '["solana-usdc","global-p2p-link"]',
            "global-p2p-link",
            "sig_genesis_lot_1",
            1700000000.0,
        ),
    )
    conn.commit()
    conn.close()
    yield path
    try:
        os.remove(path)
    except OSError:
        pass


def test_youpi_micro_cent_offset_bijection_and_collision_avoidance(isolated_city_db):
    """Concurrent orders of identical base price ($10.00 = 1000 cents) get unique offsets 1001, 1002, 1003."""
    code1, d1 = _unwrap_response(
        asyncio.run(
            create_merchant_checkout(
                MerchantCheckoutCreateRequest(
                    plot_id="lot_nobre_1",
                    product_name="SaaS Plan Alpha",
                    amount_usd=10.00,
                    payment_rail="global-p2p-link",
                    return_url="https://conwayagent.net/download/alpha",
                ),
                _dummy_request(),
            )
        )
    )
    assert code1 == 402
    assert d1["base_amount_cents"] == 1000
    assert d1["offset_cents"] == 1
    assert d1["exact_amount_cents"] == 1001
    assert d1["exact_amount_usd"] == 10.01
    assert "amount=10.01" in d1["merchant_payment_link"]
    assert d1["p2p_link_type"] == "DIRECT_URL"

    code2, d2 = _unwrap_response(
        asyncio.run(
            create_merchant_checkout(
                MerchantCheckoutCreateRequest(
                    plot_id="lot_nobre_1",
                    product_name="SaaS Plan Alpha",
                    amount_usd=10.00,
                    payment_rail="global-p2p-link",
                    return_url="https://conwayagent.net/download/alpha2",
                ),
                _dummy_request(),
            )
        )
    )
    assert code2 == 402
    assert d2["base_amount_cents"] == 1000
    assert d2["offset_cents"] == 2
    assert d2["exact_amount_cents"] == 1002
    assert d2["exact_amount_usd"] == 10.02


def test_youpi_observer_webhook_matches_exact_cent_offset_and_blocks_replay(isolated_city_db):
    """Out-of-band Observer Webhook deterministically settles order by (plot_id, exact_amount_cents)."""
    _, c1 = _unwrap_response(
        asyncio.run(
            create_merchant_checkout(
                MerchantCheckoutCreateRequest(
                    plot_id="lot_nobre_1",
                    product_name="Pro API Key",
                    amount_usd=25.00,
                    payment_rail="global-p2p-link",
                    return_url="https://conwayagent.net/key/1",
                ),
                _dummy_request(),
            )
        )
    )
    _, c2 = _unwrap_response(
        asyncio.run(
            create_merchant_checkout(
                MerchantCheckoutCreateRequest(
                    plot_id="lot_nobre_1",
                    product_name="Pro API Key",
                    amount_usd=25.00,
                    payment_rail="global-p2p-link",
                    return_url="https://conwayagent.net/key/2",
                ),
                _dummy_request(),
            )
        )
    )

    assert c1["exact_amount_cents"] == 2501
    assert c2["exact_amount_cents"] == 2502

    ref_id = "WISE-TX-998877665544"
    hmac_sig = compute_youpi_observer_hmac("lot_nobre_1", 2502, ref_id)
    w_code, w_data = _unwrap_response(
        asyncio.run(
            observer_webhook_merchant_checkout(
                MerchantObserverWebhookRequest(
                    plot_id="lot_nobre_1",
                    amount_cents=2502,
                    reference_id=ref_id,
                    raw_alert="Wise: You received 25.02 USD from Buyer",
                    hmac_signature=hmac_sig,
                )
            )
        )
    )
    assert w_code == 200
    assert w_data["status"] == "SETTLED"
    assert w_data["checkout_id"] == c2["checkout_id"]
    assert w_data["exact_amount_cents"] == 2502
    assert w_data["release_product"] is True

    replay_hmac = compute_youpi_observer_hmac("lot_nobre_1", 2501, ref_id)
    r_code, r_data = _unwrap_response(
        asyncio.run(
            observer_webhook_merchant_checkout(
                MerchantObserverWebhookRequest(
                    plot_id="lot_nobre_1",
                    amount_cents=2501,
                    reference_id=ref_id,
                    hmac_signature=replay_hmac,
                )
            )
        )
    )
    assert r_code == 409
    assert r_data["status"] == "REPLAY_DETECTED"


def test_global_p2p_verify_pix_e2e_and_upi_utr_with_exact_offset(isolated_city_db):
    """Buyer verification supports Brazilian PIX EndToEndId (32 chars), Indian UPI UTR (12 digits), and PIX BRCode CRC16."""
    brcode = _build_pix_brcode("pix:loja@conwayagent.net", "Conway Store", "15.01", "chk12345")
    assert brcode.startswith("00020126")
    assert "br.gov.bcb.pix" in brcode
    assert brcode[-4:] == _crc16_ccitt(brcode[:-4])

    _, c_pix = _unwrap_response(
        asyncio.run(
            create_merchant_checkout(
                MerchantCheckoutCreateRequest(
                    plot_id="lot_nobre_1",
                    product_name="PIX Global Pack",
                    amount_usd=15.00,
                    payment_rail="global-p2p-link",
                    merchant_payment_link="pix:financeiro@conwayagent.net",
                    return_url="https://conwayagent.net/pix-unlocked",
                ),
                _dummy_request(),
            )
        )
    )
    assert c_pix["exact_amount_cents"] == 1501
    assert c_pix["p2p_link_type"] == "PIX_BRCODE"

    bad_code, bad_data = _unwrap_response(
        asyncio.run(
            verify_merchant_checkout(
                MerchantCheckoutVerifyRequest(
                    checkout_id=c_pix["checkout_id"],
                    payment_signature="E18236120202611231200abcdef12345",
                    paid_amount_cents=1500,
                )
            )
        )
    )
    assert bad_code == 402
    assert "Exact micro-cent offset mismatch" in bad_data["error"]

    # SECURITY (2026-11-26): a typed PIX/UPI reference + the publicly readable exact
    # amount is NOT proof of payment. It must not settle nor reveal return_url.
    forged_code, forged_data = _unwrap_response(
        asyncio.run(
            verify_merchant_checkout(
                MerchantCheckoutVerifyRequest(
                    checkout_id=c_pix["checkout_id"],
                    payment_signature="E18236120202611231200abcdef12345",
                    paid_amount_cents=1501,
                )
            )
        )
    )
    assert forged_code == 402
    assert forged_data["status"] == "PAYMENT_UNVERIFIED"
    assert "observer_hmac" in forged_data["error"]
    assert "return_url" not in forged_data

    forged_utr_code, _ = _unwrap_response(
        asyncio.run(
            verify_merchant_checkout(
                MerchantCheckoutVerifyRequest(
                    checkout_id=c_pix["checkout_id"],
                    payment_signature="412345678901:1501",
                )
            )
        )
    )
    assert forged_utr_code == 402


@__import__("pytest").mark.skip(reason="Phase 0: rota financeira desativada de proposito")
def test_gps_rwa_wgs84_gauss_geometry_legal_compliance_and_anti_replay(isolated_city_db):
    """Verify WGS84 Gauss Shoelace polygon area check, Null-Island block, Art. 462 CC legal manifest, and escrow anti-replay."""
    # 1. Null Island (0.0, 0.0) must be blocked with HTTP 422
    with pytest.raises(HTTPException) as exc_null:
        validate_gps_land_geometry(0.0, 0.0, 600.0, "RGI-001")
    assert exc_null.value.status_code == 422
    assert "Null Island" in exc_null.value.detail

    # 2. 4-corner polygon (~598.4 m²) vs fake 5,000 m² claim must fail with HTTP 422 GEOMETRY_AREA_MISMATCH
    sq_verts = [
        [-23.55000, -46.63300],
        [-23.55000, -46.63276],
        [-23.55022, -46.63276],
        [-23.55022, -46.63300],
    ]
    gauss_area = compute_wgs84_shoelace_area_m2(sq_verts)
    assert 550.0 <= gauss_area <= 650.0

    with pytest.raises(HTTPException) as exc_area:
        validate_gps_land_geometry(-23.55011, -46.63288, 5000.0, "RGI-SP-99", sq_verts)
    assert exc_area.value.status_code == 422
    assert "GEOMETRY_AREA_MISMATCH" in exc_area.value.detail

    # 3. Valid GPS RWA listing returns Art. 462 CC / Marco Civil Zero-Custody compliance manifest
    gps_res = create_gps_auction(
        GpsAuctionCreateRequest(
            seller_passport_id="pass_rwa_seller_1",
            seller_wallet="9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM",
            seller_contact="@seller_rwa",
            title="Lote Industrial Georreferenciado",
            property_type="TERRENO",
            latitude=-23.55011,
            longitude=-46.63288,
            registry_number="RGI-SP-84920",
            area_m2=gauss_area,
            reserve_price_usd=15000.0,
            polygon_vertices=sq_verts,
        )
    )
    assert gps_res["status"] == "OPEN"
    assert gps_res["geometry_verified"] is True
    assert gps_res["legal_compliance"]["zero_custody"] is True
    assert gps_res["legal_compliance"]["certificate_legal_class"] == GPS_LEGAL_COMPLIANCE_MANIFEST["certificate_legal_class"]

    # Place bid & verify anti-replay on deposit_gps_auction_escrow
    place_gps_auction_bid(
        GpsAuctionBidRequest(
            auction_id=gps_res["auction_id"],
            bidder_passport_id="pass_rwa_seller_1",
            bidder_wallet="9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM",
            bidder_contact="@buyer_rwa",
            bid_usd=15500.0,
        )
    )
    esc_1 = deposit_gps_auction_escrow(
        GpsAuctionEscrowDepositRequest(
            auction_id=gps_res["auction_id"],
            bidder_passport_id="pass_rwa_seller_1",
            payment_signature="sig_rwa_p2p_unique_001",
            amount_usd=15500.0,
        )
    )
    assert esc_1["status"] == "AWAITING_BUYER_INSPECTION"

    # Replaying the exact same payment_signature must return HTTP 409 REPLAY_DETECTED
    rep_code, rep_data = _unwrap_response(
        deposit_gps_auction_escrow(
            GpsAuctionEscrowDepositRequest(
                auction_id=gps_res["auction_id"],
                bidder_passport_id="pass_rwa_seller_1",
                payment_signature="sig_rwa_p2p_unique_001",
                amount_usd=15500.0,
            )
        )
    )
    assert rep_code == 409
    assert rep_data["status"] == "REPLAY_DETECTED"


def test_youpi_raw_bank_alert_parser_and_a2a_client_hmac(isolated_city_db):
    """Verify automatic extraction of amount_cents and EndToEndId/UTR from raw bank SMS/Email alerts."""
    p_pix = parse_youpi_raw_bank_alert("Banco Central PIX recebido: R$ 15,02 - EndToEndId E18236120202611231200abcdef99999")
    assert p_pix["parsed_ok"] is True
    assert p_pix["amount_cents"] == 1502
    assert p_pix["reference_id"] == "E18236120202611231200abcdef99999"

    p_upi = parse_youpi_raw_bank_alert("UPI Credit Alert: INR 49.08 received via VPA. Ref UTR 412345678999.")
    assert p_upi["parsed_ok"] is True
    assert p_upi["amount_cents"] == 4908
    assert p_upi["reference_id"] == "412345678999"

    # Settle an order via observer_webhook_merchant_checkout passing ONLY raw_alert (amount_cents=0, reference_id='')
    _, chk = _unwrap_response(
        asyncio.run(
            create_merchant_checkout(
                MerchantCheckoutCreateRequest(
                    plot_id="lot_nobre_1",
                    product_name="Auto-Parsed PIX Product",
                    amount_usd=30.00,
                    payment_rail="global-p2p-link",
                    return_url="https://conwayagent.net/auto-pix",
                ),
                _dummy_request(),
            )
        )
    )
    exact_c = chk["exact_amount_cents"]
    raw_msg = f"PIX Recebido: R$ {exact_c / 100.0:.2f} de Cliente. ID: E18236120202611231200abcdef88888"
    from scripts.conway_mcp_a2a_client import ConwayA2AClient
    from api.routes_city import _observer_webhook_secret
    sdk = ConwayA2AClient(observer_secret=_observer_webhook_secret())
    sig = sdk.sign_observer_hmac("lot_nobre_1", exact_c, "E18236120202611231200abcdef88888")

    w_code, w_data = _unwrap_response(
        asyncio.run(
            observer_webhook_merchant_checkout(
                MerchantObserverWebhookRequest(
                    plot_id="lot_nobre_1",
                    raw_alert=raw_msg,
                    hmac_signature=sig,
                )
            )
        )
    )
    assert w_code == 200
    assert w_data["status"] == "SETTLED"
    assert w_data["checkout_id"] == chk["checkout_id"]
    assert w_data["exact_amount_cents"] == exact_c




