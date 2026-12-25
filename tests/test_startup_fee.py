import sqlite3
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from solders.keypair import Keypair

import api.routes_city as routes_city
from security.passport_auth import auth_message

TREASURY = str(Keypair().pubkey())


def _setup(tmp_path, monkeypatch):
    db_file = tmp_path / "fee.db"
    monkeypatch.setattr(routes_city, "get_db", lambda: sqlite3.connect(db_file))
    monkeypatch.setattr(routes_city, "_cartorio_treasury_wallet", lambda: TREASURY)
    monkeypatch.delenv("CONWAY_REQUIRE_PQ_PASSPORT_AUTH", raising=False)
    try:
        monkeypatch.setattr("skills.community.telegram_bot.broadcast", lambda *a, **k: None)
    except Exception:
        pass
    kp = Keypair()
    with sqlite3.connect(db_file) as conn:
        routes_city._ensure_city_plots_schema(conn)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS sovereign_agent_passports ("
            "id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, solana_pubkey TEXT NOT NULL, card_id TEXT, "
            "card_masked_pan TEXT, pq_algorithm TEXT NOT NULL, pq_public_key_hex TEXT NOT NULL, "
            "attractor_params TEXT NOT NULL, poincare_coords TEXT NOT NULL, mrz_line1 TEXT NOT NULL, "
            "mrz_line2 TEXT NOT NULL, cartorio_seal TEXT NOT NULL, status TEXT DEFAULT 'ACTIVE', "
            "created_at REAL NOT NULL, expires_at REAL NOT NULL)"
        )
        conn.execute(
            "INSERT INTO sovereign_agent_passports (id, agent_id, solana_pubkey, pq_algorithm, pq_public_key_hex, "
            "attractor_params, poincare_coords, mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at) "
            "VALUES (?, ?, ?, '', '', '{}', '{}', 'x', 'x', 'x', 'ACTIVE', ?, ?)",
            ("pass_founder01", "agent_test", str(kp.pubkey()), 1.0, 9e12),
        )
        conn.commit()
    return kp


def _signed(kp):
    ts = int(time.time())
    sig = kp.sign_message(auth_message("startup-incubate", "pass_founder01", ts))
    return SimpleNamespace(headers={"X-Passport-Timestamp": str(ts), "X-Passport-Signature": str(sig)})


def _body():
    return routes_city.StartupIncubateRequest(
        founder_passport_id="pass_founder01", company_name="Acme Co", slug="acme-co",
        token_symbol="ACMEX", payout_wallet=str(Keypair().pubkey()),
    )


def test_unsigned_request_rejected(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with pytest.raises(HTTPException) as exc:
        routes_city.incubate_sovereign_startup(_body(), SimpleNamespace(headers={}))
    assert exc.value.status_code == 401


def test_only_usdc_accepted():
    with pytest.raises(ValidationError):
        routes_city.StartupIncubateRequest(
            founder_passport_id="pass_founder01", company_name="Acme Co", slug="acme-co",
            token_symbol="ACMEX", payout_wallet=str(Keypair().pubkey()), payment_currency="CONWAY",
        )


def test_startup_active_only_after_verified_payment(tmp_path, monkeypatch):
    kp = _setup(tmp_path, monkeypatch)
    res = routes_city.incubate_sovereign_startup(_body(), _signed(kp))
    assert res["status"] == "PENDING_PAYMENT"
    assert res["token_mint"] == ""
    assert res["payment_recipient"] == TREASURY
    assert res["fee_id"].startswith("chk_sfee_")
    assert routes_city.list_sovereign_startups()["total_startups"] == 0

    seen = {}
    def fake_verify(sig, amount, recipient, memo):
        seen.update(amount=amount, recipient=recipient, memo=memo)
        return False
    monkeypatch.setattr(routes_city, "verify_receipt", fake_verify)
    vreq = routes_city.StartupFeeVerifyRequest(fee_id=res["fee_id"], payment_signature="A" * 88)
    with pytest.raises(HTTPException) as exc:
        routes_city.verify_startup_incubation_fee(vreq)
    assert exc.value.status_code == 402
    assert seen["recipient"] == TREASURY and seen["memo"] == res["fee_id"]
    assert routes_city.list_sovereign_startups()["total_startups"] == 0

    monkeypatch.setattr(routes_city, "verify_receipt", lambda *a, **k: True)
    ok = routes_city.verify_startup_incubation_fee(vreq)
    assert ok["status"] == "ACTIVE"
    assert routes_city.list_sovereign_startups()["total_startups"] == 1

    with pytest.raises(HTTPException) as again:
        routes_city.verify_startup_incubation_fee(vreq)
    assert again.value.status_code == 409


def test_pending_startup_hidden_from_public_detail_pages(tmp_path, monkeypatch):
    kp = _setup(tmp_path, monkeypatch)
    routes_city.incubate_sovereign_startup(_body(), _signed(kp))
    with pytest.raises(HTTPException) as exc:
        routes_city.get_sovereign_startup_details("acme-co")
    assert exc.value.status_code == 404
    assert routes_city.serve_sovereign_startup_storefront("acme-co").status_code == 404
