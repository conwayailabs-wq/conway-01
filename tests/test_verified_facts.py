"""Tests for the Verified Facts single source of truth (/facts, /verified, /api/facts)."""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def test_build_verified_facts_structure_and_invariants():
    from api.routes_facts import build_verified_facts, render_facts_html

    facts = build_verified_facts()
    assert facts["canonical_source"] == "https://conwayagent.net/facts"
    assert facts["updated_at_utc"].endswith("Z")

    # 1. Services: exact canonical phrase & 15 + 9 + 2 = 26 breakdown
    svc = facts["services"]
    assert svc["total_count"] == 26
    assert svc["definition"] == (
        "26 total services = 15 paid x402 work APIs (0.05 USDC) + "
        "9 paid Founder & Security services (0.05 USDC-$35.00 USDC) + "
        "2 identity/notary endpoints."
    )
    assert len(svc["paid_x402_work_apis"]) == 15
    assert len(svc["paid_founder_and_security_services"]) == 9
    assert len(svc["identity_and_notary_rails"]) == 2
    assert len(facts.get("changelog") or []) >= 1

    # 2 & 3. Jupiter Lock: 6 escrows with per-escrow unlock dates + Lock #1 active monthly vesting
    jup = facts["jupiter_locks"]
    assert jup["locks_count"] == 6
    assert len(jup["escrows"]) == 6
    l1 = jup["lock1_active_vesting"]
    assert l1["status"] == "ACTIVE_MONTHLY_VESTING"
    assert l1["periods_total"] == 12
    assert l1["periods_elapsed"] >= 1
    assert l1["claimed_onchain_tokens"] >= 0.0
    assert l1["remaining_in_vault_tokens"] > 0.0
    for esc in jup["escrows"]:
        assert esc["escrow"]
        assert esc["unlock_date_utc"]
        assert esc["solscan_escrow_url"].startswith("https://solscan.io/account/")
        assert esc["solscan_creation_tx_url"].startswith("https://solscan.io/tx/")

    # 4. DEX is PumpSwap (via Pump.fun), never Raydium
    tok = facts["token"]
    assert tok["mint"] == "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
    assert "PumpSwap" in tok["dex"]
    assert "raydium" not in tok["dex"].lower()

    # 6. Burns honesty: itemized BurnChecked separated from total supply reduction
    burns = facts["burns"]
    assert len(burns["transactions"]) == 6
    assert burns["itemized_buyback_burn_tokens"] == 513827
    assert burns["total_supply_reduction_tokens"] > burns["itemized_buyback_burn_tokens"]
    assert burns["unitemized_supply_reduction_tokens"] > 35000000

    # 7 & 8. Single Passport ID & single Zenodo Concept DOI (not peer review)
    ident = facts["identity_and_pqc"]
    assert ident["canonical_active_passport_id"] == "aac_pass_8e9bbd45a508"
    disc = facts["disclosures"]
    assert disc["zenodo_doi"] == "10.5281/zenodo.24842494"
    assert "not peer-reviewed" in disc["zenodo_note"].lower()
    assert "cern" not in disc["zenodo_note"].lower()

    # 12, 13, 14, 15. Disclosures
    hw = facts["hardware_and_guardrails"]
    assert hw["hardware"]["measurement_status"] == "estimated_not_metered"
    assert "static" in disc["audit_disclaimer"].lower()
    assert "drex_integration" not in disc

    # HTML renders cleanly with key proofs
    html_out = render_facts_html(facts)
    assert "Conway-01" in html_out
    assert "PumpSwap" in html_out
    assert "aac_pass_8e9bbd45a508" in html_out
    assert "10.5281/zenodo.24842494" in html_out
    assert "513,827" in html_out
    assert "2027-11-05" in html_out
    assert "2027-12-07" in html_out
    assert "drex" not in html_out.lower()


def test_public_gateway_allows_facts_routes():
    from scripts.public_gateway import _ALLOWED_EXACT, _PUBLIC_READ_PREFIXES

    assert ("GET", "/facts") in _ALLOWED_EXACT
    assert ("HEAD", "/facts") in _ALLOWED_EXACT
    assert ("GET", "/verified") in _ALLOWED_EXACT
    assert ("HEAD", "/verified") in _ALLOWED_EXACT
    assert ("GET", "/api/facts") in _ALLOWED_EXACT
    assert ("HEAD", "/api/facts") in _ALLOWED_EXACT
    assert ("POST", "/api/facts") not in _ALLOWED_EXACT
    assert "/api/facts" in _PUBLIC_READ_PREFIXES


def test_facts_endpoints_via_testclient():
    from fastapi.testclient import TestClient
    import main as conway_main

    client = TestClient(conway_main.app)

    r_json = client.get("/api/facts")
    assert r_json.status_code == 200
    body = r_json.json()
    assert body["services"]["total_count"] == 26
    assert body["jupiter_locks"]["locks_count"] == 6

    r_html = client.get("/facts")
    assert r_html.status_code == 200
    assert "text/html" in r_html.headers.get("content-type", "")
    assert "aac_pass_8e9bbd45a508" in r_html.text

    r_alias = client.get("/verified")
    assert r_alias.status_code == 200
    assert "aac_pass_8e9bbd45a508" in r_alias.text
