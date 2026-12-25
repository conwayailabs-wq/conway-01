"""Funnel contract test for scripts/storefront_probe.py.

The probe is the machine that decides whether the agent's storefront is
buyable, so its REQUEST SHAPE is part of the revenue chain: it must act like a
real client (send the required ``X-Order-Key`` and a supported tariff kind).
Regression: until 2026-09-18 it sent neither, so a perfectly healthy storefront
was reported as "not buyable" (HTTP 400) and the income-learner saw a broken
sales channel.

No network: ``_fetch`` is replaced with a deterministic stand-in.
"""
from __future__ import annotations

import json

import scripts.storefront_probe as sp


def _card_body(services: int = 2) -> str:
    return json.dumps({"services": [{"name": f"s{i}"} for i in range(services)]})


def _payto_body() -> str:
    return json.dumps({"payToAddress": "W" * 44, "payTo": "W" * 44,
                       "network": "solana:mainnet"})


def patches_never_signed(posts) -> bool:
    """The probe may never present a signature that could verify."""
    return all("probe_invalid" in (p["headers"].get("X-Payment") or "probe_invalid")
               for p in posts)


def test_probe_calls_the_paid_route_like_a_real_client(monkeypatch):
    """Both rejected POSTs must carry a valid order key AND a sellable kind."""
    seen = []

    def _fake_fetch(url, method="GET", payload=None, headers=None):
        seen.append({"url": url, "method": method,
                     "payload": payload, "headers": headers or {}})
        if url.endswith("/.well-known/agent-card.json"):
            return {"ok": True, "status": 200, "body": _card_body()}
        if url.endswith("/api/x402/payto"):
            return {"ok": True, "status": 200, "body": _payto_body()}
        return {"ok": False, "status": 402,
                "body": json.dumps({"error": "Payment required"})}

    monkeypatch.setattr(sp, "_fetch", _fake_fetch)
    result = sp.probe_storefront("http://127.0.0.1:8787")

    assert result["buyable"] is True
    assert result["passed"] == result["total"] == 4

    posts = [c for c in seen if c["method"] == "POST"]
    assert len(posts) == 2, "checks 3 and 4 are the mandatory POSTs"
    for call in posts:
        key = call["headers"].get(sp._ORDER_KEY_HEADER, "")
        assert 32 <= len(key) <= 128, "the paid route enforces 32-128 chars"
        assert call["payload"]["kind"] == sp._PROBE_KIND
    # Check 4 must carry a DELIBERATELY invalid payment proof (never a real one).
    assert posts[1]["headers"]["X-Payment"]
    assert patches_never_signed(posts)


def test_hint_carries_the_server_error_so_a_broken_funnel_explains_itself(monkeypatch):
    """That self-explaining hint is how the 2026-09-18 dead end was diagnosed."""
    def _fake_fetch(url, method="GET", payload=None, headers=None):
        if url.endswith("agent-card.json"):
            return {"ok": True, "status": 200, "body": _card_body(1)}
        if url.endswith("/api/x402/payto"):
            return {"ok": True, "status": 200, "body": _payto_body()}
        return {"ok": False, "status": 400,
                "body": json.dumps({"error": "X-Order-Key header required"})}

    monkeypatch.setattr(sp, "_fetch", _fake_fetch)
    result = sp.probe_storefront("http://example.invalid")

    assert result["buyable"] is False
    unpaid = [c for c in result["checks"]
              if c["check"] == "unpaid_post_rejected_402"][0]
    assert not unpaid["ok"]
    assert "X-Order-Key header required" in unpaid["hint"]
