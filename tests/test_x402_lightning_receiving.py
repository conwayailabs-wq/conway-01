"""Tests for direct Bitcoin Lightning x402 receiving (LUD-16/LUD-21, quote, settlement, anti-replay, facts)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
from types import SimpleNamespace

import pytest

from api import routes_facts, routes_x402
from database import get_db, init_db
from payment_service import lightning_receipts as lr
from scripts import public_gateway as pg


class _FakeReq:
    def __init__(self, headers: dict, body: dict):
        self.headers = headers
        self._body = body
        self.url = "https://conwayagent.net/api/x402/work"

    async def json(self):
        return self._body

    async def body(self):
        return json.dumps(self._body).encode("utf-8")


@pytest.fixture()
def ln_env(tmp_path, monkeypatch):
    db_file = tmp_path / "ln_x402_test.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    monkeypatch.setenv("TEST_ENV", "true")
    monkeypatch.setattr(lr.config, "LIGHTNING_ADDRESS", "conwayailabs@coinos.io")
    monkeypatch.setattr(routes_x402.config, "LIGHTNING_ADDRESS", "conwayailabs@coinos.io")
    monkeypatch.setattr(lr.config, "BTC_USD_PRICE_APPROX", 95000.0)
    monkeypatch.setattr(lr, "_btc_cache", {"price": 0.0, "fetched_at": 0.0, "source": "config_fallback", "ts_utc": ""})
    init_db()
    return db_file


def test_01_quote_includes_lightning_bolt11_with_rate_and_idempotency(ln_env, monkeypatch):
    preimage = secrets.token_hex(32)
    payment_hash = hashlib.sha256(bytes.fromhex(preimage)).hexdigest()
    bolt11 = "lnbc530n1ptestinvoicebolt11conwayx402"
    verify_url = f"https://names.coinos.io/lnurlp/verify/{payment_hash}"

    calls = {"count": 0}

    class _FakeResp:
        def __init__(self, payload: dict):
            self._data = json.dumps(payload).encode("utf-8")

        def read(self, *_a, **_kw):
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=5.0):
        url = req.full_url
        calls["count"] += 1
        if "/.well-known/lnurlp/" in url:
            return _FakeResp({
                "tag": "payRequest",
                "callback": "https://names.coinos.io/lnurlp/conwayailabs/cb?domain=coinos.io",
                "minSendable": 1000,
                "maxSendable": 500000000,
                "commentAllowed": 200,
            })
        if "/cb?" in url:
            return _FakeResp({"pr": bolt11, "routes": [], "verify": verify_url})
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(lr.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(routes_x402, "_payment_address", lambda: "So11111111111111111111111111111111111111112")

    order_key = "ln_test_order_key_" + secrets.token_hex(12)

    # 1. Default POST /api/x402/work ALWAYS includes real BOLT11, payment_hash, amount_sats, expiry
    req_fast = _FakeReq({"X-Order-Key": order_key}, {"request": "analyze SOL", "kind": "analysis"})
    resp_fast = asyncio.run(routes_x402.request_work(req_fast))
    assert resp_fast.status_code == 402
    assert calls["count"] == 2  # lnurlp metadata + /cb BOLT11
    data_fast = json.loads(resp_fast.body.decode("utf-8"))
    ln_fast = [a for a in data_fast["accepts"] if a.get("scheme") == "lightning"]
    assert len(ln_fast) == 1
    ln = ln_fast[0]
    assert ln["asset"] == "SAT"
    assert ln["network"] == "bip122:000000000019d6689c085ae165831e93"
    assert ln["amount"] == "53"
    assert ln["requiredDeadlineSeconds"] == 600
    assert ln["amount_sats"] == 53
    extra = ln["extra"]
    assert extra["bolt11"] == bolt11
    assert extra["payment_hash"] == payment_hash
    assert extra["fixed_rate"] is False
    assert extra["rate_source"]
    assert extra["rate_timestamp_utc"]
    assert extra["memo"] == data_fast["memo"]

    # 2. Second POST /api/x402/work with same X-Order-Key reuses persisted invoice (0 extra network calls)
    before = calls["count"]
    resp2 = asyncio.run(routes_x402.request_work(req_fast))
    assert resp2.status_code == 402
    assert calls["count"] == before

    # 3. Pre-warmed pool atomic claim binds an unassigned BOLT11 in <2ms with 0 network calls
    preimage_pw = secrets.token_hex(32)
    ph_pw = hashlib.sha256(bytes.fromhex(preimage_pw)).hexdigest()
    bolt11_pw = "lnbc530n1pprewarmedbolt11conwayx402"
    with get_db() as conn:
        cur = conn.cursor()
        lr.ensure_lightning_invoices_schema(cur)
        now = time.time()
        cur.execute(
            """
            INSERT INTO lightning_invoices
                (payment_hash, amount_sats, settled, expires_at, created_at, consumed_at,
                 bolt11, verify_url, order_key_hash, price_usd, fee_sats, btc_usd_rate, rate_source, rate_ts_utc, provider)
            VALUES (?, 53, 0, ?, ?, NULL, ?, ?, '', 0.05, 0, 95000.0, 'coinbase_spot', '2026-12-14T02:00:00Z', 'Coinos')
            """,
            (ph_pw, now + 590.0, now, bolt11_pw, f"https://names.coinos.io/lnurlp/verify/{ph_pw}"),
        )
        conn.commit()
    before_pw = calls["count"]
    other_order_key = "ln_prewarm_key_" + secrets.token_hex(12)
    req_pw = _FakeReq({"X-Order-Key": other_order_key}, {"request": "analyze SOL", "kind": "analysis"})
    resp_pw = asyncio.run(routes_x402.request_work(req_pw))
    assert resp_pw.status_code == 402
    assert calls["count"] == before_pw  # 0 external HTTP calls!
    ln_pw = next(a for a in json.loads(resp_pw.body.decode("utf-8"))["accepts"] if a.get("scheme") == "lightning")
    assert ln_pw["extra"]["bolt11"] == bolt11_pw
    assert ln_pw["extra"]["payment_hash"] == ph_pw

    # 4. Dedicated POST /api/x402/lightning/invoice also reuses bound invoice idempotently
    req_inv = _FakeReq({"X-Order-Key": order_key}, {"kind": "analysis"})
    inv_resp = asyncio.run(routes_x402.create_lightning_invoice_for_work(req_inv))
    assert inv_resp.status_code == 200
    inv_res = json.loads(inv_resp.body.decode("utf-8"))
    assert inv_res["ok"] is True
    assert inv_res["bolt11"] == bolt11
    assert inv_res["payment_hash"] == payment_hash
    assert inv_res["amount_sats"] == 53
    assert inv_res["fixed_rate"] is False


def test_02_settlement_by_payment_hash_idempotent_replay_and_public_ledger(ln_env, monkeypatch):
    preimage = secrets.token_hex(32)
    payment_hash = hashlib.sha256(bytes.fromhex(preimage)).hexdigest()
    bolt11 = "lnbc530n1ptestsettledbolt11"
    verify_url = f"https://names.coinos.io/lnurlp/verify/{payment_hash}"

    order_key = "ln_settle_key_" + secrets.token_hex(14)
    from payment_service.work_receipts import key_digest

    with get_db() as conn:
        cur = conn.cursor()
        lr.ensure_lightning_invoices_schema(cur)
        now = time.time()
        cur.execute(
            """
            INSERT INTO lightning_invoices
                (payment_hash, amount_sats, settled, expires_at, created_at, consumed_at,
                 bolt11, verify_url, order_key_hash, price_usd, fee_sats, btc_usd_rate, rate_source, rate_ts_utc, provider)
            VALUES (?, 53, 0, ?, ?, NULL, ?, ?, ?, 0.05, 0, 95000.0, 'coinbase_spot', '2026-12-13T19:00:00Z', 'Coinos')
            """,
            (payment_hash, now + 600.0, now, bolt11, verify_url, key_digest(order_key)),
        )
        conn.commit()

    monkeypatch.setattr(lr, "_poll_lud21_verify", lambda url, ph: preimage if ph == payment_hash else None)
    monkeypatch.setattr(routes_x402, "_payment_address", lambda: "So11111111111111111111111111111111111111112")
    monkeypatch.setattr("payment_service.work_receipts.verify_receipt", lambda *a, **kw: False)

    # Re-POST with X-Payment: <payment_hash> and same X-Order-Key -> 202 settled
    req1 = _FakeReq(
        {"X-Order-Key": order_key, "X-Payment": payment_hash},
        {"request": "analyze SOL", "kind": "analysis"},
    )
    resp1 = asyncio.run(routes_x402.request_work(req1))
    assert resp1.status_code == 202
    body1 = json.loads(resp1.body.decode("utf-8"))
    assert body1["order_id"]

    # Idempotent re-POST with same X-Order-Key + same payment_hash returns same order_id
    resp2 = asyncio.run(routes_x402.request_work(req1))
    assert resp2.status_code == 202
    body2 = json.loads(resp2.body.decode("utf-8"))
    assert body2["order_id"] == body1["order_id"]

    # Replay attempt with DIFFERENT X-Order-Key must be rejected (409)
    other_key = "ln_attacker_key_" + secrets.token_hex(14)
    req_attack = _FakeReq(
        {"X-Order-Key": other_key, "X-Payment": payment_hash},
        {"request": "analyze SOL", "kind": "analysis"},
    )
    resp_attack = asyncio.run(routes_x402.request_work(req_attack))
    assert resp_attack.status_code == 409

    # Public ledger exposes only privacy-safe fields (no preimage, no order_key)
    ledger = lr.get_public_lightning_ledger()
    assert ledger["verified_payments_count"] == 1
    entry = ledger["payments"][0]
    assert entry["payment_hash"] == payment_hash
    assert entry["amount_sats"] == 53
    assert "preimage" not in entry
    assert "order_key" not in entry


def test_03_expired_invoice_rejected_and_ssrf_host_blocked(ln_env):
    preimage = secrets.token_hex(32)
    payment_hash = hashlib.sha256(bytes.fromhex(preimage)).hexdigest()
    with get_db() as conn:
        cur = conn.cursor()
        lr.ensure_lightning_invoices_schema(cur)
        past = time.time() - 10.0
        cur.execute(
            "INSERT INTO lightning_invoices (payment_hash, amount_sats, settled, expires_at, created_at, consumed_at) VALUES (?, 60, 1, ?, ?, NULL)",
            (payment_hash, past, past - 600.0),
        )
        conn.commit()

    assert lr.verify_lightning_receipt(preimage, 0.05) is False
    assert lr._is_safe_lnurl_host("https://names.coinos.io/lnurlp/verify/abc", "coinos.io") is True
    assert lr._is_safe_lnurl_host("http://names.coinos.io/lnurlp/verify/abc", "coinos.io") is False
    assert lr._is_safe_lnurl_host("https://evil.example.com/lnurlp/verify/abc", "coinos.io") is False


def test_04_gateway_allowlist_and_facts_bridge_receiving(ln_env, monkeypatch):
    monkeypatch.setattr(pg, "X402_WORK_ENABLED", True)
    assert pg._allowed("GET", "/api/x402/lightning/status") is True
    assert pg._allowed("GET", "/api/x402/lightning/ledger") is True
    assert pg._allowed("POST", "/api/x402/lightning/invoice") is True

    rails = routes_facts.build_verified_facts()["payment_rails"]
    ln = rails["bitcoin_lightning"]
    assert ln["status"] == "BRIDGE_RECEIVING"
    assert ln["min_sats"] == lr.LIGHTNING_MIN_SATS
    assert ln["max_sats"] == lr.LIGHTNING_MAX_SATS
    assert ln["fixed_rate"] is False
    assert ln["proof_endpoint"].endswith("/api/x402/lightning/ledger")

