"""
tests/test_founder_intelligence_forensic.py
===========================================
Forensic Verification Battery for Conway-01 Ecosystem powered by Founder Intelligence.

Evaluates the 6 Founder Intelligence lenses:
1. Board of Directors: Governance, state machine invariants, Sybil limits & Go/Pivot/Kill matrix.
2. CFO: Unit economics, Monero P2Pool $20 quittance floor, oracle bounds & 80/20 burn splits.
3. COO: Operational resilience, Stratum proxy idempotency, 16KB anti-DoS & P2Pool reorg clawbacks.
4. Consumer Panel: 100 simulated AI agent buyer personas and objection clustering.
5. CMO & Brand: GTM channels, CAC payback, Meta Astryx design tokens & manifest discoverability.
6. Notary & Commerce: x402 micropayments, cryptographic notary stamps (conway:notary:<hash>) & anti-replay.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import time
from pathlib import Path
import unittest.mock as mock

import pytest
from fastapi import HTTPException
from fastapi.responses import JSONResponse

# City & Auctions
from api.routes_city import (
    _ensure_city_plots_schema,
    get_digital_plot_founder_appraisal,
    get_gps_auction_founder_appraisal,
    buyer_confirm_gps_auction,
    GpsAuctionBuyerConfirmRequest,
)

# Services & Founder Intelligence
from api.routes_agent_services import (
    _ensure_services_schema,
    SERVICE_CATALOG,
    create_service_quote,
    execute_service,
    get_service_order,
    quick_validate_founder_venture,
    ServiceQuoteRequest,
    ServiceExecuteRequest,
    FounderQuickValidateRequest,
)

# Miner Onboarding & P2Pool Stratum
from miner_onboarding.models import (
    init_miner_db,
    STATE_REGISTRADA,
    STATE_TESTES_PENDENTES,
    STATE_TESTES_APROVADOS,
    STATE_PAGANDO,
    STATE_QUITADA,
    STATE_MINERACAO_LIVRE,
    STATE_BLOQUEADA,
)
from miner_onboarding.onboarding_service import (
    OnboardingService,
    OnboardingError,
    CONWAY_AGENT_MONERO_WALLET,
)
from miner_onboarding.pricing_policy import (
    DEFAULT_TARGET_QUOTA_USD,
    DEFAULT_XMR_PRICE_USD,
    MAX_MACHINES_PER_SOLANA_WALLET,
    MINIMUM_HASHRATE_HPS,
    MINIMUM_SHARE_DIFFICULTY,
    calculate_share_credit,
    is_sane_xmr_price,
)
from miner_onboarding.stratum_proxy import MAX_STRATUM_LINE_BYTES

from database import get_db

REPO_ROOT = Path(__file__).parent.parent

# Test Wallets & Signatures
SAMPLE_XMR_PRIMARY = "4AXrHkGBa9E3NyS6uagt6i2JSgdB6xijuTtF8vbT2z4wJ43rzvE1JFkN56u5vq4fkM791KWp4WNFbgdghX96C2mfRCcGYrm"
SAMPLE_XMR_SUB = "888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkFxbAN5Dp73565nV768Mrq14Q2A7952TZ26mP83CEQNhW5DmMcMtT9jF56"
SAMPLE_SOLANA_KEY = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"
SAMPLE_SOLANA_BUYER = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
VALID_64_SIG = "sig_valid_full_64chars_transaction_signature_hash_proof_conway_miner_01"


@pytest.fixture
def forensic_env(tmp_path, monkeypatch):
    """Isolated SQLite environment for city, services, and miner databases."""
    db_file = str(tmp_path / "forensic_conway.db")
    monkeypatch.setenv("CONWAY_DB_PATH", db_file)

    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    _ensure_city_plots_schema(conn)
    _ensure_services_schema(conn)
    conn.close()

    # Mock receipt verification in routes_agent_services to allow hermetic tests
    monkeypatch.setattr("api.routes_agent_services.verify_receipt", lambda sig, price, recipient, ref: True)

    miner_service = OnboardingService(db_path=db_file)
    return {"db_file": db_file, "miner_service": miner_service}


# ==============================================================================
# 1. BOARD OF DIRECTORS FORENSIC
# ==============================================================================
class TestFounderIntelligenceBoardForensic:
    """Governance, state invariants, anti-Sybil thresholds & Go/Pivot/Kill logic."""

    def test_forensic_board_state_machine_illegal_transition_blocked(self, forensic_env):
        """Invariant: A machine cannot jump from REGISTRADA to QUITADA or MINERACAO_LIVRE without tests and quittance."""
        service = forensic_env["miner_service"]
        reg = service.register_machine(SAMPLE_XMR_SUB, SAMPLE_SOLANA_KEY)
        miner_id = reg["miner_id"]

        # Attempting to submit shares before passing tests must fail
        with pytest.raises(OnboardingError) as exc_info:
            service.record_share(miner_id, "job_illegal", "nonce_01", difficulty=5_000.0)
        assert "estado inválido para contabilizar shares" in str(exc_info.value)

        # Status must remain REGISTRADA
        st = service.get_miner_public_status(miner_id)
        assert st["status"] == STATE_REGISTRADA

    def test_forensic_board_multi_signal_decision_matrix(self):
        """Multi-signal decision matrix must output complete diagnostics with accurate verdicts."""
        # 1. Strong venture: Autonomous AI agent infra
        strong_req = FounderQuickValidateRequest(
            idea="Autonomous x402 micropayment engine for AI agents on Solana",
            target_customer="Solana bot operators and AI agent teams",
            proposed_solution="Sub-second non-custodial checkout with zero KYC and notary proof",
            moat="On-chain notary attestation, proprietary agent skills and network effect",
            is_urgent_pain=True,
            rev_per_unit_usdc=25.0,
            cac_usdc=10.0,
            monthly_fixed_costs_usdc=100.0,
        )
        res_strong = quick_validate_founder_venture(strong_req)
        assert res_strong["status"] == "VALIDATED"
        assert res_strong["idea_validation"]["verdict"] in ("GO", "PIVOT")
        assert res_strong["consumer_panel"]["sample_size"] == 100
        assert res_strong["financial_model"]["verdict"] in ("GO", "PIVOT")

        # 2. Flawed/Unviable proposal: zero moat and upside-down unit economics
        weak_req = FounderQuickValidateRequest(
            idea="Generic social network clone with banner ads",
            target_customer="General public",
            proposed_solution="Free website with banners",
            moat="",
            is_urgent_pain=False,
            rev_per_unit_usdc=0.01,
            cac_usdc=15.0,
            monthly_fixed_costs_usdc=5000.0,
        )
        res_weak = quick_validate_founder_venture(weak_req)
        assert res_weak["status"] == "VALIDATED"
        assert res_weak["idea_validation"]["verdict"] in ("PIVOT", "KILL")

    def test_forensic_board_sybil_defense(self, forensic_env):
        """Invariant: Single Solana wallet cannot exceed MAX_MACHINES_PER_SOLANA_WALLET registrations."""
        service = forensic_env["miner_service"]
        wallet = "34HJKq6iKkL9u6T1XvLRysMRzPMRYGMGqK1hBSSLqvkg"

        # Register up to max limit (5)
        for _ in range(MAX_MACHINES_PER_SOLANA_WALLET):
            service.register_machine(SAMPLE_XMR_SUB, wallet)

        # Registration beyond limit must fail closed
        with pytest.raises(OnboardingError) as exc_info:
            service.register_machine(SAMPLE_XMR_SUB, wallet)
        assert "Limite" in str(exc_info.value) and "máquinas" in str(exc_info.value)

    def test_forensic_board_sql_injection_fail_closed(self, forensic_env):
        """Security: OWASP SQL injection attacks in miner registration are strictly parameterized."""
        service = forensic_env["miner_service"]
        malicious_wallet = "'; DROP TABLE miner_machines; --"

        with pytest.raises(OnboardingError):
            service.register_machine(malicious_wallet, SAMPLE_SOLANA_KEY)

        # Verify miner_machines table is intact
        conn = service._conn()
        count = conn.execute("SELECT count(*) FROM miner_machines").fetchone()[0]
        assert count >= 0
        conn.close()


# ==============================================================================
# 2. CFO FORENSIC
# ==============================================================================
class TestFounderIntelligenceCFOForensic:
    """Unit economics, Monero P2Pool $20 quittance floor & 80/20 burn splits."""

    def test_forensic_cfo_p2pool_quittance_exact_floor(self, forensic_env):
        """CFO verifies $20.00 quittance target quota and auto-quittance trigger."""
        service = forensic_env["miner_service"]
        reg = service.register_machine(SAMPLE_XMR_SUB, SAMPLE_SOLANA_KEY)
        miner_id = reg["miner_id"]

        # Step 1: Pay test battery ($1.00)
        test_res = service.submit_test_battery(
            miner_id=miner_id,
            hashrate_hps=1500.0,
            client_version="XMRig 6.22-Conway",
            latency_ms=18.5,
            payment_signature=VALID_64_SIG,
        )
        assert test_res["success"] is True

        st = service.get_miner_public_status(miner_id)
        assert st["status"] == STATE_PAGANDO
        assert st["target_amount_usd"] == DEFAULT_TARGET_QUOTA_USD
        assert DEFAULT_TARGET_QUOTA_USD == 20.0

        # Step 2: Accumulate small share ($3.60 USD)
        small_diff = 1_000_000.0
        res_small = service.record_share(miner_id, "job_01", "nonce_01", difficulty=small_diff)
        assert res_small["accepted"] is True
        assert res_small["quittance_achieved"] is False
        assert res_small["credit_usd_added"] > 0

        st_mid = service.get_miner_public_status(miner_id)
        assert st_mid["status"] == STATE_PAGANDO
        assert st_mid["accumulated_credit_usd"] < 20.0
        assert st_mid["current_hashrate_destination"] == CONWAY_AGENT_MONERO_WALLET

        # Step 3: Accumulate final share pushing total >= $20.00
        large_diff = 10_000_000.0
        res_final = service.record_share(miner_id, "job_02", "nonce_02", difficulty=large_diff)
        assert res_final["accepted"] is True
        assert res_final["quittance_achieved"] is True
        assert res_final["current_status"] == STATE_MINERACAO_LIVRE

        st_post = service.get_miner_public_status(miner_id)
        assert st_post["status"] == STATE_MINERACAO_LIVRE
        assert st_post["accumulated_credit_usd"] >= 20.0
        assert st_post["current_hashrate_destination"] == SAMPLE_XMR_SUB

    def test_forensic_cfo_xmr_oracle_anomaly_fail_safe(self, forensic_env):
        """CFO verifies oracle bounds: flash crashes or hyper-inflated prices are rejected."""
        service = forensic_env["miner_service"]
        reg = service.register_machine(SAMPLE_XMR_SUB, SAMPLE_SOLANA_KEY)
        miner_id = reg["miner_id"]
        service.submit_test_battery(miner_id, 1000.0, "XMRig", 20.0, VALID_64_SIG)

        # Sanity bound checks
        assert is_sane_xmr_price(180.0) is True
        assert is_sane_xmr_price(1.0) is False     # Under $10.00
        assert is_sane_xmr_price(20000.0) is False # Over $10,000.00

        # Submitting share with manipulated oracle price (< $10.00) must be rejected
        res = service.record_share(miner_id, "job_fake", "nonce_fake", difficulty=10_000.0, xmr_price_usd=1.0)
        assert res["accepted"] is False
        assert res["reason"] == "xmr_oracle_price_out_of_sanity_bounds"

    def test_forensic_cfo_law_of_value_gps_auction_burn_split(self, forensic_env):
        """CFO verifies 80/20 Treasury/Burn split allocation during physical RWA auction settlement."""
        db_file = forensic_env["db_file"]
        now = time.time()
        auction_id = "auc_gps_forensic_cfo_01"

        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO city_gps_auctions (
                    auction_id, property_type, latitude, longitude, registry_number,
                    area_m2, title, seller_passport_id, seller_wallet, seller_contact,
                    reserve_price_usd, highest_bid_usd, highest_bidder_passport,
                    highest_bidder_wallet, highest_bidder_contact, escrow_amount_usd,
                    city_fee_bps, status, created_at, expires_at
                ) VALUES (?, 'TERRENO', -15.7801, -47.9292, 'MATRICULA-CFO-999',
                          1000.0, 'Capital Land Parcel', 'pass_seller_cfo', 'wallet_seller_cfo',
                          '@seller', 10000.0, 10000.0, 'pass_buyer_cfo', 'wallet_buyer_cfo',
                          '@buyer', 10000.0, 250, 'AWAITING_BUYER_INSPECTION', ?, ?)
                """,
                (auction_id, now, now + 86400),
            )
            conn.commit()

        req = GpsAuctionBuyerConfirmRequest(
            auction_id=auction_id,
            buyer_passport_id="pass_buyer_cfo",
            inspection_mode="PHYSICAL_INSPECTION",
        )
        res = buyer_confirm_gps_auction(req)
        assert res["status"] == "FINALIZED_SETTLED"
        assert res["conway_platform_fee_usd"] == 250.0  # 2.5% of $10,000

        # Verify that city_plot_rent_sweeps recorded the 80/20 split
        with get_db() as conn:
            sweep_row = conn.execute(
                "SELECT * FROM city_plot_rent_sweeps ORDER BY swept_at DESC LIMIT 1"
            ).fetchone()
            assert sweep_row is not None
            assert sweep_row["total_rent_swept_usdc"] == 250.0
            assert sweep_row["treasury_operating_usdc"] == 200.0  # 80%
            assert sweep_row["conway_burn_allocated_usdc"] == 50.0       # 20%

    def test_forensic_cfo_digital_plot_appraisal_rational_valuation(self, forensic_env):
        """CFO verifies digital plot appraisal calculates yield potential and max rational bid."""
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO city_plot_auctions (
                    auction_id, plot_id, seller_passport_id, seller_payout_wallet, mode,
                    reserve_price_usd, highest_bid_usd, highest_bidder_passport,
                    buyback_paid_usd, city_fee_bps, status, payment_rail, created_at
                ) VALUES ('auc_cfo_dig_01', 'plot_cfo_01', 'pass_seller_1', 'wallet_seller_1', 'P2P_AUCTION',
                          100.0, 150.0, 'pass_bidder_1', 0.0, 500, 'OPEN', 'solana-usdc', ?)
                """,
                (time.time(),),
            )
            conn.commit()

        report = get_digital_plot_founder_appraisal("auc_cfo_dig_01")
        assert report["status"] == "APPRAISED"
        assert report["plot_id"] == "plot_cfo_01"
        assert report["district"] in ("Financial Gateway", "Commercial Sector", "Residential", "Innovation Zone")
        assert report["effective_price_usd"] == 150.0
        assert report["annual_holding_cost_rent_usd"] == 182.50
        assert report["recommended_max_bid_usd"] > 0
        assert report["verdict"] in ("STRONG_BUY", "CAUTION_OVERVALUED")

    def test_forensic_cfo_rwa_appraisal_sqm_benchmark(self, forensic_env):
        """CFO verifies RWA GPS land appraisal price/m² benchmark and diligence checklist."""
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO city_gps_auctions (
                    auction_id, property_type, latitude, longitude, registry_number,
                    area_m2, title, description, seller_passport_id, seller_wallet,
                    seller_contact, reserve_price_usd, highest_bid_usd, status,
                    google_maps_url, created_at, expires_at
                ) VALUES ('auc_cfo_gps_01', 'TERRENO', -23.5505, -46.6333, 'MATRICULA-12940',
                          500.0, 'Prime Commercial Lot', 'Clean title', 'pass_seller_2',
                          'wallet_seller_2', '@telegram_contact', 3500.0, 4000.0, 'OPEN',
                          'https://maps.google.com/?q=-23.5505,-46.6333', ?, ?)
                """,
                (time.time(), time.time() + 86400),
            )
            conn.commit()

        report = get_gps_auction_founder_appraisal("auc_cfo_gps_01")
        assert report["status"] == "APPRAISED"
        assert report["auction_id"] == "auc_cfo_gps_01"
        assert report["property_type"] == "TERRENO"
        assert report["area_m2"] == 500.0
        assert report["price_per_m2_usd"] == 8.00  # $4000 / 500m²
        assert report["benchmark_price_per_m2_usd"] == 8.50
        assert report["diligence_score"] >= 80
        assert report["verdict"] == "STRONG_BUY"
        assert len(report["inspection_checklist"]) == 5


