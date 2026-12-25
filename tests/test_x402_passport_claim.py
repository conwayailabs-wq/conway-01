import base64
import sqlite3
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
from solders.keypair import Keypair


def test_x402_one_paid_order_claims_one_passport(monkeypatch, tmp_path):
    import api.routes_city as rc

    db = tmp_path / "x402_passport.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE work_orders (id TEXT, payer_wallet TEXT, status TEXT, payment_signature TEXT)")
    conn.execute(
        """CREATE TABLE sovereign_agent_passports (
            id TEXT PRIMARY KEY, agent_id TEXT, solana_pubkey TEXT, card_id TEXT,
            card_masked_pan TEXT, pq_algorithm TEXT, pq_public_key_hex TEXT,
            attractor_params TEXT, poincare_coords TEXT, mrz_line1 TEXT,
            mrz_line2 TEXT, cartorio_seal TEXT, status TEXT,
            created_at REAL, expires_at REAL
        )"""
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(rc, "get_db", lambda: sqlite3.connect(db))

    kp = Keypair()
    pubkey = str(kp.pubkey())
    ts = int(time.time())
    message = f"conway-x402-passport-claim|{pubkey}|{ts}".encode("utf-8")
    signature = base64.b64encode(bytes(kp.sign_message(message))).decode("ascii")
    payload = {"solana_pubkey": pubkey, "agent_name": "x402-agent", "ts": ts, "signature": signature}

    app = FastAPI()
    app.include_router(rc.router)
    client = TestClient(app)

    denied = client.post("/api/city/x402/claim-passport", json=payload)
    assert denied.status_code == 402
    assert denied.json()["required_paid_orders"] == 1

    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO work_orders VALUES (?, ?, 'DELIVERED', ?)",
        ("order-1", pubkey, "paid-signature"),
    )
    conn.commit()
    conn.close()

    issued = client.post("/api/city/x402/claim-passport", json=payload)
    assert issued.status_code == 200, issued.text
    assert issued.json()["status"] == "ISSUED"
    assert issued.json()["badge"] == "X402_OPERATOR"

    again = client.post("/api/city/x402/claim-passport", json=payload)
    assert again.status_code == 200
    assert again.json()["status"] == "ALREADY_CLAIMED"
    assert again.json()["passport_id"] == issued.json()["passport_id"]
