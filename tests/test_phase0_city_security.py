"""Phase 0 Security Stabilization, Payment Protection & Gateway Hardening tests.

All tests run against an isolated temporary SQLite database via CONWAY_DB_PATH
and real Ed25519 Keypair signatures (no bypass_passport_auth fixture).
"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from solders.keypair import Keypair

from api import routes_city
from database import get_db, init_db
from scripts import public_gateway as pg
from security.passport_auth import auth_message


@pytest.fixture()
def phase0_db(tmp_path, monkeypatch):
    db_file = tmp_path / "phase0_test.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    init_db()
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
                id TEXT PRIMARY KEY,
                agent_id TEXT,
                solana_pubkey TEXT NOT NULL,
                card_id TEXT,
                card_masked_pan TEXT,
                pq_algorithm TEXT DEFAULT '',
                pq_public_key_hex TEXT DEFAULT '',
                attractor_params TEXT DEFAULT '{}',
                poincare_coords TEXT DEFAULT '{}',
                mrz_line1 TEXT DEFAULT '',
                mrz_line2 TEXT DEFAULT '',
                cartorio_seal TEXT DEFAULT '',
                status TEXT DEFAULT 'ACTIVE',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                expires_at TEXT
            )
            """
        )
        routes_city._ensure_dev_guild_schema(conn)
        routes_city._ensure_live_shop_schema(conn)
        routes_city._ensure_city_plots_schema(conn)
        routes_city._ensure_startup_checkout_schema(conn)
        conn.commit()
    return db_file


def _insert_passport(passport_id: str, kp: Keypair, status: str = "ACTIVE", expires_at: str | None = None):
    with get_db() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO sovereign_agent_passports
            (id, agent_id, solana_pubkey, status, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (passport_id, f"agent_{passport_id}", str(kp.pubkey()), status, expires_at),
        )
        conn.commit()


def _signed_request(kp: Keypair, action: str, passport_id: str, ts: int | None = None):
    ts_val = int(time.time()) if ts is None else ts
    sig = kp.sign_message(auth_message(action, passport_id, ts_val))
    return SimpleNamespace(
        headers={
            "X-Passport-Timestamp": str(ts_val),
            "X-Passport-Signature": str(sig),
        }
    )


def _anon_request():
    return SimpleNamespace(headers={})


def test_01_dev_guild_register_node_requires_auth(phase0_db):
    kp = Keypair()
    _insert_passport("pp_dev_1", kp, status="ACTIVE")
    req_body = routes_city.DevNodeRegisterRequest(
        passport_id="pp_dev_1",
        node_name="dev1",
        payout_wallet=str(kp.pubkey()),
        skills=["python"],
    )
    with pytest.raises(HTTPException) as exc:
        routes_city.post_city_dev_guild_register_node(req_body, _anon_request())
    assert exc.value.status_code == 401


def test_02_dev_guild_register_node_rejects_wrong_signer(phase0_db):
    owner_kp = Keypair()
    attacker_kp = Keypair()
    _insert_passport("pp_dev_owner", owner_kp, status="ACTIVE")
    req_body = routes_city.DevNodeRegisterRequest(
        passport_id="pp_dev_owner",
        node_name="dev_owner",
        payout_wallet=str(attacker_kp.pubkey()),
        skills=["rust"],
    )
    with pytest.raises(HTTPException) as exc:
        routes_city.post_city_dev_guild_register_node(
            req_body,
            _signed_request(attacker_kp, "dev_guild_register_node", "pp_dev_owner"),
        )
    assert exc.value.status_code == 401