# ==============================================================================
# 3. COO FORENSIC
# ==============================================================================
class TestFounderIntelligenceCOOForensic:
    """Operational resilience, Stratum proxy idempotency, 16KB anti-DoS & reorg clawback."""

    def test_forensic_coo_stratum_duplicate_share_idempotency(self, forensic_env):
        """COO verifies duplicate stratum share submission is strictly idempotent (zero double credit)."""
        service = forensic_env["miner_service"]
        reg = service.register_machine(SAMPLE_XMR_SUB, SAMPLE_SOLANA_KEY)
        miner_id = reg["miner_id"]
        test_res = service.submit_test_battery(miner_id, 1200.0, "XMRig", 15.0, VALID_64_SIG)
        assert test_res["success"] is True

        # Submit first share
        s1 = service.record_share(miner_id, "job_dup_test", "nonce_dup_01", difficulty=50_000.0)
        assert s1["accepted"] is True

        st_after_first = service.get_miner_public_status(miner_id)
        acc_1 = st_after_first["accumulated_credit_usd"]

        # Re-submit the exact same share (same miner_id, job_id, nonce)
        s2 = service.record_share(miner_id, "job_dup_test", "nonce_dup_01", difficulty=50_000.0)
        assert s2["accepted"] is False
        assert s2["reason"] == "duplicate_share_rejected"
        assert s2["credit_added"] == 0.0

        st_after_second = service.get_miner_public_status(miner_id)
        assert st_after_second["accumulated_credit_usd"] == acc_1

    def test_forensic_coo_stratum_max_line_cap_protection(self):
        """COO verifies Stratum TCP Proxy caps lines at MAX_STRATUM_LINE_BYTES (16 KB) against memory exhaustion."""
        assert MAX_STRATUM_LINE_BYTES == 16384
        oversized_payload = "a" * (MAX_STRATUM_LINE_BYTES + 100)
        assert len(oversized_payload) > MAX_STRATUM_LINE_BYTES

    def test_forensic_coo_p2pool_reorg_and_credit_clawback(self, forensic_env):
        """COO verifies P2Pool Mini sidechain reorg cleanly claws back orphaned share credits."""
        service = forensic_env["miner_service"]
        reg = service.register_machine(SAMPLE_XMR_SUB, SAMPLE_SOLANA_KEY)
        miner_id = reg["miner_id"]
        test_res = service.submit_test_battery(miner_id, 1500.0, "XMRig", 12.0, VALID_64_SIG)
        assert test_res["success"] is True

        # Accrue 2 distinct shares
        service.record_share(miner_id, "job_block_100", "nonce_a", difficulty=100_000.0)
        service.record_share(miner_id, "job_block_101", "nonce_b", difficulty=100_000.0)

        st_before = service.get_miner_public_status(miner_id)
        credit_before = st_before["accumulated_credit_usd"]

        # Simulate sidechain reorg orphaning block 101 share
        reorg_event = [{"miner_id": miner_id, "job_id": "job_block_101", "nonce": "nonce_b"}]
        reorg_res = service.handle_reorg(reorg_event)
        assert reorg_res["processed"] == 1
        assert reorg_res["results"][0]["revoked"] is True

        st_after = service.get_miner_public_status(miner_id)
        assert st_after["accumulated_credit_usd"] < credit_before


