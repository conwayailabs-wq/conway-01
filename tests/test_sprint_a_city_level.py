"""
Sprint A — City Level & Learning Loop Tests
Tests GET /api/city/level, learning-loop endpoint,
city-level logic, gateway allowlist, and bot /gestao level line.
"""
from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------------------
# 1. City Level Logic unit tests
# ---------------------------------------------------------------------------

def test_city_level_vila():
    """Score 0 → Vila."""
    from api.routes_city import _compute_city_level
    result = _compute_city_level(0.0)
    assert result["level"] == "Vila"
    assert result["emoji"] == "🏘️"
    assert result["gap_to_next"] == 25.0
    assert result["is_max_level"] is False


def test_city_level_bairro():
    """Score 25 → Bairro."""
    from api.routes_city import _compute_city_level
    result = _compute_city_level(25.0)
    assert result["level"] == "Bairro"
    assert result["next_threshold"] == 50


def test_city_level_cidade():
    """Score 50 → Cidade — Season-2 plots unlock."""
    from api.routes_city import _compute_city_level
    result = _compute_city_level(50.0)
    assert result["level"] == "Cidade"
    unlocks = result["unlocks_at_this_level"]
    assert any("Season-2" in u for u in unlocks)


def test_city_level_metropole():
    """Score 75+ → Metrópole, is_max_level=True."""
    from api.routes_city import _compute_city_level
    result = _compute_city_level(100.0)
    assert result["level"] == "Metrópole"
    assert result["is_max_level"] is True
    assert result["gap_to_next"] == 0.0


def test_city_level_pct_progress():
    """Score 37.5 → 50% progress from Bairro(25) to Cidade(50)."""
    from api.routes_city import _compute_city_level
    result = _compute_city_level(37.5)
    assert result["level"] == "Bairro"
    assert abs(result["pct_progress_to_next"] - 50.0) < 0.5


# ---------------------------------------------------------------------------
# 2. /api/city/level async endpoint — static checks (no DB I/O in test suite)
# ---------------------------------------------------------------------------

def test_get_city_level_is_async():
    """get_city_level is a registered async endpoint."""
    import inspect
    from api.routes_city import get_city_level
    assert inspect.iscoroutinefunction(get_city_level)


def test_get_city_level_logic_via_compute(monkeypatch):
    """City level logic returns correct structure for a known score."""
    from api.routes_city import _compute_city_level
    result = _compute_city_level(9.0)
    assert result["level"] == "Vila"
    assert result["score"] == 9.0
    assert isinstance(result["unlocks_at_this_level"], list)
    assert result["gap_to_next"] == 16.0


def test_get_city_level_route_registered():
    """Route /api/city/level is registered in the router."""
    from api.routes_city import router
    paths = [r.path for r in router.routes]
    assert "/api/city/level" in paths


# ---------------------------------------------------------------------------
# 3. /api/city/learning-loop async endpoint — static checks
# ---------------------------------------------------------------------------

def test_get_city_learning_loop_is_async():
    """get_city_learning_loop is a registered async endpoint."""
    import inspect
    from api.routes_city import get_city_learning_loop
    assert inspect.iscoroutinefunction(get_city_learning_loop)


def test_get_city_learning_loop_route_registered():
    """Route /api/city/learning-loop is registered in the router."""
    from api.routes_city import router
    paths = [r.path for r in router.routes]
    assert "/api/city/learning-loop" in paths


def test_get_city_learning_loop_helpers_importable():
    """record_suggestion_baseline and evaluate_pending are importable."""
    from api.routes_city import (
        evaluate_pending_suggestion_outcomes,
        record_suggestion_baseline,
    )
    import inspect
    assert callable(record_suggestion_baseline)
    assert callable(evaluate_pending_suggestion_outcomes)


# ---------------------------------------------------------------------------
# 4. Gateway allowlist includes new endpoints
# ---------------------------------------------------------------------------

def test_gateway_allowlist_has_city_level():
    gateway_src = (ROOT / "scripts" / "public_gateway.py").read_text(encoding="utf-8")
    assert '"/api/city/level"' in gateway_src


def test_gateway_allowlist_has_learning_loop():
    gateway_src = (ROOT / "scripts" / "public_gateway.py").read_text(encoding="utf-8")
    assert '"/api/city/learning-loop"' in gateway_src


# ---------------------------------------------------------------------------
# 5. Frontend HTML has city level badge elements
# ---------------------------------------------------------------------------

def test_html_has_city_level_badge():
    html = (ROOT / "frontend" / "conway_city.html").read_text(encoding="utf-8")
    assert 'id="hud-level-badge"' in html
    assert 'id="hud-level-emoji"' in html
    assert 'id="hud-level-name"' in html
    assert 'id="hud-level-bar"' in html


def test_html_has_level_bar_css():
    html = (ROOT / "frontend" / "conway_city.html").read_text(encoding="utf-8")
    assert "level-bar-wrap" in html
    assert "level-bar-fill" in html
    assert "levelPulse" in html


# ---------------------------------------------------------------------------
# 6. ui_inspector.js fetches /api/city/level
# ---------------------------------------------------------------------------

def test_ui_inspector_fetches_city_level():
    js = (ROOT / "frontend" / "city" / "ui_inspector.js").read_text(encoding="utf-8")
    assert "getCityLevel" in js
    assert "/api/city/level" in js
    assert "hud-level-name" in js
    assert "hud-level-bar" in js


# ---------------------------------------------------------------------------
# 7. Bot /gestao shows city level line
# ---------------------------------------------------------------------------

def test_bot_gestao_includes_city_level():
    bot_src = (ROOT / "agent_core" / "community_bot.py").read_text(encoding="utf-8")
    assert "city_level_name" in bot_src
    assert "city_level_emoji" in bot_src
    assert "Nível da Cidade" in bot_src
    assert "City Level" in bot_src


# ---------------------------------------------------------------------------
# 8. record_suggestion_baseline & evaluate_pending are callable
# ---------------------------------------------------------------------------

def test_learning_loop_functions_importable():
    from api.routes_city import (
        evaluate_pending_suggestion_outcomes,
        record_suggestion_baseline,
    )
    # Calling with a unique id should not raise (uses live DB, may no-op)
    record_suggestion_baseline("test-sprint-a-unit", "Test suggestion", 9.0)
    result = evaluate_pending_suggestion_outcomes()
    assert isinstance(result, list)

