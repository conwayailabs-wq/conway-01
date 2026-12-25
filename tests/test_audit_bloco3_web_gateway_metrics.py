"""Regression tests for Bloco 3 Gateway HEAD, Domain Config, Frontend Safety, and /metrics."""
from __future__ import annotations

import email
import importlib.util
import io
import json
import pathlib
import socket
import urllib.error
import urllib.parse
import urllib.request

import monitoring.prometheus as prom
from database import init_db

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_public_gateway():
    spec = importlib.util.spec_from_file_location(
        "public_gateway_bloco3", REPO_ROOT / "scripts" / "public_gateway.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _invoke_gateway(pg, method: str, path: str, body_bytes: bytes = b""):
    handler = pg.GatewayHandler.__new__(pg.GatewayHandler)
    handler.client_address = ("127.0.0.1", 55555)
    handler.request_version = "HTTP/1.1"
    handler.requestline = f"{method} {path} HTTP/1.1"
    handler.command = method
    handler.path = path
    handler.headers = email.message_from_string("Host: localhost\r\n")
    handler.rfile = io.BytesIO(body_bytes)
    handler.wfile = io.BytesIO()
    handler._headers_buffer = []
    handler.close_connection = True

    getattr(handler, f"do_{method}")()

    raw = handler.wfile.getvalue()
    head_raw, _, resp_body = raw.partition(b"\r\n\r\n")
    lines = head_raw.decode("latin-1").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip()] = v.strip()
    return status, headers, resp_body


def test_public_gateway_head_forwarding_and_fail_closed_routes(monkeypatch):
    pg = _load_public_gateway()
    pg._rate.clear()
    pg.RATE_PER_MIN = 10000
    monkeypatch.setattr(pg, "UPSTREAM", "http://127.0.0.1:8000")

    seen = []

    class _FakeUpstreamResp:
        def __init__(self, method: str, path: str):
            self.status = 200
            self._payload = json.dumps({"ok": True, "path": path}).encode("utf-8")
            self._is_head = method == "HEAD"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, amt=-1):
            return b"" if self._is_head else self._payload

        def getheaders(self):
            return [
                ("Content-Type", "application/json"),
                ("Content-Length", str(len(self._payload))),
            ]

    def _fake_urlopen(req, timeout=15):
        parsed = urllib.parse.urlparse(req.full_url)
        seen.append(
            {
                "method": req.get_method(),
                "path": parsed.path,
                "headers": {k.lower(): v for k, v in req.header_items()},
            }
        )
        return _FakeUpstreamResp(req.get_method(), parsed.path)

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    monkeypatch.setattr(pg._NO_REDIRECT_OPENER, "open", _fake_urlopen)

    seen.clear()
    for path in ("/.well-known/security.txt", "/api/x402/payto", "/static/token_image.png"):
        status, headers, body = _invoke_gateway(pg, "HEAD", path)
        assert status == 200
        assert body == b""
        assert int(headers.get("Content-Length", "0")) > 0
        assert seen[-1]["method"] == "HEAD"
        assert seen[-1]["path"] == path

    seen.clear()
    for blocked in ("/metrics", "/static/app.js", "/static/index.html", "/api/status"):
        status, _, body = _invoke_gateway(pg, "HEAD", blocked)
        assert status == 403
        assert body == b""
        status_get, _, _ = _invoke_gateway(pg, "GET", blocked)
        assert status_get == 403
    assert seen == []


def test_domain_and_supervisor_alignment(monkeypatch):
    import scripts.setup_permanent_domain as spd

    assert spd.CANONICAL_DOMAIN == "conwayagent.net"
    assert spd.GATEWAY_URL == "http://127.0.0.1:8788"

    requested_urls = []

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_urlopen(req, timeout=3):
        requested_urls.append(req.full_url)
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    monkeypatch.setattr(socket, "gethostbyname_ex", lambda host: (host, [], ["1.2.3.4"]))

    res = spd.check_domain_status()
    assert res["local_gateway_online"] is True
    assert res["http_reachable"] is True
    assert "http://127.0.0.1:8788/.well-known/security.txt" in requested_urls
    assert "https://conwayagent.net/.well-known/security.txt" in requested_urls

    supervisor_src = (REPO_ROOT / "scripts" / "conway_supervisor.ps1").read_text(encoding="utf-8")
    assert "localhost:8787" not in supervisor_src
    assert "localhost:8788" in supervisor_src


