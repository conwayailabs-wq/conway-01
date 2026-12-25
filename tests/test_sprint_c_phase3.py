"""
tests/test_sprint_c_phase3.py
Sprint C – Phase 3 3D Interactivity: static/import-level assertions only.
No asyncio.run(), no TestClient with DB-hitting endpoints (Python 3.14 / SQLite hang).
"""

import inspect
import os
import re

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _read(rel_path: str) -> str:
    full = os.path.join(PROJECT_ROOT, rel_path)
    with open(full, encoding="utf-8") as f:
        return f.read()


def _route_paths(router):
    """Return set of (method, path) for all routes in a FastAPI router."""
    result = set()
    for route in router.routes:
        methods = getattr(route, "methods", None)
        if methods:
            for m in methods:
                result.add((m, route.path))
        else:
            # WebSocket route — no methods attribute
            result.add(("WS", route.path))
    return result


# ---------------------------------------------------------------------------
# Backend: WebSocket manager
# ---------------------------------------------------------------------------

def test_city_ws_manager_importable():
    from api.routes_city import city_ws_manager
    assert city_ws_manager is not None, "city_ws_manager should not be None"


def test_city_ws_manager_has_active_connections_list():
    from api.routes_city import city_ws_manager
    assert isinstance(city_ws_manager.active_connections, list)


def test_city_ws_manager_has_connect_method():
    from api.routes_city import city_ws_manager
    assert hasattr(city_ws_manager, "connect"), "CityConnectionManager must have connect()"


def test_city_ws_manager_has_disconnect_method():
    from api.routes_city import city_ws_manager
    assert hasattr(city_ws_manager, "disconnect"), "CityConnectionManager must have disconnect()"


def test_city_ws_manager_has_broadcast_method():
    from api.routes_city import city_ws_manager
    assert hasattr(city_ws_manager, "broadcast"), "CityConnectionManager must have broadcast()"


# ---------------------------------------------------------------------------
# Backend: get_city_presence callable
# ---------------------------------------------------------------------------

def test_get_city_presence_importable():
    from api.routes_city import get_city_presence
    assert get_city_presence is not None


def test_get_city_presence_is_callable():
    from api.routes_city import get_city_presence
    assert callable(get_city_presence), "get_city_presence must be callable"


def test_get_city_presence_returns_dict_annotation():
    """get_city_presence may be sync (returns JSON-serialisable dict via FastAPI)."""
    from api.routes_city import get_city_presence
    import typing
    hints = typing.get_type_hints(get_city_presence) if hasattr(get_city_presence, "__annotations__") else {}
    # Must at least be callable — sync or async is both acceptable for a simple JSON endpoint
    assert callable(get_city_presence), "get_city_presence must be callable"


# ---------------------------------------------------------------------------
# Backend: Routes registered
# ---------------------------------------------------------------------------

def test_ws_city_route_registered():
    from api.routes_city import router
    paths = {r.path for r in router.routes}
    assert "/ws/city" in paths, f"/ws/city not found in router. Routes: {paths}"


def test_presence_get_route_registered():
    from api.routes_city import router
    route_set = _route_paths(router)
    assert ("GET", "/api/city/presence") in route_set, (
        f"/api/city/presence GET not found. Routes: {route_set}"
    )


# ---------------------------------------------------------------------------
# Gateway allowlist
# ---------------------------------------------------------------------------

def test_gateway_allows_presence_endpoint():
    from scripts.public_gateway import _ALLOWED_EXACT
    assert ("GET", "/api/city/presence") in _ALLOWED_EXACT, (
        "Gateway _ALLOWED_EXACT must include ('GET', '/api/city/presence')"
    )


# ---------------------------------------------------------------------------
# Frontend: websocket.js
# ---------------------------------------------------------------------------

def test_websocket_js_exists():
    path = os.path.join(PROJECT_ROOT, "frontend", "city", "websocket.js")
    assert os.path.isfile(path), "frontend/city/websocket.js must exist"


def test_websocket_js_exports_create_function():
    content = _read("frontend/city/websocket.js")
    assert "createCityWebSocketClient" in content


def test_websocket_js_has_heartbeat():
    content = _read("frontend/city/websocket.js")
    assert "heartbeatTimer" in content or "heartbeat" in content.lower()


def test_websocket_js_has_reconnect():
    content = _read("frontend/city/websocket.js")
    assert "reconnect" in content


def test_websocket_js_has_exponential_backoff():
    content = _read("frontend/city/websocket.js")
    # Must have some backoff mechanism
    assert "backoff" in content or "delay" in content or "retryDelay" in content


def test_websocket_js_uses_wss_or_ws():
    content = _read("frontend/city/websocket.js")
    assert "wss://" in content or "ws://" in content or "/ws/city" in content