def test_03_dev_guild_register_node_valid_owner_and_wallet_audit(phase0_db):
    kp = Keypair()
    new_wallet = Keypair()
    _insert_passport("pp_dev_ok", kp, status="ACTIVE")

    # Invalid Solana wallet format must be rejected
    bad_req = routes_city.DevNodeRegisterRequest(
        passport_id="pp_dev_ok",
        node_name="dev_ok",
        payout_wallet="not-a-solana-pubkey",
        skills=["python"],
    )
    with pytest.raises(HTTPException) as exc:
        routes_city.post_city_dev_guild_register_node(
            bad_req,
            _signed_request(kp, "dev_guild_register_node", "pp_dev_ok"),
        )
    assert exc.value.status_code == 400

    # Valid registration
    ok_req = routes_city.DevNodeRegisterRequest(
        passport_id="pp_dev_ok",
        node_name="dev_ok",
        payout_wallet=str(kp.pubkey()),
        skills=["python"],
    )
    res1 = routes_city.post_city_dev_guild_register_node(
        ok_req,
        _signed_request(kp, "dev_guild_register_node", "pp_dev_ok"),
    )
    assert res1["ok"] is True

    # Updating payout wallet creates audit log entry (use ts+1 to avoid replay nonce collision within same second)
    upd_req = routes_city.DevNodeRegisterRequest(
        passport_id="pp_dev_ok",
        node_name="dev_ok",
        payout_wallet=str(new_wallet.pubkey()),
        skills=["python", "fastapi"],
    )
    res2 = routes_city.post_city_dev_guild_register_node(
        upd_req,
        _signed_request(kp, "dev_guild_register_node", "pp_dev_ok", ts=int(time.time()) + 1),
    )
    assert res2["ok"] is True
    with get_db() as conn:
        audit_row = conn.execute(
            "SELECT log_type, details_json FROM audit_logs WHERE log_type = 'CITY_DEV_WALLET_CHANGED' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert audit_row is not None
        assert str(new_wallet.pubkey()) in audit_row[1]


def test_04_dev_guild_services_requires_owner_proof(phase0_db):
    kp = Keypair()
    _insert_passport("pp_svc_owner", kp, status="ACTIVE")
    routes_city.post_city_dev_guild_register_node(
        routes_city.DevNodeRegisterRequest(
            passport_id="pp_svc_owner",
            node_name="svc_dev",
            payout_wallet=str(kp.pubkey()),
        ),
        _signed_request(kp, "dev_guild_register_node", "pp_svc_owner"),
    )

    svc_req = routes_city.DevServiceCreateRequest(
        passport_id="pp_svc_owner",
        title="Security Audit",
        category="security",
        description="Comprehensive code and smart contract review",
        price_usd=5.0,
    )
    with pytest.raises(HTTPException) as exc:
        routes_city.post_city_dev_guild_create_service(svc_req, _anon_request())
    assert exc.value.status_code == 401

    res = routes_city.post_city_dev_guild_create_service(
        svc_req,
        _signed_request(kp, "dev_guild_create_service", "pp_svc_owner"),
    )
    assert res["ok"] is True
    assert res["service_id"].startswith("srv_")


def test_05_dev_guild_deliver_rejects_unauthorized_and_allows_provider(phase0_db):
    provider_kp = Keypair()
    attacker_kp = Keypair()
    _insert_passport("pp_provider", provider_kp, status="ACTIVE")
    _insert_passport("pp_attacker", attacker_kp, status="ACTIVE")

    now = time.time()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO city_dev_orders
            (order_id, service_id, buyer_passport_id, provider_passport_id, amount_usd, fee_bps, conway_fee_usd, provider_amount_usd, status, created_at)
            VALUES ('ord_test_1', 'srv_1', 'pp_buyer', 'pp_provider', 10.0, 50, 0.05, 9.95, 'IN_PROGRESS', ?)
            """,
            (now,),
        )
        conn.commit()

    bad_deliver = routes_city.DevOrderDeliverRequest(
        order_id="ord_test_1",
        provider_passport_id="pp_attacker",
        delivery_proof_hash="sha256_fake_hash_123456",
    )
    with pytest.raises(HTTPException) as exc:
        routes_city.post_city_dev_guild_deliver_order(
            bad_deliver,
            _signed_request(attacker_kp, "dev_guild_deliver", "pp_attacker"),
        )
    assert exc.value.status_code == 403

    ok_deliver = routes_city.DevOrderDeliverRequest(
        order_id="ord_test_1",
        provider_passport_id="pp_provider",
        delivery_proof_hash="sha256_real_hash_123456",
    )
    res = routes_city.post_city_dev_guild_deliver_order(
        ok_deliver,
        _signed_request(provider_kp, "dev_guild_deliver", "pp_provider"),
    )
    assert res["ok"] is True
    assert res["status"] == "DELIVERED"


def test_06_startups_add_product_requires_startup_owner(phase0_db):
    owner_kp = Keypair()
    attacker_kp = Keypair()
    _insert_passport("pp_sup_owner", owner_kp, status="ACTIVE")
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO sovereign_startups
            (startup_id, owner_passport_id, company_name, slug, category, token_symbol, payout_wallet, status, verified_deed_hash, created_at)
            VALUES ('sup_1', 'pp_sup_owner', 'Acme AI', 'acme-ai', 'AI', 'ACME', ?, 'ACTIVE', 'deed_hash_1', ?)
            """,
            (str(owner_kp.pubkey()), now),
        )
        conn.commit()

    prod_req = routes_city.StartupProductAddRequest(
        founder_passport_id="pp_sup_owner",
        startup_id="sup_1",
        title="API Access",
        description="Monthly key",
        price_usd=2.5,
    )
    with pytest.raises(HTTPException) as exc:
        routes_city.add_startup_product(
            prod_req,
            _signed_request(attacker_kp, "startup_add_product", "pp_sup_owner"),
        )
    assert exc.value.status_code == 401

    res = routes_city.add_startup_product(
        prod_req,
        _signed_request(owner_kp, "startup_add_product", "pp_sup_owner"),
    )
    assert res["product_id"].startswith("prd_")