def test_app_js_sanitizes_innerhtml_and_avoids_inline_onclick_injection():
    app_js = (REPO_ROOT / "static" / "app.js").read_text(encoding="utf-8")

    assert "function _safeCssColor(" in app_js
    assert "openApprovalModal(${esc(JSON.stringify" not in app_js
    assert "openRequestModal('${esc(" not in app_js
    assert "reviewTx('${esc(" not in app_js
    assert "const esc = (s) =>" not in app_js
    assert "if (!promptInput || !btn) return;" in app_js
    assert "${_safeCssColor(color)}" in app_js
    assert "${esc(err && err.message ? err.message : err)}" in app_js


def test_p2pool_portal_handles_zero_and_missing_elements():
    html = (REPO_ROOT / "frontend" / "p2pool_portal.html").read_text(encoding="utf-8")

    assert "function setText(id, text)" in html
    assert "d.node.sync_pct != null" in html
    assert "Math.max(0, Math.min(100" in html


def test_prometheus_metrics_endpoint_exposes_registry():
    init_db()
    prom.record_spend_cap_rejection()

    from api.routes_status import prometheus_metrics
    from main import app

    route_paths = set()
    for r in app.routes:
        if getattr(r, "path", None):
            route_paths.add(r.path)
        orig = getattr(r, "original_router", None)
        if orig is not None:
            for sr in getattr(orig, "routes", []):
                if getattr(sr, "path", None):
                    route_paths.add(sr.path)
    assert "/metrics" in route_paths

    resp = prometheus_metrics()
    assert resp.status_code == 200
    assert "text/plain" in (resp.media_type or "")
    body = bytes(resp.body).decode("utf-8")
    assert "conway_wallet_balance" in body
    assert "conway_spend_cap_rejections_total" in body
    assert "conway_tx_total" in body


def test_storefront_dual_rail_lightning_and_coherence(monkeypatch):
    from api.storefront_page import render_storefront_html
    from api.storefront_vision import render_vision_section

    monkeypatch.setenv("STOREFRONT_ALLOW_MAINNET_UI", "true")
    html = render_storefront_html({}, 0.05, "")
    for token in (
        "tabBtnLightning",
        "tabLightning",
        "submitLightningPayment",
        "conwayailabs@coinos.io",
        "CANONICAL_KINDS",
        "resolveBackendKind",
        "syncStorefrontLiveStats",
        "Onboarding Proxy",
    ):
        assert token in html, f"missing expected storefront coherence token: {token}"

    assert "2FhK" not in html
    assert "Em Breve" not in html

    vision_html = render_vision_section()
    assert "Bitcoin Lightning" in vision_html
    assert "payment_service/lightning_receipts.py" in vision_html

    p2pool_html = (REPO_ROOT / "frontend" / "p2pool_portal.html").read_text(encoding="utf-8")
    assert "conwayailabs@coinos.io" in p2pool_html
    assert "pool.conwayagent.net:3333" in p2pool_html
    assert "SAT" in p2pool_html


