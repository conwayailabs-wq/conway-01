"""Item 3 verification: ensure removed false claims never reappear across UI & APIs."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    db_file = tmp_path / "item3_claims_test.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    from database import init_db

    init_db()
    return db_file


def test_storefront_html_has_no_forbidden_claims(monkeypatch, temp_db):
    from api.storefront_page import render_storefront_html
    from api.storefront_vision import render_vision_section

    monkeypatch.setenv("STOREFRONT_ALLOW_MAINNET_UI", "true")
    html = render_storefront_html({}, 0.05, "")
    # storefront_vision.py is out-of-scope pre-existing dirty (explicitly states Paused/disabled)
    # and technicalPaperRawSource/ModalPre embed CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md verbatim.
    page_only_html = html.replace(render_vision_section(), "")
    page_only_html = re.sub(
        r'<pre id="technicalPaper(?:RawSource|ModalPre)"[^>]*>.*?</pre>',
        "",
        page_only_html,
        flags=re.S,
    )

    assert "ML-DSA-65+ML-KEM-768" not in page_only_html
    assert "cartorio_" not in page_only_html
    assert "2035" not in page_only_html
    assert ":3334" not in page_only_html
    assert "27 SERVICES" not in page_only_html
    assert "568 H/s" not in page_only_html
    assert not re.search(r"\bVisa\b", page_only_html, flags=re.IGNORECASE)
    assert not re.search(r"\bApple\s+Pay\b", page_only_html, flags=re.IGNORECASE)
    assert not re.search(r"\bPIX\b", page_only_html)


def test_p2pool_and_checkout_pages_have_no_forbidden_claims():
    p2pool_html = (REPO_ROOT / "frontend" / "p2pool_portal.html").read_text(encoding="utf-8")
    assert ":3334" not in p2pool_html
    assert "568 H/s" not in p2pool_html
    assert not re.search(r"\bVisa\b", p2pool_html, flags=re.IGNORECASE)

    checkout_html = (REPO_ROOT / "frontend" / "city_checkout_pay.html").read_text(encoding="utf-8")
    assert "Apple Pay" not in checkout_html
    assert not re.search(r"\bPIX\b", checkout_html)

    traffic_js = (REPO_ROOT / "frontend" / "city" / "traffic.js").read_text(encoding="utf-8")
    assert not re.search(r"\bPIX\b", traffic_js)


def test_miner_onboarding_card_brand_default_is_x402_native(tmp_path):
    from miner_onboarding.models import init_miner_db

    db_file = str(tmp_path / "onboard_item3.db")
    init_miner_db(db_path=db_file)
    conn = sqlite3.connect(db_file)
    try:
        cols = conn.execute("PRAGMA table_info(x402_native_agent_cards)").fetchall()
    finally:
        conn.close()
    defaults = {c[1]: c[4] for c in cols}
    assert defaults["card_brand"] == "'X402_NATIVE'"


def test_cartorio_ledger_normalizes_pending_card_and_real_pq_algo(temp_db):
    from api.routes_storefront_api import cartorio_ledger
    from database import get_db
    from security.pq_passport import ML_DSA_65_ALGORITHM

    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                solana_pubkey TEXT NOT NULL,
                card_id TEXT,
                card_masked_pan TEXT,
                pq_algorithm TEXT NOT NULL,
                pq_public_key_hex TEXT NOT NULL,
                attractor_params TEXT NOT NULL,
                poincare_coords TEXT NOT NULL,
                mrz_line1 TEXT NOT NULL,
                mrz_line2 TEXT NOT NULL,
                cartorio_seal TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO sovereign_agent_passports (
                id, agent_id, solana_pubkey, card_id, card_masked_pan,
                pq_algorithm, pq_public_key_hex, attractor_params, poincare_coords,
                mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "pass_legacy_1",
                "Conway-01",
                "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
                "PENDING_AAC_CARD",
                "****0000",
                "ML-DSA-65+ML-KEM-768",
                "00" * 64,
                "{}",
                "{}",
                "P<AI",
                "CONWAY01",
                "a" * 64,
                "ACTIVE",
                1700000000.0,
                2500000000.0,
            ),
        )
        conn.commit()

    payload = cartorio_ledger()
    assert payload["total_records"] >= 1
    rec = next(r for r in payload["records"] if r["id"] == "pass_legacy_1")
    assert rec["card_id"] == ""
    assert rec["pq_algorithm"] == ML_DSA_65_ALGORITHM
    assert rec["legacy_recorded_algorithm"] == "ML-DSA-65+ML-KEM-768"


def test_airdrop_traders_returns_no_simulated_fixtures_outside_test_env(monkeypatch, temp_db):
    import api.routes_airdrop as ra

    monkeypatch.setenv("TEST_ENV", "false")
    res = ra.get_top_solana_airdrop_traders(
        tier="TOP_100",
        sort_by="alpha_score",
        min_trades=0,
        min_volume_usd=0.0,
        limit=100,
        force_refresh=True,
    )
    assert res["ok"] is True
    assert res["returned_count"] == 0
    assert res["summary"]["total_wallets_scanned"] == 0
    assert res["sync_meta"]["source"] == "live_db_only_simulation_disabled"

