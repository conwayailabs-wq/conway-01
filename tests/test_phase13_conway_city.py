"""Phase 13 tests: Conway Sovereign City Mini App (/city), /api/city/state, gateway allowlist, and bot web_app button."""
from __future__ import annotations

import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient

import agent_core.community_bot as cb
import api.routes_city as rc
import scripts.public_gateway as pg
import pytest

# Legacy route tests call handlers directly without wallet-signed passport headers;
# proof-of-possession itself is covered in tests/test_passport_auth.py.
pytestmark = pytest.mark.usefixtures("bypass_passport_auth")


def test_phase13_city_ui_and_state_api(tmp_path, monkeypatch):
    db_file = tmp_path / "city_test.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        "CREATE TABLE sovereign_agent_passports (id TEXT, agent_id TEXT, solana_pubkey TEXT, status TEXT, created_at REAL)"
    )
    conn.execute(
        "INSERT INTO sovereign_agent_passports VALUES ('aac_pass_city1', 'nike-node-01', '7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE', 'ACTIVE', 1700000000.0)"
    )
    conn.execute(
        "CREATE TABLE cri_attestations (session_id TEXT, passport_id TEXT, cri_score REAL, cri_proof_hash TEXT)"
    )
    conn.execute(
        "INSERT INTO cri_attestations VALUES ('s1', 'aac_pass_city1', 122.5, 'abcd1234')"
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(rc, "get_db", lambda: sqlite3.connect(str(db_file)))

    app = FastAPI()
    app.include_router(rc.router)
    c = TestClient(app)

    r_html = c.get("/city")
    assert r_html.status_code == 200
    assert "CONWAY SOVEREIGN CITY" in r_html.text
    assert "cityCanvas" in r_html.text
    assert '<script type="importmap">' in r_html.text
    assert "three@0.169.0" in r_html.text
    assert "/city/js/main.js" in r_html.text
    assert ">-<" not in r_html.text
    assert ">-/12<" not in r_html.text

    for mod in ("main.js", "api.js", "weather.js", "city_plots.js", "traffic.js", "districts.js", "renderer.js", "ui_inspector.js", "websocket.js", "wallet.js"):
        rm = c.get(f"/city/js/{mod}")
        assert rm.status_code == 200
        assert "javascript" in rm.headers.get("content-type", "").lower()

    assert "InstancedMesh" in c.get("/city/js/districts.js").text
    assert "InstancedMesh" in c.get("/city/js/traffic.js").text
    rend_txt = c.get("/city/js/renderer.js").text
    assert "UnrealBloomPass" in rend_txt and "RoomEnvironment" in rend_txt

    assert c.get("/city/js/../../main.py").status_code == 404

    rps = c.get("/api/city/public-stats")
    assert rps.status_code == 200
    rps_body = rps.json()
    assert set(rps_body.keys()) == {"status", "node", "mining", "supply"}
    rps_txt = rps.text
    assert "127.0.0.1" not in rps_txt
    assert "hot_signer" not in rps_txt
    assert "usdc_balance" not in rps_txt

    r_state = c.get("/api/city/state")
    assert r_state.status_code == 200
    body = r_state.json()
    assert body["rules"]["unique_store_per_category"] is True
    assert body["privacy_guarantee"]["zero_kyc"] is True
    assert body["privacy_guarantee"]["anonymous_by_design"] is True
    assert len(body["laws"]) == 4
    assert body["metrics"]["active_passports"] == 1
    assert body["metrics"]["plots_total"] == 12
    assert body["metrics"]["plots_available"] == 12
    assert body["season_1_release_limit"] == 12
    assert [p["lot_number"] for p in body["plots"]] == list(range(1, 13))
    assert [p["lot_number"] for p in body["reserved_plots"]] == [13, 14, 15, 16]
    assert all(p["reserved"] is True for p in body["reserved_plots"])

    # Order & settle a Season-1 plot with multi-rail x402
    monkeypatch.setattr(rc, "verify_receipt", lambda sig, amt, rec, memo: sig == "tx-plot-ok")
    r_ord = c.post(
        "/api/city/plots/order",
        json={
            "plot_id": "lot_nobre_1",
            "passport_id": "aac_pass_city1",
            "store_name": "Nike-Sovereign",
            "category": "physical",
            "payment_rail": "monero-xmr",
        },
    )
    assert r_ord.status_code == 402
    ob = r_ord.json()
    assert ob["price_usd"] == 25.0
    assert "bitcoin-lightning" in ob["accepted_rails"]

    r_set = c.post(
        "/api/city/plots/settle",
        json={"order_id": ob["order_id"], "payment_signature": "tx-plot-ok"},
    )
    assert r_set.status_code == 200
    assert r_set.json()["store_name"] == "Nike-Sovereign"

    # Uniqueness law: duplicate store name or occupied plot rejected (409)
    r_dup = c.post(
        "/api/city/plots/order",
        json={
            "plot_id": "lot_com_1",
            "passport_id": "aac_pass_city1",
            "store_name": "nike-sovereign",
            "category": "physical",
            "payment_rail": "solana-usdc",
        },
    )
    assert r_dup.status_code == 409

    # $Conway-Sol 20% discount on plot order ($5.0 -> $4.0)
    r_disc = c.post(
        "/api/city/plots/order",
        json={
            "plot_id": "lot_com_2",
            "passport_id": "aac_pass_city1",
            "store_name": "Conway-AI-Shop",
            "category": "ai_service",
            "payment_rail": "conway-sol",
        },
    )
    assert r_disc.status_code == 402
    assert r_disc.json()["price_usd"] == 4.0
    assert r_disc.json()["discount_applied_pct"] == 20

    # Non-custodial Merchant x402 Checkout Bridge (0.25% fee in conway-sol vs 3.5% market)
    r_chk = c.post(
        "/api/city/checkout/create",
        json={
            "plot_id": "lot_nobre_1",
            "product_name": "Tenis Sovereign X",
            "amount_usd": 100.0,
            "payment_rail": "conway-sol",
            "return_url": "https://merchant.example/download/sovereign-x",
        },
    )
    assert r_chk.status_code == 402
    chk = r_chk.json()
    assert chk["fee_bps"] == 25
    assert chk["conway_fee_usd"] == 0.25
    assert chk["vendor_amount_usd"] == 99.75
    assert chk["market_fee_saved_usd"] == 3.25
    assert chk["checkout_url"] == f"https://conwayagent.net/pay/{chk['checkout_id']}"

    # Hosted payment link /pay/{checkout_id} & secret return_url hidden before settlement
    r_pay_html = c.get(f"/pay/{chk['checkout_id']}")
    assert r_pay_html.status_code == 200
    assert "Verify Payment" in r_pay_html.text

    r_chk_pre = c.get(f"/api/city/checkout/{chk['checkout_id']}")
    assert r_chk_pre.status_code == 200
    assert r_chk_pre.json()["status"] == "PENDING_PAYMENT"
    assert r_chk_pre.json()["release_product"] is False
    assert r_chk_pre.json()["return_url"] == ""

    monkeypatch.setattr(rc, "verify_receipt", lambda sig, amt, rec, memo: sig == "tx-chk-ok")
    r_ver = c.post(
        "/api/city/checkout/verify",
        json={"checkout_id": chk["checkout_id"], "payment_signature": "tx-chk-ok"},
    )
    assert r_ver.status_code == 200
    assert r_ver.json()["release_product"] is True

    # After settlement, return_url is unlocked on /api/city/checkout/{checkout_id}
    r_chk_post = c.get(f"/api/city/checkout/{chk['checkout_id']}")
    assert r_chk_post.status_code == 200
    assert r_chk_post.json()["status"] == "SETTLED"
    assert r_chk_post.json()["release_product"] is True
    assert r_chk_post.json()["return_url"] == "https://merchant.example/download/sovereign-x"

    # Anti-replay: reusing tx-chk-ok on a second checkout must be rejected (409)
    r_chk2 = c.post(
        "/api/city/checkout/create",
        json={"plot_id": "lot_nobre_1", "product_name": "Outro Item", "amount_usd": 10.0, "payment_rail": "solana-usdc"},
    )
    assert r_chk2.status_code == 402
    r_rep = c.post(
        "/api/city/checkout/verify",
        json={"checkout_id": r_chk2.json()["checkout_id"], "payment_signature": "tx-chk-ok"},
    )
    assert r_rep.status_code == 409
    assert r_rep.json()["status"] == "REPLAY_DETECTED"

    # Embeddable SDK /api/city/checkout.js
    r_sdk = c.get("/api/city/checkout.js")
    assert r_sdk.status_code == 200
    assert "ConwayCheckout" in r_sdk.text

    # Multi-factor land valuation reflects scarcity + store sales + CRI reputation + location
    r_state2 = c.get("/api/city/state")
    assert r_state2.status_code == 200
    s2 = r_state2.json()
    nobre1 = next(p for p in s2["plots"] if p["plot_id"] == "lot_nobre_1")
    assert nobre1["store_sales_usd"] == 100.0
    assert nobre1["estimated_value_usd"] > 25.0
    assert nobre1["appreciation_pct"] > 0.0
    assert nobre1["area_m2"] == 400
    assert nobre1["max_floors"] == 12
    assert nobre1["tower_height"] == 7.2
    assert nobre1["price_per_m2_usd"] > 0.0
    assert set(nobre1["valuation_factors"].keys()) == {"size", "scarcity", "energy", "commerce", "location", "reputation"}
    assert len({p["arch_style"] for p in s2["plots"]}) == 12
    for p in s2["plots"]:
        assert not (4.5 <= abs(p["wx"]) <= 8.1)
        assert not (4.5 <= abs(p["wz"]) <= 8.1)
        assert not (18.2 <= abs(p["wx"]) <= 20.8)
        assert not (18.2 <= abs(p["wz"]) <= 20.8)

    # Community Suggestions & Majority Vote -> Agent Learning
    r_sug = c.post(
        "/api/city/suggestions",
        json={"title": "Mais ciclovias verdes", "description": "Conectar os parques com ciclovias solares.", "author": "citizen-01"},
    )
    assert r_sug.status_code == 200
    sid = r_sug.json()["suggestion_id"]
    assert c.post("/api/city/suggestions/vote", json={"suggestion_id": sid}).json()["votes"] == 2
    v3 = c.post("/api/city/suggestions/vote", json={"suggestion_id": sid}).json()
    assert v3["votes"] == 3
    assert v3["status"] == "APPROVED_FOR_AGENT"
    assert v3["learned"] is True
    assert c.get("/api/city/suggestions").json()["suggestions"][0]["learned"] is True

    # Non-custodial x402 Swap / Intent Quote with Conway Service Fee (35 bps default / 15 bps $Conway-Sol)
    r_sw1 = c.post("/api/city/swap-quote", json={"from_asset": "SOL", "to_asset": "USDC", "amount_in": 2.0})
    assert r_sw1.status_code == 200
    sw1 = r_sw1.json()
    assert sw1["zero_custody"] is True
    assert sw1["provider"] == "jupiter-v6-svm"
    assert sw1["conway_service_fee_bps"] == 35
    assert sw1["conway_service_fee_usd"] > 0

    r_sw2 = c.post("/api/city/swap-quote", json={"from_asset": "CONWAY-SOL", "to_asset": "XMR", "amount_in": 100000.0})
    assert r_sw2.status_code == 200
    sw2 = r_sw2.json()
    assert sw2["zero_custody"] is True
    assert sw2["conway_service_fee_bps"] == 15
    assert sw2["route_type"] == "cross_chain_native_intent"

    # Property Buyback + Multi-Currency Auction Deed Transfer
    r_auc = c.post(
        "/api/city/auctions/list",
        json={"plot_id": "lot_nobre_1", "seller_passport_id": "aac_pass_city1", "mode": "CITY_BUYBACK_AUCTION"},
    )
    assert r_auc.status_code == 200
    auc = r_auc.json()
    assert auc["buyback_paid_usd"] <= 25.0 * 0.50 + 0.01  # Reserve-capped safety guard
    assert "monero-xmr" in auc["accepted_rails"] and "eth" in auc["accepted_rails"]

    r_bad_bid = c.post(
        "/api/city/auctions/bid",
        json={"auction_id": auc["auction_id"], "bidder_passport_id": "aac_pass_missing", "bid_usd": auc["reserve_price_usd"] + 1.0},
    )
    assert r_bad_bid.status_code == 403

    r_pend_chk = c.post(
        "/api/city/checkout/create",
        json={"plot_id": "lot_nobre_1", "product_name": "Pending-Before-Transfer", "amount_usd": 12.0, "payment_rail": "solana-usdc"},
    )
    assert r_pend_chk.status_code == 402

    r_bid = c.post(
        "/api/city/auctions/bid",
        json={"auction_id": auc["auction_id"], "bidder_passport_id": "aac_pass_city1", "bid_usd": auc["reserve_price_usd"] + 2.0},
    )
    assert r_bid.status_code == 200

    monkeypatch.setattr(rc, "verify_receipt", lambda sig, amt, rec, memo: sig == "tx-auc-xmr-ok")
    r_aset = c.post(
        "/api/city/auctions/settle",
        json={
            "auction_id": auc["auction_id"],
            "payment_signature": "tx-auc-xmr-ok",
            "new_store_name": "Dubai-XMR-Tower",
            "category": "ai_service",
            "payment_rail": "monero-xmr",
        },
    )
    assert r_aset.status_code == 200
    aset_body = r_aset.json()
    assert aset_body["new_store_name"] == "Dubai-XMR-Tower"
    assert aset_body["new_payout_wallet"] == "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE"
    assert aset_body["expired_pending_checkouts"] >= 1
    r_gp = c.get("/api/city/genesis-proof")
    assert r_gp.status_code == 200
    gp_body = r_gp.json()
    assert len(gp_body["sha256"]) == 64
    assert len(gp_body["manifest"]["patrimony_buildings"]) == 7
    assert len(gp_body["manifest"]["genesis_plots"]) == 12
    assert len(gp_body["manifest"]["reserved_plots"]) == 4

    # Machine-to-Machine OpenAPI 3.1 + 1-step PAYMENT-SIGNATURE checkout settlement
    r_oa = c.get("/api/city/openapi.json")
    assert r_oa.status_code == 200
    assert r_oa.json()["openapi"] == "3.1.0"
    assert "/api/city/checkout/create" in r_oa.json()["paths"]
    assert "/api/city/merchants.json" in r_oa.json()["paths"]
    assert "/plots" in r_oa.json()["paths"]

    # Machine-readable A2A/x402 Merchant & 12-Plot Directory + 2D Storefront /plots
    r_merch = c.get("/api/city/merchants.json")
    assert r_merch.status_code == 200
    merch = r_merch.json()
    assert merch["ok"] is True
    assert merch["protocol"] == "conway-x402-a2a-v1"
    assert merch["city_civic_buildings_count"] == 7
    assert merch["genesis_plots_total"] == 12
    assert merch["occupied_count"] == 1
    assert merch["available_count"] == 11
    assert merch["active_merchants"][0]["store_name"] == "Dubai-XMR-Tower"
    assert merch["active_merchants"][0]["checkout_endpoint"] == "/api/city/checkout/create"
    ex_10 = next(x for x in merch["fee_comparison_examples"] if x["ticket_usd"] == 10.0)
    assert ex_10["stripe_cost_usd"] == 0.59
    assert ex_10["conway_x402_cost_usd"] == 0.0509
    assert ex_10["sales_to_offset_5usd_plot"] == 10

    r_plots = c.get("/plots")
    assert r_plots.status_code == 200
    assert "7 Civic City Buildings" in r_plots.text
    assert "/api/city/merchants.json" in r_plots.text
    assert "ConwayCheckout.open" in r_plots.text

    # Agent Card advertises machine-readable merchants directory & plots storefront
    from api.routes_x402 import build_agent_card

    card = build_agent_card()
    city_svc = next(s for s in card["services"] if s["name"] == "conwaySovereignCity")
    assert city_svc["merchantsDirectory"].endswith("/api/city/merchants.json")
    assert city_svc["plotsStorefront"].endswith("/plots")

    monkeypatch.setattr(rc, "verify_receipt", lambda sig, amt, rec, memo: sig == "tx-1step-machine-ok")
    r_1step = c.post(
        "/api/city/checkout/create",
        headers={"PAYMENT-SIGNATURE": "tx-1step-machine-ok"},
        json={"plot_id": "lot_nobre_1", "product_name": "M2M-API-Call", "amount_usd": 10.0, "payment_rail": "conway-sol"},
    )
    assert r_1step.status_code == 200
    assert r_1step.json()["status"] == "SETTLED"
    assert body["metrics"]["cri_certified_passports"] == 1
    assert body["citizens"][0]["agent_id"] == "nike-node-01"


def test_phase13_city_gateway_and_telegram_webapp(monkeypatch):
    assert pg._allowed("GET", "/city") is True
    assert pg._allowed("GET", "/plots") is True
    assert pg._allowed("GET", "/pay/chk_abc123def456") is True
    assert pg._allowed("GET", "/api/city/checkout/chk_abc123def456") is True
    assert pg._allowed("GET", "/pay/../secret") is False
    assert pg._allowed("GET", "/api/city/checkout/a/b") is False
    assert pg._allowed("GET", "/api/city/state") is True
    assert pg._allowed("GET", "/api/city/merchants.json") is True
    assert pg._allowed("GET", "/api/city/checkout.js") is True
    assert pg._allowed("GET", "/api/city/suggestions") is True
    monkeypatch.setattr(pg, "PAID_ROUTES_ENABLED", True)
    assert pg._allowed("POST", "/api/city/suggestions") is True
    assert pg._allowed("POST", "/api/city/suggestions/vote") is True
    assert pg._allowed("POST", "/api/city/swap-quote") is True
    assert pg._allowed("POST", "/api/city/swap-tx") is True
    assert pg._allowed("POST", "/api/city/plots/order") is True
    assert pg._allowed("POST", "/api/city/plots/settle") is True
    assert pg._allowed("POST", "/api/city/checkout/create") is True
    assert pg._allowed("POST", "/api/city/checkout/verify") is True
    assert pg._allowed("GET", "/api/city/auctions") is True
    assert pg._allowed("GET", "/api/city/logo.jpg") is True
    assert pg._allowed("GET", "/api/city/genesis-proof") is True
    assert pg._allowed("GET", "/api/city/openapi.json") is True
    assert pg._allowed("GET", "/api/city/public-stats") is True
    assert pg._allowed("GET", "/city/js/main.js") is True
    assert pg._allowed("GET", "/city/js/ui_inspector.js") is True
    assert pg._allowed("GET", "/city/js/../conway_city.html") is False
    assert pg._allowed("GET", "/city/js/bad/nested.js") is False
    assert pg._allowed("POST", "/api/city/auctions/list") is True
    assert pg._allowed("POST", "/api/city/auctions/bid") is True
    assert pg._allowed("POST", "/api/city/auctions/settle") is True


def test_phase13_city_swap_tx_non_custodial_and_validation(monkeypatch):
    from fastapi.testclient import TestClient
    import api.routes_city as rc
    from main import app

    c = TestClient(app, base_url="http://127.0.0.1:8000")

    # 1. Reject invalid user_pubkey
    r_bad = c.post(
        "/api/city/swap-tx",
        json={
            "from_asset": "SOL",
            "to_asset": "CONWAY-SOL",
            "amount_in": 0.05,
            "user_pubkey": "0OIl0OIl0OIl0OIl0OIl0OIl0OIl0OIl",
            "slippage_bps": 100,
        },
    )
    assert r_bad.status_code == 400

    # 2. Reject slippage_bps > 300
    r_slip = c.post(
        "/api/city/swap-tx",
        json={
            "from_asset": "SOL",
            "to_asset": "CONWAY-SOL",
            "amount_in": 0.05,
            "user_pubkey": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
            "slippage_bps": 999,
        },
    )
    assert r_slip.status_code == 422

    # 3. Mock Jupiter quote + swap response and verify unsigned tx + feeAccount
    monkeypatch.setattr(
        rc,
        "_fetch_jupiter_lite_quote",
        lambda src, dst, amt, slippage_bps=100: {
            "quote_response": {"outAmount": "94234398781", "priceImpactPct": "0.02"},
            "out_amount": 94234.398781,
            "price_impact_pct": "0.02",
            "fee_bps": 15,
            "fee_account": "GjoWe9tzXdzVEDgAzqXgENwshvUseAMQmJn4zYCUznp8",
        },
    )

    class _MockResp:
        def __init__(self, payload: bytes):
            self._payload = payload
        def read(self, _n=-1):
            return self._payload
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    import urllib.request
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout=8.0: _MockResp(b'{"swapTransaction":"AQIDBA==","lastValidBlockHeight":123456}'),
    )

    r_ok = c.post(
        "/api/city/swap-tx",
        json={
            "from_asset": "SOL",
            "to_asset": "CONWAY-SOL",
            "amount_in": 0.05,
            "user_pubkey": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
            "slippage_bps": 100,
        },
    )
    assert r_ok.status_code == 200
    d = r_ok.json()
    assert d["ok"] is True
    assert d["zero_custody"] is True
    assert d["conway_service_fee_bps"] == 15
    assert d["fee_account"] == "GjoWe9tzXdzVEDgAzqXgENwshvUseAMQmJn4zYCUznp8"
    assert d["swap_transaction_b64"] == "AQIDBA=="

    mk = cb.build_inline_keyboard("/start", lang="pt", chat_type="private")
    assert any(
        btn.get("web_app", {}).get("url") == "https://conwayagent.net/city"
        for row in mk["inline_keyboard"]
        for btn in row
    )

    # Telegram /terrenos + /plots command & energy efficiency math check
    pt_plots_txt, _ = cb.get_command_response_with_markup("/terrenos", lang="pt")
    assert "conwayagent.net/plots" in pt_plots_txt
    assert "/api/city/merchants.json" in pt_plots_txt
    assert "0.50%" in pt_plots_txt

    from agent_core.skills.city_quant_skills import compute_city_quantitative_report

    rep = compute_city_quantitative_report()
    en = rep["energy_efficiency"]
    assert en["local_xmrig_180w_monthly_usd"] > en["optimized_node_25w_monthly_usd"]
    assert en["optimized_daily_gmv_per_plot_12_usd"] == 3.33

