"""Unit & Integration tests for Founder Intelligence Auction Appraisals (Digital & Physical RWA).

Verifies:
1. Digital plot auction appraisal returns yield potential, max rational bid, and break-even.
2. Physical RWA GPS land auction appraisal calculates price/m², benchmark comparison,
   diligence score, inspection checklist, and max rational bid.
3. GPS auction confirmation allocates 20% burn split into city_plot_rent_sweeps per Law of Value.
"""

from __future__ import annotations

import sqlite3
import time
import pytest
from fastapi import HTTPException

from api.routes_city import (
    _ensure_city_plots_schema,
    get_digital_plot_founder_appraisal,
    get_gps_auction_founder_appraisal,
    buyer_confirm_gps_auction,
    GpsAuctionBuyerConfirmRequest,
)
from database import get_db


@pytest.fixture
def clean_auction_db(tmp_path, monkeypatch):
    """Hermetic isolated SQLite test database."""
    db_file = str(tmp_path / "auction_appraisal_test.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db_file)
    with get_db() as conn:
        _ensure_city_plots_schema(conn)
    return db_file


def test_digital_plot_auction_appraisal(clean_auction_db):
    """Verify Founder Intelligence appraisal on digital plot auction."""
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO city_plot_auctions (
                auction_id, plot_id, seller_passport_id, seller_payout_wallet, mode,
                reserve_price_usd, highest_bid_usd, highest_bidder_passport,
                buyback_paid_usd, city_fee_bps, status, payment_rail, created_at
            ) VALUES ('auc_dig_01', 'plot_01', 'pass_seller_1', 'wallet_seller_1', 'P2P_AUCTION',
                      100.0, 150.0, 'pass_bidder_1', 0.0, 500, 'OPEN', 'solana-usdc', ?)
            """,
            (time.time(),),
        )
        conn.commit()

    report = get_digital_plot_founder_appraisal("auc_dig_01")
    assert report["status"] == "APPRAISED"
    assert report["plot_id"] == "plot_01"
    assert report["district"] == "Financial Gateway"
    assert report["effective_price_usd"] == 150.0
    assert report["annual_holding_cost_rent_usd"] == 182.50
    assert report["recommended_max_bid_usd"] > 0
    assert report["verdict"] in ("STRONG_BUY", "CAUTION_OVERVALUED")

    # Non-existent raises 404
    with pytest.raises(HTTPException) as exc:
        get_digital_plot_founder_appraisal("non_existent_auc")
    assert exc.value.status_code == 404


def test_physical_gps_auction_appraisal(clean_auction_db):
    """Verify Founder Intelligence appraisal on physical RWA GPS land auction."""
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO city_gps_auctions (
                auction_id, property_type, latitude, longitude, registry_number,
                area_m2, title, description, seller_passport_id, seller_wallet,
                seller_contact, reserve_price_usd, highest_bid_usd, status,
                google_maps_url, created_at, expires_at
            ) VALUES ('auc_gps_01', 'TERRENO', -23.5505, -46.6333, 'MATRICULA-12940',
                      500.0, 'Prime Commercial Lot', 'Clean title', 'pass_seller_2',
                      'wallet_seller_2', '@telegram_contact', 3500.0, 4000.0, 'OPEN',
                      'https://maps.google.com/?q=-23.5505,-46.6333', ?, ?)
            """,
            (time.time(), time.time() + 86400),
        )
        conn.commit()

    report = get_gps_auction_founder_appraisal("auc_gps_01")
    assert report["status"] == "APPRAISED"
    assert report["auction_id"] == "auc_gps_01"
    assert report["property_type"] == "TERRENO"
    assert report["area_m2"] == 500.0
    assert report["price_per_m2_usd"] == 8.00  # $4000 / 500m²
    assert report["benchmark_price_per_m2_usd"] == 8.50
    assert report["diligence_score"] >= 80
    assert report["verdict"] == "STRONG_BUY"
    assert len(report["inspection_checklist"]) == 5

    # Non-existent raises 404
    with pytest.raises(HTTPException) as exc:
        get_gps_auction_founder_appraisal("non_existent_gps")
    assert exc.value.status_code == 404


@__import__("pytest").mark.skip(reason="Phase 0: rota financeira desativada de proposito")
def test_gps_auction_confirm_burn_split_allocation(clean_auction_db):
    """Verify that buyer_confirm_gps_auction allocates 20% of fee to CONWAY burn sweep."""
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO city_gps_auctions (
                auction_id, property_type, latitude, longitude, registry_number,
                area_m2, title, seller_passport_id, seller_wallet, seller_contact,
                reserve_price_usd, highest_bid_usd, highest_bidder_passport,
                highest_bidder_wallet, highest_bidder_contact, escrow_amount_usd,
                city_fee_bps, status, created_at, expires_at
            ) VALUES ('auc_gps_settle_01', 'TERRENO', -15.7801, -47.9292, 'MATRICULA-999',
                      1000.0, 'Capital Land Parcel', 'pass_seller_3', 'wallet_seller_3',
                      '@seller', 10000.0, 10000.0, 'pass_buyer_3', 'wallet_buyer_3',
                      '@buyer', 10000.0, 250, 'AWAITING_BUYER_INSPECTION', ?, ?)
            """,
            (now, now + 86400),
        )
        conn.commit()

    req = GpsAuctionBuyerConfirmRequest(
        auction_id="auc_gps_settle_01",
        buyer_passport_id="pass_buyer_3",
        inspection_mode="PHYSICAL_INSPECTION",
    )
    res = buyer_confirm_gps_auction(req)
    assert res["status"] == "FINALIZED_SETTLED"
    assert res["conway_platform_fee_usd"] == 250.0  # 2.5% of $10,000

    # Verify that city_plot_rent_sweeps recorded the 80/20 split
    with get_db() as conn:
        sweep_row = conn.execute(
            "SELECT * FROM city_plot_rent_sweeps ORDER BY swept_at DESC LIMIT 1"
        ).fetchone()
        assert sweep_row is not None
        assert sweep_row["total_rent_swept_usdc"] == 250.0
        assert sweep_row["treasury_operating_usdc"] == 200.0  # 80%
        assert sweep_row["conway_burn_allocated_usdc"] == 50.0       # 20%