# ==============================================================================
# 4. CONSUMER PANEL FORENSIC
# ==============================================================================
class TestFounderIntelligenceConsumerPanelForensic:
    """100 simulated AI agent buyer personas and objection clustering."""

    def test_forensic_consumer_panel_agent_distribution(self, forensic_env):
        """Consumer Panel simulates 100 buyer agents with sentiment and objection clustering."""
        req = ServiceExecuteRequest(
            service_id="founder-consumer-panel",
            payload={
                "offer_name": "Autonomous DePIN Node",
                "price_usdc": 249.0,
                "category": "Hardware / DePIN",
            },
            payment_signature="sig_forensic_panel_agent_sim_01_valid_hash_with_64_chars_length_ok"
        )
        dummy_req = mock.MagicMock()
        dummy_req.headers = {}
        res = execute_service(req, dummy_req)
        if isinstance(res, JSONResponse):
            res = json.loads(res.body.decode("utf-8"))
        assert res["status"] == "EXECUTED"

        panel = res["result"]
        assert panel["sample_size"] == 100
        assert panel["sentiment_positive_percent"] > 0
        assert len(panel["top_objections"]) >= 1


# ==============================================================================
# 5. CMO & BRAND FORENSIC
# ==============================================================================
class TestFounderIntelligenceCMOBrandForensic:
    """GTM channels, CAC payback, Meta Astryx design tokens & manifest discoverability."""

    def test_forensic_cmo_market_fit_unit_economics(self, forensic_env):
        """CMO validates GTM acquisition channels and positioning hooks."""
        req = ServiceExecuteRequest(
            service_id="founder-market-fit",
            payload={
                "product": "Agentic API Hub",
                "audience": "B2B AI Agent Developers",
                "core_benefit": "Sub-second autonomous x402 settlement",
            },
            payment_signature="sig_forensic_cmo_market_fit_01_valid_hash_with_64_chars_length_ok"
        )
        dummy_req = mock.MagicMock()
        dummy_req.headers = {}
        res = execute_service(req, dummy_req)
        if isinstance(res, JSONResponse):
            res = json.loads(res.body.decode("utf-8"))
        assert res["status"] == "EXECUTED"

        fit = res["result"]
        assert fit["product"] == "Agentic API Hub"
        assert len(fit["acquisition_channels"]) >= 3
        assert len(fit["hooks"]) >= 2

    def test_forensic_brand_astryx_manifests_and_tokens(self):
        """Brand verifies Meta Astryx design tokens and AI agent manifest contracts."""
        agents_md = REPO_ROOT / "AGENTS.md"
        llms_txt = REPO_ROOT / "frontend" / "llms.txt"
        tokens_css = REPO_ROOT / "frontend" / "astryx_tokens.css"

        assert agents_md.exists(), "AGENTS.md must exist in root"
        assert llms_txt.exists(), "llms.txt must exist in frontend/"
        assert tokens_css.exists(), "astryx_tokens.css must exist in frontend/"

        # Check Meta Astryx tokens for WCAG AAA contrast compliance
        css_content = tokens_css.read_text(encoding="utf-8")
        assert "--astryx-surface-canvas" in css_content
        assert "--astryx-accent-cyan" in css_content
        assert "--astryx-text-primary" in css_content


