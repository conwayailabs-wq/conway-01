"""
Sprint M — Sovereign Real Estate GPS Auction & Smart Escrow Protocol
===================================================================
Hermetic unit tests using in-memory SQLite and direct synchronous calls.
Isolamento: get_db é mockado com um context manager que retorna a mesma
conexão :memory: — nenhum dado de teste chega ao banco de desenvolvimento.
"""

import sqlite3
import pytest
from contextlib import contextmanager
from unittest.mock import patch, MagicMock
from fastapi import HTTPException

from api.routes_city import (
    _ensure_city_plots_schema,
    create_gps_auction,
    list_gps_auctions,
    get_gps_auction_details,
    place_gps_auction_bid,
    deposit_gps_auction_escrow,
    buyer_confirm_gps_auction,
    buyer_dispute_gps_auction,
    get_gps_auction_sovereign_deed,
    get_city_constituent_portal,
    create_city_suggestion,
    vote_city_suggestion,
    CitySuggestionCreateRequest,
    CitySuggestionVoteRequest,
    GpsAuctionCreateRequest,
    GpsAuctionBidRequest,
    GpsAuctionEscrowDepositRequest,
    GpsAuctionBuyerConfirmRequest,
    GpsAuctionBuyerDisputeRequest,
)

# Legacy route tests call handlers directly without wallet-signed passport headers;
# proof-of-possession itself is covered in tests/test_passport_auth.py.
pytestmark = pytest.mark.usefixtures("bypass_passport_auth")


class _MemoryConnCtx:
    """Wrapper que faz conn.sqlite3 se comportar como context manager (with get_db() as conn:)."""
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def __enter__(self) -> sqlite3.Connection:
        return self._conn

    def __exit__(self, *_):
        # NÃO fecha — a fixture fecha no final do teste
        pass

    # Suporte ao uso direto sem 'with': conn = get_db(); conn.execute(...)
    def execute(self, *a, **kw):
        return self._conn.execute(*a, **kw)

    def commit(self):
        return self._conn.commit()

    def close(self):
        pass  # não fecha aqui


@pytest.fixture
def mock_db():
    """Isolated in-memory SQLite — NUNCA grava no banco real de desenvolvimento."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _ensure_city_plots_schema(conn)

    # Cria tabela de passaportes no DB de teste
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
            id TEXT PRIMARY KEY,
            agent_id TEXT,
            solana_pubkey TEXT,
            status TEXT DEFAULT 'ACTIVE',
            created_at REAL
        )
        """
    )
    conn.execute(
        "INSERT INTO sovereign_agent_passports (id, agent_id, solana_pubkey, status, created_at) "
        "VALUES ('aac_seller_123', 'agent_seller', 'SolSeller11111111111111111111111111111111', 'ACTIVE', 1700000000)"
    )
    conn.execute(
        "INSERT INTO sovereign_agent_passports (id, agent_id, solana_pubkey, status, created_at) "
        "VALUES ('aac_buyer_456', 'agent_buyer', 'SolBuyer222222222222222222222222222222222', 'ACTIVE', 1700000000)"
    )
    conn.commit()

    ctx = _MemoryConnCtx(conn)

    # get_db() retorna o ctx que suporta tanto uso direto quanto `with get_db() as conn:`
    with patch("api.routes_city.get_db", return_value=ctx):
        yield conn
    conn.close()


def test_create_requires_active_passport(mock_db):
    req = GpsAuctionCreateRequest(
        seller_passport_id="fake_non_existent_pass",
        seller_wallet="SolSeller11111111111111111111111111111111",
        seller_contact="@seller_telegram",
        title="Terreno 600m² em São Paulo",
        latitude=-23.55052,
        longitude=-46.63330,
        registry_number="MAT-SP-94821",
        area_m2=600.0,
        reserve_price_usd=95000.0,
    )
    with pytest.raises(HTTPException) as exc_info:
        create_gps_auction(req)
    assert exc_info.value.status_code == 403
    assert "Passaporte AAC-402 ATIVO" in exc_info.value.detail


