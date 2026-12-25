"""tests/test_launches_fallback.py - launch feed fallback chain (fail-closed).

Chain: pump.fun -> GeckoTerminal new_pools -> DexScreener boosts.
pump.fun is commonly Cloudflare-blocked (HTTP 530); GeckoTerminal is a
TRUE launch feed (keyless). Any total failure must return {"error": ...},
never raise and never fabricate tokens.
"""
import time

import pytest

import skills.memecoins.tools as tools
from skills.memecoins.tools import (
    fetch_dexscreener_launches,
    fetch_geckoterminal_launches,
    fetch_new_launches,
)

GECKO_MINT = "PKRkFQwnVxsDhkhRqB5yfpWofUFU42R3VubBUJ8pump"


def _gecko_payload():
    return {
        "data": [
            {
                "id": "pool1",
                "attributes": {
                    "name": "SPCOIN / SOL",
                    "pool_created_at": "2026-09-13T12:19:34Z",
                    "base_token_price_usd": "0.0000051",
                    "volume_usd": {"h24": 18.94},
                    "reserve_in_usd": 2500.0,
                },
                "relationships": {
                    "base_token": {"data": {"id": f"solana_{GECKO_MINT}"}}
                },
            }
        ]
    }


def test_gecko_direct_maps_contract():
    fake = {"https://api.geckoterminal.com/api/v2/networks/solana/new_pools?page=1": _gecko_payload()}
    orig = tools._safe_get
    tools._safe_get = lambda url, **kw: fake.get(url, {"error": "no route"})
    try:
        res = fetch_geckoterminal_launches(limit=10)
    finally:
        tools._safe_get = orig
    assert "error" not in res
    assert res["source"] == "geckoterminal_new_pools"
    tok = res["tokens"][0]
    assert tok["mint"] == GECKO_MINT
    assert tok["symbol"] == "SPCOIN"
    assert isinstance(tok["created_timestamp"], float) and tok["created_timestamp"] > 0
    assert tok["priceUsd"] == pytest.approx(0.0000051)
    assert tok["volume24h"] == pytest.approx(18.94)
    assert tok["liquidityUsd"] == pytest.approx(2500.0)


def test_pump_blocked_gecko_serves():
    calls = []

    def fake_get(url, **kw):
        calls.append(url)
        if "pump.fun" in url:
            return {"error": "530"}
        if "geckoterminal" in url:
            return _gecko_payload()
        return {"error": "unreachable"}

    orig = tools._safe_get
    tools._safe_get = fake_get
    try:
        res = fetch_new_launches(limit=10)
    finally:
        tools._safe_get = orig
    assert res["source"] == "geckoterminal_new_pools"
    assert res["tokens"][0]["mint"] == GECKO_MINT
    assert any("pump.fun" in c for c in calls)


def test_gecko_down_falls_to_boosts():
    def fake_get(url, **kw):
        if "geckoterminal" in url or "pump.fun" in url:
            return {"error": "down"}
        return [{"chainId": "solana", "tokenAddress": GECKO_MINT, "symbol": "BOOSTED"}]

    orig = tools._safe_get
    tools._safe_get = fake_get
    try:
        res = fetch_new_launches(limit=10)
    finally:
        tools._safe_get = orig
    assert res["source"] == "dexscreener_boosts"
    assert res["tokens"][0]["mint"] == GECKO_MINT


def test_all_down_fail_closed():
    orig = tools._safe_get
    tools._safe_get = lambda url, **kw: {"error": "network dead"}
    try:
        res = fetch_new_launches(limit=10)
    finally:
        tools._safe_get = orig
    assert "error" in res
    assert "tokens" not in res


def test_gecko_malformed_payload_fail_closed():
    orig = tools._safe_get
    tools._safe_get = lambda url, **kw: {"data": "not-a-list"}
    try:
        res = fetch_geckoterminal_launches()
    finally:
        tools._safe_get = orig
    assert "error" in res


def test_gecko_bad_timestamp_becomes_zero_not_crash():
    payload = _gecko_payload()
    payload["data"][0]["attributes"]["pool_created_at"] = "garbage"
    orig = tools._safe_get
    tools._safe_get = lambda url, **kw: payload
    try:
        res = fetch_geckoterminal_launches()
    finally:
        tools._safe_get = orig
    assert "error" not in res
    assert res["tokens"][0]["created_timestamp"] == 0.0


def test_detect_new_launches_uses_gecko_age_window():
    """Fresh gecko launch (2 min old) passes the 60-minute radar window."""
    now = time.time()
    payload = _gecko_payload()
    payload["data"][0]["attributes"]["pool_created_at"] = (
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 120))
    )

    def fake_get(url, **kw):
        if "pump.fun" in url:
            return {"error": "530"}
        if "geckoterminal" in url:
            return payload
        return {"error": "unreachable"}

    orig = tools._safe_get
    tools._safe_get = fake_get
    try:
        res = tools.detect_new_launches(minutes_old=60)
    finally:
        tools._safe_get = orig
    assert "error" not in res
    assert res["count"] >= 1
    tok = res["tokens"][0]
    assert tok["mint"] == GECKO_MINT
    assert 1.0 <= tok["age_minutes"] <= 5.0
    assert "risk" in tok


def test_old_gecko_launch_filtered_out():
    """A 6-hour-old pool must NOT surface in the 60-minute window."""
    now = time.time()
    payload = _gecko_payload()
    payload["data"][0]["attributes"]["pool_created_at"] = (
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 6 * 3600))
    )

    def fake_get(url, **kw):
        if "pump.fun" in url:
            return {"error": "530"}
        if "geckoterminal" in url:
            return payload
        return {"error": "unreachable"}

    orig = tools._safe_get
    tools._safe_get = fake_get
    try:
        res = tools.detect_new_launches(minutes_old=60)
    finally:
        tools._safe_get = orig
    assert "error" not in res
    assert res["count"] == 0
