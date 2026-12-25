"""
tests/test_sprint_e_energy_roi.py
Sprint E – Miner Energy ROI & Community Power Transparency:
Static / import-level assertions and pure calculation tests (Python 3.14 safe).
"""

import inspect
import math
import os
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------------------
# Backend: Endpoint and Route Registration
# ---------------------------------------------------------------------------

def test_energy_roi_functions_importable():
    from api.routes_city import compute_miner_energy_roi, get_city_energy_roi
    assert callable(compute_miner_energy_roi)
    assert callable(get_city_energy_roi)


def test_energy_roi_route_registered_in_fastapi():
    from api.routes_city import router
    route_paths = {r.path for r in router.routes}
    assert "/api/city/energy/roi" in route_paths, (
        f"/api/city/energy/roi not in router paths: {route_paths}"
    )


def test_energy_roi_route_has_get_method():
    from api.routes_city import router
    route = next((r for r in router.routes if r.path == "/api/city/energy/roi"), None)
    assert route is not None
    assert "GET" in getattr(route, "methods", set())


# ---------------------------------------------------------------------------
# Gateway Allowlist
# ---------------------------------------------------------------------------

def test_gateway_allowlist_contains_energy_roi():
    from scripts.public_gateway import _ALLOWED_EXACT
    assert ("GET", "/api/city/energy/roi") in _ALLOWED_EXACT, (
        "Gateway _ALLOWED_EXACT must include ('GET', '/api/city/energy/roi')"
    )


# ---------------------------------------------------------------------------
# Economic Calculations: PC Setup (from Vision doc Section 2.1)
# ---------------------------------------------------------------------------

def test_pc_setup_energy_roi_math():
    from api.routes_city import compute_miner_energy_roi
    res = compute_miner_energy_roi(
        hashrate_hps=568.0,
        wattage_w=100.0,
        electricity_cost_kwh=0.155,
        xmr_price_usd=160.0,
    )
    assert res["ok"] is True
    # Daily XMR expected: ~0.0000818
    assert abs(res["daily"]["xmr_expected"] - 0.0000818) < 1e-6
    # Daily electricity cost: 100W * 24 / 1000 * 0.155 = $0.372
    assert abs(res["daily"]["power_cost_usd"] - 0.372) < 0.005
    # Breakeven XMR price: $0.372 / 0.000081792 ~ $4548
    assert abs(res["breakeven_xmr_price_usd"] - 4548.12) < 5.0
    # At $160/XMR, daily profit is negative
    assert res["daily"]["net_profit_usd"] < 0
    assert res["status"] == "LOSS_ENERGY_SUBSIDY"
    # Rank for 568 H/s is Guilda Ativa (>= 500 H/s)
    assert res["rank"] == "Guilda Ativa"


# ---------------------------------------------------------------------------
# Economic Calculations: Strong CPU (20 kH/s from Vision doc Section 2.1)
# ---------------------------------------------------------------------------

def test_strong_cpu_energy_roi_math():
    from api.routes_city import compute_miner_energy_roi
    res = compute_miner_energy_roi(
        hashrate_hps=20000.0,
        wattage_w=150.0,
        electricity_cost_kwh=0.155,
        xmr_price_usd=160.0,
    )
    assert res["ok"] is True
    # Daily XMR expected: ~0.00288
    assert abs(res["daily"]["xmr_expected"] - 0.00288) < 1e-5
    # Daily electricity cost: 150W * 24 / 1000 * 0.155 = $0.558
    assert abs(res["daily"]["power_cost_usd"] - 0.558) < 0.005
    # Breakeven XMR price: $0.558 / 0.00288 ~ $193.75
    assert abs(res["breakeven_xmr_price_usd"] - 193.75) < 1.0
    # Rank for 20000 H/s is Distrito Soberano (>= 2000 H/s)
    assert res["rank"] == "Distrito Soberano"


# ---------------------------------------------------------------------------
# Economic Calculations: Solar / Free Electricity (0W cost)
# ---------------------------------------------------------------------------

