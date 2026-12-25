#!/usr/bin/env python3
"""Read-only VPS standby HTTP server (127.0.0.1:18789).

Only invoked by nginx when the reverse SSH tunnel to the Edge PC (127.0.0.1:18788)
is temporarily offline/reconnecting, eliminating Cloudflare Error 1033 and 502.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

STANDBY_DIR = Path(os.getenv("CONWAY_STANDBY_DIR", "/var/lib/conway-standby"))
BIND_HOST = os.getenv("CONWAY_STANDBY_HOST", "127.0.0.1")
BIND_PORT = int(os.getenv("CONWAY_STANDBY_PORT", "18789"))

HTML_CACHE_MAP = {
    "/": "home.html",
    "/facts": "facts.html",
    "/mining": "mining.html",
    "/verified": "verified.html",
}

JSON_CACHE_MAP = {
    "/api/facts": "facts.json",
    "/api/mining/proof": "mining.json",
}

TEXT_CACHE_MAP = {
    "/robots.txt": ("robots.txt", "text/plain; charset=utf-8"),
    "/sitemap.xml": ("sitemap.xml", "application/xml; charset=utf-8"),
}

STANDBY_BANNER = (
    '<div id="conway-standby-banner" style="position:sticky;top:0;z-index:9999;'
    'background:#1a152e;color:#fde68a;border-bottom:1px solid #92400e;'
    'padding:8px 14px;font-family:system-ui,sans-serif;font-size:13px;text-align:center;">'
    'VPS Standby Cache Active — Primary ~21W Edge Node is reconnecting; '
    'read-only verified snapshots remain online (zero Error 1033).'
    '</div>'
)


def _read_cached_bytes(filename: str) -> bytes | None:
    path = STANDBY_DIR / filename
    try:
        data = path.read_bytes()
        return data if data else None
    except OSError:
        return None


def _inject_banner(html_bytes: bytes) -> bytes:
    text = html_bytes.decode("utf-8", errors="replace")
    if "conway-standby-banner" in text:
        return html_bytes
    idx = text.lower().find("<body")
    if idx != -1:
        end = text.find(">", idx)
        if end != -1:
            patched = text[: end + 1] + STANDBY_BANNER + text[end + 1 :]
            return patched.encode("utf-8")
    return (STANDBY_BANNER + text).encode("utf-8")


def _fallback_html(path: str) -> bytes:
    facts_raw = _read_cached_bytes("facts.json")
    updated = "cached"
    if facts_raw:
        try:
            facts = json.loads(facts_raw.decode("utf-8"))
            updated = str(facts.get("generated_at_utc") or facts.get("ts_utc") or "cached")
        except Exception:
            pass
    body = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Conway-01 — VPS Standby Active</title>
  <style>
    body{{margin:0;background:#0b0f19;color:#e5e7eb;font-family:system-ui,-apple-system,sans-serif;}}
    .wrap{{max-width:720px;margin:48px auto;padding:24px;border:1px solid #1f2937;border-radius:12px;background:#111827;}}
    h1{{margin-top:0;color:#c4b5fd;font-size:22px;}}
    a{{color:#60a5fa;}}
    code{{background:#1f2937;padding:2px 6px;border-radius:4px;}}
  </style>
</head>
<body>
{STANDBY_BANNER}
<div class="wrap">
  <h1>Conway-01 Autonomous Agent (VPS Standby)</h1>
  <p>The primary edge node is temporarily reconnecting. Cloud standby cache is active on <code>conwayagent.net</code>.</p>
  <p>Snapshot timestamp: <code>{updated}</code> | Requested path: <code>{path}</code></p>
  <p>Read-only endpoints: <a href="/api/facts">/api/facts</a> · <a href="/api/mining/proof">/api/mining/proof</a> · <a href="/api/health">/api/health</a></p>
</div>
</body>
</html>"""
    return body.encode("utf-8")


class StandbyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send(self, status: int, content_type: str, payload: bytes, extra_headers: dict[str, str] | None = None, head_only: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Conway-Origin", "vps-standby")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if not head_only:
            self.wfile.write(payload)

    def _handle(self, head_only: bool = False) -> None:
        path = urlparse(self.path).path or "/"
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        if path in ("/api/health", "/health", "/__gateway_health"):
            payload = json.dumps({
                "status": "standby",
                "ok": True,
                "edge_online": False,
                "mode": "vps_standby",
                "ts_utc": ts,
            }).encode("utf-8")
            self._send(HTTPStatus.OK, "application/json; charset=utf-8", payload, head_only=head_only)
            return

        if path in JSON_CACHE_MAP:
            cached = _read_cached_bytes(JSON_CACHE_MAP[path])
            if cached:
                self._send(HTTPStatus.OK, "application/json; charset=utf-8", cached, head_only=head_only)
                return
            payload = json.dumps({
                "status": "standby",
                "edge_online": False,
                "cache_missing": True,
                "ts_utc": ts,
            }).encode("utf-8")
            self._send(HTTPStatus.OK, "application/json; charset=utf-8", payload, head_only=head_only)
            return

        if path in HTML_CACHE_MAP:
            cached = _read_cached_bytes(HTML_CACHE_MAP[path])
            html_bytes = _inject_banner(cached) if cached else _fallback_html(path)
            self._send(HTTPStatus.OK, "text/html; charset=utf-8", html_bytes, head_only=head_only)
            return

        if path in TEXT_CACHE_MAP:
            fname, ctype = TEXT_CACHE_MAP[path]
            cached = _read_cached_bytes(fname)
            if not cached:
                cached = b"User-agent: *\nAllow: /\nSitemap: https://conwayagent.net/sitemap.xml\n" if path == "/robots.txt" else b'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://conwayagent.net/</loc></url><url><loc>https://conwayagent.net/facts</loc></url></urlset>'
            self._send(HTTPStatus.OK, ctype, cached, head_only=head_only)
            return

        payload = json.dumps({
            "error": "edge_node_reconnecting",
            "mode": "vps_standby",
            "retry_after_seconds": 15,
            "standby_facts": "https://conwayagent.net/api/facts",
            "ts_utc": ts,
        }).encode("utf-8")
        self._send(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "application/json; charset=utf-8",
            payload,
            extra_headers={"Retry-After": "15"},
            head_only=head_only,
        )

    def do_GET(self) -> None:  # noqa: N802
        self._handle(head_only=False)

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle(head_only=True)

    def do_POST(self) -> None:  # noqa: N802
        self._handle(head_only=False)

    def do_PUT(self) -> None:  # noqa: N802
        self._handle(head_only=False)

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle(head_only=False)


def main() -> None:
    STANDBY_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((BIND_HOST, BIND_PORT), StandbyHandler)
    server.serve_forever()


if __name__ == "__main__":
    main()