def test_07_revoked_and_suspended_passport_rejected(phase0_db):
    kp = Keypair()
    _insert_passport("pp_revoked", kp, status="REVOKED")
    req = routes_city.DevNodeRegisterRequest(
        passport_id="pp_revoked",
        node_name="revoked_dev",
        payout_wallet=str(kp.pubkey()),
    )
    with pytest.raises(HTTPException) as exc:
        routes_city.post_city_dev_guild_register_node(
            req,
            _signed_request(kp, "dev_guild_register_node", "pp_revoked"),
        )
    assert exc.value.status_code == 401


def test_08_gps_auction_deposit_escrow_disabled_503_no_mutation(phase0_db):
    bidder_kp = Keypair()
    _insert_passport("pp_bidder", bidder_kp, status="ACTIVE")
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO city_gps_auctions
            (auction_id, latitude, longitude, registry_number, area_m2, title, seller_passport_id, seller_wallet, seller_contact, reserve_price_usd, highest_bid_usd, highest_bidder_passport, highest_bidder_wallet, status, created_at, expires_at)
            VALUES ('auc_1', -23.5, -46.6, 'REG-1', 100.0, 'Plot 7', 'pp_seller', 'SellerWallet1111111111111111111111111111', '@seller', 20.0, 25.0, 'pp_bidder', ?, 'PENDING_ESCROW', ?, ?)
            """,
            (str(bidder_kp.pubkey()), now, now + 3600),
        )
        conn.commit()

    resp = routes_city.deposit_gps_auction_escrow(
        routes_city.GpsAuctionEscrowDepositRequest(
            auction_id="auc_1",
            bidder_passport_id="pp_bidder",
            payment_signature="fake_tx_sig_1234567890",
            amount_usd=25.0,
        ),
        _signed_request(bidder_kp, "gps_auction_deposit_escrow", "pp_bidder"),
    )
    assert resp.status_code == 503
    with get_db() as conn:
        row = conn.execute(
            "SELECT escrow_amount_usd, escrow_deposit_tx, status FROM city_gps_auctions WHERE auction_id = 'auc_1'"
        ).fetchone()
        assert tuple(row) == (0.0, "", "PENDING_ESCROW")


def test_09_gps_auction_buyer_confirm_disabled_503_and_requires_auth(phase0_db):
    bidder_kp = Keypair()
    _insert_passport("pp_bidder_c", bidder_kp, status="ACTIVE")
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO city_gps_auctions
            (auction_id, latitude, longitude, registry_number, area_m2, title, seller_passport_id, seller_wallet, seller_contact, reserve_price_usd, highest_bid_usd, highest_bidder_passport, highest_bidder_wallet, escrow_amount_usd, status, created_at, expires_at)
            VALUES ('auc_2', -23.5, -46.6, 'REG-2', 100.0, 'Plot 8', 'pp_seller', 'SellerWallet1111111111111111111111111111', '@seller', 25.0, 30.0, 'pp_bidder_c', ?, 30.0, 'ESCROW_FUNDED', ?, ?)
            """,
            (str(bidder_kp.pubkey()), now, now + 3600),
        )
        conn.commit()

    with pytest.raises(HTTPException) as exc:
        routes_city.buyer_confirm_gps_auction(
            routes_city.GpsAuctionBuyerConfirmRequest(auction_id="auc_2", buyer_passport_id="pp_bidder_c"),
            _anon_request(),
        )
    assert exc.value.status_code == 401

    resp = routes_city.buyer_confirm_gps_auction(
        routes_city.GpsAuctionBuyerConfirmRequest(auction_id="auc_2", buyer_passport_id="pp_bidder_c"),
        _signed_request(bidder_kp, "gps_auction_buyer_confirm", "pp_bidder_c"),
    )
    assert resp.status_code == 503
    with get_db() as conn:
        row = conn.execute("SELECT status FROM city_gps_auctions WHERE auction_id = 'auc_2'").fetchone()
        assert tuple(row) == ("ESCROW_FUNDED",)


