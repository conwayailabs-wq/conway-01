"""Loopback polling stays exempt, but write routes must remain rate-limited."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from config import config
from security.rate_limit import RateLimitMiddleware


def test_loopback_read_polls_are_exempt_but_mutations_are_limited(monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT_MAX_REQUESTS", 1)
    monkeypatch.setattr(config, "RATE_LIMIT_WINDOW_SECONDS", 60)

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)

    @app.get("/api/autonomy/status")
    def dashboard_poll():
        return {"ok": True}

    @app.post("/api/catalog/clients/register")
    def register_client():
        return {"ok": True}

    # Simulate an upstream proxy connecting over loopback. The middleware must
    # not assume every loopback POST came directly from the trusted dashboard.
    with TestClient(app, client=("127.0.0.1", 50123)) as client:
        assert client.get("/api/autonomy/status").status_code == 200
        assert client.get("/api/autonomy/status").status_code == 200
        assert client.post("/api/catalog/clients/register").status_code == 200
        blocked = client.post("/api/catalog/clients/register")
        assert blocked.status_code == 429
        assert blocked.json()["error"] == "rate_limit_exceeded"



def test_loopback_public_task_reads_are_not_dashboard_exempt(monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT_MAX_REQUESTS", 1)
    monkeypatch.setattr(config, "RATE_LIMIT_WINDOW_SECONDS", 60)

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)

    @app.get("/api/catalog/tasks/demo")
    def task_details():
        return {"ok": True}

    with TestClient(app, client=("127.0.0.1", 50124)) as client:
        assert client.get("/api/catalog/tasks/demo").status_code == 200
        blocked = client.get("/api/catalog/tasks/demo")
        assert blocked.status_code == 429


def test_city_static_and_read_burst_headroom_while_writes_stay_strict(monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT_MAX_REQUESTS", 120)
    monkeypatch.setattr(config, "RATE_LIMIT_BURST", 20)
    monkeypatch.setattr(config, "RATE_LIMIT_WINDOW_SECONDS", 60)

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)

    @app.get("/city/js/main.js")
    def static_js():
        return {"ok": True}

    @app.get("/api/city/state")
    def city_state():
        return {"ok": True}

    @app.post("/api/city/suggestions")
    def city_suggest():
        return {"ok": True}

    with TestClient(app, client=("203.0.113.10", 50125)) as client:
        for _ in range(30):
            assert client.get("/city/js/main.js").status_code == 200
            assert client.get("/api/city/state").status_code == 200

    with TestClient(app, client=("203.0.113.11", 50126)) as client:
        for _ in range(20):
            assert client.post("/api/city/suggestions").status_code == 200
        assert client.post("/api/city/suggestions").status_code == 429
