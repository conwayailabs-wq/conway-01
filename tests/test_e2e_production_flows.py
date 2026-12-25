"""End-to-end verification of core Conway-01 HTTP flows against FastAPI app + real SQLite + Ed25519."""
import base64
import hashlib
import json
import secrets
import sqlite3
import time

from fastapi.testclient import TestClient
from solders.keypair import Keypair

from main import app
import database


def _setup_e2e_db(monkeypatch, tmp_path):
    db_file = str(tmp_path / "e2e_prod.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db_file)
    monkeypatch.setattr(database, "_DB_FILE", db_file, raising=False)
    database.init_db()
    return db_file


def test_e2e_core_flows_honest_and_authenticated(monkeypatch, tmp_path):
    db_file = _setup_e2e_db(monkeypatch, tmp_path)
    client = TestClient(app, base_url="http://localhost")

    # 1. Public telemetry endpoints reflect real empty/critical state (never fake data)
    r_surv = client.get("/api/x402/survival")
    assert r_surv.status_code == 200
    surv = r_surv.json()
    assert surv["tier"] in ("CRITICAL", "DEAD")
    assert surv["emancipated"] is False

    r_lb = client.get("/api/miner/leaderboard")
    assert r_lb.status_code == 200
    lb = r_lb.json()
    assert lb["total_active_workers"] == 0
    assert lb["leaderboard"] == []

    # 2. x402 work order: 402 -> settled Lightning preimage -> 202 PAID_PENDING -> persisted in DB
    r_402 = client.post("/api/x402/work", json={"request": "analyze solana liquidity", "kind": "analysis"})
    assert r_402.status_code == 402

    from payment_service.lightning_receipts import register_lightning_invoice, required_sats_for_usd
    preimage_bytes = secrets.token_bytes(32)
    preimage_hex = preimage_bytes.hex()
    pay_hash = hashlib.sha256(preimage_bytes).hexdigest()
    register_lightning_invoice(pay_hash, amount_sats=required_sats_for_usd(0.05) + 10, settled=True, ttl_seconds=600)

    v2_hdr = base64.b64encode(
        json.dumps({"x402Version": 2, "scheme": "lightning", "payload": {"preimage": preimage_hex, "payment_hash": pay_hash}}).encode()
    ).decode("ascii")
    r_paid = client.post(
        "/api/x402/work",
        headers={"PAYMENT-SIGNATURE": v2_hdr, "X-Order-Key": "e2e_" + ("k" * 39)},
        json={"request": "analyze solana liquidity", "kind": "analysis"},
    )
    assert r_paid.status_code == 202
    assert r_paid.json()["status"] == "PAID_PENDING"

    with sqlite3.connect(db_file) as conn:
        wo_cnt = conn.execute("SELECT COUNT(*) FROM work_orders").fetchone()[0]
    assert wo_cnt >= 1

    # 3. City passport-authenticated action fails closed without signature, succeeds with Ed25519
    kp = Keypair()
    pk_str = str(kp.pubkey())
    pass_id = "pass_e2e_1"
    from api.routes_storefront_api import _ensure_sovereign_passports_schema
    from api.routes_city import _ensure_city_plots_schema
    with sqlite3.connect(db_file) as conn:
        _ensure_sovereign_passports_schema(conn)
        _ensure_city_plots_schema(conn)
        now = time.time()
        conn.execute(
            "INSERT INTO sovereign_agent_passports "
            "(id, agent_id, solana_pubkey, pq_algorithm, pq_public_key_hex, attractor_params, poincare_coords, "
            "mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at) "
            "VALUES (?, 'e2e_agent', ?, 'ED25519', 'pk', '{}', '{}', 'm1', 'm2', 'seal', 'ACTIVE', ?, ?)",
            (pass_id, pk_str, now - 10, now + 86400),
        )
        conn.commit()

    r_no_sig = client.post(
        "/api/city/startups/incubate",
        json={
            "founder_passport_id": pass_id,
            "company_name": "E2E Labs",
            "slug": "e2e-labs",
            "token_symbol": "E2ETOK",
            "payout_wallet": pk_str,
        },
    )
    assert r_no_sig.status_code == 401

    from security.passport_auth import auth_message
    ts_int = int(time.time())
    ts_str = str(ts_int)
    sig_auth = str(kp.sign_message(auth_message("startup-incubate", pass_id, ts_int)))
    r_ok_sig = client.post(
        "/api/city/startups/incubate",
        headers={"X-Passport-Timestamp": ts_str, "X-Passport-Signature": sig_auth},
        json={
            "founder_passport_id": pass_id,
            "company_name": "E2E Labs",
            "slug": "e2e-labs",
            "token_symbol": "E2ETOK",
            "payout_wallet": pk_str,
        },
    )
    assert r_ok_sig.status_code == 200
    assert r_ok_sig.json()["token_symbol"] == "E2ETOK"

    # 4. Airdrop profit gate & Ed25519 pull claim
    import finance.reconciliation_state as rs
    monkeypatch.setattr(rs, "current_state", lambda: {"status": "UNRECONCILED", "distributable_profit_usdc": 0.0})
    r_air_st = client.get("/api/solana/airdrop/claim/status")
    assert r_air_st.status_code == 200
    assert r_air_st.json()["profit_gate_open"] is False

    monkeypatch.setattr(rs, "current_state", lambda: {"status": rs.RECONCILED, "distributable_profit_usdc": 100.0, "onchain_usdc_balance": 200.0})
    r_chk = client.get(f"/api/solana/airdrop/claim/check?wallet={pk_str}")
    assert r_chk.status_code == 200
    chk = r_chk.json()
    assert chk["eligible"] is True
    claim_msg = chk["claim_message_to_sign"]
    claim_sig = bytes(kp.sign_message(claim_msg.encode("utf-8"))).hex()

    r_claim = client.post(
        "/api/solana/airdrop/claim",
        json={"wallet_address": pk_str, "signature_proof": claim_sig, "signed_message": claim_msg},
    )
    assert r_claim.status_code == 200
    assert r_claim.json()["ok"] is True

    # Replay must return 409
    r_replay = client.post(
        "/api/solana/airdrop/claim",
        json={"wallet_address": pk_str, "signature_proof": claim_sig, "signed_message": claim_msg},
    )
    assert r_replay.status_code == 409