def test_argo_coherence_audit_refinements(monkeypatch):
    from api.storefront_page import render_storefront_html
    from api.storefront_vision import render_vision_section
    from main import p2pool_live_stats

    monkeypatch.setenv("STOREFRONT_ALLOW_MAINNET_UI", "true")
    html = render_storefront_html({}, 0.05, "")

    for forbidden in (
        "valid until 2035",
        "Valid through 2035",
        "valid-until-2035",
        "APPLE PAY",
        "GOOGLE PAY",
        "ON-CHAIN CREDENTIAL (PLANNED)",
        "$3.00 USDC",
        "'virtual_card_issuance': 13.00",
        "'virtual_card_issuance': 10.50",
        "'virtual_card_reload':",
        "neural_continuity_attestation",
        "cartorio_agent_registration",
        "75.1% Synced",
        "81.9% Synced",
    ):
        assert forbidden not in html, f"unexpected stale/contradictory text in storefront: {forbidden}"

    for expected in (
        "15 SERVICES",
        "4020 19",
        "VALID THRU",
        "AAC-402 x402 CREDENTIAL (ACTIVE)",
        "Checking...",
        "storefrontFooterLocked",
        "GitHub Repository",
        "~21W (TDP Est.)",
    ):
        assert expected in html, f"missing refined storefront token: {expected}"

    vision_html = render_vision_section()
    for token in (
        "Non-Custodial",
        "USDC",
        "Built on open protocols",
    ):
        assert token in vision_html, f"missing expected vision clarification: {token}"

    p2pool_html = (REPO_ROOT / "frontend" / "p2pool_portal.html").read_text(encoding="utf-8")
    for token in (
        "0.0% SYNCED",
        "/api/stats",
        "4AXrHkGB",
        "pool.conwayagent.net:3333",
        "0.0 H/s",
    ):
        assert token in p2pool_html, f"missing p2pool coherence token: {token}"

    setup_src = (REPO_ROOT / "scripts" / "setup_permanent_domain.py").read_text(encoding="utf-8")
    assert "connect conwayai.net" not in setup_src
    assert "{CANONICAL_DOMAIN}" in setup_src

    init_db()
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *a, **k: (_ for _ in ()).throw(OSError("offline")),
    )
    coro = p2pool_live_stats()
    try:
        coro.send(None)
    except StopIteration as exc:
        resp = exc.value
    assert resp.status_code == 200
    stats = json.loads(bytes(resp.body).decode("utf-8"))
    # INTEGRITY (2026-11-26): with monerod/P2Pool offline nothing is measured, so the
    # endpoint must not report the old literals (568 H/s, 663 H/s, height 3116036).
    assert stats["mining"]["hashrate_hps"] == 0.0
    assert stats["mining"]["cluster_capacity_hps"] == 0.0
    assert stats["mining"]["measured"] is False
    assert stats["mining"]["power_watts_tdp_estimate"] == 21
    # The only allowed non-RPC source is a real bitmonero.log on disk; otherwise UNKNOWN.
    assert stats["status"] in ("UNKNOWN", "SYNCHRONIZING", "ONLINE")
    if stats["status"] == "UNKNOWN":
        assert stats["node"]["height"] is None


