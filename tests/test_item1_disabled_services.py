"""ITEM 1 verification: disabled virtual cards, 2035 services, and cartorio_* tiers.

Runs hermetically without TestClient/socketpair and against a temporary SQLite DB.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

DISABLED_KEYS = (
    "virtual_card_issuance",
    "virtual_card_reload",
    "neural_continuity_attestation",
    "flash_compute_arbitrage",
    "synaptic_experience_exchange",
    "synthetic_legal_anchor",
    "agent_malpractice_underwrite",
    "cartorio_agent_registration",
    "cartorio_memory_notarization",
    "cartorio_reputation_attestation",
    "cartorio_contract_seal",
    "cartorio_lineage_proof",
    "cartorio_soul_certificate",
)


class _DummyRequest:
    def __init__(self, body: dict, headers: dict | None = None):
        self._body = body
        self.headers = headers or {}

    async def json(self):
        return self._body

    async def body(self):
        return json.dumps(self._body).encode("utf-8")


def _run_coro(coro):
    try:
        while True:
            coro.send(None)
    except StopIteration as exc:
        return exc.value


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    db_file = tmp_path / "item1_test.db"
    sqlite3.connect(str(db_file)).close()
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    return db_file


@pytest.mark.parametrize("service_key", DISABLED_KEYS)
def test_x402_work_rejects_disabled_services_with_410(service_key, temp_db):
    from api.routes_x402 import request_work

    for payload in (
        {"kind": service_key, "request": "run"},
        {"kind": "analysis", "service": service_key, "request": "run"},
        {"kind": "analysis", "request": f"[Service: {service_key}] test prompt"},
    ):
        resp = _run_coro(request_work(_DummyRequest(payload)))
        assert resp.status_code == 410
        body = json.loads(resp.body.decode("utf-8"))
        assert body["status"] == "DISABLED"
        assert body["service"] == service_key


def test_virtual_card_endpoints_return_410_disabled(temp_db):
    from api.routes_storefront_api import (
        create_native_card_order,
        issue_agent_card,
        settle_native_card,
    )

    for fn, payload in (
        (issue_agent_card, {"agent_name": "bot", "wallet": "1111"}),
        (create_native_card_order, {"amount_usd": 10.0, "agent_id": "conway-01"}),
        (settle_native_card, {"order_id": "ord_1", "payment_signature": "sig_1", "amount_usd": 10.0}),
    ):
        resp = _run_coro(fn(_DummyRequest(payload)))
        assert resp.status_code == 410
        body = json.loads(resp.body.decode("utf-8"))
        assert body["status"] == "DISABLED"


def test_storefront_ui_excludes_all_disabled_services(monkeypatch, temp_db):
    from api.storefront_page import render_storefront_html

    monkeypatch.setenv("STOREFRONT_ALLOW_MAINNET_UI", "true")
    html = render_storefront_html({}, 0.05, "")

    assert "15 SERVICES" in html
    assert "27 SERVICES" not in html
    assert "Autonomous AI 2035" not in html
    assert "setCategoryFilter('cartorio'" not in html
    assert "setCategoryFilter('ai2035'" not in html
    assert "setCategoryFilter('cards'" not in html
    assert "Issue Native x402 Card" not in html
    assert "fetch('/api/x402/cards/native/order'" not in html
    assert "fetch('/api/x402/cards/native/settle'" not in html
    assert 'value="virtual_card_issuance"' not in html

    for key in DISABLED_KEYS:
        assert key not in html, f"disabled key still present in UI HTML: {key}"

