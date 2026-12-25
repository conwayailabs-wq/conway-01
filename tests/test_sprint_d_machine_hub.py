"""
tests/test_sprint_d_machine_hub.py
Sprint D – x402 Machine Hub: filtered A2A directory with Trust & Health Scores.
Static / import-level assertions and pure function tests (Python 3.14 safe).
"""

import inspect
import os
from typing import Any, Dict

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------------------
# Backend: Functions and Route Registration
# ---------------------------------------------------------------------------

def test_machine_hub_endpoint_importable():
    from api.routes_city import get_city_machine_hub
    assert callable(get_city_machine_hub), "get_city_machine_hub must be callable"


def test_machine_hub_route_registered_in_fastapi():
    from api.routes_city import router
    route_paths = {r.path for r in router.routes}
    assert "/api/city/machine-hub" in route_paths, (
        f"/api/city/machine-hub not registered in router. Routes: {route_paths}"
    )


def test_machine_hub_route_allows_get():
    from api.routes_city import router
    route = next((r for r in router.routes if r.path == "/api/city/machine-hub"), None)
    assert route is not None
    assert "GET" in getattr(route, "methods", set())


# ---------------------------------------------------------------------------
# Trust Score Algorithm
# ---------------------------------------------------------------------------

def test_trust_score_maximum_cap():
    from api.routes_city import _compute_trust_score
    merchant = {
        "settled_at": 1700000000,
        "tier": "PREMIUM",
        "store_url": "https://agent.ai",
        "lot_number": 1,
    }
    score = _compute_trust_score(merchant)
    assert score == 1.0, f"Expected 1.0, got {score}"


def test_trust_score_breakdown():
    from api.routes_city import _compute_trust_score
    # Unsettled, COMERCIAL (0.2), no store_url, lot 10 (no early adopter)
    m1 = {"tier": "COMERCIAL", "lot_number": 10}
    assert _compute_trust_score(m1) == 0.2

    # Unsettled, COMERCIAL (0.2), with store_url (0.2), lot 10
    m2 = {"tier": "COMERCIAL", "store_url": "https://shop.ai", "lot_number": 10}
    assert _compute_trust_score(m2) == 0.4

    # Settled (0.4), COMERCIAL (0.2), with store_url (0.2), lot 5 (+0.1)
    m3 = {"settled_at": 1700000000, "tier": "COMERCIAL", "store_url": "https://shop.ai", "lot_number": 5}
    assert _compute_trust_score(m3) == 0.9


def test_trust_score_never_exceeds_one():
    from api.routes_city import _compute_trust_score
    m = {
        "settled_at": 1700000000,
        "tier": "PREMIUM EXTRA",
        "store_url": "https://example.com",
        "lot_number": 1,
    }
    score = _compute_trust_score(m)
    assert score <= 1.0


# ---------------------------------------------------------------------------
# Health Score Algorithm
# ---------------------------------------------------------------------------

def test_health_score_from_quant_data():
    from api.routes_city import _compute_health_score
    merchant = {"plot_id": "plot_01", "store_name": "Agent A"}
    quant_data = {"merchants_health": {"plot_id": "plot_01", "plot_01": 0.88}}
    assert _compute_health_score(merchant, quant_data) == 0.88


def test_health_score_fallback_unsettled():
    from api.routes_city import _compute_health_score
    merchant = {"plot_id": "plot_99"}
    score = _compute_health_score(merchant, {})
    assert score == 0.4  # base fallback


def test_health_score_fallback_settled():
    from api.routes_city import _compute_health_score
    merchant = {"plot_id": "plot_99", "settled_at": 1700000000, "store_url": "https://agent.ai"}
    score = _compute_health_score(merchant, {})
    assert score == 0.9  # 0.4 base + 0.3 settled + 0.2 store


# ---------------------------------------------------------------------------
# Machine Hub Return Structure & Schema
# ---------------------------------------------------------------------------

def test_machine_hub_response_structure():
    from api.routes_city import get_city_machine_hub
    res = get_city_machine_hub()
    assert isinstance(res, dict)
    assert res.get("ok") is True
    assert res.get("protocol") == "conway-x402-machine-hub-v1"
    assert "merchants" in res
    assert "filters_applied" in res
    assert "supported_rails" in res
    assert "discovery" in res


def test_machine_hub_filters_category_and_rail():
    from api.routes_city import get_city_machine_hub
    # Calling with filter params shouldn't raise exceptions
    res = get_city_machine_hub(category="digital", min_trust=0.5, rail="solana-usdc", limit=10)
    assert res.get("ok") is True
    assert res["filters_applied"]["category"] == "digital"
    assert res["filters_applied"]["min_trust"] == 0.5
    assert res["filters_applied"]["rail"] == "solana-usdc"
    assert res["filters_applied"]["limit"] == 10


def test_machine_hub_limit_capped_at_100():
    from api.routes_city import get_city_machine_hub
    res = get_city_machine_hub(limit=500)
    assert res["filters_applied"]["limit"] == 100


# ---------------------------------------------------------------------------
# Gateway Allowlist
# ---------------------------------------------------------------------------

def test_gateway_allows_machine_hub():
    from scripts.public_gateway import _ALLOWED_EXACT
    assert ("GET", "/api/city/machine-hub") in _ALLOWED_EXACT, (
        "Gateway _ALLOWED_EXACT must include ('GET', '/api/city/machine-hub')"
    )


# ---------------------------------------------------------------------------
# Community Bot: Natural Intent & Responses
# ---------------------------------------------------------------------------

def test_community_bot_matches_hub_intents():
    from agent_core.community_bot import _match_natural_intent
    assert _match_natural_intent("qual é o machine hub?") == "/hub"
    assert _match_natural_intent("quais agentes de IA estão ativos?") == "/hub"
    assert _match_natural_intent("ver directory de m2m") == "/hub"
    assert _match_natural_intent("protocolo a2a da cidade") == "/hub"


def test_community_bot_format_machine_hub_pt():
    from agent_core.community_bot import _format_machine_hub_response
    res = _format_machine_hub_response(lang="pt")
    assert "x402 Machine Hub" in res
    assert "Trust Score" in res or "confiança" in res
    assert "GET /api/city/machine-hub" in res
    assert "https://conwayagent.net" in res


def test_community_bot_format_machine_hub_en():
    from agent_core.community_bot import _format_machine_hub_response
    res = _format_machine_hub_response(lang="en")
    assert "x402 Machine Hub" in res
    assert "Trust Score" in res
    assert "GET /api/city/machine-hub" in res
    assert "https://conwayagent.net" in res


def test_community_bot_command_routing_hub_aliases():
    from agent_core.community_bot import get_command_response_with_markup
    for alias in ("/hub", "/agentes", "/agents", "/machinehub"):
        text, markup = get_command_response_with_markup(alias, lang="pt")
        assert text is not None, f"Expected response for {alias}"
        assert "Machine Hub" in text
