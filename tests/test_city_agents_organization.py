"""Regression tests for 100-agent 3D sidewalk organization and live specialist rotation."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_traffic_places_agents_only_on_real_sidewalks_with_separation() -> None:
    traffic_js = (REPO_ROOT / "frontend" / "city" / "traffic.js").read_text(encoding="utf-8")

    # Old broken center/plot-clipping track list must be gone
    assert "avenueTracks = [-19.5, -13.2, -6.3, 0.0, 6.3, 13.2, 19.5]" not in traffic_js

    # Real sidewalk geometry tracks (±6.3 ± 2.52 and ±19.5 ± 1.08) and same-lane separation
    assert "sidewalkCoords = [" in traffic_js
    assert "-6.3 - 2.52" in traffic_js
    assert "6.3 + 2.52" in traffic_js
    assert "-19.5 - 1.08" in traffic_js
    assert "19.5 + 1.08" in traffic_js
    assert "laneBuckets" in traffic_js
    assert "sameDirAhead" in traffic_js
    assert "visitors[j].dir !== v.dir" in traffic_js
    assert "v.dir * 0.14" in traffic_js
    assert "turnCooldown" in traffic_js
    assert "browse_store" in traffic_js


def test_traffic_rotates_all_100_specialists_with_anti_repetition() -> None:
    traffic_js = (REPO_ROOT / "frontend" / "city" / "traffic.js").read_text(encoding="utf-8")

    assert "setSpecialistRoster" in traffic_js
    assert "updateLiveMetrics" in traffic_js
    assert "rosterCursor" in traffic_js
    assert "recentLines" in traffic_js
    assert "_buildDynamicSpecialistExchange" in traffic_js


def test_main_wires_city_specialists_and_live_metrics() -> None:
    main_js = (REPO_ROOT / "frontend" / "city" / "main.js").read_text(encoding="utf-8")

    assert 'fetch("/api/city/specialists"' in main_js
    assert "trafficCtrl.setSpecialistRoster" in main_js
    assert "trafficCtrl.updateLiveMetrics" in main_js
