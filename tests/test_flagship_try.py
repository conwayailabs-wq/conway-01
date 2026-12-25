"""Regression tests for Item 4 — Mobile-first Flagship Service Page (/try)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from main import app
from scripts.public_gateway import _ALLOWED_EXACT


def test_flagship_try_page_and_402_handshake():
    assert ("GET", "/try") in _ALLOWED_EXACT
    assert ("HEAD", "/try") in _ALLOWED_EXACT

    client = TestClient(app)

    r_html = client.get("/try")
    assert r_html.status_code == 200
    body = r_html.text
    assert 'name="viewport"' in body
    assert "founder-venture-dossier" in body
    assert "$2.50 USDC" in body
    assert "data[0] = 12;" in body  # SPL Token TransferChecked opcode 12
    assert "TransferChecked" in body
    assert "dexscreener" not in body.lower()

    # Timed live HTTP 402 handshake against the real flagship endpoint
    r_402 = client.post(
        "/api/v1/services/execute",
        json={
            "service_id": "founder-venture-dossier",
            "payload": {
                "idea": "x402 API gateway for Solana AI agents",
                "target_customer": "Solana developers",
                "proposed_solution": "Zero-API-key USDC micropayments",
            },
        },
    )
    assert r_402.status_code == 402
    assert "www-authenticate" in {k.lower() for k in r_402.headers.keys()}
    q = r_402.json().get("quote") or {}
    assert q.get("service_id") == "founder-venture-dossier"
    assert float(q.get("price_usdc") or 0.0) == 2.5
    assert str(q.get("quote_id") or "").startswith("q_")

