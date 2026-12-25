"""Tests for non-custodial Solana Actions / Blinks and Storefront Trader Trust Strip."""
from __future__ import annotations

import base64

from fastapi.testclient import TestClient
from solders.hash import Hash
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.transaction import Transaction

import main
from api.storefront_page import render_storefront_html
from scripts import public_gateway


def test_actions_manifest_and_metadata_headers():
    with TestClient(main.app) as client:
        r_manifest = client.get("/.well-known/actions.json")
        r_action = client.get("/api/actions/conway")

    assert r_manifest.status_code == 200
    assert r_manifest.headers.get("access-control-allow-origin") == "*"
    assert r_manifest.headers.get("x-action-version") == "2.2.1"
    rules = r_manifest.json().get("rules") or []
    assert any(r.get("apiPath") == "/api/actions/conway" for r in rules)

    assert r_action.status_code == 200
    assert r_action.headers.get("access-control-allow-origin") == "*"
    body = r_action.json()
    assert body["type"] == "action"
    assert body["icon"].startswith("https://conwayagent.net/")
    assert len(body["links"]["actions"]) >= 4


def test_post_conway_action_builds_unsigned_tx_and_validates_inputs(monkeypatch):
    from api import routes_storefront_api

    fake_bh = str(Hash.new_unique())

    async def _fake_bh():
        return {"blockhash": fake_bh, "lastValidBlockHeight": 123456789, "network": "solana-mainnet"}

    monkeypatch.setattr(routes_storefront_api, "get_rpc_blockhash", _fake_bh)
    user_pk = str(Pubkey.new_unique())

    with TestClient(main.app) as client:
        r_ok = client.post("/api/actions/conway?amount=0.05", json={"account": user_pk})
        r_bad_pk = client.post("/api/actions/conway?amount=0.05", json={"account": "not-a-pubkey"})
        r_bad_amt = client.post("/api/actions/conway?amount=999", json={"account": user_pk})
        r_neg_amt = client.post("/api/actions/conway?amount=-1", json={"account": user_pk})

    assert r_ok.status_code == 200
    payload = r_ok.json()
    assert payload["type"] == "transaction"
    tx = Transaction.from_bytes(base64.b64decode(payload["transaction"]))
    assert len(tx.signatures) == 1
    assert tx.signatures[0] == Signature.default()  # strictly unsigned

    assert r_bad_pk.status_code == 400
    assert r_bad_amt.status_code == 400
    assert r_neg_amt.status_code == 400


def test_public_gateway_allows_solana_actions(monkeypatch):
    monkeypatch.setattr(public_gateway, "PAID_ROUTES_ENABLED", True)
    assert public_gateway._allowed("GET", "/.well-known/actions.json") is True
    assert public_gateway._allowed("GET", "/api/actions/conway") is True
    assert public_gateway._allowed("POST", "/api/actions/conway?amount=0.01") is True
    assert public_gateway._allowed("DELETE", "/api/actions/conway") is False


def test_storefront_includes_trader_trust_strip(monkeypatch):
    monkeypatch.setenv("STOREFRONT_ALLOW_MAINNET_UI", "true")
    html = render_storefront_html(
        {
            "stats": {
                "treasury": {
                    "jupiter_lock": {"total_locked_tokens": 13_523_775.210112, "locks_count": 6},
                    "total_supply_burned": 35_530_994.33,
                    "itemized_burned": 513_827,
                }
            }
        },
        0.05,
        "",
    )
    assert 'id="traderTrustStrip"' in html
    assert 'id="btnCopyConwayCa"' in html
    assert "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump" in html
    assert "https://rugcheck.xyz/tokens/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump" in html
    assert "https://jup.ag/swap/SOL-5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump" in html
    assert "zenodo" in html.lower()