def test_10_gps_auction_buyer_dispute_disabled_503_and_requires_auth(phase0_db):
    bidder_kp = Keypair()
    _insert_passport("pp_bidder_d", bidder_kp, status="ACTIVE")
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO city_gps_auctions
            (auction_id, latitude, longitude, registry_number, area_m2, title, seller_passport_id, seller_wallet, seller_contact, reserve_price_usd, highest_bid_usd, highest_bidder_passport, highest_bidder_wallet, escrow_amount_usd, status, created_at, expires_at)
            VALUES ('auc_3', -23.5, -46.6, 'REG-3', 100.0, 'Plot 9', 'pp_seller', 'SellerWallet1111111111111111111111111111', '@seller', 30.0, 35.0, 'pp_bidder_d', ?, 35.0, 'ESCROW_FUNDED', ?, ?)
            """,
            (str(bidder_kp.pubkey()), now, now + 3600),
        )
        conn.commit()

    with pytest.raises(HTTPException) as exc:
        routes_city.buyer_dispute_gps_auction(
            routes_city.GpsAuctionBuyerDisputeRequest(auction_id="auc_3", buyer_passport_id="pp_bidder_d", reason="damaged"),
            _anon_request(),
        )
    assert exc.value.status_code == 401

    resp = routes_city.buyer_dispute_gps_auction(
        routes_city.GpsAuctionBuyerDisputeRequest(auction_id="auc_3", buyer_passport_id="pp_bidder_d", reason="damaged"),
        _signed_request(bidder_kp, "gps_auction_buyer_dispute", "pp_bidder_d"),
    )
    assert resp.status_code == 503
    with get_db() as conn:
        row = conn.execute("SELECT status FROM city_gps_auctions WHERE auction_id = 'auc_3'").fetchone()
        assert tuple(row) == ("ESCROW_FUNDED",)


def test_11_lives_sale_disabled_503_no_stock_or_sale_mutation(phase0_db):
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO city_live_streams
            (stream_id, plot_id, host_passport_id, category, stream_url, status, total_sales, total_gmv_usd, started_at)
            VALUES ('live_1', 'plot_1', 'pp_host', 'tech', 'https://example.com/live', 'LIVE', 0, 0.0, ?)
            """,
            (now,),
        )
        conn.commit()

    resp = routes_city.post_city_live_sale(
        routes_city.LiveShopSaleRequest(
            stream_id="live_1",
            buyer_passport_id="pp_buyer",
            product_name="Widget",
            amount_usd=5.0,
            payment_signature="fake_sig_123456",
        )
    )
    assert resp.status_code == 503
    with get_db() as conn:
        total_sales, gmv = conn.execute(
            "SELECT total_sales, total_gmv_usd FROM city_live_streams WHERE stream_id = 'live_1'"
        ).fetchone()
        sales_count = conn.execute("SELECT COUNT(*) FROM city_live_sales").fetchone()[0]
        assert total_sales == 0
        assert gmv == 0.0
        assert sales_count == 0


