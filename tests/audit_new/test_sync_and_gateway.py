"""
tests/audit_new/test_sync_and_gateway.py
========================================
Lote 2 (SYNC-01) regression suite:
  1. Offline claims consistency (`scripts/claims_check.py`) returns 0 FAIL.
  2. Responsible disclosure metadata (`SECURITY.md` + `/.well-known/security.txt`).
  3. Cartório lookup/ledger serve canonical SHA3-256 digests & `config.NETWORK` (never empty SHA-256).
  4. `OnboardingService` issues 25-year Sovereign Agent Passport with honest PQ envelope id.
  5. `scripts/public_gateway.py` allows public Storefront/Cartório/P2Pool GET routes, denies admin/mock routes,
     and fails closed on mutating/paid routes unless `PAID_ROUTES_ENABLED=True`.
"""
from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from config import config
from main import app
from miner_onboarding.onboarding_service import OnboardingService
import scripts.claims_check as claims_check
import scripts.public_gateway as public_gateway


ROOT = Path(__file__).resolve().parents[2]
EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
TEST_XMR_WALLET = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
TEST_SOL_WALLET = "Bad6i2eKhA7QJKMZYunqGtzBkdbDZmJqcNKEn8GuGNDQ"


def test_claims_check_has_zero_failures():
    results = claims_check.run_checks(ROOT)
    fails = [r for r in results if r.status == "FAIL"]
    assert fails == [], f"Unexpected claims_check FAILs: {fails}"
    by_name = {r.check: r for r in results}
    assert by_name["passport_pq_crypto"].status == "OK"
    assert by_name["passport_validity"].status == "OK"
    assert by_name["burns"].status == "OK"
    assert by_name["public_code_references"].status == "OK"
    assert by_name["placeholder_proof_hashes"].status == "OK"


def test_well_known_security_txt_and_security_md():
    client = TestClient(app)
    resp = client.get("/.well-known/security.txt")
    assert resp.status_code == 200
    assert "Contact:" in resp.text
    assert "Policy:" in resp.text
    assert "Preferred-Languages:" in resp.text
    assert "Expires:" in resp.text
    assert "gitlab.com" not in resp.text
    assert "conway-core-group" not in resp.text
    assert "https://github.com/conwayailabs-wq/conway-01" in resp.text

    head_resp = client.head("/.well-known/security.txt")
    assert head_resp.status_code == 200

    sec_md = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Responsible Disclosure" in sec_md
    assert "/.well-known/security.txt" in sec_md


def test_cartorio_lookup_and_ledger_real_sha3_and_network():
    client = TestClient(app)

    lookup = client.get("/api/cartorio/lookup/conway-01")
    assert lookup.status_code == 200
    body = lookup.json()
    certs = body.get("certificates", [])
    assert len(certs) >= 2
    for cert in certs:
        h = cert["proof_hash"]
        assert len(h) == 64 and all(c in "0123456789abcdef" for c in h)
        assert h != EMPTY_SHA256
        assert cert.get("seal_algorithm") == "SHA3-256"

    ledger = client.get("/api/cartorio/ledger")
    assert ledger.status_code == 200
    lbody = ledger.json()
    assert lbody["network"] == config.NETWORK
    assert lbody["source"] == "live_db"
    assert isinstance(lbody["total_records"], int)
    for rec in lbody["records"]:
        h = rec["hash"]
        assert len(h) == 64 and all(c in "0123456789abcdef" for c in h)
        assert h != EMPTY_SHA256
        assert rec.get("seal_algorithm") == "SHA3-256"


def test_onboarding_passport_25_years_and_honest_envelope_alg():
    temp_dir = tempfile.mkdtemp(prefix="audit_l2_miner_")
    db_path = os.path.join(temp_dir, "l2_miner.db")
    svc = OnboardingService(db_path=db_path)

    reg = svc.register_machine(TEST_XMR_WALLET, TEST_SOL_WALLET)
    miner_id = reg["miner_id"]
    bat = svc.submit_test_battery(
        miner_id=miner_id,
        hashrate_hps=2500.0,
        client_version="xmrig-6.21.0",
        latency_ms=42.0,
        payment_signature="test_sig_" + "x" * 60,
    )
    assert bat["success"] is True

    share = svc.record_share(
        miner_id=miner_id,
        job_id="job_l2_1",
        nonce="0000abcd",
        difficulty=10_000_000_000.0,
        p2pool_diff=30_000_000.0,
        xmr_price_usd=160.0,
    )
    assert share["quittance_achieved"] is True

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT pq_algorithm, created_at, expires_at, cartorio_seal FROM sovereign_agent_passports WHERE agent_id = ?",
            (miner_id,),
        ).fetchone()
    assert row is not None, "Expected Sovereign Agent Passport to be issued after quittance"
    pq_alg, created_at, expires_at, seal = row
    assert pq_alg == "ED25519-SHAKE256-FIPS204-ENVELOPE"
    assert len(seal) == 64
    days = (expires_at - created_at) / 86400.0
    assert 365 * 25 <= days <= 366 * 25


