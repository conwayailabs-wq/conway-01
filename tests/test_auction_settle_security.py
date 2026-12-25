import asyncio, inspect, sqlite3, time
from pathlib import Path
from types import SimpleNamespace
from fastapi import HTTPException
from solders.keypair import Keypair
import api.routes_city as rc
from database import init_db

def insert(conn, table, **v):
    conn.execute(f"INSERT INTO {table} ({','.join(v)}) VALUES ({','.join('?' * len(v))})", list(v.values()))

def setup(tmp_path, monkeypatch, mode):
    db = tmp_path / "auction.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db))
    probe = rc.get_db()
    used = probe.execute("PRAGMA database_list").fetchone()[2]
    probe.close()
    assert Path(used).resolve() == db.resolve(), f"base inesperada: {used}"
    init_db()
    kp = Keypair()
    conn = sqlite3.connect(str(db))
    rc._ensure_city_plots_schema(conn)
    cols = "id TEXT PRIMARY KEY,agent_id,solana_pubkey,pq_algorithm,pq_public_key_hex,attractor_params,poincare_coords,mrz_line1,mrz_line2,cartorio_seal,status,created_at,expires_at"
    conn.execute(f"CREATE TABLE IF NOT EXISTS sovereign_agent_passports ({cols})")
    insert(conn, "sovereign_agent_passports", id="PASS_WIN", agent_id="W", solana_pubkey=str(kp.pubkey()),
           pq_algorithm="ML-KEM-768", pq_public_key_hex="00", attractor_params="{}", poincare_coords="{}",
           mrz_line1="1", mrz_line2="2", cartorio_seal="S", status="ACTIVE", created_at=1.0, expires_at=9999999999.0)
    insert(conn, "city_plots", plot_id="plot_t", tier="COMERCIAL", price_usd=5.0, owner_passport_id="PASS_OLD",
           store_name="Old", store_name_lower="old", category="AI", store_url="https://t.example",
           accepted_rails_json='["solana-usdc"]', payment_rail="solana-usdc", tx_signature="sig_old", settled_at=1.0,
           rent_balance_usdc=2.0, rent_paid_until=9999999999.0, daily_rent_rate_usdc=0.5, rent_status="ACTIVE")
    insert(conn, "city_plot_auctions", auction_id="auc_t", plot_id="plot_t", seller_passport_id="PASS_OLD",
           seller_payout_wallet="", mode=mode, reserve_price_usd=5.0, highest_bid_usd=100.0,
           highest_bidder_passport="PASS_WIN", city_fee_bps=500, status="OPEN", created_at=time.time())
    conn.commit()
    conn.close()
    monkeypatch.setattr(rc, "_cartorio_treasury_wallet", lambda: "TreasuryTest")
    return db, kp

def settle(request=None):
    args = [rc.AuctionSettleRequest(auction_id="auc_t", new_store_name="NewShop", payment_signature="sig_test")]
    if "request" in inspect.signature(rc.settle_city_auction).parameters:
        args.append(request)
    return asyncio.run(rc.settle_city_auction(*args))

def status(db):
    conn = sqlite3.connect(str(db))
    value = conn.execute("SELECT status FROM city_plot_auctions WHERE auction_id='auc_t'").fetchone()[0]
    conn.close()
    return value

def test_sem_prova_de_dono_e_rejeitado(tmp_path, monkeypatch):
    db, _ = setup(tmp_path, monkeypatch, "CITY_BUYBACK_AUCTION")
    monkeypatch.setattr(rc, "verify_receipt", lambda *a: True)
    try:
        settle()
        code = 200
    except HTTPException as exc:
        code = exc.status_code
    assert code == 401
    assert status(db) == "OPEN"

def test_tesouraria_exige_preco_total(tmp_path, monkeypatch):
    db, kp = setup(tmp_path, monkeypatch, "OWNER_AUCTION")
    monkeypatch.setattr(rc, "verify_receipt", lambda s, amount, r, m: amount == 100.0)
    ts = int(time.time())
    sig = kp.sign_message(f"conway-city|city_auction_settle|PASS_WIN|{ts}".encode())
    settle(SimpleNamespace(headers={"X-Passport-Timestamp": str(ts), "X-Passport-Signature": str(sig)}))
    assert status(db) == "SETTLED"

def test_listar_e_licitar_sem_prova(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, "OWNER_AUCTION")
    calls = [
        lambda: rc.create_city_auction(rc.AuctionListRequest(plot_id=next(iter(rc._GENESIS_PLOT_MAP)), seller_passport_id="PASS_WIN", mode="CITY_BUYBACK_AUCTION")),
        lambda: rc.place_city_auction_bid(rc.AuctionBidRequest(auction_id="auc_t", bidder_passport_id="PASS_WIN", bid_usd=200.0)),
    ]
    for call in calls:
        try:
            asyncio.run(call())
            code = 200
        except HTTPException as exc:
            code = exc.status_code
        assert code == 401

def test_gps_licitar_sem_prova(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, "OWNER_AUCTION")
    base = dict(auction_id="gps_auc_test0001", bidder_passport_id="PASS_WIN", bidder_wallet="1" * 44)
    calls = [
        lambda: rc.place_gps_auction_bid(rc.GpsAuctionBidRequest(**base, bidder_contact="@teste", bid_usd=200.0)),
        lambda: rc.commit_gps_auction_bid(rc.GpsAuctionCommitBidRequest(**base, commitment_sha3_256="a" * 64)),
    ]
    for call in calls:
        try:
            call()
            code = 200
        except HTTPException as exc:
            code = exc.status_code
        assert code == 401

def test_gps_criar_sem_prova(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, "OWNER_AUCTION")
    req = rc.GpsAuctionCreateRequest(seller_passport_id="PASS_WIN", seller_wallet="1" * 44, seller_contact="@teste",
        title="Parcela de teste", property_type="TERRENO", latitude=38.7, longitude=-9.1,
        registry_number="REG-000001", area_m2=500.0, reserve_price_usd=1000.0)
    try:
        rc.create_gps_auction(req)
        code = 200
    except HTTPException as exc:
        code = exc.status_code
    assert code == 401