def test_create_success_with_google_maps_and_satellite_urls(mock_db):
    req = GpsAuctionCreateRequest(
        seller_passport_id="aac_seller_123",
        seller_wallet="SolSeller11111111111111111111111111111111",
        seller_contact="@seller_telegram",
        title="Terreno Comercial 600m²",
        latitude=-23.55052,
        longitude=-46.63330,
        registry_number="MAT-SP-94821",
        area_m2=600.0,
        reserve_price_usd=95000.0,
    )
    data = create_gps_auction(req)
    assert data["status"] == "OPEN"
    assert "gps_auc_" in data["auction_id"]
    assert "https://www.google.com/maps/search/?api=1&query=-23.55052,-46.6333" in data["google_maps_url"]
    assert "https://browser.dataspace.copernicus.eu/?zoom=16&lat=-23.55052&lng=-46.6333" in data["satellite_realtime_url"]
    assert data["listing_fee_usd"] == 29.0
    assert data["bond_deposit_usd"] == 100.0


def test_spatial_collision_rejected(mock_db):
    req = GpsAuctionCreateRequest(
        seller_passport_id="aac_seller_123",
        seller_wallet="SolSeller11111111111111111111111111111111",
        seller_contact="@seller_telegram",
        title="Lote Idêntico Colidindo",
        latitude=-23.55052,
        longitude=-46.63330,
        registry_number="MAT-SP-DUP",
        area_m2=600.0,
        reserve_price_usd=95000.0,
    )
    # First creation succeeds
    create_gps_auction(req)
    # Second duplicate creation must fail
    with pytest.raises(HTTPException) as exc_info:
        create_gps_auction(req)
    assert exc_info.value.status_code == 409
    assert "Colisão Espacial" in exc_info.value.detail


def test_bid_and_escrow_deposit(mock_db):
    req_create = GpsAuctionCreateRequest(
        seller_passport_id="aac_seller_123",
        seller_wallet="SolSeller11111111111111111111111111111111",
        seller_contact="@seller_telegram",
        title="Terreno Residencial 500m² Campinas",
        latitude=-22.90556,
        longitude=-47.06083,
        registry_number="MAT-CPS-1029",
        area_m2=500.0,
        reserve_price_usd=50000.0,
    )
    auc = create_gps_auction(req_create)
    auc_id = auc["auction_id"]

    # Bid with invalid passport fails
    with pytest.raises(HTTPException) as exc_info:
        place_gps_auction_bid(
            GpsAuctionBidRequest(
                auction_id=auc_id,
                bidder_passport_id="unregistered_bidder",
                bidder_wallet="SolBuyer222222222222222222222222222222222",
                bidder_contact="@buyer_tg",
                bid_usd=52000.0,
            )
        )
    assert exc_info.value.status_code == 403

    # Valid bid
    bid_res = place_gps_auction_bid(
        GpsAuctionBidRequest(
            auction_id=auc_id,
            bidder_passport_id="aac_buyer_456",
            bidder_wallet="SolBuyer222222222222222222222222222222222",
            bidder_contact="@buyer_tg",
            bid_usd=55000.0,
        )
    )
    assert bid_res["status"] == "BID_ACCEPTED"
    assert bid_res["highest_bid_usd"] == 55000.0

    # Deposit into Smart Escrow is disabled in Phase 0 (503, zero DB mutation)
    dep_res = deposit_gps_auction_escrow(
        GpsAuctionEscrowDepositRequest(
            auction_id=auc_id,
            bidder_passport_id="aac_buyer_456",
            payment_signature="tx_solana_escrow_mock_sig_999",
            amount_usd=55000.0,
        )
    )
    assert dep_res.status_code == 503
    row = mock_db.execute(
        "SELECT escrow_amount_usd, status FROM city_gps_auctions WHERE auction_id = ?", (auc_id,)
    ).fetchone()
    assert row["escrow_amount_usd"] == 0.0
    assert row["status"] == "OPEN"