def test_public_gateway_expanded_allowlist_and_strict_denials():
    # Discovery / read-only public storefront routes work even with PAID_ROUTES_ENABLED=False
    with patch.object(public_gateway, "PAID_ROUTES_ENABLED", False):
        for route in (
            "/",
            "/storefront",
            "/p2pool",
            "/pool",
            "/usina",
            "/robots.txt",
            "/.well-known/agent-card.json",
            "/.well-known/security.txt",
            "/.well-known/x402",
            "/.well-known/x402.json",
            "/openapi.json",
            "/api/x402/openapi.json",
            "/api/x402/payto",
            "/api/x402/knowledge",
            "/api/stats",
            "/api/solana/telemetry",
            "/api/cartorio/ledger",
            "/api/cartorio/lookup/conway-01",
            "/api/miner/terms",
            "/api/miner/reconciliation/daily",
            "/api/miner/status/conway-miner-123",
        ):
            assert public_gateway._allowed("GET", route), f"Expected GET {route} to be allowed"

        # Paid/mutating storefront routes fail closed when PAID_ROUTES_ENABLED=False
        for method, route in (
            ("POST", "/api/x402/work"),
            ("GET", "/api/x402/work/wo_123"),
            ("POST", "/api/x402/cards/native/order"),
            ("POST", "/api/x402/cards/native/settle"),
            ("POST", "/api/x402/sales"),
            ("GET", "/api/x402/sales/sale_1"),
            ("POST", "/api/x402/sales/sale_1/cancel"),
            ("POST", "/api/miner/register"),
            ("POST", "/api/miner/test-battery"),
        ):
            assert not public_gateway._allowed(method, route), (
                f"Expected {method} {route} to fail closed when PAID_ROUTES_ENABLED=False"
            )

    # Even with PAID_ROUTES_ENABLED=True, admin, operator, mock cards, traversal, and other methods remain forbidden
    with patch.object(public_gateway, "PAID_ROUTES_ENABLED", True):
        assert public_gateway._allowed("POST", "/api/x402/cards/native/order")
        assert public_gateway._allowed("POST", "/api/x402/sales/sale_1/cancel")
        assert public_gateway._allowed("POST", "/api/miner/register")

        for method, forbidden in (
            ("GET", "/admin"),
            ("GET", "/terminal"),
            ("GET", "/dashboard"),
            ("GET", "/docs"),
            ("GET", "/api/status"),
            ("GET", "/api/wallets"),
            ("POST", "/api/kill"),
            ("POST", "/api/reset"),
            ("POST", "/api/x402/cards/issue"),
            ("GET", "/api/cartorio/lookup/../secrets"),
            ("GET", "/api/miner/status/id/nested"),
            ("POST", "/api/x402/sales/bad/id/cancel"),
            ("PUT", "/api/x402/work"),
            ("DELETE", "/api/x402/sales/sale_1"),
            ("HEAD", "/"),
        ):
            assert not public_gateway._allowed(method, forbidden), (
                f"Expected {method} {forbidden} to remain forbidden"
            )


def test_hsts_and_no_private_gitlab_refs_in_docs():
    import io
    client = TestClient(app)
    plain_resp = client.get("/.well-known/security.txt")
    assert plain_resp.status_code == 200
    assert "strict-transport-security" not in {k.lower() for k in plain_resp.headers}

    https_resp = client.get("/.well-known/security.txt", headers={"X-Forwarded-Proto": "https"})
    assert https_resp.status_code == 200
    assert https_resp.headers.get("Strict-Transport-Security") == "max-age=31536000; includeSubDomains"

    # Gateway _reply always emits HSTS (serves exclusively behind TLS tunnel)
    raw_out = io.BytesIO()
    handler = public_gateway.GatewayHandler.__new__(public_gateway.GatewayHandler)
    handler.request_version = "HTTP/1.1"
    handler.requestline = "GET / HTTP/1.1"
    handler.command = "GET"
    handler.path = "/"
    handler.wfile = raw_out
    handler._headers_buffer = []
    handler._reply(200, b"ok", [("Content-Type", "text/plain")])
    wire = raw_out.getvalue().decode("utf-8", errors="ignore").lower()
    assert "strict-transport-security: max-age=31536000; includesubdomains" in wire

    # Zero private gitlab.com/conway-core-group refs in docs/
    for doc_name in ("INSTITUTIONAL_ARCHITECTURE_DOSSIER.md", "PROMPT_AUDITORIA_AGENTE.md"):
        txt = (ROOT / "docs" / doc_name).read_text(encoding="utf-8")
        assert "gitlab.com/conway-core-group" not in txt.lower()
