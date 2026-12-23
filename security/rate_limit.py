"""In-memory sliding-window rate limiter middleware (no external deps).

Designed for single-process deployment (uvicorn without --workers). For
multi-process, swap the dict for Redis without touching call sites.

Default budgets (overridable in .env):
  RATE_LIMIT_WINDOW_SECONDS=60
  RATE_LIMIT_MAX_REQUESTS=120          # per window, per client
  RATE_LIMIT_BURST=20                  # short-term burst headroom
  RATE_LIMIT_EXEMPT_PATHS=/api/health,/api/version
"""

import math
import time
from collections import defaultdict
from typing import Dict, List, Set
from urllib.parse import urlparse
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from config import config


class _SlidingWindow:
    """Per-client list of recent timestamps with eager pruning."""

    def __init__(self, window: float):
        try:
            w = float(window)
        except (TypeError, ValueError):
            w = 60.0
        self.window = w if (math.isfinite(w) and w > 0) else 60.0
        self.hits: List[float] = []

    def prune(self, now: float) -> None:
        cutoff = now - self.window
        if self.hits and self.hits[0] <= cutoff:
            self.hits = [t for t in self.hits if t > cutoff]

    def add_and_check(self, now: float, limit: int, burst_limit: int = 0) -> bool:
        self.prune(now)
        if len(self.hits) >= limit:
            return False
        if 0 < burst_limit < limit:
            burst_cutoff = now - 5.0
            recent_burst = sum(1 for t in self.hits if t > burst_cutoff)
            if recent_burst >= burst_limit:
                return False
        self.hits.append(now)
        return True

    def retry_after(self, now: float) -> int:
        self.prune(now)
        if not self.hits:
            return 0
        return max(1, int(self.window - (now - self.hits[0])) + 1)


_STATIC_ASSET_EXACT = frozenset({
    "/astryx/tokens.css",
    "/frontend/astryx_tokens.css",
    "/favicon.ico",
    "/robots.txt",
})
_STATIC_ASSET_PREFIXES = ("/city/js/", "/static/", "/frontend/")


