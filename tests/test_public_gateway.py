"""
tests/test_public_gateway.py
============================
Hermetic tests for scripts/public_gateway.py (Phase PUB-1).

The gateway is the ONLY component a public tunnel may point at (runbook
golden rule): allowlist of 4 x402/card routes, everything else denied
without upstream contact, auth headers stripped, body-size cap, per-IP
rate limit. A stub upstream records what actually crosses the boundary.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "public_gateway", _ROOT / "scripts" / "public_gateway.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _StubUpstream(BaseHTTPRequestHandler):
    seen = []

    def _serve(self):
        length = int(self.headers.get("Content-Length") or 0)
        body_in = self.rfile.read(length) if length else b""
        type(self).seen.append({
            "method": self.command,
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": body_in,
        })
        body = json.dumps({"stub": True, "path": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _serve

    def log_message(self, fmt, *args):
        pass


@pytest.fixture()
def gateway(monkeypatch):
    pg = _load_module()
    monkeypatch.setattr(pg, "PAID_ROUTES_ENABLED", True)
    pg._rate.clear()
    pg.RATE_PER_MIN = 10000  # per-test opt-in via rate limit test

    stub = ThreadingHTTPServer(("127.0.0.1", 0), _StubUpstream)
    thread = threading.Thread(target=stub.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(pg, "UPSTREAM", f"http://127.0.0.1:{stub.server_port}")

    gw = ThreadingHTTPServer(("127.0.0.1", 0), pg.GatewayHandler)
    thread2 = threading.Thread(target=gw.serve_forever, daemon=True)
    thread2.start()

    _StubUpstream.seen.clear()
    yield pg, f"http://127.0.0.1:{gw.server_port}"

    gw.shutdown()
    stub.shutdown()


def _request(url, method="GET", headers=None, data=None):
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read()


def test_discovery_mode_is_default(monkeypatch):
    monkeypatch.delenv("GATEWAY_PAID_ROUTES_ENABLED", raising=False)
    pg = _load_module()
    assert pg.PAID_ROUTES_ENABLED is False
    assert pg._allowed("GET", "/.well-known/agent-card.json")
    assert pg._allowed("GET", "/api/x402/payto")
    assert not pg._allowed("POST", "/api/x402/work")
    assert not pg._allowed("GET", "/api/x402/work/ord_example")
    assert not pg._allowed("GET", "/admin")


def test_allowlisted_get_is_forwarded(gateway):
    pg, base = gateway
    status, _, body = _request(f"{base}/api/x402/payto")
    assert status == 200
    assert b'"stub": true' in body
    assert _StubUpstream.seen[0]["path"] == "/api/x402/payto"


def test_founder_intelligence_routes_allowed(gateway):
    pg, base = gateway
    for path in ("/founder", "/founder-intelligence", "/astryx/tokens.css", "/api/v1/services/catalog"):
        status, _, body = _request(f"{base}{path}")
        assert status == 200, f"Expected 200 for {path}, got {status}"
    # Verify founder quick-validate allowed on POST
    quick_val = json.dumps({"idea": "Test Agent Venture"}).encode()
    status, _, _ = _request(f"{base}/api/v1/services/founder/quick-validate", method="POST", data=quick_val)
    assert status == 200
    # Verify service order receipt prefix
    status, _, _ = _request(f"{base}/api/v1/services/orders/ord_1234567890")
    assert status == 200
    # Verify traversal denied
    status, _, _ = _request(f"{base}/api/v1/services/orders/ord_123/extra")
    assert status == 403


def test_post_work_forwards_payment_header_and_strips_auth(gateway):
    pg, base = gateway
    payload = json.dumps({"request": "analyze", "kind": "report"}).encode()
    status, _, body = _request(
        f"{base}/api/x402/work", method="POST", data=payload,
        headers={"Content-Type": "application/json",
                 "X-Payment": "sig_test_123",
                 "Authorization": "Bearer operator-secret"},
    )
    assert status == 200
    seen = _StubUpstream.seen[0]
    assert seen["headers"].get("x-payment") == "sig_test_123"
    assert "authorization" not in seen["headers"]
    assert "cookie" not in seen["headers"]
    assert b"operator-secret" not in seen["body"]


def test_order_result_path_allowed_deep_path_denied(gateway):
    pg, base = gateway
    assert _request(f"{base}/api/x402/work/wo_abc123")[0] == 200
    assert _request(f"{base}/api/x402/work/wo_abc/extra")[0] == 403
    assert _request(f"{base}/api/x402/work/..%2Fstatus")[0] == 403


def test_non_allowlisted_routes_denied_without_upstream_contact(gateway):
    pg, base = gateway
    for method, path in (("GET", "/api/status"), ("GET", "/dashboard"),
                         ("GET", "/docs"), ("POST", "/api/x402/payto"),
                         ("GET", "/api/x402/work/wo_1/nested")):
        status, _, body = _request(f"{base}{path}", method=method)
        assert status == 403, (method, path, body)
    assert _StubUpstream.seen == [], "denied routes must not reach upstream"


def test_disallowed_method_denied(gateway):
    pg, base = gateway
    for method in ("PUT", "DELETE", "PATCH"):
        status, _, _ = _request(f"{base}/api/x402/payto", method=method)
        assert status == 403
    assert _StubUpstream.seen == []


def test_oversized_body_rejected(gateway, monkeypatch):
    pg, base = gateway
    big = b"x" * (pg.MAX_BODY_BYTES + 1)

    denied_status = []
    orig_deny = pg.GatewayHandler._deny

    def _mock_deny(self, status, msg):
        denied_status.append(status)
        orig_deny(self, status, msg)

    monkeypatch.setattr(pg.GatewayHandler, "_deny", _mock_deny)

    try:
        status, _, _ = _request(f"{base}/api/x402/work", method="POST", data=big)
        assert status == 413
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), (ConnectionResetError, ConnectionAbortedError)):
            pass
        else:
            raise
    except (ConnectionResetError, ConnectionAbortedError):
        pass

    assert _StubUpstream.seen == []
    # Prova inegável que o limite de bytes foi atingido e o ramo de 413 executado
    assert 413 in denied_status



def test_rate_limit_per_ip(gateway):
    pg, base = gateway
    pg.RATE_PER_MIN = 3
    codes = [_request(f"{base}/api/x402/payto")[0] for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert len(_StubUpstream.seen) == 3


def test_upstream_down_returns_502(monkeypatch):
    pg = _load_module()
    pg._rate.clear()
    monkeypatch.setattr(pg, "UPSTREAM", "http://127.0.0.1:9")  # nothing there
    gw = ThreadingHTTPServer(("127.0.0.1", 0), pg.GatewayHandler)
    thread = threading.Thread(target=gw.serve_forever, daemon=True)
    thread.start()
    try:
        status, _, body = _request(
            f"http://127.0.0.1:{gw.server_port}/api/x402/payto")
        assert status == 502
        assert b"upstream unavailable" in body
    finally:
        gw.shutdown()


def test_tunnel_host_header_is_not_forwarded(gateway):
    # M1: the admin app now refuses foreign Host headers; the gateway must
    # address the upstream by its own (loopback) host, not the tunnel's.
    _pg, base = gateway
    req = urllib.request.Request(f"{base}/api/x402/payto",
                                 headers={"Host": "abc.trycloudflare.com"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        assert resp.status == 200
    assert _StubUpstream.seen[0]["headers"]["host"].startswith("127.0.0.1:")


def test_negative_content_length_is_refused(gateway):
    # Review 2026-10-13: -1 passed `length > MAX` and rfile.read(-1) read to EOF.
    import socket
    _pg, base = gateway
    port = int(base.rsplit(":", 1)[1])
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(b"POST /api/x402/work HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  b"Content-Length: -1\r\nConnection: close\r\n\r\n")
        status = s.recv(64).split(b" ")[1]
    assert status == b"413"
    assert _StubUpstream.seen == []


def test_single_content_length_and_connection_close(gateway):
    import http.client
    _pg, base = gateway
    host_port = base.split("://", 1)[1]
    host, port_str = host_port.rsplit(":", 1)
    conn = http.client.HTTPConnection(host, int(port_str), timeout=10)
    try:
        conn.request("GET", "/api/x402/payto")
        resp = conn.getresponse()
        body = resp.read()
        assert resp.status == 200
        cl_headers = resp.headers.get_all("Content-Length")
        assert cl_headers == [str(len(body))], f"duplicate Content-Length: {cl_headers}"
        assert resp.headers.get("Connection") == "close"
    finally:
        conn.close()


def test_gateway_retries_idempotent_get_on_transient_upstream_drop(gateway, monkeypatch):
    _pg, base = gateway
    attempts = {"count": 0}
    orig_open = _pg._NO_REDIRECT_OPENER.open

    def flaky_get_open(req, timeout=25):
        if req.get_method() == "GET" and attempts["count"] == 0:
            attempts["count"] += 1
            raise ConnectionResetError("transient loopback reset")
        return orig_open(req, timeout=timeout)

    monkeypatch.setattr(_pg._NO_REDIRECT_OPENER, "open", flaky_get_open)
    with urllib.request.urlopen(f"{base}/api/city/lives/active", timeout=5) as r:
        assert r.status == 200
    assert attempts["count"] == 1


def test_gateway_local_health_probe_bypasses_upstream_and_blocks_tunnel_headers(gateway, monkeypatch):
    _pg, base = gateway
    monkeypatch.setattr(_pg._NO_REDIRECT_OPENER, "open", lambda *a, **k: (_ for _ in ()).throw(AssertionError("upstream must not be called")))
    with urllib.request.urlopen(f"{base}/__gateway_health", timeout=5) as r:
        assert r.status == 200
        body = json.loads(r.read().decode("utf-8"))
        assert body["ok"] is True

    req_tunnel = urllib.request.Request(f"{base}/__gateway_health", headers={"CF-Connecting-IP": "1.2.3.4"})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req_tunnel, timeout=5)
    assert exc.value.code == 403


def test_bla_canary_traps_ban_external_scanner_without_touching_upstream(gateway):
    pg, base = gateway
    attacker_hdr = {"CF-Connecting-IP": "203.0.113.99", "User-Agent": "ai-recon-bot/1.0"}
    normal_hdr = {"CF-Connecting-IP": "203.0.113.100", "User-Agent": "legit-client/1.0"}

    # 1. Probing a canary trap returns 403 + canary header, zero upstream calls
    status, headers, body = _request(f"{base}/.env", headers=attacker_hdr)
    assert status == 403
    assert headers.get("X-Conway-Canary") == "trapped"
    assert b"forbidden" in body
    assert _StubUpstream.seen == []

    # 2. Quarantined attacker IP is blocked (429) on legitimate routes
    status2, headers2, body2 = _request(f"{base}/api/x402/payto", headers=attacker_hdr)
    assert status2 == 429
    assert int(headers2.get("Retry-After", "0")) >= 1
    assert b"quarantined" in body2
    assert _StubUpstream.seen == []

    # 3. Unrelated legitimate IP still works normally
    status3, _, _ = _request(f"{base}/api/x402/payto", headers=normal_hdr)
    assert status3 == 200
    assert len(_StubUpstream.seen) == 1

    # 4. Loopback /__gateway_health exposes bounded canary telemetry locally
    status_h, _, body_h = _request(f"{base}/__gateway_health")
    assert status_h == 200
    snap = json.loads(body_h.decode("utf-8"))
    assert snap["canary"]["hits_total"] >= 1
    assert snap["canary"]["quarantined_ips"] >= 1
    assert snap["canary"]["recent_events"][-1]["path"] == "/.env"


def test_city_public_read_polling_gets_360_rpm_headroom_while_writes_stay_at_60(gateway):
    pg, base = gateway
    pg._rate.clear()
    pg.RATE_PER_MIN = 60
    client_hdr = {"CF-Connecting-IP": "198.51.100.42"}

    # 65 GET polls on /api/city/presence must all succeed (headroom = 360 rpm)
    codes = [_request(f"{base}/api/city/presence", headers=client_hdr)[0] for _ in range(65)]
    assert all(c == 200 for c in codes)

    # A POST mutation from the same IP is still capped at RATE_PER_MIN (60) -> 429
    post_code, _, _ = _request(
        f"{base}/api/city/suggestions",
        method="POST",
        data=b'{"text":"hi"}',
        headers={"Content-Type": "application/json", **client_hdr},
    )
    assert post_code == 429
