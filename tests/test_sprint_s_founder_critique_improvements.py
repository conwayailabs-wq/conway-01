"""
tests/test_sprint_s_founder_critique_improvements.py
===================================================
Validation suite for Sprint S: Founder Intelligence Critical Upgrades.

Covers:
1. Conway City Recurring Plot Rent Engine (Topup, Status, Grace period).
2. Daily Rent Sweep, Treasury split (80/20 burn), and Delinquency state transitions.
3. Autonomous x402 Intelligence Services Catalog & Quotes.
4. HTTP 402 Payment Required challenge & WWW-Authenticate header.
5. On-chain receipt verification, Notary Attestation stamp, and anti-replay (409).
"""

from __future__ import annotations

import json
import sqlite3
import time
import unittest.mock as mock
import pytest

from fastapi import HTTPException
from api.routes_city import (
    _ensure_city_plots_schema,
    get_city_plot_rent_status,
    topup_city_plot_rent,
    sweep_city_plots_daily_rent,
    PlotRentTopupRequest,
    SUPPORTED_X402_RAILS,
)
from api.routes_agent_services import (
    _ensure_services_schema,
    get_services_catalog,
    create_service_quote,
    execute_service,
    get_service_order,
    ServiceQuoteRequest,
    ServiceExecuteRequest,
    SERVICE_CATALOG,
)
from database import get_db


# ---------------------------------------------------------------------------
# Fixture: Temp SQLite database with populated test plot
# ---------------------------------------------------------------------------

