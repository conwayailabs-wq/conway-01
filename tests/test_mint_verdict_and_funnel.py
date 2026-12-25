"""Tests for Star Service ('Cola o mint, recebe o veredito'), shareable reports, and /api/facts funnel metrics."""
from __future__ import annotations

import asyncio
import json
import secrets

import pytest

from api import routes_facts, routes_mint_verdict as mv
from database import init_db
from scripts import public_gateway as pg


class _FakeReq:
    def __init__(self, headers: dict):
        self.headers = headers


@pytest.fixture()
def mv_env(tmp_path, monkeypatch):
    db_file = tmp_path / "mint_verdict_test.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    monkeypatch.setenv("TEST_ENV", "true")
    init_db()
    return db_file


def test_01_star_page_and_funnel_view_counter(mv_env):
    resp = mv.mint_verdict_star_page()
    assert resp.status_code == 200
    html = resp.body.decode("utf-8")
    assert "Paste a mint, get an instant verdict." in html
    assert "import requests" in html
    assert "const q = await" in html

    snap = mv.get_funnel_metrics_snapshot()
    assert snap["star_page_views"] == 1
    assert snap["star_quotes_started"] == 0
    assert snap["star_orders_paid"] == 0


def test_02_quote_paid_delivery_and_shareable_report_link(mv_env, monkeypatch):
    mint = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
    order_key = "mv_order_key_" + secrets.token_hex(12)

    # 0. Short X-Order-Key (<32 chars) must return 402 with 32-128 instructions (never 500)
    r_short = asyncio.run(mv.run_mint_verdict(mv.MintVerdictRequest(mint=mint), _FakeReq({"X-Order-Key": "short_key_20_chars__"})))
    assert r_short.status_code == 402
    q_short = json.loads(r_short.body.decode("utf-8"))
    assert q_short["price_usdc"] == 0.50
    assert "32-128" in q_short["instructions"]

    # 1. Quote without payment -> HTTP 402
    r1 = asyncio.run(mv.run_mint_verdict(mv.MintVerdictRequest(mint=mint), _FakeReq({"X-Order-Key": order_key})))
    assert r1.status_code == 402
    q = json.loads(r1.body.decode("utf-8"))
    assert q["service_id"] == "mint_verdict"
    assert q["memo"]
    assert q["price_usdc"] == 0.50

    # 2. Paid run with verified signature -> shareable report
    monkeypatch.setattr("payment_service.work_receipts.verify_receipt", lambda sig, price, to, memo: sig == "ValidSigMintVerdict123")
    r2 = asyncio.run(
        mv.run_mint_verdict(
            mv.MintVerdictRequest(mint=mint),
            _FakeReq({"X-Order-Key": order_key, "X-Payment": "ValidSigMintVerdict123"}),
        )
    )
    assert r2["ok"] is True
    rid = r2["report_id"]
    assert rid.startswith("mv_")
    assert r2["share_url"].endswith(f"/verdict/r/{rid}")
    assert set(r2["report"]["layers"].keys()) == {"preflight_rugcheck", "pump_radar", "analysis"}

    # 3. Shareable report HTML and JSON endpoints work
    rep_json = mv.get_mint_verdict_report_json(rid)
    assert rep_json["mint"] == mint
    rep_html = mv.get_mint_verdict_report_page(rid)
    assert rep_html.status_code == 200
    assert mint in rep_html.body.decode("utf-8")

    # 4. /api/facts reflects aggregate funnel metrics without PII
    facts = routes_facts.build_verified_facts()
    funnel = facts["funnel_metrics"]

    assert funnel["star_quotes_started"] == 2
    assert funnel["star_orders_paid"] == 1
    assert funnel["revenue_by_service"]["mint_verdict"]["paid_orders"] == 1
    assert facts["star_service"]["pricing_status"] == "APPROVED_LIVE"
    assert facts["star_service"]["active_price_usdc"] == 0.50


def test_03_gateway_allows_verdict_routes(monkeypatch):
    monkeypatch.setattr(pg, "X402_WORK_ENABLED", True)
    assert pg._allowed("GET", "/verdict") is True
    assert pg._allowed("GET", "/verdict/r/mv_0123456789abcdef") is True
    assert pg._allowed("GET", "/api/v1/verdict/reports/mv_0123456789abcdef") is True
    assert pg._allowed("POST", "/api/v1/verdict/run") is True
    assert pg._allowed("GET", "/verdict/r/../../etc/passwd") is False

