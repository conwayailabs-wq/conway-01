"""W-1 regression: web_research must not follow HTTP redirects.

The SSRF / I-1 checks validate only the URL the LLM passed; a followed 3xx
would fetch an unvalidated Location (internal host, metadata, other domain).
Hermetic: local http.server on 127.0.0.1; the SSRF check is stubbed in-test
(it would otherwise block 127.0.0.1) — the guard itself is not weakened.
"""
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from agent_core.skills import research_skills


class _Handler(BaseHTTPRequestHandler):
    hits = []

    def do_GET(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        _Handler.hits.append(self.path)
        if self.path.startswith("/r"):
            self.send_response(int(self.path[2:]))
            self.send_header("Location", "/target")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = b"TARGET" if self.path == "/target" else b"plain-ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(research_skills, "_is_internal_network_url", lambda u: False)
    # W-2: egress is allowlisted; this local fixture server is the allowed host
    from config import config
    monkeypatch.setattr(config, "WEB_RESEARCH_ALLOWED_HOSTS", "127.0.0.1")
    _Handler.hits = []
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


@pytest.mark.parametrize("code", [301, 302, 307])
def test_redirect_is_refused_and_target_never_fetched(server, code):
    res = research_skills._handler_web_research({"url": f"{server}/r{code}", "timeout_sec": 5})
    assert "error" in res and "status" not in res, res
    assert "TARGET" not in str(res)
    assert _Handler.hits == [f"/r{code}"]


def test_plain_200_still_works(server):
    res = research_skills._handler_web_research({"url": f"{server}/page", "timeout_sec": 5})
    assert res.get("status") == "SUCCESS" and res["content"] == "plain-ok"
    assert _Handler.hits == ["/page"]