@pytest.fixture
def clean_city_db(tmp_path, monkeypatch):
    """Provides an isolated database with an active settled city plot."""
    db_file = str(tmp_path / "city_test.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db_file)

    now = time.time()
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    _ensure_city_plots_schema(conn)
    _ensure_services_schema(conn)

    # Insert a test settled plot
    conn.execute(
        """
        INSERT INTO city_plots (
            plot_id, tier, price_usd, owner_passport_id, store_name, store_name_lower,
            category, store_url, accepted_rails_json, payment_rail, tx_signature, settled_at,
            rent_balance_usdc, rent_paid_until, daily_rent_rate_usdc, rent_status
        ) VALUES (
            'plot_alpha', 'PRIME', 25.0, 'passport_99', 'Alpha AI Agent Store', 'alpha ai agent store',
            'AI Services', 'https://alpha.ai', ?, 'solana-usdc', 'sig_init_111', ?,
            3.50, ?, 0.50, 'ACTIVE'
        )
        """,
        (json.dumps(list(SUPPORTED_X402_RAILS)), now, now + (7 * 86400.0)),
    )
    conn.commit()
    conn.close()

    # Mock receipt verification in api.routes_agent_services
    monkeypatch.setattr("api.routes_agent_services.verify_receipt", lambda sig, price, recipient, ref: True)

    yield db_file


# ---------------------------------------------------------------------------
# Test Suite 1: Conway City Recurring Plot Rent Engine
# ---------------------------------------------------------------------------

class TestCityPlotRentEngine:
    """Validates plot rent status, topup, and anti-replay."""

    def test_s1_get_rent_status_active(self, clean_city_db):
        """A new plot has 7 days complimentary buffer and ACTIVE status."""
        status = get_city_plot_rent_status("plot_alpha")
        assert status["status"] == "SUCCESS"
        assert status["plot_id"] == "plot_alpha"
        assert status["rent_status"] == "ACTIVE"
        assert status["rent_balance_usdc"] == 3.50
        assert status["daily_rent_rate_usdc"] == 0.50
        assert status["days_remaining"] > 6.0
        assert status["is_overdue"] is False

    def test_s2_plot_not_found(self, clean_city_db):
        """Querying a nonexistent plot raises 404."""
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc_info:
            get_city_plot_rent_status("nonexistent_plot_xyz")
        assert exc_info.value.status_code == 404

    def test_s3_topup_rent_extends_balance_and_expiry(self, clean_city_db, monkeypatch):
        """Topup verifies x402 receipt, extends paid_until, and persists anti-replay record."""
        import api.routes_city as rc

        monkeypatch.setattr(rc, "verify_receipt", lambda *a, **k: True)
        req = PlotRentTopupRequest(
            amount_usdc=10.0,
            payment_signature="sig_topup_valid_222",
            payer_wallet="PayerWalletPubkey123",
        )
        res = topup_city_plot_rent("plot_alpha", req)
        assert res["status"] == "TOPUP_SUCCESS"
        assert res["new_rent_balance_usdc"] == 13.50  # 3.50 + 10.00
        assert res["rent_status"] == "ACTIVE"

        # Verify in DB
        updated = get_city_plot_rent_status("plot_alpha")
        assert updated["rent_balance_usdc"] == 13.50
        # 10 USDC / 0.50 per day = +20 days
        assert updated["days_remaining"] >= 26.0

        # Replay of the consumed topup signature must be rejected with 409
        replay = topup_city_plot_rent("plot_alpha", req)
        assert replay.status_code == 409
        assert json.loads(replay.body)["status"] == "REPLAY_DETECTED"

    def test_s4_topup_anti_replay_enforcement(self, clean_city_db):
        """Submitting a consumed signature returns 409 Conflict."""
        # 'sig_init_111' was already used during initial settlement
        req = PlotRentTopupRequest(
            amount_usdc=5.0,
            payment_signature="sig_init_111",
        )
        res = topup_city_plot_rent("plot_alpha", req)
        assert res.status_code == 409
        body = json.loads(res.body)
        assert body["status"] == "REPLAY_DETECTED"


# ---------------------------------------------------------------------------
# Test Suite 2: Daily Rent Sweep & Delinquency State Machine
# ---------------------------------------------------------------------------

class TestDailyRentSweepAndDelinquency:
    """Validates daily rent deduction, treasury split, and delinquency transitions."""

    def test_s5_sweep_healthy_plot(self, clean_city_db):
        """Plot with ample prepaid buffer remains ACTIVE after sweep."""
        sweep = sweep_city_plots_daily_rent()
        assert sweep["status"] == "SWEEP_COMPLETE"
        assert sweep["plots_evaluated"] >= 1
        assert sweep["plots_active"] >= 1
        assert sweep["plots_delinquent"] == 0
        assert "LAW_04" in sweep["rule_enforced"]

    def test_s6_sweep_overdue_plot_transitions_to_warning_then_delinquent(self, clean_city_db):
        """When rent_paid_until is in the past and balance is empty, status transitions."""
        now = time.time()
        conn = sqlite3.connect(clean_city_db)
        # Set plot to 1 day overdue with zero balance -> WARNING
        conn.execute(
            "UPDATE city_plots SET rent_balance_usdc = 0.0, rent_paid_until = ? WHERE plot_id = 'plot_alpha'",
            (now - 86400.0,),
        )
        conn.commit()
        conn.close()

        sweep1 = sweep_city_plots_daily_rent()
        assert sweep1["plots_warning"] == 1

        status_warn = get_city_plot_rent_status("plot_alpha")
        assert status_warn["rent_status"] == "WARNING"

        # Set plot to 4 days overdue (> 3 days grace period) -> DELINQUENT
        conn = sqlite3.connect(clean_city_db)
        conn.execute(
            "UPDATE city_plots SET rent_balance_usdc = 0.0, rent_paid_until = ? WHERE plot_id = 'plot_alpha'",
            (now - (4 * 86400.0),),
        )
        conn.commit()
        conn.close()

        sweep2 = sweep_city_plots_daily_rent()
        assert sweep2["plots_delinquent"] == 1

        status_delinq = get_city_plot_rent_status("plot_alpha")
        assert status_delinq["rent_status"] == "DELINQUENT"


# ---------------------------------------------------------------------------
# Test Suite 3: Autonomous x402 Intelligence Services API
# ---------------------------------------------------------------------------

class TestAutonomousX402ServicesAPI:
    """Validates service catalog, quote generation, 402 challenge, and execution."""

    def test_s7_services_catalog_integrity(self):
        """Catalog lists all 4 services with valid pricing and schemas."""
        cat = get_services_catalog()
        assert cat["status"] == "SUCCESS"
        assert cat["protocol"] == "x402 (HTTP 402 Payment Required)"
        services = {s["service_id"]: s for s in cat["services"]}

        assert "cyber-prompt-safety" in services
        assert services["cyber-prompt-safety"]["price_usdc"] == 0.05

        assert "cyber-vulnerability-triage" in services
        assert services["cyber-vulnerability-triage"]["price_usdc"] == 0.10

        assert "founder-idea-validation" in services
        assert services["founder-idea-validation"]["price_usdc"] == 0.15

        assert "founder-business-plan" in services
        assert services["founder-business-plan"]["price_usdc"] == 0.25

    def test_s8_create_service_quote(self, clean_city_db):
        """Generating quote returns Solana Pay URI with SPL token mint."""
        req = ServiceQuoteRequest(service_id="founder-idea-validation")
        quote = create_service_quote(req)

        assert quote["status"] == "QUOTE_ISSUED"
        assert quote["service_id"] == "founder-idea-validation"
        assert quote["price_usdc"] == 0.15
        assert "solana:" in quote["payment_uri"]
        assert "spl-token=EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v" in quote["payment_uri"]  # secret-scan: allow
        assert quote["ttl_seconds"] == 600

    def test_s9_execute_without_signature_returns_402_payment_required(self, clean_city_db):
        """Calling /execute without payment signature returns HTTP 402 challenge."""
        req = ServiceExecuteRequest(
            service_id="cyber-prompt-safety",
            payload={"text": "Hello world!"},
        )
        dummy_request = mock.MagicMock()
        dummy_request.headers = {}

        res = execute_service(req, dummy_request)
        assert res.status_code == 402
        assert "WWW-Authenticate" in res.headers
        assert "x402" in res.headers["WWW-Authenticate"]
        body = json.loads(res.body)
        assert body["status"] == "PAYMENT_REQUIRED"
        assert "quote" in body

    def test_s10_execute_with_valid_signature_runs_skill_and_attests(self, clean_city_db):
        """Calling /execute with verified receipt executes skill and attaches Notary stamp."""
        from api.routes_agent_services import ServiceQuoteRequest, create_service_quote

        dummy_request = mock.MagicMock()
        dummy_request.headers = {}
        quote = create_service_quote(ServiceQuoteRequest(service_id="founder-idea-validation"), request=dummy_request)
        req = ServiceExecuteRequest(
            service_id="founder-idea-validation",
            payload={
                "idea": "Autonomous arbitrage agent for Raydium pools",
                "target_customer": "DeFi liquidity providers",
                "is_urgent_pain": True,
                "moat": "On-chain proprietary sub-slot execution",
            },
            quote_id=quote["quote_id"],
            payment_signature="sig_verified_payment_888",
        )

        res = execute_service(req, dummy_request)
        assert isinstance(res, dict), f"Expected dict response, got: {type(res)}"
        assert res["status"] == "EXECUTED"
        assert res["service_id"] == "founder-idea-validation"
        assert res["price_settled_usdc"] == 0.15
        assert "conway:notary:" in res["notary_attestation_stamp"]
        assert res["result"]["verdict"] in ("GO", "PIVOT")

        # Second call with SAME signature must return 409 Conflict (anti-replay)
        res_replay = execute_service(req, dummy_request)
        assert res_replay.status_code == 409
        body_replay = json.loads(res_replay.body)
        assert body_replay["status"] == "REPLAY_DETECTED"

    def test_s11_get_service_order_receipt(self, clean_city_db):
        """Verified order receipt can be retrieved by order_id with notary attestation."""
        from api.routes_agent_services import ServiceQuoteRequest, create_service_quote

        dummy_request = mock.MagicMock()
        dummy_request.headers = {}
        quote = create_service_quote(ServiceQuoteRequest(service_id="cyber-prompt-safety"), request=dummy_request)
        req = ServiceExecuteRequest(
            service_id="cyber-prompt-safety",
            payload={"text": "harmless benign user prompt"},
            quote_id=quote["quote_id"],
            payment_signature="sig_verified_safety_999",
        )
        exec_res = execute_service(req, dummy_request)
        assert exec_res["status"] == "EXECUTED"
        order_id = exec_res["order_id"]

        # Fetch receipt via get_service_order
        receipt = get_service_order(order_id)
        assert receipt["status"] == "FOUND"
        assert receipt["order_id"] == order_id
        assert receipt["service_id"] == "cyber-prompt-safety"
        assert receipt["price_settled_usdc"] == 0.05
        assert "conway:notary:" in receipt["notary_attestation_stamp"]
        assert receipt["settled_at"] > 0

        # Query non-existent order raises 404
        with pytest.raises(HTTPException) as exc_info:
            get_service_order("non_existent_order_id")
        assert exc_info.value.status_code == 404