def test_institutional_startup_web_and_technical_paper(monkeypatch):
    from api.storefront_page import render_storefront_html

    paper_path = REPO_ROOT / "docs" / "CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md"
    assert paper_path.is_file()
    paper_src = paper_path.read_text(encoding="utf-8")
    for token in (
        "ExactSvmScheme",
        "lightning",
        ":3333",
        "50 Connected PCs",
        "13,523,775.21",
        "2,000 $Conway-Sol",
        "conwayailabs@coinos.io",
        "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
        "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
        "PAYMENT-REQUIRED",
        "2160",
        "2048",
        "ComputeBudget111111111111111111111111111111",
    ):
        assert token in paper_src, f"missing technical paper token: {token}"

    monkeypatch.setenv("STOREFRONT_ALLOW_MAINNET_UI", "true")
    html = render_storefront_html({}, 0.05, "")
    for forbidden in (
        "faucet.solana.com",
        "spl-token-faucet.com",
        "Precisa de Tokens de Teste?",
        "x402 Quotes — Payment Disabled",
        'href="/docs"',
    ):
        assert forbidden not in html, f"unexpected amateur/devnet token in storefront: {forbidden}"

    for expected in (
        "minerOnboardingPanel",
        "swarmYieldCalculator",
        "registerMinerMachineUI",
        "lookupMinerStatusUI",
        "updateSwarmYieldSimulator",
        "docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md",
        "x402 A2A Dry-Run Quote Sandbox",
        "/api/miner/register",
        "/api/miner/status/",
        'href="/whitepaper"',
        'href="/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md"',
        "technicalPaperModal",
        "openTechnicalPaperModal",
        "copyTechnicalPaperMarkdown",
        "downloadTechnicalPaperMarkdown",
        "technicalPaperRawSource",
        "officialProtocolConformanceCard",
        "inspectLiveX402V2Protocol",
        "/api/x402/specs",
    ):
        assert expected in html, f"missing institutional storefront token: {expected}"

    p2pool_html = (REPO_ROOT / "frontend" / "p2pool_portal.html").read_text(encoding="utf-8")
    for token in (
        "p2poolSwarmPcCount",
        "p2poolSwarmCpuTier",
        "updateP2PoolSwarmSimulator",
        'href="/whitepaper"',
        'href="/#whitepaper"',
        "moneroOfficialSpecCard",
    ):
        assert token in p2pool_html, f"missing p2pool swarm simulator token: {token}"

    import main as app_main

    registered_paths = {getattr(r, "path", None) for r in app_main.app.routes}
    for route_path in (
        "/whitepaper",
        "/paper",
        "/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md",
    ):
        assert route_path in registered_paths, f"missing public paper route: {route_path}"

    paper_html_resp = app_main.technical_paper_view()
    assert paper_html_resp.status_code == 200
    assert b"CONWAY" in paper_html_resp.body
    assert b"ExactSvmScheme" in paper_html_resp.body

    paper_md_resp = app_main.technical_paper_raw()
    assert paper_md_resp.status_code == 200
    assert "text/markdown" in (paper_md_resp.media_type or "")
    assert b"ExactSvmScheme" in paper_md_resp.body

    pg = _load_public_gateway()
    for public_path in (
        "/whitepaper",
        "/paper",
        "/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md",
    ):
        assert ("GET", public_path) in pg._ALLOWED_EXACT
        assert pg._allowed("GET", public_path) is True

    class _DummyUpstreamResponse:
        def __init__(self, status: int, body: bytes, content_type: str):
            self.status = status
            self._body = body
            self._content_type = content_type

        def read(self, _limit: int = -1) -> bytes:
            return self._body

        def getheaders(self):
            return [("Content-Type", self._content_type)]

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    def _fake_urlopen(req, timeout=15):
        url = getattr(req, "full_url", "")
        if url.endswith("/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md"):
            res = app_main.technical_paper_raw()
            return _DummyUpstreamResponse(res.status_code, res.body, res.media_type or "text/markdown; charset=utf-8")
        if url.endswith("/whitepaper") or url.endswith("/paper"):
            res = app_main.technical_paper_view()
            return _DummyUpstreamResponse(res.status_code, res.body, res.media_type or "text/html; charset=utf-8")
        raise AssertionError(f"Unexpected upstream request: {url}")

    monkeypatch.setattr(pg.urllib.request, "urlopen", _fake_urlopen)
    monkeypatch.setattr(pg._NO_REDIRECT_OPENER, "open", _fake_urlopen)

    for method in ("GET", "HEAD"):
        for public_path in ("/whitepaper", "/paper", "/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md"):
            status, _headers, body = _invoke_gateway(pg, method, public_path)
            assert status == 200, f"gateway failed for {method} {public_path}: {status}"
            if method == "GET":
                assert b"ExactSvmScheme" in body
            else:
                assert body == b""

    import re as _re
    from api import routes_x402

    spec_resp = routes_x402.get_work_specification()
    assert spec_resp.status_code == 200
    spec_json = json.loads(spec_resp.body)
    assert spec_json.get("docs") == "/whitepaper"
    assert spec_json.get("openapi") == "/api/x402/openapi.json"
    assert spec_json.get("endpoints", {}).get("protocol_specs") == "GET /api/x402/specs"
    assert routes_x402.get_public_deliveries().status_code == 200
    assert routes_x402.get_sample_work().status_code == 200

    proto_resp = routes_x402.get_protocol_specs()
    assert proto_resp.status_code == 200
    proto_json = json.loads(proto_resp.body)
    assert proto_json["x402_v2"]["caip2_mainnet"] == "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"
    assert proto_json["solana"]["programs"]["token_2022"] == "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
    assert proto_json["monero_randomx_p2pool"]["p2pool_pplns_window_blocks"] == 2160
    assert proto_json["monero_randomx_p2pool"]["seed_hash_epoch_blocks"] == 2048
    assert proto_json["bitcoin_lightning"]["scheme"] == "lightning"

    for discovery_path in ("/api/x402/work", "/api/x402/specs", "/api/x402/deliveries", "/api/x402/sample-work"):
        assert pg._allowed("GET", discovery_path) is True

    for source_name, source_html in (("storefront", html), ("p2pool", p2pool_html)):
        local_hrefs = _re.findall(r'href\s*=\s*["\'](/[^"\'\s]+)', source_html)
        assert local_hrefs, f"expected local href links in {source_name}"
        for raw_href in local_hrefs:
            route_target = raw_href.split("#", 1)[0] or "/"
            if "${" in route_target:
                continue
            assert pg._allowed("GET", route_target) is True, (
                f"Broken/403 href in {source_name}: {raw_href!r} -> {route_target!r}"
            )