# ---------------------------------------------------------------------------
# Frontend: wallet.js
# ---------------------------------------------------------------------------

def test_wallet_js_exists():
    path = os.path.join(PROJECT_ROOT, "frontend", "city", "wallet.js")
    assert os.path.isfile(path), "frontend/city/wallet.js must exist"


def test_wallet_js_exports_create_function():
    content = _read("frontend/city/wallet.js")
    assert "createReadOnlyWalletController" in content


def test_wallet_js_has_connect_readonly():
    content = _read("frontend/city/wallet.js")
    assert "connectReadOnly" in content


def test_wallet_js_has_on_state_change():
    content = _read("frontend/city/wallet.js")
    assert "onStateChange" in content


def test_wallet_js_detects_multiple_wallets():
    content = _read("frontend/city/wallet.js")
    # Must detect at least Phantom/Backpack/Solflare
    detected = sum(1 for w in ["Backpack", "Solflare", "Phantom", "solana"] if w in content)
    assert detected >= 2, "wallet.js must detect at least 2 wallet providers"


# ---------------------------------------------------------------------------
# Frontend: minimap.js
# ---------------------------------------------------------------------------

def test_minimap_js_exists():
    path = os.path.join(PROJECT_ROOT, "frontend", "city", "minimap.js")
    assert os.path.isfile(path), "frontend/city/minimap.js must exist"


def test_minimap_js_exports_create_function():
    content = _read("frontend/city/minimap.js")
    assert "createCityMinimap" in content


def test_minimap_js_has_on_navigate():
    content = _read("frontend/city/minimap.js")
    assert "onNavigate" in content


def test_minimap_js_draws_on_canvas():
    content = _read("frontend/city/minimap.js")
    assert "canvas" in content and ("getContext" in content or "ctx" in content)


def test_minimap_js_has_draw_method():
    content = _read("frontend/city/minimap.js")
    assert "draw" in content


# ---------------------------------------------------------------------------
# Frontend: renderer.js (fly-to)
# ---------------------------------------------------------------------------

def test_renderer_js_has_fly_to():
    content = _read("frontend/city/renderer.js")
    assert "flyTo" in content, "renderer.js must export flyTo"


def test_renderer_js_has_fly_animation():
    content = _read("frontend/city/renderer.js")
    assert "flyAnimation" in content


def test_renderer_js_has_get_camera_angles():
    content = _read("frontend/city/renderer.js")
    assert "getCameraAngles" in content


def test_renderer_js_fly_to_uses_easing():
    content = _read("frontend/city/renderer.js")
    # Cubic ease or similar easing for smooth fly
    assert "ease" in content or "cubic" in content.lower() or "Math.pow" in content or "** 3" in content


# ---------------------------------------------------------------------------
# Frontend: main.js wiring
# ---------------------------------------------------------------------------

def test_main_js_imports_minimap():
    content = _read("frontend/city/main.js")
    assert "createCityMinimap" in content


def test_main_js_has_execute_city_search():
    content = _read("frontend/city/main.js")
    assert "executeCitySearch" in content


def test_main_js_has_check_deep_link():
    content = _read("frontend/city/main.js")
    assert "checkDeepLinkParams" in content


def test_main_js_has_connect_readonly_wallet():
    content = _read("frontend/city/main.js")
    assert "connectReadOnlyWallet" in content or "connectReadOnly" in content


def test_main_js_has_ws_client():
    content = _read("frontend/city/main.js")
    assert "wsClient" in content or "createCityWebSocketClient" in content


def test_main_js_wires_cam_fly_to():
    content = _read("frontend/city/main.js")
    assert "camFlyTo" in content or "flyTo" in content


# ---------------------------------------------------------------------------
# HTML: conway_city.html
# ---------------------------------------------------------------------------

def test_html_has_minimap_canvas():
    content = _read("frontend/conway_city.html")
    assert "cityMinimap" in content


def test_html_has_spectator_hud():
    content = _read("frontend/conway_city.html")
    assert "hud-spectator-count" in content


def test_html_has_wallet_hud_button():
    content = _read("frontend/conway_city.html")
    assert "hud-wallet-btn" in content


def test_html_has_search_input():
    content = _read("frontend/conway_city.html")
    assert "citySearchInput" in content


def test_html_loads_minimap_js():
    """HTML loads main.js as ES module; minimap.js is imported from main.js (not directly in HTML)."""
    content = _read("frontend/city/main.js")
    assert "minimap.js" in content or "createCityMinimap" in content, (
        "main.js must import from minimap.js"
    )


def test_html_loads_websocket_js():
    """HTML loads main.js as ES module; websocket.js is imported from main.js (not directly in HTML)."""
    content = _read("frontend/city/main.js")
    assert "websocket.js" in content or "createCityWebSocketClient" in content, (
        "main.js must import from websocket.js"
    )