def test_buyer_physical_inspection_confirm_settlement(mock_db):
    req_create = GpsAuctionCreateRequest(
        seller_passport_id="aac_seller_123",
        seller_wallet="SolSeller11111111111111111111111111111111",
        seller_contact="@seller_signal",
        title="Chácara 1200m² Cantareira",
        latitude=-23.40000,
        longitude=-46.60000,
        registry_number="MAT-SERRA-5541",
        area_m2=1200.0,
        reserve_price_usd=80000.0,
    )
    auc = create_gps_auction(req_create)
    auc_id = auc["auction_id"]

    place_gps_auction_bid(
        GpsAuctionBidRequest(
            auction_id=auc_id,
            bidder_passport_id="aac_buyer_456",
            bidder_wallet="SolBuyer222222222222222222222222222222222",
            bidder_contact="@buyer_signal",
            bid_usd=85000.0,
        )
    )
    dep_res = deposit_gps_auction_escrow(
        GpsAuctionEscrowDepositRequest(
            auction_id=auc_id,
            bidder_passport_id="aac_buyer_456",
            payment_signature="tx_escrow_sig_85k",
            amount_usd=85000.0,
        )
    )
    assert dep_res.status_code == 503

    confirm_res = buyer_confirm_gps_auction(
        GpsAuctionBuyerConfirmRequest(
            auction_id=auc_id,
            buyer_passport_id="aac_buyer_456",
            inspection_mode="PHYSICAL_INSPECTION",
        )
    )
    assert confirm_res.status_code == 503
    row = mock_db.execute(
        "SELECT escrow_amount_usd, status FROM city_gps_auctions WHERE auction_id = ?", (auc_id,)
    ).fetchone()
    assert row["escrow_amount_usd"] == 0.0
    assert row["status"] == "OPEN"


def test_buyer_fraud_dispute_refund(mock_db):
    req_create = GpsAuctionCreateRequest(
        seller_passport_id="aac_seller_123",
        seller_wallet="SolSeller11111111111111111111111111111111",
        seller_contact="@seller_scam",
        title="Terreno Fake em Praça Pública",
        latitude=-15.793889,
        longitude=-47.882778,
        registry_number="MAT-FAKE-9999",
        area_m2=1000.0,
        reserve_price_usd=60000.0,
    )
    auc = create_gps_auction(req_create)
    auc_id = auc["auction_id"]

    place_gps_auction_bid(
        GpsAuctionBidRequest(
            auction_id=auc_id,
            bidder_passport_id="aac_buyer_456",
            bidder_wallet="SolBuyer222222222222222222222222222222222",
            bidder_contact="@buyer_tg",
            bid_usd=60000.0,
        )
    )
    dep_res = deposit_gps_auction_escrow(
        GpsAuctionEscrowDepositRequest(
            auction_id=auc_id,
            bidder_passport_id="aac_buyer_456",
            payment_signature="tx_escrow_sig_fake_60k",
            amount_usd=60000.0,
        )
    )
    assert dep_res.status_code == 503

    dispute_res = buyer_dispute_gps_auction(
        GpsAuctionBuyerDisputeRequest(
            auction_id=auc_id,
            buyer_passport_id="aac_buyer_456",
            reason="Coordenadas caem em praça pública e vendedor não apresentou registro real.",
        )
    )
    assert dispute_res.status_code == 503
    row = mock_db.execute(
        "SELECT escrow_amount_usd, status FROM city_gps_auctions WHERE auction_id = ?", (auc_id,)
    ).fetchone()
    assert row["escrow_amount_usd"] == 0.0
    assert row["status"] == "OPEN"


def test_constituent_portal_access_control_and_treasury(mock_db):
    # 1. Unauthenticated or invalid passport receives restricted view
    unauth = get_city_constituent_portal("fake_unregistered_pass")
    assert unauth["status"] == "RESTRICTED"
    assert unauth["authenticated"] is False
    assert "ACESSO PRIVILEGIADO" in unauth["message"]
    assert "p2pool_live" in unauth
    # Status is measured live (monerod/P2Pool); never hardcoded to ONLINE.
    assert unauth["p2pool_live"]["status"] in {"ONLINE", "SYNCING", "OFFLINE"}

    # 2. Registered active constituent receives full authorized governance portal
    auth = get_city_constituent_portal("aac_seller_123")
    assert auth["status"] == "AUTHORIZED"
    assert auth["authenticated"] is True
    assert auth["constituent"]["passport_id"] == "aac_seller_123"
    assert auth["constituent"]["role"] == "CONSTITUINTE_SOBERANO"
    assert auth["constituent"]["voting_power"] == "QUALIFIED_2X"

    # Check Treasury breakdown
    assert "treasury" in auth
    assert "public_funds_allocation" in auth["treasury"]
    assert "token_burn_pool_usd" in auth["treasury"]["public_funds_allocation"]
    assert "monero_p2pool_subsidy_usd" in auth["treasury"]["public_funds_allocation"]

    # 3. Constituent decree submission with 2x initial weight
    sug = create_city_suggestion(
        CitySuggestionCreateRequest(
            title="Decreto de Zoneamento Solar",
            description="Todos os lotes comerciais devem instalar painéis solares para alimentar a rede.",
            passport_id="aac_seller_123",
        )
    )
    assert sug["is_constituent"] is True
    assert sug["votes"] == 2  # Constituent weight

    # 4. Constituent voting with qualified weight
    vote_res = vote_city_suggestion(
        CitySuggestionVoteRequest(
            suggestion_id=sug["suggestion_id"],
            passport_id="aac_buyer_456",
        )
    )
    assert vote_res["vote_weight"] == 2
    assert vote_res["votes"] == 4  # 2 + 2 = 4 (promulgated decree!)
    assert vote_res["learned"] is True