def test_solar_free_energy_roi():
    from api.routes_city import compute_miner_energy_roi
    res = compute_miner_energy_roi(
        hashrate_hps=1000.0,
        wattage_w=0.0,
        electricity_cost_kwh=0.0,
        xmr_price_usd=160.0,
    )
    assert res["daily"]["power_cost_usd"] == 0.0
    assert res["breakeven_xmr_price_usd"] == 0.0
    assert res["daily"]["net_profit_usd"] > 0
    assert res["status"] == "PROFITABLE"


# ---------------------------------------------------------------------------
# Edge Case: Zero Hashrate
# ---------------------------------------------------------------------------

def test_zero_hashrate_roi():
    from api.routes_city import compute_miner_energy_roi
    res = compute_miner_energy_roi(hashrate_hps=0.0, wattage_w=50.0)
    assert res["daily"]["xmr_expected"] == 0.0
    assert res["rank"] == "Cidadão Registrado"


# ---------------------------------------------------------------------------
# Consistency: Monthly Figures are 30x Daily Figures
# ---------------------------------------------------------------------------

def test_monthly_scaling_consistency():
    from api.routes_city import compute_miner_energy_roi
    res = compute_miner_energy_roi(hashrate_hps=2500.0, wattage_w=80.0)
    assert abs(res["monthly"]["power_cost_usd"] - (res["daily"]["power_cost_usd"] * 30.0)) < 0.01
    assert abs(res["monthly"]["xmr_expected"] - (res["daily"]["xmr_expected"] * 30.0)) < 1e-5


# ---------------------------------------------------------------------------
# Honest Disclaimers Present
# ---------------------------------------------------------------------------

def test_honest_disclaimers_present():
    from api.routes_city import compute_miner_energy_roi
    res = compute_miner_energy_roi(hashrate_hps=568.0)
    assert "honest_disclaimer_pt" in res
    assert "honest_disclaimer_en" in res
    assert "RandomX" in res["honest_disclaimer_pt"]
    assert "RandomX" in res["honest_disclaimer_en"]


# ---------------------------------------------------------------------------
# Community Bot: Natural Intent Matching
# ---------------------------------------------------------------------------

def test_bot_matches_energy_roi_intents():
    from agent_core.community_bot import _match_natural_intent
    assert _match_natural_intent("qual a energia da p2pool?") == "/energia"
    assert _match_natural_intent("como calcular o roi de mineração?") == "/energia"
    assert _match_natural_intent("quanto custa a luz do miner?") == "/energia"
    assert _match_natural_intent("rentabilidade de xmr") == "/energia"
    assert _match_natural_intent("ver kwh e watts do nó") == "/energia"


# ---------------------------------------------------------------------------
# Community Bot: Formatting Responses
# ---------------------------------------------------------------------------

def test_bot_format_energy_roi_pt():
    from agent_core.community_bot import _format_energy_roi_response
    res = _format_energy_roi_response("", lang="pt")
    assert "Painel de Energia" in res
    assert "RandomX" in res
    assert "XMR" in res
    assert "/api/city/energy/roi" in res


def test_bot_format_energy_roi_en():
    from agent_core.community_bot import _format_energy_roi_response
    res = _format_energy_roi_response("", lang="en")
    assert "P2Pool Energy" in res
    assert "RandomX" in res
    assert "XMR" in res
    assert "/api/city/energy/roi" in res


def test_bot_format_energy_roi_with_custom_hashrate():
    from agent_core.community_bot import _format_energy_roi_response
    res = _format_energy_roi_response("20000", lang="pt")
    assert "20,000 H/s" in res
    assert "Distrito Soberano" in res


# ---------------------------------------------------------------------------
# Community Bot: Command Routing Aliases
# ---------------------------------------------------------------------------

def test_bot_command_routing_energy_aliases():
    from agent_core.community_bot import get_command_response_with_markup
    for alias in ("/energia", "/energy", "/roi", "/power", "/calcenergia"):
        text, markup = get_command_response_with_markup(alias, lang="pt")
        assert text is not None, f"Expected text for {alias}"
        assert "Painel de Energia" in text
