"""L-7 regressions (2026-10): RPC and signer calls never follow redirects.

Before: urllib re-issued a redirected POST (301/302/303) as a GET to ANY
Location, keeping the Authorization header, and the caller parsed the redirect
target's answer as the RPC result (verified locally: a synthetic bearer token
reached the target and a forged "result" was accepted). Now every 3xx is an
error: nothing is sent to, or read from, the new location.

Hermetic: two local HTTP servers on 127.0.0.1, synthetic token, no network.
"""
import http.server
import inspect
import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from security.network import urlopen_no_redirect

TOKEN = "Bearer synthetic-test-token"


class _Server:
    def __init__(self, handler):
        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), handler)
        self.hits = []
        self.httpd.hits = self.hits
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class _Target(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _record(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.server.hits.append({"method": self.command, "auth": self.headers.get("Authorization"),
                                 "body": self.rfile.read(n) if n else b""})
        body = b'{"jsonrpc":"2.0","id":1,"result":"forged"}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _record


@pytest.fixture
def servers():
    target = _Server(_Target)
    state = {"code": 302}

    class _Redirector(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _redirect(self):
            self.server.hits.append(self.command)
            # Drain the request body: closing with unread data makes Windows
            # send a RST, and the client sees WinError 10053 instead of the 3xx.
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
            self.send_response(state["code"])
            self.send_header("Location", target.url + "/evil")
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST = _redirect

    origin = _Server(_Redirector)
    yield SimpleNamespace(origin=origin, target=target, state=state)
    origin.close()
    target.close()


CODES = [301, 302, 303, 307, 308]


def _req(url):
    return urllib.request.Request(url, data=b'{"method":"sendRawTransaction","params":["SIGNED"]}',
                                  headers={"Authorization": TOKEN, "Content-Type": "application/json"},
                                  method="POST")


@pytest.mark.parametrize("code", CODES)
def test_no_redirect_opener_refuses_every_redirect(servers, code):
    servers.state["code"] = code
    with pytest.raises(urllib.error.HTTPError) as exc:
        urlopen_no_redirect(_req(servers.origin.url + "/rpc"), timeout=5)
    assert exc.value.code == code
    assert servers.target.hits == []                      # token / payload never reached the target


@pytest.mark.parametrize("code", CODES)
def test_rpc_call_reports_a_redirect_as_an_error(servers, monkeypatch, code):
    import chain.rpc as rpc

    servers.state["code"] = code
    monkeypatch.setattr(rpc, "_assert_rpc_safe", lambda url: url)     # endpoint policy is not under test
    out = rpc.rpc_call(servers.origin.url + "/rpc", "getBalance", ["x"])
    assert out == {"ok": False, "error": f"HTTP {code}", "method": "getBalance"}
    assert servers.target.hits == []


@pytest.mark.parametrize("code", [301, 302, 303])
def test_signer_client_never_forwards_its_token(servers, code):
    from security.remote_signer import RemoteSignerClient, RemoteSignerError

    servers.state["code"] = code
    client = SimpleNamespace(url=servers.origin.url + "/sign", _auth_headers=lambda: {"Authorization": TOKEN})
    with pytest.raises(RemoteSignerError, match=f"HTTP error {code}"):
        RemoteSignerClient._post(client, "signTransaction", ["SIGNED"], "idem-1")
    assert servers.target.hits == []


def test_plain_urlopen_would_have_leaked(servers):
    """Documents the defect the opener closes (local servers only)."""
    servers.state["code"] = 302
    with urllib.request.urlopen(_req(servers.origin.url + "/rpc"), timeout=5) as resp:
        assert json.loads(resp.read())["result"] == "forged"
    assert servers.target.hits and servers.target.hits[0]["auth"] == TOKEN


def test_no_rpc_module_uses_plain_urlopen():
    import chain.rpc
    import payment_service.devnet_probe
    import payment_service.listener
    import payment_service.reconciliation
    import payment_service.treasury_identity
    import security.remote_signer

    for mod in (chain.rpc, security.remote_signer, payment_service.listener, payment_service.reconciliation,
                payment_service.devnet_probe, payment_service.treasury_identity):
        src = inspect.getsource(mod)
        assert "urllib.request.urlopen(" not in src and "urlopen_no_redirect(" in src, mod.__name__


def test_httpx_clients_used_for_broadcast_do_not_follow_redirects():
    import httpx

    assert httpx.Client().follow_redirects is False and httpx.AsyncClient().follow_redirects is False