def test_gps_auction_wallet_binding_pii_redaction_and_rate_limit(mock_db):
    import json
    from types import SimpleNamespace
    import api.routes_city as rc

    rc._GPS_AUCTION_CREATE_IP_HISTORY.clear()

    # 1. Wallet spoofing with another user's ACTIVE passport must fail closed (HTTP 403)
    bad_wallet_req = GpsAuctionCreateRequest(
        seller_passport_id="aac_seller_123",
        seller_wallet="AttackerWallet99999999999999999999999999999",
        seller_contact="@attacker",
        title="Terreno Fraudulento",
        latitude=-23.55052,
        longitude=-46.63330,
        registry_number="MAT-FRAUD-01",
        area_m2=600.0,
        reserve_price_usd=50000.0,
    )
    with pytest.raises(HTTPException) as exc_wallet:
        create_gps_auction(bad_wallet_req)
    assert exc_wallet.value.status_code == 403
    assert "Carteira Solana do vendedor" in exc_wallet.value.detail

    # 2. Valid listing succeeds, redacts PII on public details, and includes Copernicus + OSM URLs
    fake_req = SimpleNamespace(
        headers={},
        client=SimpleNamespace(host="198.51.100.77"),
    )
    valid_req = GpsAuctionCreateRequest(
        seller_passport_id="aac_seller_123",
        seller_wallet="SolSeller11111111111111111111111111111111",
        seller_contact="@private_seller_tg",
        title="Terreno Seguro 600m²",
        latitude=-23.55052,
        longitude=-46.63330,
        registry_number="MAT-SP-SAFE-1",
        area_m2=600.0,
        reserve_price_usd=95000.0,
    )
    created = create_gps_auction(valid_req, request=fake_req)
    assert "openstreetmap.org" in created["openstreetmap_url"]
    assert "dataspace.copernicus.eu" in created["satellite_realtime_url"]

    details = get_gps_auction_details(created["auction_id"])
    assert details["contact_protected"] is True
    assert "seller_contact" not in details
    assert "highest_bidder_contact" not in details
    assert "@private_seller_tg" not in json.dumps(details)
    assert "openstreetmap.org" in details["openstreetmap_url"]
    assert "dataspace.copernicus.eu" in details["satellite_realtime_url"]

    # 3. Rate limit: 5 listings/hour per IP -> 6th call fails with HTTP 429
    for idx in range(2, 6):
        req_i = GpsAuctionCreateRequest(
            seller_passport_id="aac_seller_123",
            seller_wallet="SolSeller11111111111111111111111111111111",
            seller_contact="@private_seller_tg",
            title=f"Lote {idx}",
            latitude=-23.55052 + (idx * 0.01),
            longitude=-46.63330 + (idx * 0.01),
            registry_number=f"MAT-RL-{idx}",
            area_m2=500.0,
            reserve_price_usd=20000.0,
        )
        create_gps_auction(req_i, request=fake_req)

    req_6 = GpsAuctionCreateRequest(
        seller_passport_id="aac_seller_123",
        seller_wallet="SolSeller11111111111111111111111111111111",
        seller_contact="@private_seller_tg",
        title="Lote 6 Bloqueado",
        latitude=-23.65052,
        longitude=-46.73330,
        registry_number="MAT-RL-6",
        area_m2=500.0,
        reserve_price_usd=20000.0,
    )
    with pytest.raises(HTTPException) as exc_rl:
        create_gps_auction(req_6, request=fake_req)
    assert exc_rl.value.status_code == 429


