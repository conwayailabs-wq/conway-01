"""Phase 12 E2E integration tests: CRI 2PL IRT session -> Cartório Passport & Card binding."""
from __future__ import annotations

import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient

from cognitive_index.session_store import PersistentRateLimiter, SessionStore


def test_phase12_cri_result_binds_to_paid_cartorio_passport(monkeypatch, tmp_path):
    import api.routes_cognitive_index as rci
    import api.routes_storefront_api as rsa

    cri_db = tmp_path / "cri_p12.db"
    cal_db = tmp_path / "cri_cal_p12.db"
    card_db = tmp_path / "cartorio_p12.db"

    store = SessionStore(db_path=str(cri_db), calibration_db_path=str(cal_db))
    limiter = PersistentRateLimiter(db_path=str(cri_db), max_requests=200, window_sec=60.0)
    monkeypatch.setattr(rci, "_store", store)
    monkeypatch.setattr(rci, "_rate_limiter", limiter)

    monkeypatch.setattr(rsa, "get_db", lambda: sqlite3.connect(str(card_db)))
    monkeypatch.setattr(rsa.config, "TREASURY_OWNER_WALLET", "", raising=False)
    monkeypatch.setattr(rsa, "verify_receipt", lambda sig, amt, rec, memo: sig == "usdc-p12-sig")

    app = FastAPI()
    app.include_router(rci.router)
    app.include_router(rsa.router)
    c = TestClient(app)

    # 1. Start CRI session
    sess = c.post("/api/cri/sessions", json={"lang": "en", "mode": "agent"}).json()
    sid = sess["session_id"]
    token = sess["session_token"]
    headers = {"X-CRI-Token": token}

    # 2. Paid Passport issuance is enabled; incomplete CRI must be rejected
    r_disabled = c.post(
        "/api/x402/cards/native/settle",
        json={
            "order_id": "ord_p12_inc",
            "payment_signature": "usdc-p12-sig",
            "amount_usd": 10.0,
            "agent_id": "agent-p12",
            "cri_session_id": sid,
            "cri_token": token,
        },
    )
    assert r_disabled.status_code == 400
    assert r_disabled.json()["status"] == "CRI_SESSION_INCOMPLETE"

    # 3. Complete adaptive 2PL IRT session
    for _ in range(25):
        nxt = c.get(f"/api/cri/sessions/{sid}/next", headers=headers).json()
        if str(nxt.get("status", "")).lower() == "completed" or not nxt.get("item"):
            break
        ans = c.post(
            f"/api/cri/sessions/{sid}/answer",
            headers=headers,
            json={"item_id": nxt["item"]["item_id"], "selected_index": 0},
        ).json()
        if str(ans.get("status", "")).lower() == "completed":
            break

    res = c.get(f"/api/cri/sessions/{sid}/result", headers=headers).json()
    assert str(res["status"]).lower() == "completed"
    assert res["cri_attestation"]["certifiable"] is True
    proof_hash = res["cri_attestation"]["cri_proof_hash"]
    assert len(proof_hash) == 64


    r_settled = c.post(
        "/api/x402/cards/native/settle",
        json={
            "order_id": "ord_p12_done",
            "payment_signature": "usdc-p12-sig",
            "amount_usd": 10.0,
            "agent_id": "agent-p12",
            "cri_session_id": sid,
            "cri_token": token,
        },
    )
    assert r_settled.status_code == 200, r_settled.text
    assert r_settled.json()["status"] == "SETTLED"
    assert r_settled.json()["passport_id"].startswith("aac_pass_")
def test_phase12_cri_and_storefront_ui_wiring():
    """Frontend /cri works and storefront removes disabled virtual card checkout calls."""
    import api.routes_cognitive_index as rci
    from api.storefront_page import render_storefront_html

    app = FastAPI()
    app.include_router(rci.router)
    c = TestClient(app)

    r_cri = c.get("/cri")
    assert r_cri.status_code == 200
    assert "bindCriToPassport" in r_cri.text
    assert "conway_cri_attestation" in r_cri.text

    html = render_storefront_html(
        {
            "wallet": "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
            "tier": "DEVNET",
            "network": "solana-devnet",
            "price": 0.05,
        },
        0.05,
        "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE",
    )
    assert 'href="/cri"' in html
    assert "fetch('/api/x402/cards/issue'" not in html
    assert "fetch('/api/x402/cards/native/order'" not in html
    assert "fetch('/api/x402/cards/native/settle'" not in html