def _is_static_asset_path(path: str) -> bool:
    return path in _STATIC_ASSET_EXACT or path.startswith(_STATIC_ASSET_PREFIXES)


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, **kwargs):
        super().__init__(app, **kwargs)
        self._windows: Dict[str, _SlidingWindow] = defaultdict(
            lambda: _SlidingWindow(config.RATE_LIMIT_WINDOW_SECONDS)
        )
        self._exempt: Set[str] = set(
            p.strip()
            for p in (config.RATE_LIMIT_EXEMPT_PATHS or "/api/health,/api/version").split(",")
            if p.strip()
        )

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        method = request.method.upper()
        if path in self._exempt:
            return await call_next(request)
        if method in {"GET", "HEAD"} and _is_static_asset_path(path):
            return await call_next(request)

                # Exempt only the exact high-frequency dashboard polling endpoints.
        # A local reverse proxy makes external requests appear to originate from
        # loopback, so a blanket GET/HEAD exemption would also bypass rate limits
        # on public task details and client APIs.
        loopback_dashboard_reads = {
            "/api/autonomy/status",
            "/api/balance/history",
            "/api/livestream/status",
            "/api/catalog",
            "/api/whitelist",
            "/api/radar/summary",
            # RATE2 city polling reads (loopback only)
            "/api/facts",
            "/api/vault/status",
            "/api/cartorio/ledger",
            "/api/miner/leaderboard",
            "/api/x402/lightning/status",
            "/api/x402/lightning/ledger",
            "/api/city/merchants.json",
            "/api/city/market-screen",
        }
        if (
            request.client
            and request.client.host in ("127.0.0.1", "::1", "localhost")
            and method in {"GET", "HEAD"}
            and path in loopback_dashboard_reads
        ):
            return await call_next(request)

        client = self._client_key(request)
        now = time.time()
        window = self._windows[client]
        self._prune_clients(now)

        # Burst check (5s short window) then sustained window.
        try:
            burst_limit = int(getattr(config, "RATE_LIMIT_BURST", 0) or 0)
        except (TypeError, ValueError):
            burst_limit = 0
        sustained_limit = config.RATE_LIMIT_MAX_REQUESTS
        # Public frontends and external M2M discovery crawlers fire ~15-30 parallel
        # read requests during startup/discovery; give GET/HEAD public read routes
        # higher burst headroom while keeping write/payment mutations strictly capped.
        _public_read_prefixes = (
            "/api/city/",
            "/api/x402/",
            "/api/v1/services/catalog",
            "/api/cartorio/",
            "/api/pay-pass/",
            "/api/solana/",
            "/api/miner/",
            "/api/pool/",
            "/api/cri/",
            "/api/cognitive/",
            "/.well-known/",
        )
        _public_read_exact = {
            "/",
            "/storefront",
            "/openapi.json",
            "/llms.txt",
            "/api-docs",
            "/whitepaper",
            "/paper",
            "/api/stats",
            "/api/treasury/summary",
            "/api/vault/status",
            "/pay-pass",
            "/cri",
            "/founder", "/city", "/city/legacy", "/plots", "/city/plots", "/mining",
        }
        if (
            method in {"GET", "HEAD"}
            and sustained_limit >= 60
            and (path in _public_read_exact or path.startswith(_public_read_prefixes))
        ):
            sustained_limit = max(sustained_limit, 360)
            if burst_limit > 0:
                burst_limit = max(burst_limit, 60)
        elif (
            method == "POST"
            and sustained_limit >= 60
            and path in {
                "/api/x402/work",
                "/api/v1/services/quote",
                "/api/x402/lightning/invoice",
                "/api/city/presence/beat",
                "/api/city/presence/leave",
                "/api/city/plots/order",
            }
        ):
            # Allow x402 agents performing discovery + rapid quote bursts + live presence heartbeats without false 429s
            sustained_limit = max(sustained_limit, 240 if path in {"/api/city/presence/beat", "/api/city/presence/leave"} else 180)
            if burst_limit > 0:
                burst_limit = max(burst_limit, 40)
        if not window.add_and_check(now, sustained_limit, burst_limit=burst_limit):
            retry = window.retry_after(now)
            return JSONResponse(
                status_code=429,
                content={"error": "rate_limit_exceeded", "retry_after_seconds": retry},
                headers={"Retry-After": str(retry)},
            )

        return await call_next(request)

    # Bound the per-client table so forged client keys cannot grow process
    # memory indefinitely (DoS vector). Oldest entries are evicted first.
    _MAX_TRACKED_CLIENTS = 10_000

    def _prune_clients(self, now: float) -> None:
        if len(self._windows) <= self._MAX_TRACKED_CLIENTS:
            return
        cutoff = now - config.RATE_LIMIT_WINDOW_SECONDS
        stale = [k for k, w in self._windows.items() if not w.hits or w.hits[-1] <= cutoff]
        for k in stale:
            del self._windows[k]
        while len(self._windows) > self._MAX_TRACKED_CLIENTS:
            del self._windows[next(iter(self._windows))]

    @staticmethod
    def _client_key(request: Request) -> str:
        # SECURITY: Never trust unauthenticated X-Forwarded-For / CF-Connecting-IP.
        # Only trust X-Conway-Gateway-IP when peer is loopback AND the HMAC matches
        # the shared gateway/server secret configured in .secrets/.env.
        import hashlib as _hashlib
        import hmac as _hmac
        peer_ip = (request.client.host if request.client else None) or "unknown"
        if peer_ip in ("127.0.0.1", "::1", "localhost"):
            gw_ip = (request.headers.get("X-Conway-Gateway-IP") or "").strip()
            gw_sig = (request.headers.get("X-Conway-Gateway-Sig") or "").strip()
            secret = str(getattr(config, "OPERATOR_TOKEN", "") or getattr(config, "MAINNET_SIGNER_TOKEN", "") or "").strip()
            if gw_ip and gw_sig and secret:
                expected = _hmac.new(secret.encode("utf-8"), gw_ip.encode("utf-8"), _hashlib.sha256).hexdigest()[:24]
                if _hmac.compare_digest(gw_sig, expected):
                    return gw_ip
        return peer_ip


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add baseline security headers incl. a strict CSP for the dashboard."""

    @staticmethod
    def _safe_rpc_origin(rpc_url: str) -> str:
        """Return scheme://host[:port] only, stripping credentials, path, query, and fragments."""
        raw = (rpc_url or "").strip()
        if not raw:
            return "https://api.devnet.solana.com"
        try:
            parsed = urlparse(raw)
        except Exception:
            return "https://api.devnet.solana.com"
        host = parsed.hostname or ""
        if (
            parsed.scheme not in ("http", "https")
            or not host
            or any(ch in host for ch in " \t\r\n;'\"")
        ):
            return "https://api.devnet.solana.com"
        try:
            port = parsed.port
        except ValueError:
            return "https://api.devnet.solana.com"
        return f"{parsed.scheme}://{host}:{port}" if port else f"{parsed.scheme}://{host}"

    @classmethod
    def get_csp(cls, rpc_host: str = "") -> str:
        rpc = cls._safe_rpc_origin(rpc_host)
        return (
            "default-src 'none';"
            "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' https://unpkg.com https://cdnjs.cloudflare.com https://cdn.jsdelivr.net https://esm.sh;"
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com https://cdn.jsdelivr.net;"
            "img-src 'self' data: blob: https: https://fastapi.tiangolo.com;"
            "media-src 'self';"
            f"connect-src 'self' data: blob: https://unpkg.com https://cdnjs.cloudflare.com https://cdn.jsdelivr.net https://esm.sh {rpc} https://api.mainnet-beta.solana.com https://api.devnet.solana.com https://solana-rpc.publicnode.com https://pro-api.solscan.io;"
            "font-src 'self' data: https://fonts.gstatic.com https://cdnjs.cloudflare.com;"
            "frame-src 'self' https://www.youtube.com https://www.youtube-nocookie.com https://youtube.com https://player.twitch.tv https://*.twitch.tv https://player.kick.com https://kick.com;"
            "object-src 'none';"
            "base-uri 'self';"
            "form-action 'self';"
            "frame-ancestors 'none'"
        )

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        forwarded_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        if request.url.scheme == "https" or forwarded_proto == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        from config import config as _cfg  # local import to avoid circular
        rpc_host = _cfg.SOLANA_RPC_URL or "https://api.devnet.solana.com"
        response.headers["Content-Security-Policy"] = self.get_csp(rpc_host)
        return response