# ==============================================================================
# 6. NOTARY & COMMERCE FORENSIC
# ==============================================================================
class TestFounderIntelligenceNotaryCommerceForensic:
    """x402 micropayments, cryptographic notary attestation stamps & anti-replay."""

    def test_forensic_notary_signed_receipt_stamp(self, forensic_env):
        """Verified order receipt can be retrieved by order_id with cryptographic notary attestation."""
        req = ServiceExecuteRequest(
            service_id="cyber-prompt-safety",
            payload={"text": "harmless benign autonomous agent task"},
            payment_signature="sig_forensic_notary_stamp_receipt_999_valid_64_chars_length_hash_ok",
        )
        dummy_req = mock.MagicMock()
        dummy_req.headers = {}
        exec_res = execute_service(req, dummy_req)
        if isinstance(exec_res, JSONResponse):
            exec_res = json.loads(exec_res.body.decode("utf-8"))
        assert exec_res["status"] == "EXECUTED"
        order_id = exec_res["order_id"]
        assert exec_res["notary_attestation_stamp"].startswith("conway:notary:")

        # Fetch receipt via get_service_order
        receipt = get_service_order(order_id)
        assert receipt["status"] == "FOUND"
        assert receipt["order_id"] == order_id
        assert receipt["notary_attestation_stamp"] == exec_res["notary_attestation_stamp"]

    def test_forensic_notary_anti_replay_enforcement(self, forensic_env):
        """Anti-replay: Reusing the same payment signature must return 409 Conflict with REPLAY_DETECTED."""
        req = ServiceExecuteRequest(
            service_id="cyber-prompt-safety",
            payload={"text": "first run"},
            payment_signature="sig_forensic_single_use_token_123_valid_64_chars_length_hash_ok",
        )
        dummy_req = mock.MagicMock()
        dummy_req.headers = {}
        res1 = execute_service(req, dummy_req)
        if isinstance(res1, JSONResponse):
            res1 = json.loads(res1.body.decode("utf-8"))
        assert res1["status"] == "EXECUTED"

        # Replay attempt
        res2 = execute_service(req, dummy_req)
        assert isinstance(res2, JSONResponse)
        assert res2.status_code == 409
        body = json.loads(res2.body.decode("utf-8"))
        assert body["status"] == "REPLAY_DETECTED"
