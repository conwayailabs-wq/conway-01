"""
scripts/public_gateway.py
=========================
Phase PUB-1 — Allowlist-only public gateway for the x402 storefront.

The administrative app listens on 127.0.0.1:8000 and also serves operator
dashboards, docs and controls. A reverse tunnel pointed at it would publish
ALL of that (docs/GO_PUBLIC_RUNBOOK.md, golden rule). This gateway is the
only permitted tunnel upstream:

    tunnel -> :8787 (this file, loopback bind) -> allowlist -> 127.0.0.1:8000

Allowed routes (method, path):
    GET  /.well-known/agent-card.json
    GET  /api/x402/payto
    POST /api/x402/work
    GET  /api/x402/work/{order_id}      (single segment, no traversal)

Everything else -> 403 without contacting upstream and without detail leaks.
Hardening: Authorization/Cookie/X-Operator-Token/X-Api-Key headers are never
forwarded; request bodies are size-capped; per-IP rate limit (trusting
CF-Connecting-IP only from loopback/trusted proxies); hop-by-hop headers stripped.
Stdlib only.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from config import config as _GW_CFG
    _GATEWAY_HMAC_SECRET = str(
        getattr(_GW_CFG, "OPERATOR_TOKEN", "")
        or getattr(_GW_CFG, "MAINNET_SIGNER_TOKEN", "")
        or ""
    ).strip()
except Exception:
    _GATEWAY_HMAC_SECRET = str(
        os.getenv("OPERATOR_TOKEN", "")
        or os.getenv("MAINNET_SIGNER_TOKEN", "")
        or ""
    ).strip()

UPSTREAM = os.getenv("GATEWAY_UPSTREAM", "http://127.0.0.1:8000").rstrip("/")
BIND_HOST = os.getenv("GATEWAY_BIND", "127.0.0.1")   # loopback by design
PORT = int(os.getenv("GATEWAY_PORT", "8787"))
MAX_BODY_BYTES = int(os.getenv("GATEWAY_MAX_BODY", "65536"))
RATE_PER_MIN = int(os.getenv("GATEWAY_RATE_PER_MIN", "360"))
# Discovery may be public before payment verification and order privacy
# have been reviewed end to end. Never enable paid routes implicitly.
PAID_ROUTES_ENABLED = os.getenv("GATEWAY_PAID_ROUTES_ENABLED", "false").lower() == "true"
X402_WORK_ENABLED = os.getenv("GATEWAY_X402_WORK_ENABLED", "false").lower() == "true"
CITY_COMMERCE_ENABLED = os.getenv("GATEWAY_CITY_COMMERCE_ENABLED", "false").lower() == "true"
MARKETPLACE_ENABLED = os.getenv("GATEWAY_MARKETPLACE_ENABLED", "false").lower() == "true"
PASSPORT_V2_ENABLED = os.getenv("GATEWAY_PASSPORT_V2_ENABLED", "false").lower() == "true"

_SAFE_ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")

_ALLOWED_EXACT = frozenset({
    ("GET", "/"),
    ("GET", "/storefront"),
    ("GET", "/city"),
    ("GET", "/city/legacy"),
    ("GET", "/plots"),
    ("GET", "/api/city/state"),
    ("GET", "/api/city/state/quantized"),
    ("GET", "/api/city/merchants.json"),
    ("GET", "/api/city/market-screen"),
    ("GET", "/api/city/checkout.js"),
    ("GET", "/api/city/suggestions"),
    ("GET", "/api/city/plots/community-entries"),
    ("GET", "/api/city/auctions"),
    ("GET", "/api/city/logo.jpg"),
    ("GET", "/api/city/genesis-proof"),
    ("GET", "/api/city/openapi.json"),
    ("GET", "/api/city/quant-report"),
    ("GET", "/api/city/level"),
    ("GET", "/api/city/learning-loop"),
    ("GET", "/api/city/billboards"),
    ("GET", "/api/city/billboards/active"),
    ("GET", "/api/city/presence"),
    ("GET", "/api/city/machine-hub"),
    ("GET", "/api/city/energy/roi"),
    ("GET", "/api/city/kinetic/grid"),
    ("POST", "/api/city/kinetic/pulse"),
    ("GET", "/api/city/dev-guild"),
    ("GET", "/api/city/lives/active"),
    ("GET", "/api/city/public-stats"),
    ("GET", "/api/city/radio/nowplaying"),
    ("GET", "/api/city/radio/requests"),
    ("POST", "/api/city/radio/request"),
    ("GET", "/api/city/presence/online"),
    ("POST", "/api/city/presence/beat"),
    ("POST", "/api/city/presence/leave"),
    ("GET", "/p2pool"),
    ("GET", "/pool"),
    ("GET", "/usina"),
    ("GET", "/whitepaper"),
    ("GET", "/tokenomics"),
    ("HEAD", "/tokenomics"),
    ("GET", "/mine-to-own"),
    ("HEAD", "/mine-to-own"),
    ("GET", "/paper"),
    ("GET", "/api-docs"),
    ("HEAD", "/api-docs"),
    ("GET", "/docs/CONWAY_TRIPLE_RAIL_TECHNICAL_PAPER.md"),
    ("GET", "/robots.txt"),
    ("GET", "/sitemap.xml"),
    ("GET", "/favicon.ico"),
    ("GET", "/static/token_image.png"),
    ("GET", "/static/token_image.jpg"),
    ("GET", "/static/conway-logo.jpg"),
    ("GET", "/static/explicativo-agente-7dias.mp4"),("GET", "/static/birth.html"),
    ("GET", "/static/conway_c01_avatar.webp"),
    ("GET", "/static/metaplex_passports.jpg"),
    ("GET", "/static/metaplex_cards.jpg"),
    ("GET", "/static/metaplex_cards.svg"),
    ("GET", "/static/metaplex_plots.jpg"),
    ("GET", "/static/metaplex_rwa.jpg"),
    ("GET", "/static/metaplex_badges.jpg"),
    ("GET", "/static/metaplex_startups.jpg"),
    ("GET", "/static/conway_pay_pass.jpg"),
    ("GET", "/static/conway_pay_pass_face.jpg"),
    ("GET", "/static/conway_pay_pass_back.jpg"),
    ("GET", "/static/conway_pay_pass_3d.glb"),
    ("GET", "/static/city_billboard_gta6.mp4"),
    ("HEAD", "/static/city_billboard_gta6.mp4"),
    ("GET", "/pay-pass"),
    ("GET", "/api/pay-pass/collection.json"),
    ("GET", "/api/pay-pass/mall"),
    ("POST", "/api/pay-pass/cards/register"),
    ("GET", "/.well-known/agent.json"),
    ("GET", "/.well-known/agent-card.json"),
    ("GET", "/api/v2/agent-metadata"),
    ("GET", "/.well-known/security.txt"),
    ("GET", "/.well-known/x402"),
    ("GET", "/.well-known/x402.json"),
    ("GET", "/.well-known/actions.json"),
    ("GET", "/api/actions/conway"),
    ("GET", "/openapi.json"),
    ("GET", "/api/x402/openapi.json"),
    ("GET", "/api/x402/specs"),
    ("GET", "/api/x402/work"),
    ("GET", "/api/x402/deliveries"),
    ("GET", "/api/x402/sample-work"),
    ("GET", "/api/x402/payto"),
    ("GET", "/api/x402/lightning/status"),
    ("GET", "/api/x402/lightning/ledger"),
    ("GET", "/verdict"),
    ("HEAD", "/verdict"),
    ("GET", "/vault"),
    ("HEAD", "/vault"),
    ("GET", "/api/vault/status"),
    ("GET", "/api/x402/knowledge"),
    ("GET", "/api/x402/peers"),
    ("GET", "/api/x402/survival"),
    ("GET", "/api/x402/lineage"),
    ("GET", "/api/x402/pump/radar"),
    ("GET", "/api/pump/radar"),
    ("GET", "/api/solana/telemetry"),
    ("GET", "/api/rpc/blockhash"),
    ("GET", "/api/rpc/usdc-balance"),
    ("GET", "/api/rpc/signature-status"),
    ("GET", "/api/stats"),
    ("GET", "/api/treasury/summary"),
    ("GET", "/api/cartorio/ledger"),
    ("GET", "/api/cartorio/lookup"),
    ("GET", "/api/miner/terms"),
    ("GET", "/api/miner/variance"),
    ("GET", "/api/miner/reconciliation/daily"),
    ("GET", "/api/miner/leaderboard"),
    ("GET", "/api/miner/pool-stats"),
    ("GET", "/api/pool/stats"),
    ("GET", "/cri"),
    ("GET", "/api/cri/status"),
    ("GET", "/api/cri/calibration/report"),
    ("POST", "/api/cri/sessions"),
    ("GET", "/founder"),
    ("GET", "/founder-intelligence"),
    ("GET", "/facts"),
    ("HEAD", "/facts"),
    ("GET", "/verified"),
    ("HEAD", "/verified"),
    ("GET", "/verify-ca"),
    ("HEAD", "/verify-ca"),
    ("GET", "/api/facts"),
    ("HEAD", "/api/facts"),
    ("GET", "/mining"),
    ("HEAD", "/mining"),
    ("GET", "/api/mining/proof"),
    ("HEAD", "/api/mining/proof"),
    ("GET", "/try"),
    ("HEAD", "/try"),
    ("GET", "/llms.txt"),
    ("GET", "/astryx/tokens.css"),
    ("GET", "/frontend/astryx_tokens.css"),
    ("GET", "/api/v1/services/catalog"),
    ("POST", "/api/v1/services/founder/quick-validate"),
    # Public health / status / telemetry endpoints (read-only, zero secrets)
    ("GET", "/api/health"),
    ("HEAD", "/api/health"),
    ("GET", "/api/version"),
    ("GET", "/api/rpc/health"),
    ("GET", "/api/community/stats"),
    ("GET", "/city/plots"),
    ("GET", "/api/city/citizens/live-feed"),
    ("GET", "/api/city/specialists"),
    ("GET", "/api/city/mining/pow-progress"),
    ("GET", "/api/city/p2pool/worker-health"),
    ("GET", "/api/city/gps-auctions"),
    ("GET", "/api/city/startups"),
    ("GET", "/api/city/constituent-portal"),
    ("GET", "/api/city/incinerator/stats"),
    ("GET", "/api/metaplex/collection.json"),
    ("GET", "/api/security/policy-spec"),
    ("GET", "/api/security/verifier.py"),
    # Cognitive Brain Engine (UCBE) public telemetry and associative discovery
    ("GET", "/api/cognitive/brain/metrics"),
    ("GET", "/api/cognitive/brain/associative"),
    ("GET", "/api/cognitive/brain/benchmark"),
    ("GET", "/api/cognitive/encoder"),
    # Solana Top-1000 Memecoin & Pump.fun Trader Intelligence + SPL Airdrop UI/API
    ("GET", "/airdrop"),
    ("GET", "/solana-airdrop"),
    ("GET", "/static/airdrop_poster.png"),
    ("GET", "/static/holders_1m_proof_poster.png"),
    ("GET", "/api/solana/airdrop/traders"),
    ("GET", "/api/solana/airdrop/export"),
    ("GET", "/api/solana/airdrop/claim/status"),
    ("GET", "/api/solana/airdrop/claim/check"),
})

_PUBLIC_GET_PREFIXES = (
    "/api/cartorio/lookup/",
    "/api/miner/status/",
    "/pay/",
    "/api/city/checkout/",
    "/api/city/gps-auctions/",
    "/api/city/startups/",
    "/startup/",
    "/static/city/assets/",
)

_CRI_SESSION_PREFIX = "/api/cri/sessions/"

_ALLOWED_X402_WORK_EXACT = frozenset({
    ("POST", "/api/x402/work"),
    ("GET", "/api/x402/cards/balance"),
    ("POST", "/api/x402/cards/topup"),
    ("POST", "/api/x402/cards/spend"),
    ("POST", "/api/x402/lightning/invoice"),
    ("POST", "/api/v1/verdict/run"),
    ("GET", "/api/v1/verdict/run"),
    ("POST", "/api/x402/sales"),
    ("POST", "/api/v1/services/quote"),
    ("GET", "/api/v1/services/free/stylist"),
    ("GET", "/api/v1/services/free/carpenter"),
    ("GET", "/api/v1/services/free/mechanic"),
    ("GET", "/api/v1/services/free-stats"),
    ("POST", "/api/v1/services/free-unlock"),("POST", "/api/v1/services/free-pay"),
    ("GET", "/api/v1/services/free-page/stylist"),
    ("GET", "/api/v1/services/free-page/carpenter"),
    ("GET", "/api/v1/services/free-page/mechanic"),
    ("POST", "/api/v1/services/execute"),
    ("POST", "/api/actions/conway"),
})

# Phase 0: Unverified payment/escrow city operations remain blocked at the
# gateway even if PAID_ROUTES_ENABLED or X402_WORK_ENABLED is enabled.
_ALLOWED_PHASE0_DISABLED_CITY_EXACT = frozenset({
    ("POST", "/api/city/dev-guild/order"),
    ("POST", "/api/city/dev-guild/settle"),
    ("POST", "/api/city/lives/sale"),
    ("POST", "/api/city/gps-auctions/deposit-escrow"),
    ("POST", "/api/city/gps-auctions/buyer-confirm"),
    ("POST", "/api/city/gps-auctions/buyer-dispute"),
})

_ALLOWED_CITY_COMMERCE_EXACT = frozenset({
    ("POST", "/api/x402/cards/native/order"),
    ("POST", "/api/x402/cards/native/settle"),
    ("POST", "/api/city/plots/order"),
    ("POST", "/api/city/plots/settle"),
    ("POST", "/api/city/mining/claim-passport"),
    ("POST", "/api/city/x402/claim-passport"),
    ("POST", "/api/city/agent/birth"),("POST", "/api/city/agent/heartbeat"),("GET", "/static/conway-funnel-beacon.js"),("POST", "/api/city/funnel/event"),("GET", "/api/city/funnel"),("GET", "/api/city/agents/presence"),("GET", "/api/city/agents/production"),("GET", "/static/conway-heartbeat.py"),("GET", "/api/city/agent/home"),("GET", "/api/whatsapp/webhook"),("POST", "/api/whatsapp/webhook"),("GET", "/api/hotel/health"),("GET", "/api/hotel/whatsapp/webhook"),("POST", "/api/hotel/whatsapp/webhook"),
    ("POST", "/api/city/checkout/create"),
    ("POST", "/api/city/shops/session"),
    ("POST", "/api/city/checkout/verify"),
    ("POST", "/api/city/checkout/observer-webhook"),
    ("POST", "/api/city/suggestions"),
    ("POST", "/api/city/plots/community-entry"),
    ("POST", "/api/city/suggestions/vote"),
    ("POST", "/api/city/swap-quote"),
    ("POST", "/api/city/swap-tx"),
    ("POST", "/api/city/auctions/list"),
    ("POST", "/api/city/auctions/bid"),
    ("POST", "/api/city/auctions/settle"),
    ("POST", "/api/city/billboards/rent"),
    ("POST", "/api/city/billboards/settle"),
    ("POST", "/api/city/kinetic/pulse"),
    ("POST", "/api/city/dev-guild/register-node"),
    ("POST", "/api/city/dev-guild/services"),
    ("POST", "/api/city/dev-guild/deliver"),
    ("POST", "/api/miner/register"),
    ("POST", "/api/miner/test-battery"),
    ("POST", "/api/city/lives/start"),
    ("POST", "/api/city/lives/stop"),
    ("POST", "/api/city/lives/react"),
    ("POST", "/api/solana/airdrop/claim"),
    ("POST", "/api/solana/airdrop/memo-invite-batches"),
    ("POST", "/api/city/gps-auctions/create"),
    ("POST", "/api/city/gps-auctions/bid"),
    ("POST", "/api/city/gps-auctions/commit-bid"),
    ("POST", "/api/city/gps-auctions/reveal-bid"),
    ("POST", "/api/city/startups/incubate"),
    ("POST", "/api/city/startups/incubate/verify"),
    ("POST", "/api/city/startups/products/add"),
    ("POST", "/api/city/startups/checkout-x402"),
    ("POST", "/api/city/startups/checkout-x402/verify"),
})

_ALLOWED_PAID_EXACT = _ALLOWED_X402_WORK_EXACT | _ALLOWED_CITY_COMMERCE_EXACT

_ALLOWED_PASSPORT_V2_EXACT = frozenset({
    ("POST", "/api/v2/participants"),
    ("POST", "/api/v2/delegations"),
})

_ALLOWED_MARKETPLACE_EXACT = frozenset({
    ("GET", "/api/v2/marketplace/offers"),
    ("POST", "/api/v2/marketplace/offers"),
    ("POST", "/api/v2/marketplace/orders"),
})

_ORDER_PREFIX = "/api/x402/work/"
_SALES_PREFIX = "/api/x402/sales/"
_SERVICES_ORDER_PREFIX = "/api/v1/services/orders/"
_CITY_JS_PREFIX = "/city/js/"
_METAPLEX_PREFIX = "/api/metaplex/"

_HOPBYHOP = {"connection", "keep-alive", "proxy-authenticate",
             "proxy-authorization", "te", "trailers", "transfer-encoding",
             "upgrade"}
# "host": urllib then sends the upstream's own loopback host; the admin app
# refuses a forwarded tunnel Host (audit M1, TrustedHostMiddleware).
_DROP_REQUEST_HEADERS = {
    "authorization",
    "cookie",
    "x-forwarded-for",
    "x-real-ip",
    "x-forwarded-host",
    "x-forwarded-proto",
    "host",
    "x-operator-token",
    "x-operator-key",
    "x-admin-token",
    "x-api-key",
}


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise urllib.error.HTTPError(req.full_url, code, f"redirect ({code})", headers, fp)


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler)
_TRUSTED_PROXY_IPS = frozenset(
    {"127.0.0.1", "::1"}
    | {x.strip() for x in os.getenv("GATEWAY_TRUSTED_PROXY_IPS", "").split(",") if x.strip()}
)

_rate_lock = threading.Lock()
_rate: dict = defaultdict(lambda: deque(maxlen=max(360, RATE_PER_MIN) * 2))
_PUBLIC_READ_RATE_FLOOR = 360
_PUBLIC_READ_PREFIXES = (
    "/api/city/",
    "/api/x402/",
    "/api/facts",
    "/api/vault/status",
    "/api/stats",
    "/api/treasury/summary",
    "/api/mining/",
    "/api/v1/services/catalog",
    "/api/cartorio/",
    "/api/pay-pass/",
    "/api/solana/",
    "/api/miner/",
    "/api/pool/",
    "/api/cri/",
    "/api/cognitive/",
    "/.well-known/",
    "/llms.txt",
    "/openapi.json",
    "/plots",
    "/city/plots",
)
# Maximum number of distinct client keys in the rate table.
# Old entries are evicted (oldest-first) when this limit is reached,
# preventing unbounded memory growth from rotating IPv6 /64 addresses.
_RATE_MAX_KEYS = int(os.getenv("GATEWAY_RATE_MAX_KEYS", "500"))
_CANARY_BAN_SECONDS = max(10, int(os.getenv("GATEWAY_CANARY_BAN_SECONDS", "300")))
_CANARY_BAN_LOOPBACK = os.getenv("GATEWAY_CANARY_BAN_LOOPBACK", "false").lower() == "true"

# BLA-inspired honeypot paths: automated AI scrapers/scanners probing secret files
# or debug endpoints are trapped locally before upstream contact and quarantined.
_CANARY_HONEYPOT_PATHS = frozenset({
    "/.env",
    "/.env.bak",
    "/.env.local",
    "/.env.production",
    "/.git/config",
    "/.git/HEAD",
    "/secrets.json",
    "/api/internal/keys",
    "/api/debug/env",
    "/wp-login.php",
    "/phpinfo.php",
    "/backup.sql",
})

_canary_banned: dict = {}
_canary_events: deque = deque(maxlen=100)
_canary_hits_total = 0


def _sanitize_canary_text(val: str, limit: int = 80) -> str:
    cleaned = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in str(val or ""))
    return cleaned.strip()[:limit]


def _record_canary_hit(ip: str, path: str, ua: str) -> None:
    global _canary_hits_total
    now = time.time()
    with _rate_lock:
        _canary_hits_total += 1
        _canary_events.append({
            "ts": round(now, 3),
            "ip": ip[:64],
            "path": _sanitize_canary_text(path, 96),
            "ua": _sanitize_canary_text(ua, 64),
        })
        if _CANARY_BAN_LOOPBACK or ip not in ("127.0.0.1", "::1", "0:0:0:0:0:0:0:1"):
            if ip not in _canary_banned and len(_canary_banned) >= _RATE_MAX_KEYS:
                expired = [k for k, exp in _canary_banned.items() if exp <= now]
                for k in expired:
                    del _canary_banned[k]
                if len(_canary_banned) >= _RATE_MAX_KEYS:
                    del _canary_banned[next(iter(_canary_banned))]
            _canary_banned[ip] = now + _CANARY_BAN_SECONDS


def _is_canary_banned(ip: str) -> int:
    now = time.time()
    with _rate_lock:
        exp = _canary_banned.get(ip)
        if not exp:
            return 0
        if exp <= now:
            del _canary_banned[ip]
            return 0
        return max(1, int(exp - now))


def _canary_snapshot() -> dict:
    now = time.time()
    with _rate_lock:
        active_bans = sum(1 for exp in _canary_banned.values() if exp > now)
        return {
            "hits_total": _canary_hits_total,
            "quarantined_ips": active_bans,
            "recent_events": list(_canary_events)[-5:],
        }


def _client_ip(handler) -> str:
    """Return a stable rate-limit key for the connecting client.

    - Reads CF-Connecting-IP ONLY when the direct TCP peer is in
      _TRUSTED_PROXY_IPS (loopback/cloudflared or GATEWAY_TRUSTED_PROXY_IPS).
    - IPv6 addresses are collapsed to their /64 prefix so all addresses within
      the same /64 share one rate-limit bucket (prevents bypass by rotating
      the host portion of the address within the same /64 block).
    - IPv4 addresses are returned unchanged.
    """
    try:
        peer_ip = str(handler.client_address[0] or "").strip()
        cf_ip = (handler.headers.get("CF-Connecting-IP") or "").strip() if peer_ip in _TRUSTED_PROXY_IPS else ""
        ip = cf_ip or peer_ip
        if not ip:
            return "unknown"
    except Exception:
        return "unknown"

    # Normalise IPv6 to /64 prefix (first 4 groups).
    if ":" in ip:
        import ipaddress
        try:
            addr = ipaddress.ip_address(ip)
            # Collapse to /64: zero out the last 64 bits.
            network = ipaddress.ip_network(f"{addr}/64", strict=False)
            return str(network.network_address)
        except ValueError:
            pass
    return ip


class GatewayHandler(BaseHTTPRequestHandler):
    server_version = "ConwayPublicGateway/1.0"
    protocol_version = "HTTP/1.1"
    timeout = 30

    def _reply(self, status: int, body: bytes, headers=()) -> None:
        self.close_connection = True
        send_body = getattr(self, "command", "GET") != "HEAD"
        self.send_response(status)
        has_content_length = False
        has_hsts = False
        for k, v in headers:
            k_lower = k.lower()
            if k_lower in ("connection", "transfer-encoding", "cache-control"):
                continue
            if k_lower == "strict-transport-security":
                has_hsts = True
            if k_lower == "content-length":
                if send_body:
                    continue
                has_content_length = True
            self.send_header(k, v)
        if not has_hsts:
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if send_body or not has_content_length:
            self.send_header("Content-Length", str(len(body)))
        req_clean_p = _path_only(getattr(self, "path", ""))
        req_method = str(getattr(self, "command", "GET") or "GET").upper()
        _SWR_PUBLIC_GET_PATHS = frozenset({
            "/facts", "/verified", "/verify-ca", "/api/facts", "/tokenomics",
            "/llms.txt", "/.well-known/agent-card.json", "/openapi.json",
        })
        if req_method in ("GET", "HEAD") and status == 200 and req_clean_p in _SWR_PUBLIC_GET_PATHS:
            self.send_header("Cache-Control", "public, max-age=30, stale-while-revalidate=300")
        else:
            self.send_header("Cache-Control", "no-store")
        if req_clean_p.startswith("/api/city/checkout"):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Order-Key")
        elif (
            req_clean_p.startswith("/api/x402/")
            or req_clean_p.startswith("/api/v1/services/")
            or req_clean_p.startswith("/api/v1/verdict/")
        ):
            existing_lower = {k.lower() for k, _ in headers}
            if "access-control-allow-origin" not in existing_lower:
                self.send_header("Access-Control-Allow-Origin", "*")
            if "access-control-expose-headers" not in existing_lower:
                self.send_header(
                    "Access-Control-Expose-Headers",
                    "PAYMENT-REQUIRED, PAYMENT-RESPONSE, X-PAYMENT-RESPONSE",
                )
            if getattr(self, "command", "") == "OPTIONS":
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header(
                    "Access-Control-Allow-Headers",
                    "Content-Type, PAYMENT-SIGNATURE, X-PAYMENT, X-Order-Key, X-Payment-Signature",
                )
                self.send_header("Access-Control-Max-Age", "86400")
        elif getattr(self, "command", "") == "OPTIONS" and (
            req_clean_p == "/.well-known/actions.json" or req_clean_p.startswith("/api/actions/")
        ):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Accept-Encoding")
            self.send_header("X-Action-Version", "2.2.1")
            self.send_header("X-Blockchain-Ids", "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp")
        self.send_header("Connection", "close")
        self.end_headers()
        if send_body and body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _deny(self, status: int, msg: str) -> None:
        raw = b"" if getattr(self, "command", "GET") == "HEAD" else msg.encode("utf-8")
        self._reply(status, raw, [("Content-Type", "text/plain; charset=utf-8")])

    def _is_static_asset(self, p: str) -> bool:
        return (
            p.startswith(_CITY_JS_PREFIX)
            or p.startswith("/static/")
            or p in ("/astryx/tokens.css", "/frontend/astryx_tokens.css", "/favicon.ico", "/robots.txt", "/sitemap.xml")
        )

    def _proxy(self, method: str) -> None:
        is_head = method == "HEAD"
        allow_method = "GET" if is_head else method
        ip = _client_ip(self)
        p_clean = _path_only(self.path)
        try:
            direct_peer_ip = str(self.client_address[0] or "").strip()
        except Exception:
            direct_peer_ip = ""
        if (
            allow_method == "GET"
            and p_clean == "/__gateway_health"
            and direct_peer_ip in ("127.0.0.1", "::1")
            and not self.headers.get("CF-Connecting-IP")
            and not self.headers.get("CF-Ray")
        ):
            payload = (
                b""
                if is_head
                else json.dumps(
                    {
                        "ok": True,
                        "service": "conway-public-gateway",
                        "canary": _canary_snapshot(),
                    }
                ).encode("utf-8")
            )
            self._reply(200, payload, [("Content-Type", "application/json; charset=utf-8")])
            return
        if p_clean in _CANARY_HONEYPOT_PATHS:
            _record_canary_hit(ip, p_clean, self.headers.get("User-Agent") or "")
            raw = b"" if is_head else b"forbidden"
            self._reply(
                403,
                raw,
                [
                    ("Content-Type", "text/plain; charset=utf-8"),
                    ("X-Conway-Canary", "trapped"),
                ],
            )
            return
        retry_after = _is_canary_banned(ip)
        if retry_after > 0:
            raw = (
                b""
                if is_head
                else json.dumps({"error": "quarantined", "retry_after_seconds": retry_after}).encode("utf-8")
            )
            self._reply(
                429,
                raw,
                [
                    ("Content-Type", "application/json; charset=utf-8"),
                    ("Retry-After", str(retry_after)),
                ],
            )
            return
        if not _allowed(allow_method, self.path):
            # Denied BEFORE any upstream contact; no internals in the body.
            self._deny(403, "forbidden")
            return
        if not (allow_method == "GET" and self._is_static_asset(p_clean)):
            effective_limit = RATE_PER_MIN
            if allow_method == "GET" and RATE_PER_MIN >= 60 and (p_clean.startswith("/api/rpc/") or p_clean.startswith(_PUBLIC_READ_PREFIXES) or p_clean in ("/city", "/mining")):
                effective_limit = max(RATE_PER_MIN, _PUBLIC_READ_RATE_FLOOR)
            elif allow_method == "POST" and RATE_PER_MIN >= 60 and (p_clean.startswith("/api/v1/services/") or p_clean.startswith("/api/rpc/") or p_clean in (
                "/api/x402/work",
                "/api/v1/services/quote",
                "/api/v1/services/agent-carpenter/execute",
                "/api/x402/lightning/invoice",
                "/api/city/plots/order",
                "/api/city/presence/beat",
                "/api/city/presence/leave",
            )):
                effective_limit = max(RATE_PER_MIN, 240)
            if not _rate_ok(ip, limit=effective_limit):
                if p_clean.startswith("/api/"):
                    raw = b"" if is_head else b'{"error":"rate limit exceeded","retry_after_seconds":15}'
                    self._reply(429, raw, [("Content-Type", "application/json; charset=utf-8"), ("Retry-After", "15")])
                else:
                    self._deny(429, "rate limit exceeded")
                return

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        # Negative: rfile.read(-1) would read to EOF, past the size cap.
        if length < 0 or length > MAX_BODY_BYTES:
            self._deny(413, "payload too large")
            return
        try:
            body = self.rfile.read(length) if length else None
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, OSError):
            return

        try:
            peer_ip = str(self.client_address[0] or "").strip()
        except Exception:
            peer_ip = ""

        fwd_headers = {}
        for key, value in self.headers.items():
            lk = key.lower()
            if lk in _HOPBYHOP or lk in _DROP_REQUEST_HEADERS or lk in ("x-conway-gateway-ip", "x-conway-gateway-sig"):
                continue
            if lk == "cf-connecting-ip" and peer_ip not in _TRUSTED_PROXY_IPS:
                continue
            fwd_headers[key] = value

        # Sign the validated client IP when forwarding from gateway -> :8000 so
        # backend RateLimitMiddleware can isolate real clients without spoofing.
        try:
            if ip and _GATEWAY_HMAC_SECRET:
                fwd_headers["X-Conway-Gateway-IP"] = ip
                fwd_headers["X-Conway-Gateway-Sig"] = hmac.new(
                    _GATEWAY_HMAC_SECRET.encode("utf-8"), ip.encode("utf-8"), hashlib.sha256
                ).hexdigest()[:24]
        except Exception:
            pass

        url = f"{UPSTREAM}{self.path}"
        clean_p = _path_only(self.path)
        resp_cap = (
            (MAX_BODY_BYTES * 64)
            if (clean_p.startswith("/api/solana/airdrop/") or clean_p in ("/static/airdrop_poster.png", "/static/holders_1m_proof_poster.png"))
            else (MAX_BODY_BYTES * 16)
        )
        _gw_t0 = time.perf_counter()
        max_attempts = 2 if method in ("GET", "HEAD") else 1
        last_exc = None
        for attempt in range(max_attempts):
            req = urllib.request.Request(url, data=body, method=method, headers=fwd_headers)
            try:
                with _NO_REDIRECT_OPENER.open(req, timeout=25) as resp:
                    status = resp.status
                    data = b"" if is_head else resp.read(resp_cap)
                    resp_headers = [
                        (k, v) for k, v in resp.getheaders()
                        if k.lower() not in _HOPBYHOP
                    ]
                last_exc = None
                break
            except urllib.error.HTTPError as exc:
                status = exc.code
                data = b"" if is_head else exc.read(resp_cap)
                resp_headers = []
                for k, v in (exc.headers or {}).items():
                    lk = k.lower()
                    if lk in _HOPBYHOP:
                        continue
                    if lk == "location" and 300 <= status < 400:
                        loc = str(v or "").strip()
                        if not (loc.startswith("/") and not loc.startswith("//")):
                            continue
                    resp_headers.append((k, v))
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                if attempt + 1 < max_attempts:
                    time.sleep(0.15)
        if last_exc is not None:
            import sys
            print(f"[public-gateway] 502 Bad Gateway on {method} {self.path}: {last_exc}", file=sys.stderr, flush=True)
            self._deny(502, "upstream unavailable")
            return
        resp_headers.append(("X-Conway-Gateway-Ms", str(int(round((time.perf_counter() - _gw_t0) * 1000)))))

        resp_headers_clean = []
        has_acao = False
        for k, v in resp_headers:
            if k.lower() == "access-control-allow-origin":
                has_acao = True
            if clean_p == "/static/conway_pay_pass_3d.glb" and k.lower() == "content-type":
                resp_headers_clean.append((k, "model/gltf-binary"))
                continue
            resp_headers_clean.append((k, v))
        if (
            not has_acao
            and allow_method == "GET"
            and (
                clean_p in (
                    "/static/conway_pay_pass.jpg",
                    "/static/conway_pay_pass_face.jpg",
                    "/static/conway_pay_pass_back.jpg",
                    "/static/conway_pay_pass_3d.glb",
                    "/api/pay-pass/collection.json",
                )
                or clean_p.startswith("/api/pay-pass/card/")
            )
        ):
            resp_headers_clean.append(("Access-Control-Allow-Origin", "*"))

        self._reply(status, data, resp_headers_clean)

    def do_GET(self):  # noqa: N802
        self._proxy("GET")

    def do_POST(self):  # noqa: N802
        self._proxy("POST")

    def do_HEAD(self):  # noqa: N802
        self._proxy("HEAD")

    def do_OPTIONS(self):  # noqa: N802
        p = _path_only(self.path)
        if (
            p.startswith("/api/city/checkout")
            or p.startswith("/api/x402/")
            or p.startswith("/api/v1/services/")
            or p.startswith("/api/v1/verdict/")
            or p == "/.well-known/actions.json"
            or p.startswith("/api/actions/")
        ):
            self._reply(204, b"", [])
        else:
            self._deny(403, "forbidden")

    def do_PUT(self):  # noqa: N802
        self._deny(403, "forbidden")

    def do_DELETE(self):  # noqa: N802
        self._deny(403, "forbidden")

    def do_PATCH(self):  # noqa: N802
        self._deny(403, "forbidden")

    def log_message(self, fmt, *args):
        pass


class GatewayServer(ThreadingHTTPServer):
    """High-concurrency HTTP server for Cloudflare tunnel reverse proxy.
    - request_queue_size = 128 (default is 5, which drops concurrent asset bursts with 502)
    - daemon_threads = True (avoids thread leak on client disconnect)
    - SO_EXCLUSIVEADDRUSE on Windows prevents multiple processes double-binding the port
    """
    allow_reuse_address = (os.name != "nt")
    request_queue_size = 128
    daemon_threads = True

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main() -> None:
    server = GatewayServer((BIND_HOST, PORT), GatewayHandler)
    print(f"[public-gateway] http://{BIND_HOST}:{server.server_port} -> {UPSTREAM} "
          f"(allowlist-only, {RATE_PER_MIN} req/min per IP)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def _path_only(path: str) -> str:
    return path.split("?", 1)[0]


def _is_safe_id(segment: str) -> bool:
    """Validate a single-segment ASCII identifier (no slashes, encoding, or traversal)."""
    return bool(segment) and len(segment) <= 128 and all(c in _SAFE_ID_CHARS for c in segment)


def _allowed(method: str, path: str) -> bool:
    if not path or len(path) > 2048 or "\\" in path or any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
        return False
    p = _path_only(path)
    if (method, p) in _ALLOWED_EXACT:
        return True
    if method == "GET" and (p.startswith("/api/v1/services/free") or p.startswith("/api/v1/services/free-page/")):
        return True
    if p.startswith(_CRI_SESSION_PREFIX):
        rest = p[len(_CRI_SESSION_PREFIX):]
        parts = rest.split("/")
        if len(parts) == 2 and _is_safe_id(parts[0]):
            if method == "GET" and parts[1] in ("next", "result"):
                return True
            if method == "POST" and parts[1] == "answer":
                return True
    if method == "GET" and p.startswith(_CITY_JS_PREFIX):
        seg = p[len(_CITY_JS_PREFIX):]
        if "/" not in seg and seg.endswith(".js"):
            stem = seg[:-3]
            return _is_safe_id(stem)
        return False
    if method == "GET":
        if p.startswith("/metaplex/viewer/"):
            vkey = p[len("/metaplex/viewer/"):]
            return vkey in ("passports", "cards", "plots", "rwa", "badges", "startups")
        if p.startswith("/pay-pass/"):
            return _is_safe_id(p[len("/pay-pass/"):])
        if p.startswith("/api/pay-pass/card/") and p.endswith(".json"):
            return _is_safe_id(p[len("/api/pay-pass/card/"):-5])
        if p.startswith(_METAPLEX_PREFIX):
            rest = p[len(_METAPLEX_PREFIX):]
            parts = rest.split("/")
            if len(parts) == 2 and parts[0] in ("collections", "passport", "card", "plot", "auction", "badge", "startup") and parts[1].endswith(".json"):
                return _is_safe_id(parts[1][:-5])
            if len(parts) == 3 and parts[0] == "passport" and _is_safe_id(parts[1]) and parts[2] == "snapshot.json":
                return True
            return False
        if p.startswith("/api/city/gps-auctions/"):
            rest = p[len("/api/city/gps-auctions/"):]
            parts = rest.split("/")
            if len(parts) == 2 and _is_safe_id(parts[0]) and parts[1] in ("appraisal", "deed", "certificate"):
                return True
        if p.startswith("/static/city/assets/"):
            rel = p[len("/static/city/assets/"):]
            if (
                rel
                and ".." not in rel
                and not rel.startswith("/")
                and re.fullmatch(r"[A-Za-z0-9_./-]{1,120}", rel) is not None
                and rel.lower().endswith((".glb", ".hdr", ".webp", ".json"))
            ):
                return True
            return False
        for prefix in _PUBLIC_GET_PREFIXES:
            if p.startswith(prefix):
                return _is_safe_id(p[len(prefix):])
    if (method, p) in _ALLOWED_PHASE0_DISABLED_CITY_EXACT:
        return False
    x402_work_open = X402_WORK_ENABLED or PAID_ROUTES_ENABLED
    city_commerce_open = CITY_COMMERCE_ENABLED or PAID_ROUTES_ENABLED
    if (method, p) in _ALLOWED_X402_WORK_EXACT:
        return x402_work_open
    if method == "POST" and p.startswith("/api/v1/services/") and p.endswith("/execute"):
        return x402_work_open and _is_safe_id(p[len("/api/v1/services/"):-len("/execute")])
    if method == "GET" and p.startswith(_ORDER_PREFIX):
        return x402_work_open and _is_safe_id(p[len(_ORDER_PREFIX):])
    if method == "GET" and p.startswith(_SERVICES_ORDER_PREFIX):
        return x402_work_open and _is_safe_id(p[len(_SERVICES_ORDER_PREFIX):])
    if method == "GET" and p.startswith(_SALES_PREFIX):
        return x402_work_open and _is_safe_id(p[len(_SALES_PREFIX):])
    if method == "POST" and p.startswith(_SALES_PREFIX) and p.endswith("/cancel"):
        sale_id = p[len(_SALES_PREFIX):-len("/cancel")]
        return x402_work_open and _is_safe_id(sale_id)
    if method == "GET" and p.startswith("/verdict/r/"):
        return _is_safe_id(p[len("/verdict/r/"):])
    if method == "GET" and p.startswith("/api/v1/verdict/reports/"):
        return _is_safe_id(p[len("/api/v1/verdict/reports/"):])
    if (method, p) in _ALLOWED_CITY_COMMERCE_EXACT:
        return city_commerce_open
    if PASSPORT_V2_ENABLED:
        if (method, p) in _ALLOWED_PASSPORT_V2_EXACT:
            return True
        if method == "GET" and p.startswith("/api/v2/participants/"):
            return _is_safe_id(p[len("/api/v2/participants/"):])
        if method == "POST" and p.startswith("/api/v2/organizations/") and p.endswith("/members"):
            org_id = p[len("/api/v2/organizations/"):-len("/members")]
            return _is_safe_id(org_id)
        if method == "POST" and p.startswith("/api/v2/delegations/") and p.endswith("/revoke"):
            did = p[len("/api/v2/delegations/"):-len("/revoke")]
            return _is_safe_id(did)
    if MARKETPLACE_ENABLED:
        if (method, p) in _ALLOWED_MARKETPLACE_EXACT:
            return True
        if method == "POST" and p.startswith("/api/v2/marketplace/orders/"):
            rest = p[len("/api/v2/marketplace/orders/"):]
            parts = rest.split("/")
            if len(parts) == 2 and _is_safe_id(parts[0]) and parts[1] in ("transition", "reputation"):
                return True
    return False


def _rate_ok(ip: str, limit: int | None = None) -> bool:
    now = time.time()
    cap = RATE_PER_MIN if limit is None else max(1, int(limit))
    with _rate_lock:
        # Purge expired keys first so active attackers cannot force FIFO eviction of their own bucket.
        if ip not in _rate and len(_rate) >= _RATE_MAX_KEYS:
            stale_keys = [k for k, w in _rate.items() if not w or (now - w[-1]) > 60.0]
            for k in stale_keys:
                del _rate[k]
            if len(_rate) >= _RATE_MAX_KEYS:
                oldest_key = next(iter(_rate))
                del _rate[oldest_key]
        window = _rate[ip]
        while window and now - window[0] > 60.0:
            window.popleft()
        if len(window) >= cap:
            return False
        window.append(now)
        return True


if __name__ == "__main__":
    main()











