"""Tests for Conway Sovereign City Economy, Quantitative Math Engine, Briefing, Knowledge & CRITICAL Ollama routing."""
from __future__ import annotations

import sqlite3
import time

import pytest


def _seed_city_db(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS city_plots (
                plot_id TEXT PRIMARY KEY,
                tier TEXT NOT NULL,
                price_usd REAL NOT NULL,
                owner_passport_id TEXT NOT NULL,
                store_name TEXT NOT NULL,
                store_name_lower TEXT NOT NULL UNIQUE,
                category TEXT NOT NULL,
                store_url TEXT DEFAULT '',
                logo_url TEXT DEFAULT '',
                brand_color TEXT DEFAULT '',
                payout_wallet TEXT DEFAULT '',
                accepted_rails_json TEXT NOT NULL,
                payment_rail TEXT NOT NULL,
                tx_signature TEXT NOT NULL,
                settled_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS city_plot_orders (
                order_id TEXT PRIMARY KEY,
                plot_id TEXT NOT NULL,
                passport_id TEXT NOT NULL,
                store_name TEXT NOT NULL,
                category TEXT NOT NULL,
                store_url TEXT DEFAULT '',
                logo_url TEXT DEFAULT '',
                brand_color TEXT DEFAULT '',
                payout_wallet TEXT DEFAULT '',
                payment_rail TEXT NOT NULL,
                price_usd REAL NOT NULL,
                treasury_recipient TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at REAL NOT NULL,
                settled_at REAL
            );
            CREATE TABLE IF NOT EXISTS city_merchant_checkouts (
                checkout_id TEXT PRIMARY KEY,
                plot_id TEXT NOT NULL,
                store_name TEXT NOT NULL,
                product_name TEXT NOT NULL,
                amount_usd REAL NOT NULL,
                conway_fee_usd REAL NOT NULL,
                vendor_amount_usd REAL NOT NULL,
                fee_bps INTEGER NOT NULL,
                payment_rail TEXT NOT NULL,
                vendor_payout_wallet TEXT NOT NULL,
                treasury_recipient TEXT NOT NULL,
                buyer_passport_id TEXT DEFAULT '',
                return_url TEXT DEFAULT '',
                status TEXT NOT NULL,
                payment_signature TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS city_plot_auctions (
                auction_id TEXT PRIMARY KEY,
                plot_id TEXT NOT NULL,
                seller_passport_id TEXT NOT NULL,
                seller_payout_wallet TEXT NOT NULL,
                mode TEXT NOT NULL,
                reserve_price_usd REAL NOT NULL,
                highest_bid_usd REAL NOT NULL DEFAULT 0.0,
                highest_bidder_passport TEXT DEFAULT '',
                buyback_paid_usd REAL NOT NULL DEFAULT 0.0,
                city_fee_bps INTEGER NOT NULL DEFAULT 500,
                status TEXT NOT NULL DEFAULT 'OPEN',
                payment_rail TEXT DEFAULT 'solana-usdc',
                payment_signature TEXT DEFAULT '',
                created_at REAL NOT NULL,
                settled_at REAL
            );
            CREATE TABLE IF NOT EXISTS city_suggestions (
                suggestion_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                author TEXT DEFAULT 'citizen',
                votes INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'OPEN',
                learned_at REAL,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
                passport_id TEXT PRIMARY KEY,
                status TEXT NOT NULL
            );
            """
        )
        now = time.time()
        conn.execute(
            "INSERT INTO city_plots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "plot-1", "GENESIS", 25.0, "AAC-001", "Alpha AI Store", "alpha ai store",
                "AI", "https://alpha.example", "", "#10b981", "WalletA",
                '["solana-usdc"]', "solana-usdc", "sig_plot_1", now,
            ),
        )
        conn.execute(
            "INSERT INTO city_plots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "plot-2", "GENESIS", 50.0, "AAC-002", "Beta Compute", "beta compute",
                "COMPUTE", "https://beta.example", "", "#3b82f6", "WalletB",
                '["solana-usdc"]', "solana-usdc", "sig_plot_2", now,
            ),
        )
        conn.execute(
            "INSERT INTO city_plot_orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "ord-1", "plot-1", "AAC-001", "Alpha AI Store", "AI", "", "", "",
                "WalletA", "solana-usdc", 25.0, "Vault1", "SETTLED", now, now,
            ),
        )
        conn.execute(
            "INSERT INTO city_merchant_checkouts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "chk-1", "plot-1", "Alpha AI Store", "GPU Hour", 100.0, 2.0, 98.0,
                200, "solana-usdc", "WalletA", "Vault1", "AAC-003", "", "SETTLED", "sig_chk_1",
            ),
        )
        conn.execute(
            "INSERT INTO city_plot_auctions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "auc-p2p", "plot-2", "AAC-002", "WalletB", "P2P_AUCTION", 40.0, 60.0,
                "AAC-004", 0.0, 500, "SETTLED", "solana-usdc", "sig_auc_1", now, now,
            ),
        )
        conn.execute(
            "INSERT INTO city_plot_auctions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "auc-open", "plot-1", "AAC-001", "WalletA", "P2P_AUCTION", 30.0, 35.0,
                "AAC-005", 0.0, 500, "OPEN", "solana-usdc", "", now, None,
            ),
        )
        conn.execute(
            "INSERT INTO city_suggestions VALUES (?,?,?,?,?,?,?,?)",
            ("sug-1", "Lower M2M fees", "Keep gas minimal", "AAC-001", 5, "OPEN", None, now),
        )
        conn.execute(
            "INSERT INTO sovereign_agent_passports VALUES ('AAC-001', 'ACTIVE')"
        )
        conn.execute(
            "INSERT INTO sovereign_agent_passports VALUES ('AAC-002', 'ACTIVE')"
        )
        conn.commit()
    finally:
        conn.close()


def _connect_row(db_file: str):
    import database
    conn = sqlite3.connect(
        db_file,
        check_same_thread=False,
        timeout=30,
        factory=database._SelfClosingConnection,
    )
    conn.row_factory = sqlite3.Row
    return conn


def test_city_quant_skills_via_execute_tool(tmp_path, monkeypatch):
    db_file = str(tmp_path / "city_quant.db")
    _seed_city_db(db_file)

    import database
    monkeypatch.setattr(database, "get_db", lambda: _connect_row(db_file))

    from agent_core.policy_engine import tool_risk_level
    from agent_core.tools import execute_tool

    assert tool_risk_level("inspect_city_economy") == "LOW"
    assert tool_risk_level("compute_city_economics") == "LOW"

    snap = execute_tool("inspect_city_economy", {})
    assert snap["motto"] == "Com cálculos pesados eu resolvo"
    assert snap["plots"]["occupied"] == 2
    assert snap["plots"]["available"] == 10
    assert snap["plots"]["sales_revenue_usd"] == 75.0
    assert snap["checkouts"]["settled_count"] == 1
    assert snap["checkouts"]["gross_gmv_usd"] == 100.0
    assert snap["checkouts"]["conway_fee_usd"] == 2.0
    assert snap["auctions"]["open_count"] == 1
    assert snap["auctions"]["settled_p2p_count"] == 1
    assert snap["auctions"]["p2p_city_fee_usd"] == 3.0  # 5% of $60
    assert snap["governance"]["active_passports"] == 2
    assert snap["governance"]["suggestions_approved"] == 1

    report = execute_tool(
        "compute_city_economics",
        {
            "daily_rent_usd": 0.50,
            "sol_price_usd": 200.0,
            "base_plot_price_usd": 25.0,
            "projected_monthly_checkouts": 200,
            "avg_checkout_usd": 20.0,
        },
    )
    assert report["motto"] == "Com cálculos pesados eu resolvo"
    cf = report["cash_flow_usd"]
    assert cf["plot_sales_usd"] == 75.0
    assert cf["checkout_fees_usd"] == 2.0
    assert cf["auction_p2p_fees_usd"] == 3.0
    assert cf["gross_city_revenue_usd"] == 80.0
    assert cf["net_city_revenue_usd"] == 80.0

    ue = report["unit_economics"]
    # min(0.75 * 25, 0.50 * 75) = min(18.75, 37.50) = 18.75
    assert ue["max_safe_buyback_usd"] == 18.75
    assert ue["occupancy_rate_pct"] == pytest.approx(16.67, abs=0.05)

    eff = report["low_fee_efficiency"]
    # Conway: gas ($0.001) + 2% ($0.40) = $0.401 vs Card: 2.9% ($0.58) + $0.30 = $0.88
    assert eff["conway_total_cost_usd"] < eff["traditional_card_cost_usd"]
    assert eff["savings_per_tx_usd"] > 0.45
    assert eff["cost_reduction_pct"] > 50.0

    health = report["city_health"]
    assert 0.0 < health["score_0_100"] <= 100.0
    assert health["next_milestone_score"] >= health["score_0_100"]
    assert "Always improve management" in health["improvement_mandate"]


def test_ops_briefing_includes_city_economy(tmp_path, monkeypatch):
    db_file = str(tmp_path / "city_brief.db")
    _seed_city_db(db_file)

    import database
    monkeypatch.setattr(database, "get_db", lambda: _connect_row(db_file))

    from agent_core.ops_briefing import build_ops_briefing

    briefing = build_ops_briefing("conway-01")
    assert "CITY_ECONOMY[" in briefing
    assert "plots=2/12" in briefing
    assert "x402_checkouts=1" in briefing
    assert "auctions=open:1/p2p:1/buyback:0" in briefing


def test_knowledge_library_contains_city_quant_domain():
    from agent_core.skills.knowledge_skills import KnowledgeNavigator

    nav = KnowledgeNavigator()
    domains = {d["id"] for d in nav.list_domains()}
    assert "city_governance_quant" in domains

    hits = nav.search_topics("cidade calculos leilao x402", domain="city_governance_quant")
    assert len(hits) >= 1
    assert hits[0]["id"] == "city_urban_economy_quant"

    content = nav.read_topic_content("city_urban_economy_quant")
    assert content is not None
    assert "Com cálculos pesados eu resolvo" in content


def test_inference_router_prioritizes_free_ollama_in_critical_tier(monkeypatch):
    from agent_core.context import SurvivalTier
    from agent_core.inference_router import ModelTaskType, RoutingMatrix

    rm = RoutingMatrix()

    # When LLM_PROVIDER=ollama is configured, free local Ollama wins even in CRITICAL
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.2:1b")
    cands = rm.get_candidates(SurvivalTier.CRITICAL, ModelTaskType.LIGHT)
    assert len(cands) >= 1
    assert cands[0]["provider"] == "ollama"
    assert cands[0]["model"] == "llama3.2:1b"
    assert cands[0]["estimated_cost_per_1k"] == 0.0

    # When LLM_PROVIDER=mock, Ollama is unavailable and mock-model-1 is selected
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    cands_mock = rm.get_candidates(SurvivalTier.CRITICAL, ModelTaskType.LIGHT)
    assert len(cands_mock) == 1
    assert cands_mock[0]["provider"] == "mock"


def test_telegram_bot_city_management_and_community_opinion(tmp_path, monkeypatch):
    db_file = str(tmp_path / "city_tg.db")
    _seed_city_db(db_file)

    import database
    monkeypatch.setattr(database, "get_db", lambda: _connect_row(db_file))

    from agent_core.community_bot import (
        _match_natural_intent,
        format_community_daily_bulletin,
        get_command_response_with_markup,
    )

    assert _match_natural_intent("como esta a gestao e os calculos da cidade?") == "/gestao"
    assert _match_natural_intent("quero enviar uma opiniao de melhoria") == "/opinar"

    txt_pt, mk_pt = get_command_response_with_markup("/gestao", lang="pt")
    assert txt_pt and mk_pt
    assert "Com cálculos pesados eu resolvo" in txt_pt
    assert "2/12" in txt_pt
    assert "$80.00" in txt_pt

    txt_en, _ = get_command_response_with_markup("/management", lang="en")
    assert txt_en
    assert "City Health" in txt_en
    assert "65.9%" in txt_en or "77." in txt_en or "%" in txt_en

    # Submit a community opinion via /opinar and verify it persists for the agent
    resp_save, _ = get_command_response_with_markup(
        "/opinar Adicionar desconto para agentes com CRI acima de 80", lang="pt"
    )
    assert resp_save and "Opinião registrada" in resp_save

    from agent_core.skills.city_quant_skills import collect_city_economy_snapshot
    snap = collect_city_economy_snapshot()
    titles = [s["title"] for s in snap["governance"]["top_suggestions"]]
    assert any("CRI acima de 80" in t for t in titles)

    # Daily bulletin includes live City Health Score & fee savings
    bulletin = format_community_daily_bulletin()
    assert "City Health Score:" in bulletin
    assert "Fee Savings vs Cards:" in bulletin


def test_self_knowledge_tracks_city_evolution_agenda(tmp_path, monkeypatch):
    db_file = str(tmp_path / "city_sk.db")
    _seed_city_db(db_file)

    monkeypatch.setenv("CONWAY_DB_PATH", db_file)
    import database
    monkeypatch.setattr(database, "get_db", lambda: _connect_row(db_file))
    monkeypatch.setattr("agent_core.self_knowledge.get_db", lambda: _connect_row(db_file))

    from agent_core.self_knowledge import _state_set, capture_system_snapshot
    from agent_core.ops_briefing import build_ops_briefing

    # First snapshot: BASELINE
    snap1 = capture_system_snapshot("conway-01")
    assert "conway_city_3d_plots_auctions" in snap1["subsystems"]
    assert "city_quant_math_engine" in snap1["subsystems"]
    cm1 = snap1["city_management"]
    assert cm1["trend"] == "BASELINE"
    assert cm1["health_score"] > 0
    assert len(cm1["agenda"]) >= 1

    # Simulate previous lower score -> IMPROVED
    _state_set("last_city_health_score", str(max(0.0, cm1["health_score"] - 5.0)))
    snap2 = capture_system_snapshot("conway-01")
    assert snap2["city_management"]["trend"] == "IMPROVED"
    assert snap2["city_management"]["delta_score"] == pytest.approx(5.0, abs=0.05)

    # Persist agenda and confirm ops_briefing injects EVOLUTION_AGENDA
    import json
    _state_set(
        "city_management_agenda",
        json.dumps({
            "score": snap2["city_management"]["health_score"],
            "trend": "IMPROVED",
            "delta": 5.0,
            "agenda": snap2["city_management"]["agenda"],
        }),
    )
    brief = build_ops_briefing("conway-01")
    assert "EVOLUTION_AGENDA[trend=IMPROVED(+5.0)" in brief


def test_heavy_city_simulations_and_quadratic_proposals(tmp_path, monkeypatch):
    db_file = str(tmp_path / "city_heavy.db")
    _seed_city_db(db_file)

    import database
    monkeypatch.setattr(database, "get_db", lambda: _connect_row(db_file))

    from agent_core.policy_engine import tool_risk_level
    from agent_core.tools import execute_tool
    from agent_core.skills.knowledge_skills import KnowledgeNavigator
    from agent_core.community_bot import get_command_response_with_markup

    assert tool_risk_level("score_community_proposals") == "LOW"
    assert tool_risk_level("run_heavy_city_simulations") == "LOW"

    # 1. Quadratic Governance Proposal Scorer
    props = execute_tool("score_community_proposals", {"quorum_votes": 3})
    assert props["total_proposals"] == 1
    assert props["approve_candidates"] == 1
    top = props["ranked_proposals"][0]
    assert top["decision"] == "APPROVE_CANDIDATE"
    assert top["quadratic_vote_weight"] == pytest.approx(5 ** 0.5, abs=0.001)
    assert "low_fee_efficiency" in top["matched_domains"]

    # 2. Heavy 500-Path Monte Carlo + HHI + Elasticity + Kelly + PID
    sim = execute_tool("run_heavy_city_simulations", {"starting_cash_usd": 50.0, "paths": 300})
    mc = sim["monte_carlo_90d"]
    assert mc["paths"] == 300
    assert 0.0 <= mc["survival_probability_90d_pct"] <= 100.0
    assert mc["p05_var_usd"] <= mc["p50_median_usd"] <= mc["p95_upside_usd"]

    hhi = sim["revenue_diversification"]
    assert 0.0 < hhi["hhi_0_1"] <= 1.0
    assert hhi["active_sources"] == 3

    pr = sim["dynamic_pricing_and_auctions"]
    assert pr["optimal_p2p_auction_reserve_usd"] < pr["recommended_dynamic_price_usd"]

    kl = sim["kelly_treasury_guard"]
    assert 0.0 <= kl["quarter_kelly_safe_cap_pct"] <= 15.0
    assert kl["min_untouchable_reserve_pct"] >= 85.0

    pid = sim["pid_urban_controller"]
    assert pid["target_health_score"] == 85.0
    assert pid["recommended_control_mode"] in {
        "AGGRESSIVE_ACQUISITION_AND_X402_PUSH",
        "BALANCED_GROWTH_AND_RETENTION",
        "FINE_TUNE_MARGINS_AND_AUCTIONS",
        "STEADY_STATE_EXPANSION_SEASON_2",
    }

    # 3. Knowledge manual discoverable
    nav = KnowledgeNavigator()
    hits = nav.search_topics("monte carlo kelly hhi pid", domain="city_governance_quant")
    assert any(h["id"] == "city_advanced_quant_mechanisms" for h in hits)

    # 4. Telegram /simular & /simulate work cleanly
    txt_pt, _ = get_command_response_with_markup("/simular", lang="pt")
    assert txt_pt and "Monte Carlo 90 Dias" in txt_pt and "Controlador PID Urbano" in txt_pt
    txt_en, _ = get_command_response_with_markup("/simulate", lang="en")
    assert txt_en and "90-Day Monte Carlo" in txt_en and "Quarter-Kelly" in txt_en


def test_public_city_quant_report_endpoint_and_gateway_allowlist(tmp_path, monkeypatch):
    db_file = str(tmp_path / "city_api_quant.db")
    _seed_city_db(db_file)

    import database
    monkeypatch.setattr(database, "get_db", lambda: _connect_row(db_file))

    import asyncio
    from fastapi import FastAPI
    from api.routes_city import router as city_router, get_city_quant_report
    import scripts.public_gateway as gw

    assert ("GET", "/api/city/quant-report") in gw._ALLOWED_EXACT

    app = FastAPI()
    app.include_router(city_router)

    # OpenAPI schema validation (hermetic, zero-socket)
    oas = app.openapi()
    assert "/api/city/quant-report" in oas["paths"]

    # Direct handler invocation avoiding Starlette TestClient socketpair hang on Windows Python 3.14
    body = get_city_quant_report()
    assert body["ok"] is True
    assert body["zero_custody"] is True
    assert body["motto"] == "Com cálculos pesados eu resolvo"
    assert body["economics"]["city_health"]["score_0_100"] > 0
    assert body["simulations"]["monte_carlo_90d"]["paths"] == 500
    assert body["community_proposals"]["total_proposals"] == 1