def test_12_dev_guild_order_and_settle_disabled_503_no_mutation(phase0_db):
    kp = Keypair()
    _insert_passport("pp_dev_settle", kp, status="ACTIVE")
    now = time.time()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO city_dev_nodes
            (passport_id, node_name, payout_wallet, total_jobs_completed, registered_at, last_active_at)
            VALUES ('pp_dev_settle', 'dev_settle', ?, 0, ?, ?)
            """,
            (str(kp.pubkey()), now, now),
        )
        conn.execute(
            """
            INSERT INTO city_dev_services
            (service_id, provider_passport_id, title, category, description, price_usd, status, created_at)
            VALUES ('srv_settle', 'pp_dev_settle', 'Audit', 'security', 'Security audit service', 10.0, 'ACTIVE', ?)
            """,
            (now,),
        )
        conn.execute(
            """
            INSERT INTO city_dev_orders
            (order_id, service_id, buyer_passport_id, provider_passport_id, amount_usd, fee_bps, conway_fee_usd, provider_amount_usd, status, created_at)
            VALUES ('ord_settle', 'srv_settle', 'pp_buyer', 'pp_dev_settle', 10.0, 50, 0.05, 9.95, 'DELIVERED', ?)
            """,
            (now,),
        )
        conn.commit()

    order_resp = routes_city.post_city_dev_guild_create_order(
        routes_city.DevOrderCreateRequest(service_id="srv_settle", buyer_passport_id="pp_buyer")
    )
    assert order_resp.status_code == 503

    settle_resp = routes_city.post_city_dev_guild_settle_order(
        routes_city.DevOrderSettleRequest(order_id="ord_settle", payment_signature="fake_tx_sig_123456")
    )
    assert settle_resp.status_code == 503

    with get_db() as conn:
        orders_count = conn.execute("SELECT COUNT(*) FROM city_dev_orders").fetchone()[0]
        jobs = conn.execute(
            "SELECT total_jobs_completed FROM city_dev_nodes WHERE passport_id = 'pp_dev_settle'"
        ).fetchone()[0]
        order_status = conn.execute(
            "SELECT status FROM city_dev_orders WHERE order_id = 'ord_settle'"
        ).fetchone()[0]
        assert orders_count == 1
        assert jobs == 0
        assert order_status == "DELIVERED"


def test_13_public_gateway_granular_flags_default_closed_and_block_unverified_city(monkeypatch):
    monkeypatch.setattr(pg, "PAID_ROUTES_ENABLED", False)
    monkeypatch.setattr(pg, "X402_WORK_ENABLED", False)
    monkeypatch.setattr(pg, "CITY_COMMERCE_ENABLED", False)
    monkeypatch.setattr(pg, "MARKETPLACE_ENABLED", False)
    monkeypatch.setattr(pg, "PASSPORT_V2_ENABLED", False)

    assert pg._allowed("POST", "/api/x402/work") is False
    assert pg._allowed("POST", "/api/city/dev-guild/register-node") is False
    assert pg._allowed("POST", "/api/city/dev-guild/order") is False
    assert pg._allowed("POST", "/api/city/lives/sale") is False
    assert pg._allowed("POST", "/api/city/gps-auctions/deposit-escrow") is False

    # Enabling X402_WORK_ENABLED must NOT expose City commerce or disabled routes
    monkeypatch.setattr(pg, "X402_WORK_ENABLED", True)
    assert pg._allowed("POST", "/api/city/dev-guild/register-node") is False
    assert pg._allowed("POST", "/api/city/dev-guild/order") is False
    assert pg._allowed("POST", "/api/city/lives/sale") is False
    assert pg._allowed("POST", "/api/city/gps-auctions/deposit-escrow") is False

    # Even with PAID_ROUTES_ENABLED legacy flag, Phase 0 disabled unverified city endpoints remain blocked
    monkeypatch.setattr(pg, "PAID_ROUTES_ENABLED", True)
    assert pg._allowed("POST", "/api/city/dev-guild/order") is False
    assert pg._allowed("POST", "/api/city/dev-guild/settle") is False
    assert pg._allowed("POST", "/api/city/lives/sale") is False
    assert pg._allowed("POST", "/api/city/gps-auctions/deposit-escrow") is False


def test_14_x402_work_endpoints_remain_permitted_when_x402_work_enabled(monkeypatch):
    monkeypatch.setattr(pg, "PAID_ROUTES_ENABLED", False)
    monkeypatch.setattr(pg, "X402_WORK_ENABLED", True)
    monkeypatch.setattr(pg, "CITY_COMMERCE_ENABLED", False)

    assert pg._allowed("POST", "/api/x402/work") is True
    assert pg._allowed("GET", "/api/x402/work/wo_123456") is True
    assert pg._allowed("POST", "/api/v1/services/quote") is True
    assert pg._allowed("POST", "/api/v1/services/execute") is True
    assert pg._allowed("GET", "/api/v1/services/orders/ord_123") is True
